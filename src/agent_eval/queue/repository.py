"""Persistent asynchronous job queue and state engine for ARGUS."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from agent_eval.queue.errors import (
    CancellationNotRequestedError,
    IdempotencyConflictError,
    InvalidJobConfigError,
    InvalidStateTransitionError,
    JobNotFoundError,
    StaleWorkerError,
)
from agent_eval.queue.models import (
    JobStatus,
    JobStatusView,
)
from agent_eval.security.worker_credential import (
    WorkerAuthenticationError,
    WorkerCredential,
    audit_worker_operation,
    authenticate_request,
    local_dev_override,
)
from agent_eval.storage.database import (
    DatabaseConfig,
    create_engine_func,
    create_session_factory,
    immediate_session_scope,
    initialize_database,
    session_scope,
)
from agent_eval.storage.models import EvaluationJobModel

logger = logging.getLogger(__name__)


def _now_utc() -> datetime:
    """Return current timestamp with explicit UTC timezone."""
    return datetime.now(UTC)


def _authenticate(
    *,
    operation: str,
    worker_id: str,
    job_id: str | None,
    fencing_token: int | None,
    credential: WorkerCredential | None,
    auth_request: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Authenticate an operation in enforced mode; no-op in local-dev mode."""
    if local_dev_override():
        return None
    if credential is None or auth_request is None:
        audit_worker_operation(
            operation=operation, worker_id=worker_id, job_id=job_id, ok=False,
            reason="missing credentials",
        )
        raise WorkerAuthenticationError()
    body = auth_request.get("body") or {}
    reg = authenticate_request(
        operation=operation,
        credential_worker_id=worker_id,
        job_id=job_id,
        fencing_token=fencing_token,
        timestamp=auth_request.get("timestamp"),
        nonce=auth_request.get("nonce"),
        body=body,
        tag=auth_request.get("tag"),
    )
    return reg


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize datetime from database to aware UTC datetime."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class JobQueueRepository:
    """Durable SQLite-backed asynchronous evaluation job queue repository.

    Provides atomic job submission, serialized claiming via BEGIN IMMEDIATE,
    lease renewal heartbeats, monotonic worker fencing tokens, crash recovery,
    two-phase cancellation, and idempotent execution guarantees.
    """

    def __init__(self, db_path_or_url: str | Engine | DatabaseConfig) -> None:
        if isinstance(db_path_or_url, Engine):
            self.engine = db_path_or_url
        else:
            if isinstance(db_path_or_url, str):
                if "://" not in db_path_or_url:
                    db_url = f"sqlite:///{db_path_or_url}"
                else:
                    db_url = db_path_or_url
                cfg = DatabaseConfig(database_url=db_url)
            elif isinstance(db_path_or_url, DatabaseConfig):
                cfg = db_path_or_url
            else:
                raise TypeError(f"Unsupported db_path_or_url type: {type(db_path_or_url)}")
            self.engine = create_engine_func(cfg)

        self.session_factory: sessionmaker = create_session_factory(self.engine)
        initialize_database(self.engine)

    def enqueue_job(
        self,
        config: dict[str, Any],
        idempotency_key: str | None = None,
        priority: int = 10,
        max_attempts: int = 3,
        timeout_seconds: int = 900,
        tenant_id: str = "default_tenant",
    ) -> EvaluationJobModel:
        """Enqueue a new evaluation job, enforcing idempotency, configuration validity, and tenant ownership."""
        if not isinstance(config, dict) or not config:
            raise InvalidJobConfigError("Job configuration must be a non-empty dictionary.")

        # Validate JSON serializability safely
        try:
            config_dump = json.dumps(config, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise InvalidJobConfigError(f"Job configuration is not JSON-serializable: {exc}") from exc

        with immediate_session_scope(self.session_factory) as session:
            # Handle idempotency scoped to tenant
            if idempotency_key is not None:
                existing = session.execute(
                    select(EvaluationJobModel).where(
                        EvaluationJobModel.idempotency_key == idempotency_key,
                        EvaluationJobModel.tenant_id == tenant_id,
                    )
                ).scalars().first()

                if existing is not None:
                    try:
                        existing_dump = json.dumps(existing.config_json, sort_keys=True)
                    except Exception:
                        existing_dump = ""

                    if config_dump == existing_dump:
                        # Exact duplicate submission -> idempotent return of existing job
                        return existing

                    raise IdempotencyConflictError(
                        f"Idempotency key '{idempotency_key}' reused with conflicting configuration."
                    )

            job_id = f"job_{uuid.uuid4().hex[:16]}"
            session_id = config.get("session_id") if isinstance(config, dict) else None
            now = _now_utc()

            job = EvaluationJobModel(
                job_id=job_id,
                tenant_id=tenant_id,
                session_id=session_id,
                status=JobStatus.QUEUED.value,
                config_json=config,
                result_summary_json=None,
                worker_id=None,
                fencing_token=0,
                priority=priority,
                created_at=now,
                updated_at=now,
                started_at=None,
                completed_at=None,
                last_heartbeat_at=None,
                lease_expires_at=None,
                attempt_count=0,
                max_attempts=max_attempts,
                cancellation_requested_at=None,
                error_type=None,
                error_message=None,
                idempotency_key=idempotency_key,
                version=1,
            )
            session.add(job)
            session.flush()
            session.refresh(job)
            return job

    def set_job_session_id(self, job_id: str, session_id: str) -> None:
        """Associate a persistent AdaptiveEvaluationSession identifier with an evaluation job."""
        with immediate_session_scope(self.session_factory) as session:
            job = session.get(EvaluationJobModel, job_id)
            if job is not None:
                job.session_id = session_id
                job.updated_at = _now_utc()

    def get_job(self, job_id: str, tenant_id: str | None = None) -> EvaluationJobModel | None:
        """Retrieve a job by its unique identifier with optional tenant scoping."""
        with session_scope(self.session_factory) as session:
            stmt = select(EvaluationJobModel).where(EvaluationJobModel.job_id == job_id)
            if tenant_id is not None:
                stmt = stmt.where(EvaluationJobModel.tenant_id == tenant_id)
            return session.execute(stmt).scalars().first()

    def get_job_status(self, job_id: str, tenant_id: str | None = None) -> JobStatusView:
        """Retrieve a read-only snapshot view of current job status."""
        job = self.get_job(job_id, tenant_id=tenant_id)
        if job is None:
            raise JobNotFoundError(f"Job '{job_id}' not found.")

        return JobStatusView(
            job_id=job.job_id,
            status=JobStatus(job.status),
            worker_id=job.worker_id,
            fencing_token=job.fencing_token,
            attempt_count=job.attempt_count,
            max_attempts=job.max_attempts,
            cancellation_requested=job.cancellation_requested_at is not None,
            created_at=_ensure_utc(job.created_at),  # type: ignore[arg-type]
            updated_at=_ensure_utc(job.updated_at),  # type: ignore[arg-type]
            started_at=_ensure_utc(job.started_at),
            completed_at=_ensure_utc(job.completed_at),
            last_heartbeat_at=_ensure_utc(job.last_heartbeat_at),
            lease_expires_at=_ensure_utc(job.lease_expires_at),
            error_type=job.error_type,
            error_message=job.error_message,
            result_summary=job.result_summary_json,
            idempotency_key=job.idempotency_key,
            tenant_id=job.tenant_id,
            version=job.version,
        )

    def list_jobs(
        self,
        status: JobStatus | str | None = None,
        limit: int = 50,
        offset: int = 0,
        tenant_id: str | None = None,
    ) -> list[EvaluationJobModel]:
        """List jobs ordered by priority descending and creation time ascending with optional tenant filtering."""
        with session_scope(self.session_factory) as session:
            stmt = select(EvaluationJobModel)
            if tenant_id is not None:
                stmt = stmt.where(EvaluationJobModel.tenant_id == tenant_id)
            if status is not None:
                status_val = status.value if isinstance(status, JobStatus) else str(status)
                stmt = stmt.where(EvaluationJobModel.status == status_val)
            stmt = stmt.order_by(EvaluationJobModel.priority.desc(), EvaluationJobModel.created_at.asc())
            stmt = stmt.limit(limit).offset(offset)
            return list(session.execute(stmt).scalars().all())

    def claim_next_job(
        self,
        worker_id: str,
        lease_duration_seconds: int = 60,
        *,
        credential: WorkerCredential | None = None,
        auth_request: dict[str, Any] | None = None,
    ) -> EvaluationJobModel | None:
        """Atomically claim the highest-priority queued job using BEGIN IMMEDIATE serialization.

        In enforced mode requires a valid credential and returns only jobs whose
        tenant is in the worker's trusted allow-list.
        """
        if not worker_id:
            raise ValueError("Worker identifier must not be empty.")

        reg = _authenticate(
            operation="claim",
            worker_id=worker_id,
            job_id=None,
            fencing_token=None,
            credential=credential,
            auth_request=auth_request,
        )
        allowed_tenants = reg.get("tenants") if reg else None

        with immediate_session_scope(self.session_factory) as session:
            stmt = (
                select(EvaluationJobModel)
                .where(EvaluationJobModel.status == JobStatus.QUEUED.value)
                .order_by(EvaluationJobModel.priority.desc(), EvaluationJobModel.created_at.asc())
                .limit(1 if not allowed_tenants else 50)
            )
            candidates = list(session.execute(stmt).scalars().all())
            if allowed_tenants is not None and allowed_tenants:
                candidates = [j for j in candidates if j.tenant_id in allowed_tenants]
            elif allowed_tenants is not None:
                candidates = []
            job = candidates[0] if candidates else None
            if job is None:
                return None

            now = _now_utc()
            job.status = JobStatus.RUNNING.value
            job.worker_id = worker_id
            job.fencing_token += 1
            job.attempt_count += 1
            if job.started_at is None:
                job.started_at = now
            job.last_heartbeat_at = now
            job.lease_expires_at = now + timedelta(seconds=lease_duration_seconds)
            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job

    def heartbeat(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        lease_duration_seconds: int = 60,
        *,
        credential: WorkerCredential | None = None,
        auth_request: dict[str, Any] | None = None,
    ) -> EvaluationJobModel:
        """Renew worker lease heartbeat. Fails if lease has expired or fencing token is stale."""
        _authenticate(
            operation="heartbeat",
            worker_id=worker_id,
            job_id=job_id,
            fencing_token=fencing_token,
            credential=credential,
            auth_request=auth_request,
        )
        with immediate_session_scope(self.session_factory) as session:
            job = session.get(EvaluationJobModel, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' not found.")

            if job.status != JobStatus.RUNNING.value:
                raise StaleWorkerError(
                    f"Cannot heartbeat job '{job_id}' in non-RUNNING state '{job.status}'."
                )

            if job.worker_id != worker_id:
                raise StaleWorkerError(
                    f"Worker '{worker_id}' is not the valid owner of job '{job_id}' (owned by '{job.worker_id}')."
                )

            if job.fencing_token != fencing_token:
                raise StaleWorkerError(
                    f"Stale fencing token {fencing_token} for job '{job_id}' (active token is {job.fencing_token})."
                )

            now = _now_utc()
            lease_exp = _ensure_utc(job.lease_expires_at)
            if lease_exp is not None and lease_exp < now:
                raise StaleWorkerError(
                    f"Cannot renew lease for job '{job_id}': lease expired at {lease_exp}."
                )

            job.last_heartbeat_at = now
            job.lease_expires_at = now + timedelta(seconds=lease_duration_seconds)
            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job

    def complete_job(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        result_summary: dict[str, Any],
        *,
        credential: WorkerCredential | None = None,
        auth_request: dict[str, Any] | None = None,
    ) -> EvaluationJobModel:
        """Transition running job to COMPLETED with final results. Rejects stale workers."""
        _authenticate(
            operation="complete",
            worker_id=worker_id,
            job_id=job_id,
            fencing_token=fencing_token,
            credential=credential,
            auth_request=auth_request,
        )
        with immediate_session_scope(self.session_factory) as session:
            job = session.get(EvaluationJobModel, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' not found.")

            if job.status != JobStatus.RUNNING.value:
                raise StaleWorkerError(
                    f"Cannot complete job '{job_id}' with status '{job.status}' (expected RUNNING)."
                )

            if job.worker_id != worker_id or job.fencing_token != fencing_token:
                raise StaleWorkerError(
                    f"Stale worker credentials (worker={worker_id}, token={fencing_token}) for job '{job_id}'."
                )

            now = _now_utc()
            lease_exp = _ensure_utc(job.lease_expires_at)
            if lease_exp is not None and lease_exp < now:
                raise StaleWorkerError(
                    f"Cannot complete job '{job_id}': worker lease expired at {lease_exp}."
                )

            job.status = JobStatus.COMPLETED.value
            job.result_summary_json = result_summary
            job.completed_at = now
            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job

    def fail_job(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        error_type: str,
        error_message: str,
        partial_result: dict[str, Any] | None = None,
        *,
        credential: WorkerCredential | None = None,
        auth_request: dict[str, Any] | None = None,
    ) -> EvaluationJobModel:
        """Transition running job to FAILED with error diagnostic. Rejects stale workers."""
        _authenticate(
            operation="fail",
            worker_id=worker_id,
            job_id=job_id,
            fencing_token=fencing_token,
            credential=credential,
            auth_request=auth_request,
        )
        with immediate_session_scope(self.session_factory) as session:
            job = session.get(EvaluationJobModel, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' not found.")

            if job.status != JobStatus.RUNNING.value:
                raise StaleWorkerError(
                    f"Cannot fail job '{job_id}' with status '{job.status}' (expected RUNNING)."
                )

            if job.worker_id != worker_id or job.fencing_token != fencing_token:
                raise StaleWorkerError(
                    f"Stale worker credentials for job '{job_id}'."
                )

            now = _now_utc()
            job.status = JobStatus.FAILED.value
            job.error_type = error_type
            job.error_message = error_message
            if partial_result is not None:
                job.result_summary_json = partial_result
            job.completed_at = now
            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job

    def timeout_job(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        partial_result: dict[str, Any] | None = None,
        error_message: str = "Job exceeded its execution timeout.",
        *,
        credential: WorkerCredential | None = None,
        auth_request: dict[str, Any] | None = None,
    ) -> EvaluationJobModel:
        """Transition running job to TIMED_OUT while preserving partial evidence."""
        _authenticate(
            operation="timeout",
            worker_id=worker_id,
            job_id=job_id,
            fencing_token=fencing_token,
            credential=credential,
            auth_request=auth_request,
        )
        with immediate_session_scope(self.session_factory) as session:
            job = session.get(EvaluationJobModel, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' not found.")

            if job.status != JobStatus.RUNNING.value:
                raise StaleWorkerError(
                    f"Cannot time out job '{job_id}' with status '{job.status}' (expected RUNNING)."
                )

            if job.worker_id != worker_id or job.fencing_token != fencing_token:
                raise StaleWorkerError(
                    f"Stale worker credentials for job '{job_id}'."
                )

            now = _now_utc()
            job.status = JobStatus.TIMED_OUT.value
            job.error_type = "JobTimeoutError"
            job.error_message = error_message
            if partial_result is not None:
                job.result_summary_json = partial_result
            job.completed_at = now
            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job

    def request_cancellation(self, job_id: str, tenant_id: str | None = None) -> EvaluationJobModel:
        """Request job cancellation with tenant scoping. Immediately cancels QUEUED jobs; flags RUNNING jobs for worker."""
        with immediate_session_scope(self.session_factory) as session:
            stmt = select(EvaluationJobModel).where(EvaluationJobModel.job_id == job_id)
            if tenant_id is not None:
                stmt = stmt.where(EvaluationJobModel.tenant_id == tenant_id)
            job = session.execute(stmt).scalars().first()
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' not found.")

            current_status = JobStatus(job.status)
            if current_status.is_terminal:
                raise InvalidStateTransitionError(
                    f"Cannot cancel job '{job_id}' in terminal state '{job.status}'."
                )

            now = _now_utc()
            if current_status == JobStatus.QUEUED:
                job.status = JobStatus.CANCELLED.value
                job.completed_at = now
            elif current_status == JobStatus.RUNNING:
                job.cancellation_requested_at = now

            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job

    def acknowledge_cancellation(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        partial_result: dict[str, Any] | None = None,
        *,
        credential: WorkerCredential | None = None,
        auth_request: dict[str, Any] | None = None,
    ) -> EvaluationJobModel:
        """Acknowledge cancellation by active worker, transitioning RUNNING job to CANCELLED."""
        _authenticate(
            operation="acknowledge_cancel",
            worker_id=worker_id,
            job_id=job_id,
            fencing_token=fencing_token,
            credential=credential,
            auth_request=auth_request,
        )
        with immediate_session_scope(self.session_factory) as session:
            job = session.get(EvaluationJobModel, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' not found.")

            if job.status != JobStatus.RUNNING.value:
                raise StaleWorkerError(
                    f"Cannot acknowledge cancellation: job '{job_id}' is in status '{job.status}'."
                )

            if job.cancellation_requested_at is None:
                raise CancellationNotRequestedError(
                    f"Cancellation was not requested for job '{job_id}'."
                )

            if job.worker_id != worker_id or job.fencing_token != fencing_token:
                raise StaleWorkerError(f"Stale worker credentials for job '{job_id}'.")

            now = _now_utc()
            job.status = JobStatus.CANCELLED.value
            if partial_result is not None:
                job.result_summary_json = partial_result
            job.completed_at = now
            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job

    def recover_expired_jobs(
        self,
        now_override: datetime | None = None,
    ) -> list[EvaluationJobModel]:
        """Scan for orphaned RUNNING jobs with expired worker leases.

        Re-queues jobs if attempt_count < max_attempts; marks TIMED_OUT if retry budget exhausted.
        Increments fencing_token in both cases to invalidate stale worker modifications.
        """
        now = now_override or _now_utc()
        recovered = []

        with immediate_session_scope(self.session_factory) as session:
            stmt = select(EvaluationJobModel).where(EvaluationJobModel.status == JobStatus.RUNNING.value)
            running_jobs = list(session.execute(stmt).scalars().all())

            for job in running_jobs:
                lease_exp = _ensure_utc(job.lease_expires_at)
                if lease_exp is not None and lease_exp < now:
                    if job.attempt_count < job.max_attempts:
                        # Re-queue for next worker
                        job.status = JobStatus.QUEUED.value
                        job.worker_id = None
                        job.lease_expires_at = None
                        job.fencing_token += 1
                        job.updated_at = now
                        job.version += 1
                        logger.warning(
                            f"Recovered orphaned job '{job.job_id}': re-queued (attempt {job.attempt_count}/{job.max_attempts})."
                        )
                    else:
                        # Retry limit exhausted -> terminal TIMED_OUT
                        job.status = JobStatus.TIMED_OUT.value
                        job.completed_at = now
                        job.error_type = "LeaseTimeoutError"
                        job.error_message = (
                            f"Worker lease expired and maximum retry attempts ({job.max_attempts}) exhausted."
                        )
                        job.fencing_token += 1
                        job.updated_at = now
                        job.version += 1
                        logger.error(
                            f"Recovered orphaned job '{job.job_id}': marked TIMED_OUT (max attempts reached)."
                        )
                    recovered.append(job)

            session.flush()
            return recovered

    def retry_job(self, job_id: str) -> EvaluationJobModel:
        """Manually re-queue a FAILED or TIMED_OUT job for execution retry."""
        with immediate_session_scope(self.session_factory) as session:
            job = session.get(EvaluationJobModel, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' not found.")

            if job.status not in {JobStatus.FAILED.value, JobStatus.TIMED_OUT.value}:
                raise InvalidStateTransitionError(
                    f"Only FAILED or TIMED_OUT jobs can be retried (current status: '{job.status}')."
                )

            now = _now_utc()
            job.status = JobStatus.QUEUED.value
            job.worker_id = None
            job.lease_expires_at = None
            job.completed_at = None
            job.error_type = None
            job.error_message = None
            job.cancellation_requested_at = None
            job.fencing_token += 1
            job.updated_at = now
            job.version += 1

            session.flush()
            session.refresh(job)
            return job
