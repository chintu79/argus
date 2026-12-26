"""RFC 7807 Problem Details exception handlers and error formatting."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from agent_eval.api.schemas.common import ProblemDetail
from agent_eval.queue.errors import (
    CancellationNotRequestedError,
    IdempotencyConflictError,
    InvalidJobConfigError,
    InvalidStateTransitionError,
    JobNotFoundError,
    JobQueueError,
    StaleWorkerError,
)

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"


class APIError(Exception):
    """Base exception for API layer errors."""

    def __init__(
        self,
        status_code: int,
        title: str,
        detail: str,
        problem_type: str = "about:blank",
        invalid_params: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.title = title
        self.detail = detail
        self.problem_type = problem_type
        self.invalid_params = invalid_params


def create_problem_response(
    status: int,
    title: str,
    detail: str,
    problem_type: str = "about:blank",
    instance: str | None = None,
    invalid_params: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Create an RFC 7807 compliant JSONResponse."""
    payload = ProblemDetail(
        type=problem_type,
        title=title,
        status=status,
        detail=detail,
        instance=instance,
        invalid_params=invalid_params,
    ).model_dump(exclude_none=True)

    return JSONResponse(
        status_code=status,
        content=payload,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all application-wide RFC 7807 problem detail exception handlers."""

    from agent_eval.api.rate_limiting import RateLimitExceededError
    from agent_eval.security.paths import PathTraversalError

    @app.exception_handler(RateLimitExceededError)
    async def handle_rate_limit(request: Request, exc: RateLimitExceededError) -> JSONResponse:
        return create_problem_response(
            status=429,
            title="Rate Limit Exceeded",
            detail=exc.detail,
            problem_type="https://argus.dev/errors/rate-limit-exceeded",
            instance=str(request.url.path),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )

    @app.exception_handler(PathTraversalError)
    async def handle_path_traversal(request: Request, exc: PathTraversalError) -> JSONResponse:
        return create_problem_response(
            status=403,
            title="Access Denied: Path Traversal",
            detail="The requested file path is invalid or attempts to escape directory boundaries.",
            problem_type="https://argus.dev/errors/path-traversal",
            instance=str(request.url.path),
        )

    @app.exception_handler(APIError)
    async def handle_api_error(request: Request, exc: APIError) -> JSONResponse:
        return create_problem_response(
            status=exc.status_code,
            title=exc.title,
            detail=exc.detail,
            problem_type=exc.problem_type,
            instance=str(request.url.path),
            invalid_params=exc.invalid_params,
        )

    @app.exception_handler(JobNotFoundError)
    async def handle_job_not_found(request: Request, exc: JobNotFoundError) -> JSONResponse:
        return create_problem_response(
            status=404,
            title="Job Not Found",
            detail=str(exc),
            problem_type="https://argus.dev/errors/job-not-found",
            instance=str(request.url.path),
        )

    @app.exception_handler(InvalidJobConfigError)
    async def handle_invalid_config(request: Request, exc: InvalidJobConfigError) -> JSONResponse:
        return create_problem_response(
            status=422,
            title="Invalid Evaluation Configuration",
            detail=str(exc),
            problem_type="https://argus.dev/errors/invalid-configuration",
            instance=str(request.url.path),
        )

    @app.exception_handler(IdempotencyConflictError)
    async def handle_idempotency_conflict(request: Request, exc: IdempotencyConflictError) -> JSONResponse:
        return create_problem_response(
            status=409,
            title="Idempotency Key Conflict",
            detail=str(exc),
            problem_type="https://argus.dev/errors/idempotency-conflict",
            instance=str(request.url.path),
        )

    @app.exception_handler(InvalidStateTransitionError)
    async def handle_invalid_transition(request: Request, exc: InvalidStateTransitionError) -> JSONResponse:
        return create_problem_response(
            status=409,
            title="Invalid State Transition",
            detail=str(exc),
            problem_type="https://argus.dev/errors/invalid-state-transition",
            instance=str(request.url.path),
        )

    @app.exception_handler(StaleWorkerError)
    async def handle_stale_worker(request: Request, exc: StaleWorkerError) -> JSONResponse:
        return create_problem_response(
            status=409,
            title="Stale Worker Conflict",
            detail=str(exc),
            problem_type="https://argus.dev/errors/stale-worker",
            instance=str(request.url.path),
        )

    @app.exception_handler(CancellationNotRequestedError)
    async def handle_cancellation_not_requested(
        request: Request, exc: CancellationNotRequestedError
    ) -> JSONResponse:
        return create_problem_response(
            status=409,
            title="Cancellation Not Requested",
            detail=str(exc),
            problem_type="https://argus.dev/errors/cancellation-not-requested",
            instance=str(request.url.path),
        )

    @app.exception_handler(JobQueueError)
    async def handle_queue_error(request: Request, exc: JobQueueError) -> JSONResponse:
        return create_problem_response(
            status=500,
            title="Job Queue Error",
            detail=str(exc),
            problem_type="https://argus.dev/errors/queue-error",
            instance=str(request.url.path),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        invalid_params = []
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", []))
            invalid_params.append(
                {
                    "name": loc,
                    "reason": err.get("msg", "Invalid parameter"),
                    "type": err.get("type", "value_error"),
                }
            )

        return create_problem_response(
            status=422,
            title="Request Validation Failed",
            detail="The request body or parameters failed validation schema checks.",
            problem_type="https://argus.dev/errors/validation-error",
            instance=str(request.url.path),
            invalid_params=invalid_params,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail_msg = exc.detail if isinstance(exc.detail, str) else "HTTP error encountered."
        title = "HTTP Error"
        if exc.status_code == 404:
            title = "Resource Not Found"
        elif exc.status_code == 405:
            title = "Method Not Allowed"
        elif exc.status_code == 413:
            title = "Payload Too Large"

        return create_problem_response(
            status=exc.status_code,
            title=title,
            detail=detail_msg,
            problem_type=f"https://argus.dev/errors/http-{exc.status_code}",
            instance=str(request.url.path),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled server exception: %s", exc)
        # Never leak raw tracebacks or SQL details to client
        return create_problem_response(
            status=500,
            title="Internal Server Error",
            detail="An unexpected internal error occurred while processing the request.",
            problem_type="https://argus.dev/errors/internal-server-error",
            instance=str(request.url.path),
        )
