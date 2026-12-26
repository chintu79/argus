"""Unit tests for JobQueueRepository: persistence, state machine, and idempotency."""

from __future__ import annotations

import concurrent.futures

import pytest

from agent_eval.queue import (
    IdempotencyConflictError,
    InvalidJobConfigError,
    InvalidStateTransitionError,
    JobQueueRepository,
    JobStatus,
    StaleWorkerError,
)
from agent_eval.storage import create_engine_func


@pytest.fixture
def temp_db_path(tmp_path):
    """Fixture providing a temporary SQLite database path."""
    return str(tmp_path / "queue_test.db")


@pytest.fixture
def repo(temp_db_path):
    """Fixture providing an initialized JobQueueRepository."""
    return JobQueueRepository(temp_db_path)


def test_enqueue_and_get_job_basic(repo):
    """Test job submission and retrieval."""
    cfg = {"agent_id": "agent-1", "budget": 1000, "strategy": "mcts"}
    job = repo.enqueue_job(cfg, priority=20, max_attempts=4)

    assert job.job_id.startswith("job_")
    assert job.status == JobStatus.QUEUED.value
    assert job.priority == 20
    assert job.max_attempts == 4
    assert job.attempt_count == 0
    assert job.fencing_token == 0
    assert job.config_json == cfg

    # Read back
    status_view = repo.get_job_status(job.job_id)
    assert status_view.job_id == job.job_id
    assert status_view.status == JobStatus.QUEUED
    assert status_view.created_at.tzinfo is not None  # Explicit UTC
    assert not status_view.status.is_terminal


def test_persistence_across_engine_restart(temp_db_path):
    """Test that jobs survive complete engine disposal and reconnection."""
    engine1 = create_engine_func(f"sqlite:///{temp_db_path}")
    repo1 = JobQueueRepository(engine1)
    job1 = repo1.enqueue_job({"model": "test-v1"})
    job_id = job1.job_id
    engine1.dispose()

    # Reopen in new repository
    engine2 = create_engine_func(f"sqlite:///{temp_db_path}")
    repo2 = JobQueueRepository(engine2)
    job2 = repo2.get_job(job_id)
    assert job2 is not None
    assert job2.job_id == job_id
    assert job2.config_json == {"model": "test-v1"}
    assert job2.status == JobStatus.QUEUED.value
    engine2.dispose()


def test_invalid_configuration_rejection(repo):
    """Test that non-dictionary or un-serializable configurations are safely rejected."""
    with pytest.raises(InvalidJobConfigError, match="must be a non-empty dictionary"):
        repo.enqueue_job({})  # empty dict

    with pytest.raises(InvalidJobConfigError, match="must be a non-empty dictionary"):
        repo.enqueue_job("string-config")  # type: ignore[arg-type]

    # Non-serializable object
    class Unserializable:
        pass

    with pytest.raises(InvalidJobConfigError, match="not JSON-serializable"):
        repo.enqueue_job({"bad_obj": Unserializable()})


def test_list_jobs_and_filtering(repo):
    """Test listing jobs with status filtering, limits, and ordering."""
    j1 = repo.enqueue_job({"val": 1}, priority=10)
    j2 = repo.enqueue_job({"val": 2}, priority=50)  # High priority
    j3 = repo.enqueue_job({"val": 3}, priority=30)

    # All queued ordered by priority DESC
    all_jobs = repo.list_jobs()
    assert len(all_jobs) == 3
    assert [j.job_id for j in all_jobs] == [j2.job_id, j3.job_id, j1.job_id]

    # Claim j2
    claimed = repo.claim_next_job("w1")
    assert claimed is not None
    assert claimed.job_id == j2.job_id

    # Filter by RUNNING
    running = repo.list_jobs(status=JobStatus.RUNNING)
    assert len(running) == 1
    assert running[0].job_id == j2.job_id

    # Filter by QUEUED with limit
    queued = repo.list_jobs(status=JobStatus.QUEUED, limit=1)
    assert len(queued) == 1
    assert queued[0].job_id == j3.job_id


def test_idempotency_exact_duplicate(repo):
    """Test that submitting duplicate requests with the same idempotency key returns the existing job."""
    cfg = {"agent": "gpt-4", "budget": 5000}
    job1 = repo.enqueue_job(cfg, idempotency_key="key-abc-123")
    job2 = repo.enqueue_job(cfg, idempotency_key="key-abc-123")

    assert job1.job_id == job2.job_id
    assert job1.created_at == job2.created_at


def test_idempotency_conflicting_config_rejection(repo):
    """Test that reusing an idempotency key with different configuration raises IdempotencyConflictError."""
    repo.enqueue_job({"agent": "gpt-4", "seed": 1}, idempotency_key="unique-req-99")

    with pytest.raises(IdempotencyConflictError, match="conflicting configuration"):
        repo.enqueue_job({"agent": "gpt-4", "seed": 2}, idempotency_key="unique-req-99")


def test_concurrent_idempotent_submissions(temp_db_path):
    """Test concurrent duplicate submissions with the same idempotency key."""
    # Pre-initialize database once
    main_repo = JobQueueRepository(temp_db_path)
    cfg = {"agent": "claude-3-opus", "seed": 42}
    key = "concurrent-idempotency-key"

    job_ids = []
    errors = []

    def submitter():
        try:
            res = main_repo.enqueue_job(cfg, idempotency_key=key)
            job_ids.append(res.job_id)
        except Exception as exc:
            errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(submitter) for _ in range(5)]
        concurrent.futures.wait(futures)

    assert not errors, f"Errors during concurrent idempotent submissions: {errors}"
    assert len(job_ids) == 5
    # All threads must receive the exact same job ID
    assert len(set(job_ids)) == 1


def test_legal_and_terminal_lifecycle(repo):
    """Test standard execution lifecycle: QUEUED -> RUNNING -> COMPLETED."""
    job = repo.enqueue_job({"task": "audit"})
    assert job.status == JobStatus.QUEUED.value

    # Worker claims
    claimed = repo.claim_next_job("worker-alpha")
    assert claimed is not None
    assert claimed.status == JobStatus.RUNNING.value
    assert claimed.worker_id == "worker-alpha"
    assert claimed.attempt_count == 1
    assert claimed.fencing_token == 1

    # Worker completes
    summary = {"passed": True, "tokens": 450}
    completed = repo.complete_job(
        job_id=claimed.job_id,
        worker_id="worker-alpha",
        fencing_token=claimed.fencing_token,
        result_summary=summary,
    )
    assert completed.status == JobStatus.COMPLETED.value
    assert completed.result_summary_json == summary
    assert completed.completed_at is not None

    # Verify terminal status is immutable
    with pytest.raises(InvalidStateTransitionError, match="terminal state"):
        repo.request_cancellation(completed.job_id)

    with pytest.raises(InvalidStateTransitionError, match="Only FAILED or TIMED_OUT"):
        repo.retry_job(completed.job_id)


def test_direct_terminal_transition_prohibited(repo):
    """Verify that jobs cannot jump directly from QUEUED to COMPLETED or FAILED without claiming."""
    job = repo.enqueue_job({"task": "invalid-transition"})

    # Attempting to complete an un-claimed (QUEUED) job
    with pytest.raises(StaleWorkerError, match="expected RUNNING"):
        repo.complete_job(job.job_id, worker_id="fake-worker", fencing_token=0, result_summary={})

    # Attempting to fail an un-claimed (QUEUED) job
    with pytest.raises(StaleWorkerError, match="expected RUNNING"):
        repo.fail_job(job.job_id, worker_id="fake-worker", fencing_token=0, error_type="E", error_message="msg")


def test_retry_job_flow(repo):
    """Test that FAILED and TIMED_OUT jobs can be explicitly retried, returning to QUEUED."""
    _ = repo.enqueue_job({"task": "retry-target"})
    claimed = repo.claim_next_job("w-err")
    assert claimed is not None

    failed = repo.fail_job(
        job_id=claimed.job_id,
        worker_id="w-err",
        fencing_token=claimed.fencing_token,
        error_type="NetworkError",
        error_message="Connection reset",
    )
    assert failed.status == JobStatus.FAILED.value

    # Retry the job
    retried = repo.retry_job(failed.job_id)
    assert retried.status == JobStatus.QUEUED.value
    assert retried.worker_id is None
    assert retried.fencing_token == claimed.fencing_token + 1
    assert retried.error_type is None
    assert retried.completed_at is None
