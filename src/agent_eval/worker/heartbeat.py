"""Periodic heartbeat renewal and lease fence monitoring for active workers."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from agent_eval.queue.errors import StaleWorkerError
from agent_eval.security.worker_credential import (
    WorkerCredential,
    signed_request,
)

if TYPE_CHECKING:
    from agent_eval.queue.repository import JobQueueRepository

logger = logging.getLogger("agent_eval.worker.heartbeat")


class HeartbeatManager:
    """Manages lease heartbeat renewal in a dedicated background thread for an active evaluation job."""

    def __init__(
        self,
        queue_repo: JobQueueRepository,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        heartbeat_interval_seconds: float = 5.0,
        lease_duration_seconds: int = 30,
        credential: WorkerCredential | None = None,
    ) -> None:
        self.queue_repo = queue_repo
        self.job_id = job_id
        self.worker_id = worker_id
        self.fencing_token = fencing_token
        self.credential = credential
        self.heartbeat_interval = heartbeat_interval_seconds
        self.lease_duration = lease_duration_seconds

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lost_lease = threading.Event()
        self._last_error: Exception | None = None

    @property
    def has_valid_lease(self) -> bool:
        """Return True if worker retains valid ownership and lease of the job."""
        if hasattr(self, "_lease_valid") and not self._lease_valid:
            return False
        return not self._lost_lease.is_set()

    @property
    def last_error(self) -> Exception | None:
        """Return the exception encountered during heartbeat failure, if any."""
        return self._last_error

    def start(self) -> None:
        """Launch the background heartbeat thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._lost_lease.clear()
        self._last_error = None
        self._thread = threading.Thread(
            target=self._run_heartbeat_loop,
            name=f"heartbeat-{self.worker_id}-{self.job_id}",
            daemon=True,
        )
        self._thread.start()
        logger.debug(
            "Heartbeat manager started for job '%s' (worker=%s, token=%d, interval=%.1fs)",
            self.job_id,
            self.worker_id,
            self.fencing_token,
            self.heartbeat_interval,
        )

    def stop(self) -> None:
        """Signal and await termination of the background heartbeat thread."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
            logger.debug("Heartbeat manager stopped for job '%s'", self.job_id)

    def _run_heartbeat_loop(self) -> None:
        """Continuous heartbeat execution loop."""
        while not self._stop_event.is_set():
            # Wait for next heartbeat interval or stop signal
            if self._stop_event.wait(timeout=self.heartbeat_interval):
                break

            try:
                credential_kwargs: dict[str, object] = {}
                if self.credential is not None:
                    credential_kwargs = {
                        "credential": self.credential,
                        "auth_request": signed_request(
                            self.credential,
                            "heartbeat",
                            job_id=self.job_id,
                            fencing_token=self.fencing_token,
                        ),
                    }
                self.queue_repo.heartbeat(
                    job_id=self.job_id,
                    worker_id=self.worker_id,
                    fencing_token=self.fencing_token,
                    lease_duration_seconds=self.lease_duration,
                    **credential_kwargs,
                )
                logger.debug(
                    "Renewed heartbeat for job '%s' (fencing_token=%d)",
                    self.job_id,
                    self.fencing_token,
                )
            except StaleWorkerError as exc:
                logger.warning(
                    "Lost job ownership lease for job '%s' (worker=%s, token=%d): %s",
                    self.job_id,
                    self.worker_id,
                    self.fencing_token,
                    exc,
                )
                self._last_error = exc
                self._lost_lease.set()
                break
            except Exception as exc:
                logger.error(
                    "Unexpected error during heartbeat for job '%s': %s",
                    self.job_id,
                    exc,
                )
                self._last_error = exc
                self._lost_lease.set()
                break
