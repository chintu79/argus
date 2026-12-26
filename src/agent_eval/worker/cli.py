"""CLI commands for managing ARGUS background worker pool."""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

import click

from agent_eval.storage.database import _DEFAULT_SQLITE_PATH
from agent_eval.worker.models import SupervisorConfig
from agent_eval.worker.supervisor import WorkerSupervisor

DEFAULT_PID_FILE = ".argus_worker.pid"
DEFAULT_STATUS_FILE = ".argus_worker_status.json"


@click.group("worker")
def worker_group() -> None:
    """Manage ARGUS background worker pool and execution pipelines."""


@worker_group.command("start")
@click.option(
    "--workers",
    "-w",
    default=2,
    type=int,
    show_default=True,
    help="Number of dedicated worker processes to spawn.",
)
@click.option(
    "--database-url",
    "-d",
    default=_DEFAULT_SQLITE_PATH,
    show_default=True,
    help="Database URL for SQLite queue.",
)
@click.option(
    "--lease-duration",
    default=30,
    type=int,
    show_default=True,
    help="Worker lease expiration duration in seconds.",
)
@click.option(
    "--heartbeat-interval",
    default=5.0,
    type=float,
    show_default=True,
    help="Frequency of lease heartbeat renewal in seconds.",
)
@click.option(
    "--poll-interval",
    default=1.0,
    type=float,
    show_default=True,
    help="Job queue polling interval in seconds.",
)
@click.option(
    "--job-timeout",
    default=300,
    type=int,
    show_default=True,
    help="Maximum execution duration per job before timeout in seconds.",
)
@click.option(
    "--pid-file",
    default=DEFAULT_PID_FILE,
    show_default=True,
    help="Path to PID tracking file.",
)
@click.option(
    "--status-file",
    default=DEFAULT_STATUS_FILE,
    show_default=True,
    help="Path to status telemetry file.",
)
@click.option(
    "--daemon/--foreground",
    default=False,
    show_default=True,
    help="Run supervisor as background daemon process.",
)
def worker_start(
    workers: int,
    database_url: str,
    lease_duration: int,
    heartbeat_interval: float,
    poll_interval: float,
    job_timeout: int,
    pid_file: str,
    status_file: str,
    daemon: bool,
) -> None:
    """Start background worker supervisor and worker pool."""
    pid_path = Path(pid_file)
    if pid_path.exists():
        try:
            existing_pid = int(pid_path.read_text().strip())
            os.kill(existing_pid, 0)
            click.secho(
                f"Error: Worker supervisor is already running with PID {existing_pid}. "
                f"Use 'argus worker stop' first.",
                fg="red",
                err=True,
            )
            sys.exit(1)
        except (ValueError, OSError):
            # Stale PID file
            pid_path.unlink()

    config = SupervisorConfig(
        database_url=database_url,
        worker_count=workers,
        poll_interval_seconds=poll_interval,
        lease_duration_seconds=lease_duration,
        heartbeat_interval_seconds=heartbeat_interval,
        job_timeout_seconds=job_timeout,
        pid_file=pid_file,
        status_file=status_file,
    )

    if daemon:
        click.echo(f"Starting {workers} workers as background daemon...")
        # Fork daemon
        pid = os.fork()
        if pid > 0:
            click.secho(f"Worker supervisor started in background (PID {pid}).", fg="green")
            sys.exit(0)

        # Child process setup
        os.setsid()
        # Redirect standard streams to devnull
        with open(os.devnull, "r") as devnull_r, open(os.devnull, "a+") as devnull_w:
            os.dup2(devnull_r.fileno(), sys.stdin.fileno())
            os.dup2(devnull_w.fileno(), sys.stdout.fileno())
            os.dup2(devnull_w.fileno(), sys.stderr.fileno())

    click.secho(f"Starting ARGUS Worker Supervisor with {workers} worker processes...", fg="cyan")
    supervisor = WorkerSupervisor(config)
    supervisor.start()

    try:
        supervisor.run_forever()
    except (KeyboardInterrupt, SystemExit):
        click.echo("Stopping worker pool...")
        supervisor.stop()


@worker_group.command("status")
@click.option(
    "--status-file",
    default=DEFAULT_STATUS_FILE,
    show_default=True,
    help="Path to status telemetry file.",
)
@click.option(
    "--pid-file",
    default=DEFAULT_PID_FILE,
    show_default=True,
    help="Path to PID file.",
)
def worker_status(status_file: str, pid_file: str) -> None:
    """Check health and execution status of the worker supervisor and pool."""
    pid_path = Path(pid_file)
    status_path = Path(status_file)

    if not pid_path.exists():
        click.secho("No active worker supervisor found (PID file does not exist).", fg="yellow")
        sys.exit(0)

    try:
        pid = int(pid_path.read_text().strip())
        os.kill(pid, 0)
        is_alive = True
    except (ValueError, OSError):
        is_alive = False

    if not is_alive:
        click.secho("Stale supervisor PID file found (process not running).", fg="red")
        sys.exit(1)

    click.secho(f"Worker Supervisor is RUNNING (PID {pid})", fg="green", bold=True)

    if status_path.exists():
        try:
            data = json.loads(status_path.read_text())
            click.echo(f"  Worker Count: {data.get('worker_count', 0)}")
            click.echo(f"  Uptime:       {data.get('uptime_seconds', 0):.1f}s")
            click.echo("  Child Processes:")
            for w in data.get("workers", []):
                alive_str = click.style("ALIVE", fg="green") if w["is_alive"] else click.style("DEAD", fg="red")
                click.echo(f"    - {w['worker_id']} (PID {w['pid']}): {alive_str} [restarts: {w['restart_count']}]")
        except Exception:
            click.echo("  (Unable to parse status file)")


@worker_group.command("stop")
@click.option(
    "--pid-file",
    default=DEFAULT_PID_FILE,
    show_default=True,
    help="Path to PID file.",
)
@click.option(
    "--timeout",
    default=10,
    type=int,
    show_default=True,
    help="Graceful shutdown timeout in seconds before SIGKILL.",
)
def worker_stop(pid_file: str, timeout: int) -> None:
    """Stop active worker supervisor and child worker processes."""
    pid_path = Path(pid_file)
    if not pid_path.exists():
        click.secho("No running worker supervisor found (PID file does not exist).", fg="yellow")
        return

    try:
        pid = int(pid_path.read_text().strip())
    except ValueError:
        click.secho("Malformed PID file. Removing.", fg="red")
        pid_path.unlink()
        return

    try:
        os.kill(pid, 0)
    except OSError:
        click.secho(f"Process {pid} is not running. Removing stale PID file.", fg="yellow")
        pid_path.unlink()
        return

    click.echo(f"Sending SIGTERM to worker supervisor (PID {pid})...")
    os.kill(pid, signal.SIGTERM)

    # Wait for process exit
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        try:
            os.kill(pid, 0)
            time.sleep(0.5)
        except OSError:
            click.secho(f"Worker supervisor (PID {pid}) stopped gracefully.", fg="green")
            if pid_path.exists():
                pid_path.unlink()
            return

    # Force kill if still alive
    click.secho(f"Worker supervisor did not exit within {timeout}s. Sending SIGKILL...", fg="red")
    try:
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)
    except OSError:
        pass

    if pid_path.exists():
        pid_path.unlink()
    click.secho("Worker supervisor terminated.", fg="green")
