"""Entry point for the running service:

    uvicorn --factory kb_service.server:create --host 0.0.0.0 --port 8120
"""

import logging
from collections.abc import Iterable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from kb_service import wiring
from kb_service.app import Tenant, create_app
from kb_service.auth import ApiKeyVerifier
from kb_service.interfaces import VectorIndex
from kb_service.ratelimit import RateLimiter
from kb_service.settings import ConfigError, KnowledgeBase, Settings

logger = logging.getLogger(__name__)


def create() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    require_keys(settings.knowledge_bases)

    pool = wiring.open_pool(settings)
    pool.open(wait=True, timeout=15)
    warn_if_empty((base, wiring.build_index(pool, settings, base)) for base in settings.knowledge_bases)
    client = wiring.build_openai_client(settings, max_retries=1)
    warm = wiring.build_warmup(client, settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        warm.start()
        yield
        warm.stop()
        pool.close()

    tenants = {
        base.name: Tenant(wiring.build_answerer(pool, settings, base, client), RateLimiter(settings.rate_limit_per_minute))
        for base in settings.knowledge_bases
    }
    return create_app(
        tenants,
        ApiKeyVerifier({base.name: base.key_hashes for base in settings.knowledge_bases}),
        max_question_chars=settings.max_question_chars,
        lifespan=lifespan,
    )


def require_keys(knowledge_bases: Iterable[KnowledgeBase]) -> None:
    """Refuses to start when a knowledge base has no key: its agent would get 401 on every
    question and fall back without anyone noticing."""
    missing = [base.name for base in knowledge_bases if not base.key_hashes]
    if missing:
        raise ConfigError(
            f"no API key hashes for knowledge base {', '.join(missing)}; "
            "make one with python -m kb_service.keys and set its KEY_HASHES"
        )


def warn_if_empty(indexes: Iterable[tuple[KnowledgeBase, VectorIndex]]) -> None:
    """An empty table means every question is declined, so say so at startup."""
    for base, index in indexes:
        if not index.fingerprints():
            logger.warning(
                "knowledge base %s (table %s) is empty: every question will be declined until its "
                "content is ingested with python -m kb_service.ingest --kb %s",
                base.name, base.table, base.name,
            )
