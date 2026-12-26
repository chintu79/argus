"""SDK Exception Hierarchy for ARGUS Developer Integration.

Maps HTTP status codes and RFC 7807 Problem Details to strongly typed exceptions
while ensuring sensitive credentials and tokens are redacted from string representations.
"""

from __future__ import annotations

import re
from typing import Any

SECRET_REGEX = re.compile(r"argus_(live|dev)_[a-zA-Z0-9_-]+")


def _sanitize_message(msg: str) -> str:
    """Mask any potential API key or secret in exception messages."""
    return SECRET_REGEX.sub(r"argus_\1_***", msg)


class ArgusError(Exception):
    """Base exception for all ARGUS SDK errors."""

    def __init__(self, message: str) -> None:
        super().__init__(_sanitize_message(message))
        self.raw_message = message

    def __str__(self) -> str:
        return _sanitize_message(super().__str__())

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({_sanitize_message(super().__str__())!r})"


class ArgusAPIError(ArgusError):
    """Exception raised when the ARGUS API returns an error response."""

    def __init__(
        self,
        status_code: int,
        title: str,
        detail: str,
        problem_type: str = "about:blank",
        invalid_params: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        sanitized_detail = _sanitize_message(detail)
        super().__init__(f"[{status_code}] {title}: {sanitized_detail}")
        self.status_code = status_code
        self.title = title
        self.detail = sanitized_detail
        self.problem_type = problem_type
        self.invalid_params = invalid_params or []
        self.headers = headers or {}

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(status_code={self.status_code}, "
            f"title={self.title!r}, detail={self.detail!r})"
        )


class AuthenticationError(ArgusAPIError):
    """Exception raised on HTTP 401 Unauthorized."""


class PermissionDeniedError(ArgusAPIError):
    """Exception raised on HTTP 403 Forbidden."""


class NotFoundError(ArgusAPIError):
    """Exception raised on HTTP 404 Not Found (also serves IDOR protection)."""


class ValidationError(ArgusAPIError):
    """Exception raised on HTTP 422 Unprocessable Entity."""


class ConflictError(ArgusAPIError):
    """Exception raised on HTTP 409 Conflict."""


class IdempotencyConflictError(ConflictError):
    """Exception raised when a submitted idempotency key conflicts with an existing job payload."""


class IncompleteEvaluationError(ConflictError):
    """Exception raised when evaluation results are requested before the job has reached COMPLETED."""


class RateLimitExceededError(ArgusAPIError):
    """Exception raised on HTTP 429 Too Many Requests."""

    def __init__(
        self,
        status_code: int,
        title: str,
        detail: str,
        problem_type: str = "about:blank",
        invalid_params: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(status_code, title, detail, problem_type, invalid_params, headers)
        self.retry_after = retry_after
        if self.retry_after is None and headers and "retry-after" in headers:
            try:
                self.retry_after = float(headers["retry-after"])
            except (ValueError, TypeError):
                self.retry_after = None


class APIUnavailableError(ArgusAPIError):
    """Exception raised on HTTP 502/503 Service Unavailable."""


class APITimeoutError(ArgusAPIError):
    """Exception raised on HTTP 504 Gateway Timeout or connection timeouts."""


# ── Execution & Lifecycle Errors ─────────────────────────────────────────────


class EvaluationExecutionError(ArgusError):
    """Exception raised when an evaluation job terminates abnormally."""

    def __init__(self, job_id: str, status: str, message: str) -> None:
        super().__init__(f"Evaluation job '{job_id}' ended in status '{status}': {message}")
        self.job_id = job_id
        self.status = status


class EvaluationFailedError(EvaluationExecutionError):
    """Exception raised when an evaluation job enters FAILED status."""


class EvaluationCancelledError(EvaluationExecutionError):
    """Exception raised when an evaluation job enters CANCELLED status."""


class EvaluationTimedOutError(EvaluationExecutionError):
    """Exception raised when an evaluation job enters server-side TIMED_OUT status."""


class WaitingTimeoutError(ArgusError):
    """Exception raised when client-side polling timeout expires before job completes."""

    def __init__(self, job_id: str, timeout_seconds: float) -> None:
        super().__init__(
            f"Timed out waiting for evaluation job '{job_id}' after {timeout_seconds:.1f}s."
        )
        self.job_id = job_id
        self.timeout_seconds = timeout_seconds


class ArtifactDownloadError(ArgusError):
    """Exception raised when an artifact fails to download or validate."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def error_from_response(
    status_code: int,
    body: dict[str, Any] | None,
    headers: dict[str, str] | None = None,
) -> ArgusAPIError:
    """Factory creating a typed ArgusAPIError from an HTTP response and ProblemDetail payload."""
    payload = body or {}
    title = payload.get("title") or "API Error"
    detail = payload.get("detail") or "An unexpected API error occurred."
    problem_type = payload.get("type") or "about:blank"
    invalid_params = payload.get("invalid_params")

    if status_code == 401:
        return AuthenticationError(status_code, title, detail, problem_type, invalid_params, headers)
    if status_code == 403:
        return PermissionDeniedError(status_code, title, detail, problem_type, invalid_params, headers)
    if status_code == 404:
        return NotFoundError(status_code, title, detail, problem_type, invalid_params, headers)
    if status_code == 422:
        return ValidationError(status_code, title, detail, problem_type, invalid_params, headers)
    if status_code == 409:
        if "idempotency" in detail.lower() or "idempotency" in title.lower():
            return IdempotencyConflictError(status_code, title, detail, problem_type, invalid_params, headers)
        if (
            "not completed" in detail.lower()
            or "incomplete" in detail.lower()
            or "running" in detail.lower()
            or "results not ready" in title.lower()
            or "results are only available" in detail.lower()
        ):
            return IncompleteEvaluationError(status_code, title, detail, problem_type, invalid_params, headers)
        return ConflictError(status_code, title, detail, problem_type, invalid_params, headers)
    if status_code == 429:
        return RateLimitExceededError(status_code, title, detail, problem_type, invalid_params, headers)
    if status_code in (502, 503):
        return APIUnavailableError(status_code, title, detail, problem_type, invalid_params, headers)
    if status_code == 504:
        return APITimeoutError(status_code, title, detail, problem_type, invalid_params, headers)

    return ArgusAPIError(status_code, title, detail, problem_type, invalid_params, headers)
