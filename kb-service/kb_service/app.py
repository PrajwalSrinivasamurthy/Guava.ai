"""The HTTP interface to the knowledge base.

    POST /answer   {"question": "..."}  ->  {"found": true, "text": "..."}
    GET  /health

Every /answer request needs `Authorization: Bearer <key>`, and the key decides which
knowledge base answers. Question text is never logged: the logs record only which knowledge
base answered, whether an answer was found and how long it took.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any, Mapping

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from kb_service.auth import ApiKeyVerifier
from kb_service.interfaces import Answerer
from kb_service.ratelimit import RateLimiter

logger = logging.getLogger("kb_service.app")


class AnswerResponse(BaseModel):
    found: bool
    text: str


@dataclass(frozen=True)
class Tenant:
    """What serves one knowledge base. Each has its own rate limit, so one agent's traffic
    (or a leaked key) can't use up another's."""

    answerer: Answerer
    limiter: RateLimiter


def create_app(
    tenants: Mapping[str, Tenant],
    verifier: ApiKeyVerifier,
    *,
    max_question_chars: int = 500,
    lifespan: Any = None,
) -> FastAPI:
    # The interactive docs are switched off: this endpoint is reachable from the internet.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    class AnswerRequest(BaseModel):
        question: str = Field(min_length=1, max_length=max_question_chars)

    def caller(authorization: str | None = Header(default=None)) -> str:
        scheme, _, token = (authorization or "").partition(" ")
        name = verifier.identify(token.strip()) if scheme.lower() == "bearer" else None
        if name not in tenants:
            raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})
        return name

    def caller_with_capacity(name: str = Depends(caller)) -> str:
        limiter = tenants[name].limiter
        if not limiter.allow():
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(int(limiter.window_seconds))})
        return name

    @app.exception_handler(RequestValidationError)
    def invalid_request(_request: Any, _error: RequestValidationError) -> JSONResponse:
        # The default response echoes the offending input back, which here is a caller's question.
        return JSONResponse({"detail": "invalid request"}, status_code=422)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/answer", response_model=AnswerResponse)
    def answer(request: AnswerRequest, name: str = Depends(caller_with_capacity)) -> AnswerResponse:
        started = time.monotonic()
        try:
            result = tenants[name].answerer.answer(request.question)
        except Exception as error:
            logger.error("answering failed kb=%s: %s", name, type(error).__name__)
            raise HTTPException(503, "temporarily unavailable")
        logger.info("answered kb=%s found=%s ms=%d", name, result.found, (time.monotonic() - started) * 1000)
        return AnswerResponse(found=result.found, text=result.text)

    return app
