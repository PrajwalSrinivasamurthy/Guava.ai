"""Entry point for the running service:

    uvicorn --factory kb_service.server:create --host 0.0.0.0 --port 8120
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from kb_service import wiring
from kb_service.app import Tenant, create_app
from kb_service.auth import ApiKeyVerifier
from kb_service.ratelimit import RateLimiter
from kb_service.settings import ConfigError, Settings


def create() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    if not any(base.key_hashes for base in settings.knowledge_bases):
        raise ConfigError("no API key hashes are set; the service would accept no requests")

    pool = wiring.open_pool(settings)
    pool.open(wait=True, timeout=15)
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
