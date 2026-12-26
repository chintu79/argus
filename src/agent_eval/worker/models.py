"""Worker models, lifecycle states, and telemetry data structures for ARGUS P5.4."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


class WorkerState(str, Enum):
    """Explicit lifecycle states for background worker processes."""

    STARTING = "STARTING"
    IDLE = "IDLE"
    CLAIMING = "CLAIMING"
    EXECUTING = "EXECUTING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    FAILED = "FAILED"

    @property
    def is_active(self) -> bool:
        """Return True if worker is alive and capable of processing."""
        return self in {
            WorkerState.STARTING,
            WorkerState.IDLE,
            WorkerState.CLAIMING,
            WorkerState.EXECUTING,
        }


@dataclass(frozen=True)
class WorkerConfig:
    """Configuration parameters for an individual background worker process."""

    database_url: str
    worker_id: str
    poll_interval_seconds: float = 1.0
    lease_duration_seconds: int = 30
    heartbeat_interval_seconds: float = 5.0
    job_timeout_seconds: int = 300
    shutdown_timeout_seconds: float = 10.0
    recovery_interval_seconds: float = 15.0
    max_jobs_before_recycle: int | None = None


@dataclass(frozen=True)
class SupervisorConfig:
    """Configuration parameters for multi-process worker pool supervisor."""

    database_url: str
    worker_count: int = 2
    poll_interval_seconds: float = 1.0
    lease_duration_seconds: int = 30
    heartbeat_interval_seconds: float = 5.0
    job_timeout_seconds: int = 300
    shutdown_timeout_seconds: float = 10.0
    max_restart_count: int = 5
    restart_backoff_seconds: float = 2.0
    pid_file: str | None = None
    status_file: str | None = None


@dataclass
class WorkerTelemetry:
    """Runtime snapshot of worker telemetry, health, and throughput metrics."""

    worker_id: str
    pid: int
    state: WorkerState
    current_job_id: str | None = None
    fencing_token: int = 0
    jobs_completed: int = 0
    jobs_failed: int = 0
    jobs_cancelled: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_poll_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize telemetry snapshot for status inspection and CLI rendering."""
        return {
            "worker_id": self.worker_id,
            "pid": self.pid,
            "state": self.state.value,
            "current_job_id": self.current_job_id,
            "fencing_token": self.fencing_token,
            "jobs_completed": self.jobs_completed,
            "jobs_failed": self.jobs_failed,
            "jobs_cancelled": self.jobs_cancelled,
            "started_at": self.started_at.isoformat(),
            "uptime_seconds": (datetime.now(UTC) - self.started_at).total_seconds(),
            "last_poll_at": self.last_poll_at.isoformat() if self.last_poll_at else None,
            "last_heartbeat_at": self.last_heartbeat_at.isoformat() if self.last_heartbeat_at else None,
            "error_message": self.error_message,
        }
