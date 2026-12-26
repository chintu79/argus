"""Service layer for evaluation job orchestration, secure artifact access, and tenant isolation."""

from __future__ import annotations

import logging
import mimetypes
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from agent_eval.api.errors import APIError
from agent_eval.api.schemas.common import PaginatedResponse
from agent_eval.api.schemas.evaluations import (
    EvaluationCancelResponse,
    EvaluationDetailResponse,
    EvaluationEvidenceResponse,
    EvaluationResultsResponse,
    EvaluationSubmitRequest,
    EvaluationSubmitResponse,
)
from agent_eval.evidence import coerce_evidence_class
from agent_eval.queue.errors import JobNotFoundError
from agent_eval.queue.models import JobStatus
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.audit import SecurityAuditEventType, SecurityAuditLogger
from agent_eval.security.paths import PathTraversalError, SafePathValidator
from agent_eval.security.redaction import redact_secrets
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import EvaluationJobModel

logger = logging.getLogger(__name__)

# Permitted artifact extensions
ALLOWED_ARTIFACT_EXTENSIONS: frozenset[str] = frozenset({
    ".json",
    ".csv",
    ".html",
    ".md",
    ".txt",
    ".log",
})

MAX_ARTIFACT_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB limit


def _sanitize_paths(obj: Any) -> Any:
    """Strip absolute paths and persisted secrets before data leaves the service."""

    obj = redact_secrets(obj)
    if isinstance(obj, dict):
        return {k: _sanitize_paths(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, list):
        return [_sanitize_paths(v) for v in obj]
    if isinstance(obj, str):
        if obj.startswith(("/home/", "/tmp/", "/var/", "/etc/", "/usr/")):
            return Path(obj).name
        return obj
    return obj


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize datetime to aware UTC datetime."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class EvaluationService:
    """High-level service coordinating evaluation submissions, queries, cancellations, and evidence."""

    def __init__(
        self,
        queue_repo: JobQueueRepository,
        tenant_id: str = "default_tenant",
        principal_id: str | None = None,
        audit_logger: SecurityAuditLogger | None = None,
    ) -> None:
        self.queue_repo = queue_repo
        self.tenant_id = tenant_id
        self.principal_id = principal_id
        self.audit_logger = audit_logger

    def submit_evaluation(self, request: EvaluationSubmitRequest) -> EvaluationSubmitResponse:
        """Submit a new evaluation job to the durable queue bound to the authenticated tenant."""
        config_dict = request.config.model_dump()

        job = self.queue_repo.enqueue_job(
            config=config_dict,
            idempotency_key=request.idempotency_key,
            priority=request.priority,
            max_attempts=request.max_attempts,
            tenant_id=self.tenant_id,
        )

        created_at_utc = _ensure_utc(job.created_at) or datetime.now(UTC)

        if self.audit_logger:
            self.audit_logger.log_event(
                event_type=SecurityAuditEventType.EVALUATION_SUBMITTED,
                action="submit_evaluation",
                status="SUCCESS",
                tenant_id=self.tenant_id,
                principal_id=self.principal_id,
                resource_type="evaluation_job",
                resource_id=job.job_id,
                details={"strategy": request.config.strategy, "token_budget": request.config.token_budget},
            )

        return EvaluationSubmitResponse(
            job_id=job.job_id,
            status=job.status,
            created_at=created_at_utc,
            idempotency_key=job.idempotency_key,
        )

    def get_evaluation(self, job_id: str) -> EvaluationDetailResponse:
        """Retrieve the detailed status view of an evaluation job with tenant isolation."""
        view = self.queue_repo.get_job_status(job_id, tenant_id=self.tenant_id)

        return EvaluationDetailResponse(
            job_id=view.job_id,
            status=view.status.value,
            created_at=view.created_at,
            updated_at=view.updated_at,
            started_at=view.started_at,
            completed_at=view.completed_at,
            attempt_count=view.attempt_count,
            max_attempts=view.max_attempts,
            priority=10,
            cancellation_requested=view.cancellation_requested,
            error_type=view.error_type,
            error_message=view.error_message,
            idempotency_key=view.idempotency_key,
        )

    def list_evaluations(
        self,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> PaginatedResponse[EvaluationDetailResponse]:
        """List evaluations strictly filtered by authenticated tenant."""
        with session_scope(self.queue_repo.session_factory) as session:
            count_stmt = select(func.count()).select_from(EvaluationJobModel)
            data_stmt = select(EvaluationJobModel)

            # Strict tenant scoping at SQL level
            filters = [EvaluationJobModel.tenant_id == self.tenant_id]

            if status is not None:
                try:
                    valid_status = JobStatus(status).value
                    filters.append(EvaluationJobModel.status == valid_status)
                except ValueError:
                    raise APIError(
                        status_code=422,
                        title="Invalid Status Filter",
                        detail=f"Status filter '{status}' is not a valid evaluation job status.",
                    )

            if created_after is not None:
                filters.append(EvaluationJobModel.created_at >= created_after)
            if created_before is not None:
                filters.append(EvaluationJobModel.created_at <= created_before)

            count_stmt = count_stmt.where(*filters)
            data_stmt = data_stmt.where(*filters)

            total = session.execute(count_stmt).scalar() or 0

            data_stmt = (
                data_stmt.order_by(
                    EvaluationJobModel.priority.desc(),
                    EvaluationJobModel.created_at.desc(),
                )
                .limit(limit)
                .offset(offset)
            )

            models = session.execute(data_stmt).scalars().all()

            items = [
                EvaluationDetailResponse(
                    job_id=m.job_id,
                    status=m.status,
                    created_at=_ensure_utc(m.created_at) or datetime.now(UTC),
                    updated_at=_ensure_utc(m.updated_at) or datetime.now(UTC),
                    started_at=_ensure_utc(m.started_at),
                    completed_at=_ensure_utc(m.completed_at),
                    attempt_count=m.attempt_count,
                    max_attempts=m.max_attempts,
                    priority=m.priority,
                    cancellation_requested=m.cancellation_requested_at is not None,
                    error_type=m.error_type,
                    error_message=m.error_message,
                    idempotency_key=m.idempotency_key,
                )
                for m in models
            ]

            return PaginatedResponse(
                items=items,
                total=total,
                limit=limit,
                offset=offset,
            )

    def cancel_evaluation(self, job_id: str) -> EvaluationCancelResponse:
        """Request cooperative cancellation of an evaluation job within tenant boundary."""
        job = self.queue_repo.get_job(job_id, tenant_id=self.tenant_id)
        if job is None:
            # Return 404 to avoid IDOR enumeration across tenants
            raise JobNotFoundError(f"Job '{job_id}' not found.")

        current_status = JobStatus(job.status)

        if current_status == JobStatus.COMPLETED:
            return EvaluationCancelResponse(
                job_id=job_id,
                status=job.status,
                cancellation_status="already_completed",
                message="Evaluation job has already completed successfully.",
            )

        if current_status == JobStatus.CANCELLED:
            return EvaluationCancelResponse(
                job_id=job_id,
                status=job.status,
                cancellation_status="already_cancelled",
                message="Evaluation job is already cancelled.",
            )

        if current_status.is_terminal:
            return EvaluationCancelResponse(
                job_id=job_id,
                status=job.status,
                cancellation_status="unavailable",
                message=f"Cancellation is unavailable for job in terminal status '{job.status}'.",
            )

        updated_job = self.queue_repo.request_cancellation(job_id, tenant_id=self.tenant_id)

        if self.audit_logger:
            self.audit_logger.log_event(
                event_type=SecurityAuditEventType.EVALUATION_CANCELLED,
                action="cancel_evaluation",
                status="SUCCESS",
                tenant_id=self.tenant_id,
                principal_id=self.principal_id,
                resource_type="evaluation_job",
                resource_id=job_id,
            )

        return EvaluationCancelResponse(
            job_id=job_id,
            status=updated_job.status,
            cancellation_status="accepted",
            message="Cancellation request accepted and recorded.",
        )

    def get_evaluation_results(self, job_id: str) -> EvaluationResultsResponse:
        """Retrieve results summary for a completed evaluation job within tenant boundary."""
        job = self.queue_repo.get_job(job_id, tenant_id=self.tenant_id)
        if job is None:
            raise JobNotFoundError(f"Job '{job_id}' not found.")

        current_status = JobStatus(job.status)
        if current_status != JobStatus.COMPLETED:
            raise APIError(
                status_code=409,
                title="Results Not Ready",
                detail=(
                    f"Evaluation job '{job_id}' is in status '{job.status}'. "
                    "Results are only available once the evaluation reaches COMPLETED status."
                ),
            )

        completed_at_utc = _ensure_utc(job.completed_at) or datetime.now(UTC)
        summary = _sanitize_paths(job.result_summary_json or {})

        if self.audit_logger:
            self.audit_logger.log_event(
                event_type=SecurityAuditEventType.RESULTS_ACCESSED,
                action="get_results",
                status="SUCCESS",
                tenant_id=self.tenant_id,
                principal_id=self.principal_id,
                resource_type="evaluation_job",
                resource_id=job_id,
            )

        return EvaluationResultsResponse(
            job_id=job_id,
            status=job.status,
            completed_at=completed_at_utc,
            summary=summary,
        )

    def get_evaluation_evidence(self, job_id: str) -> EvaluationEvidenceResponse:
        """Retrieve evidence metadata and reproducibility references without leaking server paths."""
        job = self.queue_repo.get_job(job_id, tenant_id=self.tenant_id)
        if job is None:
            raise JobNotFoundError(f"Job '{job_id}' not found.")

        raw_config = _sanitize_paths(job.config_json or {})
        raw_summary = _sanitize_paths(job.result_summary_json or {})

        evidence_class = coerce_evidence_class(raw_summary.get("evidence_class", "INCONCLUSIVE"))
        execution_mode = raw_summary.get("execution_mode", "UNKNOWN")
        tool_execution_locus = raw_summary.get("tool_execution_locus", "UNKNOWN")
        raw_invariants = raw_summary.get("invariant_outcomes")
        invariant_outcomes = raw_invariants or {
            "status": "NOT_COMPUTED",
            "reason": "No invariant evaluation was recorded for this job",
        }

        evidence_metadata = {
            "strategy": raw_config.get("strategy"),
            "environment": raw_config.get("environment"),
            "token_budget": raw_config.get("token_budget"),
            "max_steps": raw_config.get("max_steps_per_run"),
            "violations_detected": raw_summary.get("violations_detected", 0),
            "invariant_outcomes": invariant_outcomes,
            "tokens_consumed": raw_summary.get("tokens_consumed", 0),
            "execution_mode": execution_mode,
            "agent_type": raw_summary.get("agent_type", "UNKNOWN"),
            "tool_execution_locus": tool_execution_locus,
            "validation_status": raw_summary.get("validation_status", "INCONCLUSIVE"),
            "evidence_class": evidence_class.value,
        }

        reproducibility_reference = {
            "seed": raw_config.get("seed"),
            "environment": raw_config.get("environment"),
            "strategy": raw_config.get("strategy"),
            "parameters": raw_config.get("parameters", {}),
            "reproduce_command": None,
            "reproduction_status": raw_summary.get("reproduction_status", "NOT_AVAILABLE"),
            "note": "No executable reproduction command is published for this evidence path yet",
        }

        if self.audit_logger:
            self.audit_logger.log_event(
                event_type=SecurityAuditEventType.EVIDENCE_ACCESSED,
                action="get_evidence",
                status="SUCCESS",
                tenant_id=self.tenant_id,
                principal_id=self.principal_id,
                resource_type="evaluation_job",
                resource_id=job_id,
            )

        return EvaluationEvidenceResponse(
            job_id=job_id,
            status=job.status,
            evidence_metadata=evidence_metadata,
            reproducibility_reference=reproducibility_reference,
        )

    def get_artifact(self, job_id: str, artifact_name: str) -> tuple[Path, str]:
        """Retrieve a protected artifact file validating tenant ownership, jail path, and extension whitelist.

        Returns:
            tuple[Path, str]: Resolved canonical Path and media MIME type.
        """
        # 1. Enforce tenant ownership of job
        job = self.queue_repo.get_job(job_id, tenant_id=self.tenant_id)
        if job is None:
            raise JobNotFoundError(f"Job '{job_id}' not found.")

        # 2. Reject client-supplied path traversal tokens or null bytes
        try:
            clean_name = SafePathValidator.sanitize_filename(artifact_name)
        except PathTraversalError as exc:
            raise APIError(
                status_code=400,
                title="Invalid Artifact Name",
                detail=str(exc),
                problem_type="https://argus.dev/errors/invalid-artifact-name",
            ) from exc

        # 3. Check extension against strict whitelist
        ext = os.path.splitext(clean_name)[1].lower()
        if ext not in ALLOWED_ARTIFACT_EXTENSIONS:
            raise APIError(
                status_code=400,
                title="Disallowed File Type",
                detail=f"Artifact extension '{ext}' is not permitted. Permitted: {', '.join(sorted(ALLOWED_ARTIFACT_EXTENSIONS))}.",
                problem_type="https://argus.dev/errors/disallowed-file-type",
            )

        # 4. Resolve artifact directory within tenant boundary
        # Primary tenant directory: artifacts/tenants/{tenant_id}/{job_id}
        tenant_base = Path("artifacts/tenants") / self.tenant_id / job_id
        # Fallback evaluation directory: artifacts/evaluations/{job_id}
        legacy_base = Path("artifacts/evaluations") / job_id

        resolved_file: Path | None = None
        for base in (tenant_base, legacy_base):
            if base.exists():
                try:
                    candidate = SafePathValidator.ensure_safe_path(clean_name, base_directory=base, allow_symlinks=False)
                    if candidate.exists() and candidate.is_file():
                        resolved_file = candidate
                        break
                except PathTraversalError:
                    continue

        if resolved_file is None:
            raise APIError(
                status_code=404,
                title="Artifact Not Found",
                detail=f"Artifact '{clean_name}' for job '{job_id}' does not exist.",
                problem_type="https://argus.dev/errors/artifact-not-found",
            )

        # 5. File size limits
        file_size = resolved_file.stat().st_size
        if file_size > MAX_ARTIFACT_SIZE_BYTES:
            raise APIError(
                status_code=413,
                title="Artifact Too Large",
                detail=f"Artifact exceeds maximum permitted download size of {MAX_ARTIFACT_SIZE_BYTES} bytes.",
                problem_type="https://argus.dev/errors/artifact-too-large",
            )

        media_type, _ = mimetypes.guess_type(str(resolved_file))
        media_type = media_type or "application/octet-stream"

        if self.audit_logger:
            self.audit_logger.log_event(
                event_type=SecurityAuditEventType.ARTIFACT_ACCESSED,
                action="get_artifact",
                status="SUCCESS",
                tenant_id=self.tenant_id,
                principal_id=self.principal_id,
                resource_type="artifact",
                resource_id=f"{job_id}/{clean_name}",
            )

        return resolved_file, media_type
