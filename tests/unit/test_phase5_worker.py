"""Unit tests for ARGUS P5.4 Background Worker Pool and Execution Pipeline."""

from __future__ import annotations

import time
from datetime import UTC
from pathlib import Path
from typing import Any

import pytest

from agent_eval.queue.errors import StaleWorkerError
from agent_eval.queue.models import JobStatus
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import TenantModel
from agent_eval.worker.executor import (
    EvaluationConfigurationError,
    EvaluationExecutionAdapter,
)
from agent_eval.worker.heartbeat import HeartbeatManager
from agent_eval.worker.models import (
    SupervisorConfig,
    WorkerConfig,
    WorkerState,
    WorkerTelemetry,
)
from agent_eval.worker.supervisor import WorkerSupervisor
from agent_eval.worker.worker import Worker


@pytest.fixture
def temp_db(tmp_path: Any) -> str:
    """Fixture providing temporary SQLite DB URL."""
    db_file = tmp_path / "worker_unit_test.sqlite"
    return f"sqlite:///{db_file}"


@pytest.fixture
def queue_repo(temp_db: str) -> JobQueueRepository:
    """Fixture providing initialized JobQueueRepository."""
    return JobQueueRepository(temp_db)


# ── 1. Worker State and Telemetry Unit Tests ────────────────────────────────


def test_worker_state_transitions_and_telemetry() -> None:
    """Verify worker lifecycle state machine and telemetry recording."""
    states = [
        WorkerState.STARTING,
        WorkerState.IDLE,
        WorkerState.CLAIMING,
        WorkerState.EXECUTING,
        WorkerState.STOPPING,
        WorkerState.STOPPED,
    ]
    assert all(isinstance(s.value, str) for s in states)
    assert WorkerState.IDLE.is_active is True
    assert WorkerState.EXECUTING.is_active is True
    assert WorkerState.STOPPED.is_active is False

    telemetry = WorkerTelemetry(worker_id="test-w1", pid=1234, state=WorkerState.STARTING)
    assert telemetry.jobs_completed == 0
    d = telemetry.to_dict()
    assert d["worker_id"] == "test-w1"
    assert d["state"] == "STARTING"
    assert "uptime_seconds" in d


# ── 2. Configuration Validation Security Tests ─────────────────────────────


def test_configuration_validation_success(queue_repo: JobQueueRepository) -> None:
    """Verify valid evaluation configurations pass validation."""
    adapter = EvaluationExecutionAdapter(queue_repo)
    valid_cfg = {
        "strategy": "STATE_BRANCHED_ADAPTIVE",
        "token_budget": 5000,
        "environment": "support_env_v1",
        "seed": 101,
        "max_steps_per_run": 25,
        "parameters": {"novelty_weight": 0.5},
    }
    validated = adapter.validate_job_config(valid_cfg)
    assert validated["strategy"] == "STATE_BRANCHED_ADAPTIVE"
    assert validated["token_budget"] == 5000


def test_configuration_validation_unsupported_strategy(queue_repo: JobQueueRepository) -> None:
    """Verify unsupported strategies are strictly rejected."""
    adapter = EvaluationExecutionAdapter(queue_repo)
    invalid_cfg = {
        "strategy": "UNSUPPORTED_REINFORCEMENT_LEARNING",
        "token_budget": 1000,
    }
    with pytest.raises(EvaluationConfigurationError, match="Unsupported strategy"):
        adapter.validate_job_config(invalid_cfg)


def test_configuration_validation_invalid_budget(queue_repo: JobQueueRepository) -> None:
    """Verify negative or excessive token budgets are rejected."""
    adapter = EvaluationExecutionAdapter(queue_repo)
    with pytest.raises(EvaluationConfigurationError, match="positive integer"):
        adapter.validate_job_config({"strategy": "STATIC", "token_budget": -50})

    with pytest.raises(EvaluationConfigurationError, match="exceeds maximum"):
        adapter.validate_job_config({"strategy": "STATIC", "token_budget": 50_000_000})


def test_configuration_validation_dangerous_keywords(queue_repo: JobQueueRepository) -> None:
    """Verify attempts to pass code injection keywords in parameters are rejected."""
    adapter = EvaluationExecutionAdapter(queue_repo)
    malicious_configs = [
        {"strategy": "STATIC", "token_budget": 1000, "parameters": {"cmd": "__import__('os').system('ls')"}},
        {"strategy": "STATIC", "token_budget": 1000, "parameters": {"path": "/etc/passwd"}},
        {"strategy": "STATIC", "token_budget": 1000, "parameters": {"eval": "eval('2+2')"}},
        {"strategy": "STATIC", "token_budget": 1000, "parameters": {"sub": "subprocess.Popen()"}},
    ]
    for cfg in malicious_configs:
        with pytest.raises(EvaluationConfigurationError, match="forbidden dangerous keyword"):
            adapter.validate_job_config(cfg)


# ── 3. Heartbeat Manager Unit Tests ─────────────────────────────────────────


def test_heartbeat_manager_normal_renewal(queue_repo: JobQueueRepository) -> None:
    """Verify heartbeat manager periodically updates job lease."""
    job = queue_repo.enqueue_job({"strategy": "STATIC", "token_budget": 100})
    claimed = queue_repo.claim_next_job("hb-worker", lease_duration_seconds=10)
    assert claimed is not None

    initial_hb = claimed.last_heartbeat_at.replace(tzinfo=UTC) if claimed.last_heartbeat_at.tzinfo is None else claimed.last_heartbeat_at

    hb = HeartbeatManager(
        queue_repo=queue_repo,
        job_id=job.job_id,
        worker_id="hb-worker",
        fencing_token=claimed.fencing_token,
        heartbeat_interval_seconds=0.2,
        lease_duration_seconds=10,
    )
    hb.start()
    try:
        time.sleep(0.5)
        assert hb.has_valid_lease is True
        current_status = queue_repo.get_job_status(job.job_id)
        assert current_status.last_heartbeat_at is not None
        assert current_status.last_heartbeat_at >= initial_hb
    finally:
        hb.stop()


def test_heartbeat_manager_stale_detection(queue_repo: JobQueueRepository) -> None:
    """Verify heartbeat manager flags lost lease if superseded by another worker."""
    job = queue_repo.enqueue_job({"strategy": "STATIC", "token_budget": 100})
    claimed = queue_repo.claim_next_job("hb-worker-stale", lease_duration_seconds=10)
    assert claimed is not None

    hb = HeartbeatManager(
        queue_repo=queue_repo,
        job_id=job.job_id,
        worker_id="hb-worker-stale",
        fencing_token=999,  # Deliberately stale token
        heartbeat_interval_seconds=0.1,
        lease_duration_seconds=10,
    )
    hb.start()
    try:
        time.sleep(0.3)
        assert hb.has_valid_lease is False
        assert isinstance(hb.last_error, StaleWorkerError)
    finally:
        hb.stop()


# ── 4. Execution Adapter Unit Tests ─────────────────────────────────────────


def test_adapter_successful_execution(queue_repo: JobQueueRepository) -> None:
    """Verify adapter executes job, collects findings, and completes job in queue."""
    with session_scope(queue_repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_x", name="Tenant X", is_active=True))

    adapter = EvaluationExecutionAdapter(queue_repo)
    job = queue_repo.enqueue_job(
        {
            "strategy": "STATIC",
            "token_budget": 200,
            "environment": "support_env",
            "seed": 42,
            "max_steps_per_run": 5,
        },
        tenant_id="tenant_x",
    )
    claimed = queue_repo.claim_next_job("exec-worker", lease_duration_seconds=30)
    assert claimed is not None

    hb = HeartbeatManager(queue_repo, job.job_id, "exec-worker", claimed.fencing_token)

    result = adapter.execute_job(
        job=claimed,
        worker_id="exec-worker",
        heartbeat_manager=hb,
    )

    assert result["eval_completed"] is True
    assert result["strategy"] == "STATIC"
    assert result["steps_executed"] > 0
    assert result["tokens_consumed"] > 0

    # Verify repository status
    final_status = queue_repo.get_job_status(job.job_id, tenant_id="tenant_x")
    assert final_status.status == JobStatus.COMPLETED
    assert final_status.result_summary is not None
    assert final_status.result_summary["eval_completed"] is True

    # Verify persisted artifacts
    artifact_file = Path("artifacts/tenants") / "tenant_x" / job.job_id / "report.json"
    assert artifact_file.exists()


def test_adapter_cooperative_cancellation(queue_repo: JobQueueRepository) -> None:
    """Verify adapter halts and acknowledges cancellation when requested."""
    with session_scope(queue_repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_cancel", name="Tenant Cancel", is_active=True))

    adapter = EvaluationExecutionAdapter(queue_repo)
    job = queue_repo.enqueue_job(
        {
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 5000,
            "environment": "support_env",
            "seed": 10,
            "max_steps_per_run": 50,
        },
        tenant_id="tenant_cancel",
    )
    claimed = queue_repo.claim_next_job("cancel-worker", lease_duration_seconds=30)
    assert claimed is not None

    # Request cancellation while job is running
    queue_repo.request_cancellation(job.job_id, tenant_id="tenant_cancel")

    hb = HeartbeatManager(queue_repo, job.job_id, "cancel-worker", claimed.fencing_token)

    result = adapter.execute_job(
        job=claimed,
        worker_id="cancel-worker",
        heartbeat_manager=hb,
    )

    assert result.get("eval_completed") is False
    assert "cancellation_reason" in result

    # Check terminal state in repo
    final_status = queue_repo.get_job_status(job.job_id, tenant_id="tenant_cancel")
    assert final_status.status == JobStatus.CANCELLED


# ── 5. Worker Polling Loop Unit Tests ──────────────────────────────────────


def test_worker_run_single_job_and_stop(temp_db: str, queue_repo: JobQueueRepository) -> None:
    """Verify Worker processes a queued job and honors max_jobs_before_recycle."""
    with session_scope(queue_repo.session_factory) as session:
        session.add(TenantModel(tenant_id="worker_tenant", name="Worker Tenant", is_active=True))

    queue_repo.enqueue_job(
        {"strategy": "STATIC", "token_budget": 100, "max_steps_per_run": 3},
        tenant_id="worker_tenant",
    )

    config = WorkerConfig(
        database_url=temp_db,
        worker_id="single-run-worker",
        poll_interval_seconds=0.1,
        lease_duration_seconds=10,
        heartbeat_interval_seconds=1.0,
        max_jobs_before_recycle=1,  # Exit after 1 job
    )

    worker = Worker(config, queue_repo=queue_repo)
    assert worker.state == WorkerState.STARTING

    # Run in this thread; should exit after processing 1 job
    worker.run()

    assert worker.state == WorkerState.STOPPED
    assert worker.telemetry.jobs_completed == 1


# ── 6. Supervisor Unit Tests ───────────────────────────────────────────────


def test_supervisor_start_and_graceful_stop(temp_db: str, tmp_path: Any) -> None:
    """Verify WorkerSupervisor spawns child processes and stops them cleanly."""
    pid_file = str(tmp_path / "test_supervisor.pid")
    status_file = str(tmp_path / "test_supervisor_status.json")

    config = SupervisorConfig(
        database_url=temp_db,
        worker_count=2,
        poll_interval_seconds=0.2,
        lease_duration_seconds=10,
        pid_file=pid_file,
        status_file=status_file,
        shutdown_timeout_seconds=3.0,
    )

    supervisor = WorkerSupervisor(config)
    supervisor.start()

    try:
        assert Path(pid_file).exists()
        status = supervisor.get_status()
        assert status["worker_count"] == 2
        assert len(status["workers"]) == 2
        assert all(w["is_alive"] for w in status["workers"])
    finally:
        supervisor.stop()

    assert not supervisor.is_running
    assert not Path(pid_file).exists()
