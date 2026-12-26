"""Multi-process supervisor for background worker pools with health monitoring and auto-restart."""

from __future__ import annotations

import json
import logging
import multiprocessing as mp
import os
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.worker.models import SupervisorConfig, WorkerConfig
from agent_eval.worker.worker import run_worker_process

logger = logging.getLogger("agent_eval.worker.supervisor")


class WorkerSupervisor:
    """Supervises a pool of dedicated worker processes, restarting crashed instances."""

    def __init__(self, config: SupervisorConfig) -> None:
        self.config = config
        self._processes: dict[str, mp.Process] = {}
        self._restarts: dict[str, int] = {}
        self._worker_configs: dict[str, WorkerConfig] = {}
        self._stopping = False
        self._started_at = datetime.now(UTC)

    @property
    def is_running(self) -> bool:
        """Return True if the supervisor is actively running workers."""
        return not self._stopping and any(p.is_alive() for p in self._processes.values())

    def start(self) -> None:
        """Spawn all configured worker processes and write supervisor PID file."""
        self._stopping = False
        self._install_signals()

        if self.config.pid_file:
            pid_path = Path(self.config.pid_file)
            pid_path.parent.mkdir(parents=True, exist_ok=True)
            pid_path.write_text(str(os.getpid()))

        logger.info(
            "Starting WorkerSupervisor (PID %d) with %d workers.",
            os.getpid(),
            self.config.worker_count,
        )

        for i in range(self.config.worker_count):
            worker_id = f"worker-{i + 1}"
            self._restarts[worker_id] = 0
            w_cfg = WorkerConfig(
                database_url=self.config.database_url,
                worker_id=worker_id,
                poll_interval_seconds=self.config.poll_interval_seconds,
                lease_duration_seconds=self.config.lease_duration_seconds,
                heartbeat_interval_seconds=self.config.heartbeat_interval_seconds,
                job_timeout_seconds=self.config.job_timeout_seconds,
                shutdown_timeout_seconds=self.config.shutdown_timeout_seconds,
            )
            self._worker_configs[worker_id] = w_cfg
            self._spawn_worker(worker_id, w_cfg)

        self._write_status()

    def run_forever(self, check_interval_seconds: float = 1.0) -> None:
        """Supervisory loop monitoring process health and auto-restarting failed instances."""
        try:
            while not self._stopping:
                self.check_and_restart_workers()
                self._write_status()
                time.sleep(check_interval_seconds)
        finally:
            self.stop()

    def check_and_restart_workers(self) -> None:
        """Inspect all child worker processes, reaping exited ones and restarting as necessary."""
        if self._stopping:
            return

        for worker_id, proc in list(self._processes.items()):
            if not proc.is_alive():
                exitcode = proc.exitcode
                logger.warning(
                    "Worker process '%s' (PID %s) terminated with exit code %s.",
                    worker_id,
                    proc.pid,
                    exitcode,
                )
                proc.join(timeout=0.1)

                current_restarts = self._restarts.get(worker_id, 0)
                if current_restarts < self.config.max_restart_count:
                    self._restarts[worker_id] = current_restarts + 1
                    logger.info(
                        "Restarting worker '%s' (attempt %d/%d) after %.1fs backoff.",
                        worker_id,
                        self._restarts[worker_id],
                        self.config.max_restart_count,
                        self.config.restart_backoff_seconds,
                    )
                    time.sleep(self.config.restart_backoff_seconds)
                    w_cfg = self._worker_configs[worker_id]
                    self._spawn_worker(worker_id, w_cfg)
                else:
                    logger.error(
                        "Worker '%s' exceeded max restart limit of %d. Not restarting.",
                        worker_id,
                        self.config.max_restart_count,
                    )

    def stop(self) -> None:
        """Signal graceful shutdown to all worker processes and wait for exit."""
        if self._stopping:
            return
        self._stopping = True
        logger.info("WorkerSupervisor stopping %d worker processes...", len(self._processes))

        # 1. Send SIGTERM to all child processes
        for worker_id, proc in self._processes.items():
            if proc.is_alive():
                logger.debug("Sending SIGTERM to worker '%s' (PID %d)", worker_id, proc.pid)
                proc.terminate()

        # 2. Wait up to shutdown_timeout_seconds
        deadline = time.monotonic() + self.config.shutdown_timeout_seconds
        for worker_id, proc in self._processes.items():
            remaining = max(0.1, deadline - time.monotonic())
            proc.join(timeout=remaining)

        # 3. Force kill any remaining stubborn processes
        for worker_id, proc in self._processes.items():
            if proc.is_alive():
                logger.warning("Worker '%s' (PID %d) did not terminate in time. Sending SIGKILL.", worker_id, proc.pid)
                proc.kill()
                proc.join(timeout=1.0)

        self._processes.clear()

        # Clean up files
        if self.config.pid_file:
            pid_path = Path(self.config.pid_file)
            if pid_path.exists():
                try:
                    pid_path.unlink()
                except OSError:
                    pass

        if self.config.status_file:
            status_path = Path(self.config.status_file)
            if status_path.exists():
                try:
                    status_path.unlink()
                except OSError:
                    pass

        logger.info("WorkerSupervisor shutdown complete.")

    def get_status(self) -> dict[str, Any]:
        """Return runtime status dictionary of supervisor and child workers."""
        workers_info = []
        for worker_id, proc in self._processes.items():
            workers_info.append({
                "worker_id": worker_id,
                "pid": proc.pid,
                "is_alive": proc.is_alive(),
                "exitcode": proc.exitcode,
                "restart_count": self._restarts.get(worker_id, 0),
            })

        return {
            "supervisor_pid": os.getpid(),
            "started_at": self._started_at.isoformat(),
            "uptime_seconds": (datetime.now(UTC) - self._started_at).total_seconds(),
            "worker_count": len(self._processes),
            "is_running": self.is_running,
            "workers": workers_info,
        }

    def _spawn_worker(self, worker_id: str, config: WorkerConfig) -> mp.Process:
        """Spawn a single worker operating in a child process."""
        proc = mp.Process(
            target=run_worker_process,
            args=(config,),
            name=f"argus-{worker_id}",
        )
        proc.start()
        self._processes[worker_id] = proc
        logger.info("Spawned worker '%s' (PID %d)", worker_id, proc.pid)
        return proc

    def _write_status(self) -> None:
        """Write current status JSON to status_file if configured."""
        if not self.config.status_file:
            return
        try:
            status_path = Path(self.config.status_file)
            status_path.parent.mkdir(parents=True, exist_ok=True)
            status_path.write_text(json.dumps(self.get_status(), indent=2))
        except Exception as exc:
            logger.debug("Failed to write supervisor status file: %s", exc)

    def _install_signals(self) -> None:
        """Install signal handlers on supervisor process."""
        def handler(signum: int, frame: Any) -> None:
            logger.info("Supervisor caught shutdown signal %d. Stopping.", signum)
            self.stop()
            sys.exit(0)

        try:
            signal.signal(signal.SIGTERM, handler)
            signal.signal(signal.SIGINT, handler)
        except (ValueError, AttributeError):
            pass
