"""Runtime configuration, read from environment variables.

Settings.from_env() validates everything up front and reports every problem in a single
ConfigError, so a misconfigured deploy fails at startup with the full list instead of
one missing variable at a time. Secrets are excluded from repr() so they can't leak
into a log line or traceback.

The numeric defaults are starting points to be tuned against real questions.
"""

import os
import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping


_MAX_INDEXED_DIMENSIONS = 2000
_DEFAULT_ORGANIZATION = "Career Learning Academy"
_NAME = re.compile(r"[a-z0-9_]+")
_TABLE = re.compile(r"[a-z_][a-z0-9_]*")


class ConfigError(Exception):
    """One or more environment variables are missing or invalid."""


@dataclass(frozen=True)
class KnowledgeBase:
    """One agent's knowledge: the organization its answers speak for, the table its passages
    live in, and the hashes of the API keys that may read it."""

    name: str
    organization: str
    table: str
    key_hashes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Settings:
    openai_api_key: str = field(repr=False)
    database_url: str = field(repr=False)
    chat_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    chunk_size: int = 1200
    chunk_overlap: int = 150
    retrieval_limit: int = 4
    answer_max_tokens: int = 200
    # The agent waits 8 s for an answer, so each OpenAI call gets 3 s and its one retry still
    # has a chance to finish in time.
    openai_timeout_seconds: float = 3.0
    warm_interval_seconds: float = 30.0
    max_question_chars: int = 500
    rate_limit_per_minute: int = 60
    knowledge_bases: tuple[KnowledgeBase, ...] = ()

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        problems: list[str] = []

        def text(name: str, default: str | None = None) -> str:
            value = env.get(name, "").strip()
            if value:
                return value
            if default is None:
                problems.append(f"{name} is not set")
                return ""
            return default

        def number(name: str, default: float, cast: Callable[[str], float]) -> float:
            raw = env.get(name, "").strip()
            if not raw:
                return default
            try:
                value = cast(raw)
            except ValueError:
                problems.append(f"{name} must be a number, got {raw!r}")
                return default
            if value <= 0:
                problems.append(f"{name} must be greater than zero, got {raw!r}")
                return default
            return value

        settings = cls(
            openai_api_key=text("OPENAI_API_KEY"),
            database_url=text("DATABASE_URL"),
            chat_model=text("OPENAI_CHAT_MODEL", cls.chat_model),
            embedding_model=text("OPENAI_EMBEDDING_MODEL", cls.embedding_model),
            embedding_dimensions=int(number("OPENAI_EMBEDDING_DIMENSIONS", cls.embedding_dimensions, int)),
            chunk_size=int(number("KB_CHUNK_SIZE", cls.chunk_size, int)),
            chunk_overlap=int(number("KB_CHUNK_OVERLAP", cls.chunk_overlap, int)),
            retrieval_limit=int(number("KB_RETRIEVAL_LIMIT", cls.retrieval_limit, int)),
            answer_max_tokens=int(number("KB_ANSWER_MAX_TOKENS", cls.answer_max_tokens, int)),
            openai_timeout_seconds=number("OPENAI_TIMEOUT_SECONDS", cls.openai_timeout_seconds, float),
            warm_interval_seconds=number("KB_WARM_INTERVAL_SECONDS", cls.warm_interval_seconds, float),
            max_question_chars=int(number("KB_MAX_QUESTION_CHARS", cls.max_question_chars, int)),
            rate_limit_per_minute=int(number("KB_RATE_LIMIT_PER_MINUTE", cls.rate_limit_per_minute, int)),
            knowledge_bases=_knowledge_bases(env, problems),
        )

        if settings.chunk_overlap >= settings.chunk_size:
            problems.append("KB_CHUNK_OVERLAP must be smaller than KB_CHUNK_SIZE")
        if settings.embedding_dimensions > _MAX_INDEXED_DIMENSIONS:
            problems.append(
                f"OPENAI_EMBEDDING_DIMENSIONS must be at most {_MAX_INDEXED_DIMENSIONS} "
                "(the limit of pgvector's HNSW index)"
            )

        if problems:
            raise ConfigError("; ".join(problems))
        return settings

    def knowledge_base(self, name: str | None = None) -> KnowledgeBase:
        """The knowledge base with this name, or the only one when no name is given."""
        names = ", ".join(base.name for base in self.knowledge_bases)
        if name is None:
            if len(self.knowledge_bases) == 1:
                return self.knowledge_bases[0]
            raise ConfigError(f"several knowledge bases are configured ({names}); name one")
        for base in self.knowledge_bases:
            if base.name == name:
                return base
        raise ConfigError(f"no knowledge base named {name!r}; configured: {names}")


def _knowledge_bases(env: Mapping[str, str], problems: list[str]) -> tuple[KnowledgeBase, ...]:
    """KB_NAMES lists the knowledge bases, each configured by KB_<NAME>_ORGANIZATION,
    KB_<NAME>_KEY_HASHES and optionally KB_<NAME>_TABLE (default kb_<name>). Without
    KB_NAMES there is one knowledge base, set up the way the service was before it held
    several: ORGANIZATION_NAME, KB_API_KEY_HASHES and the kb_chunks table."""
    names = [name.strip().lower() for name in env.get("KB_NAMES", "").split(",") if name.strip()]
    if not names:
        organization = env.get("ORGANIZATION_NAME", "").strip() or _DEFAULT_ORGANIZATION
        hashes = _hashes("KB_API_KEY_HASHES", env.get("KB_API_KEY_HASHES", ""), problems)
        return (KnowledgeBase("default", organization, "kb_chunks", hashes),)

    bases = []
    for name in names:
        if not _NAME.fullmatch(name):
            problems.append(f"KB_NAMES: {name!r} may only use letters, digits and underscores")
            continue
        prefix = f"KB_{name.upper()}_"
        organization = env.get(prefix + "ORGANIZATION", "").strip()
        if not organization:
            problems.append(f"{prefix}ORGANIZATION is not set")
        table = env.get(prefix + "TABLE", "").strip().lower() or f"kb_{name}"
        if not _TABLE.fullmatch(table):
            problems.append(f"{prefix}TABLE must be a plain table name")
        hashes = _hashes(prefix + "KEY_HASHES", env.get(prefix + "KEY_HASHES", ""), problems)
        bases.append(KnowledgeBase(name, organization, table, hashes))

    if _repeats(base.name for base in bases):
        problems.append("KB_NAMES lists a name more than once")
    if _repeats(base.table for base in bases):
        problems.append("two knowledge bases share a table")
    if _repeats(key_hash for base in bases for key_hash in base.key_hashes):
        problems.append("an API key hash is given to more than one knowledge base")
    return tuple(bases)


def _repeats(values: Iterable[str]) -> bool:
    values = list(values)
    return len(values) != len(set(values))


def _hashes(variable: str, raw: str, problems: list[str]) -> tuple[str, ...]:
    hashes = tuple(item.strip().lower() for item in raw.split(",") if item.strip())
    if any(not re.fullmatch(r"[0-9a-f]{64}", item) for item in hashes):
        problems.append(f"{variable} must be comma-separated SHA-256 hex digests")
        return ()
    return hashes
