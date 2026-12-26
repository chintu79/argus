"""Unit tests for worker leases, monotonic fencing tokens, crash recovery, and cancellation."""

from __future__ import annotations

import concurrent.futures
from datetime import UTC, datetime, timedelta

import pytest

from agent_eval.queue import (
    CancellationNotRequestedError,
    JobQueueRepository,
    JobStatus,
    StaleWorkerError,
)


@pytest.fixture
def temp_db_path(tmp_path):
    """Fixture providing a temporary SQLite database path."""
    return str(tmp_path / "fencing_test.db")


@pytest.fixture
def repo(temp_db_path):
    """Fixture providing an initialized JobQueueRepository."""
    return JobQueueRepository(temp_db_path)


def test_concurrent_job_claiming_zero_duplicates(temp_db_path):
    """Test that multiple concurrent workers claiming from the queue never claim the same job."""
    repo = JobQueueRepository(temp_db_path)
    num_jobs = 30
    for i in range(num_jobs):
        repo.enqueue_job({"job_num": i}, priority=i)

    claimed_jobs = []
    worker_claims = {f"worker-{w}": [] for w in range(6)}
    errors = []

    def worker_loop(wid: str):
        try:
            worker_repo = JobQueueRepository(temp_db_path)
            for _ in range(num_jobs):
                job = worker_repo.claim_next_job(worker_id=wid, lease_duration_seconds=30)
                if job:
                    claimed_jobs.append(job.job_id)
                    worker_claims[wid].append(job.job_id)
        except Exception as exc:
            errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(worker_loop, f"worker-{w}") for w in range(6)]
        concurrent.futures.wait(futures)

    assert not errors, f"Errors during concurrent claiming: {errors}"
    assert len(claimed_jobs) == num_jobs
    # Zero duplicates: set length equals list length
    assert len(set(claimed_jobs)) == num_jobs
    # Every job was claimed
    assert repo.claim_next_job("leftover-worker") is None


def test_worker_lease_and_heartbeat_renewal(repo):
    """Test that active workers can renew their lease via heartbeats."""
    _ = repo.enqueue_job({"task": "heartbeat-test"})
    claimed = repo.claim_next_job("worker-hb", lease_duration_seconds=10)
    assert claimed is not None

    initial_expires = claimed.lease_expires_at
    initial_version = claimed.version

    # Heartbeat
    renewed = repo.heartbeat(
        job_id=claimed.job_id,
        worker_id="worker-hb",
        fencing_token=claimed.fencing_token,
        lease_duration_seconds=20,
    )
    assert renewed.lease_expires_at > initial_expires
    assert renewed.version > initial_version
    assert renewed.fencing_token == claimed.fencing_token


def test_stale_worker_rejected_on_heartbeat_due_to_lease_expiration(repo):
    """Test that a worker cannot renew a lease that has already expired."""
    job = repo.enqueue_job({"task": "lease-expire"})
    claimed = repo.claim_next_job("worker-late", lease_duration_seconds=1)
    assert claimed is not None

    # Manually backdate lease expiration in the past
    with repo.session_factory() as session:
        j = session.get(type(job), claimed.job_id)
        assert j is not None
        j.lease_expires_at = datetime.now(UTC) - timedelta(seconds=10)
        session.commit()

    with pytest.raises(StaleWorkerError, match="lease expired"):
        repo.heartbeat(
            job_id=claimed.job_id,
            worker_id="worker-late",
            fencing_token=claimed.fencing_token,
        )


def test_stale_worker_rejected_on_completion_with_obsolete_fencing_token(repo):
    """Test that a worker whose job was recovered cannot complete it with an obsolete fencing token."""
    _ = repo.enqueue_job({"task": "fencing-test"}, max_attempts=3)
    claimed1 = repo.claim_next_job("worker-1", lease_duration_seconds=1)
    assert claimed1 is not None
    token1 = claimed1.fencing_token

    # Simulate worker-1 hanging and lease expiring
    simulated_now = datetime.now(UTC) + timedelta(seconds=10)
    recovered = repo.recover_expired_jobs(now_override=simulated_now)
    assert len(recovered) == 1
    assert recovered[0].job_id == claimed1.job_id
    assert recovered[0].status == JobStatus.QUEUED.value

    # Worker-2 claims the recovered job with incremented fencing token
    claimed2 = repo.claim_next_job("worker-2", lease_duration_seconds=60)
    assert claimed2 is not None
    assert claimed2.job_id == claimed1.job_id
    assert claimed2.fencing_token > token1

    # Worker-1 wakes up and tries to complete the job with stale token1
    with pytest.raises(StaleWorkerError, match="Stale worker credentials"):
        repo.complete_job(
            job_id=claimed1.job_id,
            worker_id="worker-1",
            fencing_token=token1,
            result_summary={"output": "stale_data"},
        )

    # Worker-1 tries to report failure with stale credentials -> rejected
    with pytest.raises(StaleWorkerError, match="Stale worker credentials"):
        repo.fail_job(
            job_id=claimed1.job_id,
            worker_id="worker-1",
            fencing_token=token1,
            error_type="LateError",
            error_message="Late message",
        )

    # Worker-2 completes the job successfully with valid token
    done = repo.complete_job(
        job_id=claimed2.job_id,
        worker_id="worker-2",
        fencing_token=claimed2.fencing_token,
        result_summary={"output": "valid_data"},
    )
    assert done.status == JobStatus.COMPLETED.value
    assert done.result_summary_json == {"output": "valid_data"}


def test_recovery_terminal_timeout_after_max_attempts(repo):
    """Test that a job exceeding max_attempts during lease recovery transitions to TIMED_OUT."""
    _ = repo.enqueue_job({"task": "flaky-job"}, max_attempts=2)

    # Attempt 1
    c1 = repo.claim_next_job("w1", lease_duration_seconds=1)
    assert c1 is not None
    assert c1.attempt_count == 1

    # Recovery 1 -> re-queued (attempt 1 < 2)
    now1 = datetime.now(UTC) + timedelta(seconds=10)
    rec1 = repo.recover_expired_jobs(now_override=now1)
    assert len(rec1) == 1
    assert rec1[0].status == JobStatus.QUEUED.value

    # Attempt 2
    c2 = repo.claim_next_job("w2", lease_duration_seconds=1)
    assert c2 is not None
    assert c2.attempt_count == 2

    # Recovery 2 -> max attempts reached (attempt 2 >= 2) -> TIMED_OUT
    now2 = datetime.now(UTC) + timedelta(seconds=20)
    rec2 = repo.recover_expired_jobs(now_override=now2)
    assert len(rec2) == 1
    assert rec2[0].status == JobStatus.TIMED_OUT.value
    assert rec2[0].error_type == "LeaseTimeoutError"
    assert "maximum retry attempts (2) exhausted" in rec2[0].error_message


def test_two_phase_cancellation_flow(repo):
    """Test cooperative cancellation for QUEUED and RUNNING jobs."""
    # 1. Cancel QUEUED job -> immediate CANCELLED
    j_queued = repo.enqueue_job({"task": "queued-cancel"})
    res_q = repo.request_cancellation(j_queued.job_id)
    assert res_q.status == JobStatus.CANCELLED.value
    assert res_q.completed_at is not None

    # 2. Cancel RUNNING job -> sets flag, stays RUNNING until acknowledged
    _ = repo.enqueue_job({"task": "running-cancel"})
    c = repo.claim_next_job("w-cancel", lease_duration_seconds=60)
    assert c is not None

    res_r = repo.request_cancellation(c.job_id)
    assert res_r.status == JobStatus.RUNNING.value
    assert res_r.cancellation_requested_at is not None

    # Status view reflects cancellation request
    status_view = repo.get_job_status(c.job_id)
    assert status_view.cancellation_requested is True
    assert status_view.status == JobStatus.RUNNING

    # Worker acknowledges cancellation at safe step boundary
    partial_data = {"steps_executed": 4, "interrupted": True}
    ack = repo.acknowledge_cancellation(
        job_id=c.job_id,
        worker_id="w-cancel",
        fencing_token=c.fencing_token,
        partial_result=partial_data,
    )
    assert ack.status == JobStatus.CANCELLED.value
    assert ack.result_summary_json == partial_data
    assert ack.completed_at is not None


def test_acknowledge_cancellation_unrequested_rejection(repo):
    """Test that worker cannot acknowledge cancellation if cancellation was never requested."""
    _ = repo.enqueue_job({"task": "no-cancel-requested"})
    claimed = repo.claim_next_job("w-normal")
    assert claimed is not None

    with pytest.raises(CancellationNotRequestedError, match="Cancellation was not requested"):
        repo.acknowledge_cancellation(
            job_id=claimed.job_id,
            worker_id="w-normal",
            fencing_token=claimed.fencing_token,
        )
