"""Builds the real implementations from Settings.

The only module that knows which vendors are behind the interfaces, so swapping the
database or the embedding provider means changing this file and nothing else.
"""

from typing import Any

from psycopg_pool import ConnectionPool

from kb_service.answering import RagAnswerer
from kb_service.embedding import OpenAIEmbedder
from kb_service.generation import OpenAIGenerator
from kb_service.interfaces import VectorIndex
from kb_service.pgvector_index import PgVectorIndex
from kb_service.retrieval import IndexRetriever
from kb_service.settings import KnowledgeBase, Settings
from kb_service.warmup import KeepWarm

# OpenAI's client closes idle connections after 5 seconds by default. Questions on a call
# are 10-20 seconds apart, so each one would otherwise open a new connection (a DNS lookup
# and a TLS handshake) while the caller waits.
_KEEPALIVE_SECONDS = 300.0

# Nobody is waiting while documents are ingested, and a batch of 64 passages takes longer to
# embed than one question, so ingest gets more time than answering does.
_INGEST_TIMEOUT_SECONDS = 30.0


def build_openai_client(settings: Settings, max_retries: int, timeout: float | None = None) -> Any:
    # The openai package bundles its own copy of httpx, so use its public client and limits
    # types rather than importing httpx, which the service image doesn't install.
    from openai import DEFAULT_CONNECTION_LIMITS, DefaultHttpxClient, OpenAI

    limits = type(DEFAULT_CONNECTION_LIMITS)(
        max_connections=100, max_keepalive_connections=10, keepalive_expiry=_KEEPALIVE_SECONDS
    )
    http_client = DefaultHttpxClient(limits=limits)
    return OpenAI(
        api_key=settings.openai_api_key,
        timeout=timeout or settings.openai_timeout_seconds,
        max_retries=max_retries,
        http_client=http_client,
    )


def build_warmup(client: Any, settings: Settings) -> KeepWarm:
    """A free request (no tokens) on a timer, so one connection to OpenAI is always open."""
    return KeepWarm(lambda: client.models.retrieve(settings.chat_model), settings.warm_interval_seconds)


def build_embedder(settings: Settings, client: Any = None) -> OpenAIEmbedder:
    client = client or build_openai_client(settings, max_retries=2, timeout=_INGEST_TIMEOUT_SECONDS)
    return OpenAIEmbedder(client, settings.embedding_model, settings.embedding_dimensions)


def open_pool(settings: Settings) -> ConnectionPool:
    """Use as a context manager (`with open_pool(settings) as pool:`) or call pool.open()."""
    return ConnectionPool(settings.database_url, min_size=1, max_size=4, open=False)


def build_index(pool: ConnectionPool, settings: Settings, knowledge_base: KnowledgeBase) -> PgVectorIndex:
    index = PgVectorIndex(pool, knowledge_base.table)
    index.ensure_schema(settings.embedding_dimensions)
    return index


def build_answerer(
    pool: ConnectionPool,
    settings: Settings,
    knowledge_base: KnowledgeBase,
    client: Any = None,
    index: VectorIndex | None = None,
) -> RagAnswerer:
    """A caller is waiting on the phone, so requests made while answering retry only once.

    Pass an index to search through it instead of the one built from settings (the evals
    wrap the real index to record distances)."""
    client = client or build_openai_client(settings, max_retries=1)
    retriever = IndexRetriever(build_embedder(settings, client), index or build_index(pool, settings, knowledge_base))
    generator = OpenAIGenerator(client, settings.chat_model, knowledge_base.organization, settings.answer_max_tokens)
    return RagAnswerer(retriever, generator, settings.retrieval_limit)
