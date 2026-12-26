"""Domain models and lifecycle states for asynchronous evaluation jobs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any


class JobStatus(str, Enum):
    """Lifecycle states of an asynchronous evaluation job."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"

    @property
    def is_terminal(self) -> bool:
        """Return True if the job is in an immutable terminal state."""
        return self in {
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
            JobStatus.TIMED_OUT,
        }


# Strict transition graph enforcing legal state transitions
LEGAL_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED}),
    JobStatus.RUNNING: frozenset({
        JobStatus.COMPLETED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
        JobStatus.TIMED_OUT,
        JobStatus.QUEUED,  # Re-queue on lease recovery or retry
    }),
    JobStatus.COMPLETED: frozenset(),
    JobStatus.FAILED: frozenset({JobStatus.QUEUED}),  # Only via explicit retry_job()
    JobStatus.CANCELLED: frozenset(),
    JobStatus.TIMED_OUT: frozenset({JobStatus.QUEUED}),  # Only via explicit retry_job()
}


@dataclass(frozen=True)
class JobStatusView:
    """Read-only view of a job's current execution status and lease info."""

    job_id: str
    status: JobStatus
    worker_id: str | None
    fencing_token: int
    attempt_count: int
    max_attempts: int
    cancellation_requested: bool
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    lease_expires_at: datetime | None = None
    error_type: str | None = None
    error_message: str | None = None
    result_summary: dict[str, Any] | None = None
    idempotency_key: str | None = None
    tenant_id: str = "default_tenant"
    version: int = 1
