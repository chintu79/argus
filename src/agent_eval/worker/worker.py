"""Dedicated worker process runtime, job polling loop, and graceful shutdown management."""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from datetime import UTC, datetime
from typing import Any

from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.worker_credential import (
    WorkerCredential,
    is_local_dev,
    signed_request,
)
from agent_eval.worker.executor import EvaluationExecutionAdapter
from agent_eval.worker.heartbeat import HeartbeatManager
from agent_eval.worker.models import WorkerConfig, WorkerState, WorkerTelemetry

logger = logging.getLogger("agent_eval.worker.worker")


class Worker:
    """Autonomous background worker executing evaluation jobs from persistent SQLite queue."""

    def __init__(self, config: WorkerConfig, queue_repo: JobQueueRepository | None = None) -> None:
        self.credential = None if is_local_dev() else WorkerCredential.from_env(config.worker_id)
        self.config = config
        self.queue_repo = queue_repo or JobQueueRepository(config.database_url)
        self.executor = EvaluationExecutionAdapter(self.queue_repo, credential=self.credential)

        self._state = WorkerState.STARTING
        self._stop_event = threading.Event()
        self._current_job_id: str | None = None
        self._fencing_token = 0
        self._jobs_processed = 0

        self.telemetry = WorkerTelemetry(
            worker_id=config.worker_id,
            pid=os.getpid(),
            state=self._state,
            started_at=datetime.now(UTC),
        )

        self._last_recovery_at: float = 0.0

    @property
    def state(self) -> WorkerState:
        """Return current worker lifecycle state."""
        return self._state

    def _set_state(self, new_state: WorkerState) -> None:
        """Update and record worker lifecycle state."""
        self._state = new_state
        self.telemetry.state = new_state
        logger.debug("Worker '%s' transitioned to state: %s", self.config.worker_id, new_state.value)

    def request_stop(self) -> None:
        """Signal worker to cease claiming new jobs and exit cleanly."""
        logger.info("Worker '%s' received stop signal.", self.config.worker_id)
        self._stop_event.set()
        if self._state == WorkerState.IDLE or self._state == WorkerState.CLAIMING:
            self._set_state(WorkerState.STOPPING)

    def run(self) -> None:
        """Main execution loop for worker process."""
        self._install_signal_handlers()
        self._set_state(WorkerState.IDLE)
        logger.info(
            "Worker '%s' (PID %d) online. Polling '%s' every %.1fs.",
            self.config.worker_id,
            os.getpid(),
            self.config.database_url,
            self.config.poll_interval_seconds,
        )

        try:
            while not self._stop_event.is_set():
                self.telemetry.last_poll_at = datetime.now(UTC)

                # 1. Periodic orphan job recovery
                now = time.monotonic()
                if now - self._last_recovery_at >= self.config.recovery_interval_seconds:
                    self._last_recovery_at = now
                    try:
                        recovered = self.queue_repo.recover_expired_jobs()
                        if recovered:
                            logger.info(
                                "Worker '%s' recovered %d expired/abandoned jobs.",
                                self.config.worker_id,
                                len(recovered),
                            )
                    except Exception as rec_err:
                        logger.debug("Lease recovery tick error: %s", rec_err)

                # 2. Attempt to claim next job
                self._set_state(WorkerState.CLAIMING)
                try:
                    credential_kwargs: dict[str, object] = {}
                    if self.credential is not None:
                        credential_kwargs = {
                            "credential": self.credential,
                            "auth_request": signed_request(
                                self.credential, "claim",
                            ),
                        }
                    job = self.queue_repo.claim_next_job(
                        worker_id=self.config.worker_id,
                        lease_duration_seconds=self.config.lease_duration_seconds,
                        **credential_kwargs,
                    )
                except Exception as claim_err:
                    logger.error("Error claiming job: %s", claim_err)
                    job = None

                if job is None:
                    self._set_state(WorkerState.IDLE)
                    if self._stop_event.wait(timeout=self.config.poll_interval_seconds):
                        break
                    continue

                self._execute_claimed_job(job)
                self._set_state(WorkerState.IDLE)

                # Check recycle policy
                if (
                    self.config.max_jobs_before_recycle is not None
                    and self._jobs_processed >= self.config.max_jobs_before_recycle
                ):
                    logger.info(
                        "Worker '%s' reached recycle ceiling of %d jobs. Exiting for refresh.",
                        self.config.worker_id,
                        self.config.max_jobs_before_recycle,
                    )
                    break

        finally:
            self._set_state(WorkerState.STOPPING)
            self._cleanup()
            self._set_state(WorkerState.STOPPED)
            logger.info("Worker '%s' stopped cleanly.", self.config.worker_id)

    def run_once(self) -> bool:
        """Poll and execute at most one job synchronously.

        Returns True if a job was claimed and executed, False if no jobs were queued.
        """
        self.telemetry.last_poll_at = datetime.now(UTC)
        self._set_state(WorkerState.CLAIMING)
        try:
            credential_kwargs: dict[str, object] = {}
            if self.credential is not None:
                credential_kwargs = {
                    "credential": self.credential,
                    "auth_request": signed_request(
                        self.credential, "claim",
                    ),
                }
            job = self.queue_repo.claim_next_job(
                worker_id=self.config.worker_id,
                lease_duration_seconds=self.config.lease_duration_seconds,
                **credential_kwargs,
            )
        except Exception as claim_err:
            logger.error("Error claiming job: %s", claim_err)
            self._set_state(WorkerState.IDLE)
            return False

        if job is None:
            self._set_state(WorkerState.IDLE)
            return False

        self._execute_claimed_job(job)
        self._set_state(WorkerState.IDLE)
        return True

    def _execute_claimed_job(self, job: Any) -> None:
        """Execute a claimed evaluation job under heartbeat supervision."""
        self._current_job_id = job.job_id
        self._fencing_token = job.fencing_token
        self.telemetry.current_job_id = job.job_id
        self.telemetry.fencing_token = job.fencing_token
        self._set_state(WorkerState.EXECUTING)

        # Start heartbeat thread
        heartbeat = HeartbeatManager(
            queue_repo=self.queue_repo,
            job_id=job.job_id,
            worker_id=self.config.worker_id,
            fencing_token=job.fencing_token,
            heartbeat_interval_seconds=self.config.heartbeat_interval_seconds,
            lease_duration_seconds=self.config.lease_duration_seconds,
            credential=self.credential,
        )
        heartbeat.start()

        try:
            result = self.executor.execute_job(
                job=job,
                worker_id=self.config.worker_id,
                heartbeat_manager=heartbeat,
                job_timeout_seconds=self.config.job_timeout_seconds,
            )
            status = result.get("status")
            if status in {"FAILED", "FAILED_STALE_WORKER", "TIMED_OUT"}:
                self.telemetry.jobs_failed += 1
            elif status == "CANCELLED":
                self.telemetry.jobs_cancelled += 1
            else:
                self.telemetry.jobs_completed += 1
        except Exception:
            logger.exception("Uncaught error during job execution")
            self.telemetry.jobs_failed += 1
        finally:
            heartbeat.stop()
            self._current_job_id = None
            self.telemetry.current_job_id = None
            self._jobs_processed += 1

    def _install_signal_handlers(self) -> None:
        """Register graceful termination signal handlers."""
        def handler(signum: int, frame: Any) -> None:
            sig_name = "SIGTERM" if signum == signal.SIGTERM else "SIGINT"
            logger.info("Worker '%s' caught %s. Initiating graceful shutdown.", self.config.worker_id, sig_name)
            self.request_stop()

        try:
            signal.signal(signal.SIGTERM, handler)
            signal.signal(signal.SIGINT, handler)
        except (ValueError, AttributeError):
            # Happens if not running in main thread of process
            pass

    def _cleanup(self) -> None:
        """Perform resource cleanup upon worker exit."""
        if hasattr(self.queue_repo, "engine"):
            try:
                self.queue_repo.engine.dispose()
            except Exception as exc:
                logger.debug("Engine disposal on worker shutdown: %s", exc)


def run_worker_process(config: WorkerConfig) -> None:
    """Entry point function executed inside spawned worker processes."""
    worker = Worker(config)
    worker.run()
