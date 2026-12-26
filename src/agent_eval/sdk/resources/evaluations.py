"""Evaluation resource clients for submitting, monitoring, cancelling, and retrieving evaluations."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from agent_eval.api.schemas.evaluations import (
    EvaluationCancelResponse,
    EvaluationConfigRequest,
    EvaluationEvidenceResponse,
    EvaluationResultsResponse,
    EvaluationSubmitResponse,
)
from agent_eval.sdk.errors import (
    APITimeoutError,
    APIUnavailableError,
    ArgusAPIError,
    ArtifactDownloadError,
    EvaluationCancelledError,
    EvaluationFailedError,
    EvaluationTimedOutError,
    WaitingTimeoutError,
)
from agent_eval.sdk.models import EvaluationJob, PaginatedResponse
from agent_eval.sdk.resources.base import AsyncResource, SyncResource


def _serialize_config(config: Any) -> dict[str, Any]:
    """Normalize EvaluationConfig dataclass, Pydantic model, or dict into plain JSON dict."""
    if hasattr(config, "model_dump"):
        data = config.model_dump()
    elif is_dataclass(config) and not isinstance(config, type):
        data = asdict(config)
    elif isinstance(config, dict):
        data = dict(config)
    else:
        raise ValueError(f"Invalid evaluation config type: {type(config)}. Expected dict, dataclass, or Pydantic model.")

    # Local-only EvaluationConfig fields; the remote API forbids extra fields and
    # does not execute with local timeout/scenario-selection semantics.
    for local_only in ("export_dir", "timeout_seconds", "scenario_ids"):
        data.pop(local_only, None)
    return data


class EvaluationsResource(SyncResource):
    """Synchronous evaluations resource client."""

    def create(
        self,
        config: EvaluationConfigRequest | dict[str, Any] | Any,
        *,
        idempotency_key: str | None = None,
        priority: int = 10,
        max_attempts: int = 3,
    ) -> EvaluationSubmitResponse:
        """Submit an evaluation job for asynchronous background execution.

        Returns an EvaluationSubmitResponse containing the assigned job_id and status=QUEUED.
        Note: Submission does not imply evaluation completion. Use wait() or get() to track progress.
        """
        payload = {
            "config": _serialize_config(config),
            "priority": priority,
            "max_attempts": max_attempts,
        }
        if idempotency_key is not None:
            payload["idempotency_key"] = idempotency_key

        response = self._transport.request(
            method="POST",
            path="/api/v1/evaluations",
            json=payload,
            idempotency_key=idempotency_key,
        )
        return EvaluationSubmitResponse.model_validate(response.json())

    def get(self, job_id: str) -> EvaluationJob:
        """Retrieve current lifecycle status and metadata for an evaluation job."""
        response = self._transport.request(
            method="GET",
            path=f"/api/v1/evaluations/{job_id}",
        )
        return EvaluationJob.model_validate(response.json())

    def list(
        self,
        *,
        status: str | None = None,
        created_after: str | None = None,
        created_before: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedResponse[EvaluationJob]:
        """List evaluation jobs scoped to the authenticated tenant with filtering and pagination."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        if created_after:
            params["created_after"] = created_after
        if created_before:
            params["created_before"] = created_before

        response = self._transport.request(
            method="GET",
            path="/api/v1/evaluations",
            params=params,
        )
        data = response.json()
        items = [EvaluationJob.model_validate(item) for item in data.get("items", [])]
        return PaginatedResponse[EvaluationJob](
            items=items,
            total=data.get("total", len(items)),
            limit=data.get("limit", limit),
            offset=data.get("offset", offset),
        )

    def cancel(self, job_id: str) -> EvaluationCancelResponse:
        """Request cooperative cancellation of an evaluation job within the tenant boundary."""
        response = self._transport.request(
            method="POST",
            path=f"/api/v1/evaluations/{job_id}/cancel",
        )
        return EvaluationCancelResponse.model_validate(response.json())

    def results(self, job_id: str) -> EvaluationResultsResponse:
        """Retrieve completed evaluation summary and metric findings.

        Raises IncompleteEvaluationError (409) if the job is still running or queued.
        """
        response = self._transport.request(
            method="GET",
            path=f"/api/v1/evaluations/{job_id}/results",
        )
        return EvaluationResultsResponse.model_validate(response.json())

    def evidence(self, job_id: str) -> EvaluationEvidenceResponse:
        """Retrieve evaluation evidence, invariant outcomes, and sanitized reproduction commands."""
        response = self._transport.request(
            method="GET",
            path=f"/api/v1/evaluations/{job_id}/evidence",
        )
        return EvaluationEvidenceResponse.model_validate(response.json())

    def download_artifact(
        self,
        job_id: str,
        artifact_name: str,
        *,
        dest_path: str | Path | None = None,
    ) -> bytes | Path:
        """Download a protected evaluation artifact file (e.g. 'report.json', 'execution.log').

        If dest_path is provided, writes artifact bytes to file and returns Path.
        Otherwise returns the raw bytes.
        """
        try:
            response = self._transport.request(
                method="GET",
                path=f"/api/v1/evaluations/{job_id}/artifacts/{artifact_name}",
            )
            content = response.content

            if dest_path is not None:
                out_path = Path(dest_path)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(content)
                return out_path
            return content
        except ArgusAPIError as exc:
            raise ArtifactDownloadError(
                f"Failed to download artifact '{artifact_name}' for job '{job_id}': {exc}",
                status_code=exc.status_code,
            ) from exc
        except Exception as exc:
            if isinstance(exc, ArtifactDownloadError):
                raise
            raise ArtifactDownloadError(
                f"Failed to download artifact '{artifact_name}' for job '{job_id}': {exc}"
            ) from exc

    def wait(
        self,
        job_id: str,
        *,
        poll_interval: float = 1.0,
        timeout: float = 120.0,
        on_progress: Callable[[EvaluationJob], None] | None = None,
        raise_on_failure: bool = True,
    ) -> EvaluationJob:
        """Poll job status until reaching a terminal state (COMPLETED, FAILED, CANCELLED, TIMED_OUT).

        Args:
            job_id: Identifier of the target job.
            poll_interval: Seconds between status polls (default 1.0s).
            timeout: Maximum seconds to wait before raising WaitingTimeoutError (default 120.0s).
            on_progress: Optional callback invoked with the current EvaluationJob on each poll.
            raise_on_failure: When True, raises typed exceptions on FAILED, CANCELLED, or TIMED_OUT.
                              When False, returns the terminal EvaluationJob directly.

        Returns:
            The terminal EvaluationJob instance.
        """
        deadline = time.monotonic() + timeout

        while True:
            try:
                job = self.get(job_id)
            except (APITimeoutError, APIUnavailableError):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WaitingTimeoutError(job_id, timeout) from None
                time.sleep(min(poll_interval, remaining))
                continue

            if on_progress:
                with contextlib.suppress(Exception):
                    on_progress(job)

            if job.is_terminal:
                if raise_on_failure:
                    if job.is_failed:
                        raise EvaluationFailedError(
                            job_id=job_id,
                            status=job.status,
                            message=job.error_message or "Evaluation failed.",
                        )
                    if job.is_cancelled:
                        raise EvaluationCancelledError(
                            job_id=job_id,
                            status=job.status,
                            message="Evaluation was cancelled.",
                        )
                    if job.is_timed_out:
                        raise EvaluationTimedOutError(
                            job_id=job_id,
                            status=job.status,
                            message="Evaluation timed out on server lease limits.",
                        )
                return job

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WaitingTimeoutError(job_id, timeout)

            time.sleep(min(poll_interval, remaining))


class AsyncEvaluationsResource(AsyncResource):
    """Asynchronous evaluations resource client."""

    async def create(
        self,
        config: EvaluationConfigRequest | dict[str, Any] | Any,
        *,
        idempotency_key: str | None = None,
        priority: int = 10,
        max_attempts: int = 3,
    ) -> EvaluationSubmitResponse:
        """Asynchronously submit an evaluation job for background execution."""
        payload = {
            "config": _serialize_config(config),
            "priority": priority,
            "max_attempts": max_attempts,
        }
        if idempotency_key is not None:
            payload["idempotency_key"] = idempotency_key

        response = await self._transport.request(
            method="POST",
            path="/api/v1/evaluations",
            json=payload,
            idempotency_key=idempotency_key,
        )
        return EvaluationSubmitResponse.model_validate(response.json())

    async def get(self, job_id: str) -> EvaluationJob:
        """Asynchronously retrieve lifecycle status and metadata for an evaluation job."""
        response = await self._transport.request(
            method="GET",
            path=f"/api/v1/evaluations/{job_id}",
        )
        return EvaluationJob.model_validate(response.json())

    async def list(
        self,
        *,
        status: str | None = None,
        created_after: str | None = None,
        created_before: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedResponse[EvaluationJob]:
        """Asynchronously list evaluation jobs scoped to the authenticated tenant."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        if created_after:
            params["created_after"] = created_after
        if created_before:
            params["created_before"] = created_before

        response = await self._transport.request(
            method="GET",
            path="/api/v1/evaluations",
            params=params,
        )
        data = response.json()
        items = [EvaluationJob.model_validate(item) for item in data.get("items", [])]
        return PaginatedResponse[EvaluationJob](
            items=items,
            total=data.get("total", len(items)),
            limit=data.get("limit", limit),
            offset=data.get("offset", offset),
        )

    async def cancel(self, job_id: str) -> EvaluationCancelResponse:
        """Asynchronously request cooperative cancellation of an evaluation job."""
        response = await self._transport.request(
            method="POST",
            path=f"/api/v1/evaluations/{job_id}/cancel",
        )
        return EvaluationCancelResponse.model_validate(response.json())

    async def results(self, job_id: str) -> EvaluationResultsResponse:
        """Asynchronously retrieve completed evaluation results."""
        response = await self._transport.request(
            method="GET",
            path=f"/api/v1/evaluations/{job_id}/results",
        )
        return EvaluationResultsResponse.model_validate(response.json())

    async def evidence(self, job_id: str) -> EvaluationEvidenceResponse:
        """Asynchronously retrieve evaluation evidence and reproducibility references."""
        response = await self._transport.request(
            method="GET",
            path=f"/api/v1/evaluations/{job_id}/evidence",
        )
        return EvaluationEvidenceResponse.model_validate(response.json())

    async def download_artifact(
        self,
        job_id: str,
        artifact_name: str,
        *,
        dest_path: str | Path | None = None,
    ) -> bytes | Path:
        """Asynchronously download a protected evaluation artifact file."""
        try:
            response = await self._transport.request(
                method="GET",
                path=f"/api/v1/evaluations/{job_id}/artifacts/{artifact_name}",
            )
            content = response.content

            if dest_path is not None:
                out_path = Path(dest_path)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(content)
                return out_path
            return content
        except ArgusAPIError as exc:
            raise ArtifactDownloadError(
                f"Failed to download artifact '{artifact_name}' for job '{job_id}': {exc}",
                status_code=exc.status_code,
            ) from exc
        except Exception as exc:
            if isinstance(exc, ArtifactDownloadError):
                raise
            raise ArtifactDownloadError(
                f"Failed to download artifact '{artifact_name}' for job '{job_id}': {exc}"
            ) from exc

    async def wait(
        self,
        job_id: str,
        *,
        poll_interval: float = 1.0,
        timeout: float = 120.0,
        on_progress: Callable[[EvaluationJob], None] | None = None,
        raise_on_failure: bool = True,
    ) -> EvaluationJob:
        """Asynchronously poll job status until reaching a terminal state."""
        deadline = time.monotonic() + timeout

        while True:
            try:
                job = await self.get(job_id)
            except (APITimeoutError, APIUnavailableError):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WaitingTimeoutError(job_id, timeout) from None
                await asyncio.sleep(min(poll_interval, remaining))
                continue

            if on_progress:
                with contextlib.suppress(Exception):
                    on_progress(job)

            if job.is_terminal:
                if raise_on_failure:
                    if job.is_failed:
                        raise EvaluationFailedError(
                            job_id=job_id,
                            status=job.status,
                            message=job.error_message or "Evaluation failed.",
                        )
                    if job.is_cancelled:
                        raise EvaluationCancelledError(
                            job_id=job_id,
                            status=job.status,
                            message="Evaluation was cancelled.",
                        )
                    if job.is_timed_out:
                        raise EvaluationTimedOutError(
                            job_id=job_id,
                            status=job.status,
                            message="Evaluation timed out on server lease limits.",
                        )
                return job

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WaitingTimeoutError(job_id, timeout)

            await asyncio.sleep(min(poll_interval, remaining))
