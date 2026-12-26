"""FastAPI application factory, lifespan management, and middleware setup."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from agent_eval.api.config import APISettings
from agent_eval.api.errors import create_problem_response, register_exception_handlers
from agent_eval.api.rate_limiting import default_rate_limiter
from agent_eval.api.routers import credentials_router, evaluations_router, health_router
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.audit import SecurityAuditLogger

logger = logging.getLogger(__name__)


class RequestSizeLimitMiddleware(BaseHTTPMiddleware):
    """Middleware enforcing a maximum request payload size in bytes."""

    def __init__(self, app: FastAPI, max_bytes: int) -> None:
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > self.max_bytes:
                    return create_problem_response(
                        status=413,
                        title="Payload Too Large",
                        detail=f"Request body of {content_length} bytes exceeds maximum permitted size of {self.max_bytes} bytes.",
                        problem_type="https://argus.dev/errors/payload-too-large",
                        instance=str(request.url.path),
                    )
            except ValueError:
                pass
        return await call_next(request)


def create_app(
    settings: APISettings | None = None,
    queue_repo: JobQueueRepository | None = None,
) -> FastAPI:
    """Create and configure a new FastAPI application instance."""
    resolved_settings = settings or APISettings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        # Startup lifecycle: initialize shared JobQueueRepository
        if queue_repo is not None:
            app.state.queue_repo = queue_repo
        else:
            app.state.queue_repo = JobQueueRepository(resolved_settings.database_url)
        app.state.settings = resolved_settings
        app.state.audit_logger = SecurityAuditLogger(
            session_factory=app.state.queue_repo.session_factory,
            engine=app.state.queue_repo.engine,
        )
        app.state.rate_limiter = default_rate_limiter

        yield

        # Shutdown lifecycle: clean up connections
        repo: JobQueueRepository | None = getattr(app.state, "queue_repo", None)
        if repo is not None and hasattr(repo, "engine"):
            try:
                repo.engine.dispose()
            except Exception as exc:
                logger.debug("Failed to dispose queue repository engine on shutdown: %s", exc)

    app = FastAPI(
        title=resolved_settings.title,
        version=resolved_settings.version,
        description=resolved_settings.description,
        docs_url=resolved_settings.docs_url,
        redoc_url=resolved_settings.redoc_url,
        openapi_url=resolved_settings.openapi_url,
        lifespan=lifespan,
    )

    # Eagerly initialize app state if queue_repo was supplied
    if queue_repo is not None:
        app.state.queue_repo = queue_repo
        app.state.settings = resolved_settings
        app.state.audit_logger = SecurityAuditLogger(
            session_factory=queue_repo.session_factory,
            engine=queue_repo.engine,
        )
        app.state.rate_limiter = default_rate_limiter

    # Restrictive CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # Request size limiter
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_bytes=resolved_settings.max_request_payload_bytes,
    )

    # RFC 7807 Exception Handlers
    register_exception_handlers(app)

    # Mount Routers
    app.include_router(health_router)
    app.include_router(credentials_router)
    app.include_router(evaluations_router)

    return app
