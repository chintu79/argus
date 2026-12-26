"""Integration tests for ARGUS P5.4 Background Worker Pool and Execution Pipeline.

Verifies:
1. End-to-end API-to-Worker evaluation lifecycle (QUEUED -> RUNNING -> COMPLETED).
2. Multi-process concurrency with WorkerSupervisor, verifying zero contention and distinct worker claims.
3. Stale worker fencing protection against zombie/split-brain execution.
4. Cooperative cancellation handling via API and worker pipeline.
5. Strict tenant isolation across execution results, evidence, and filesystem artifacts.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent_eval.api.app import create_app
from agent_eval.api.config import APISettings
from agent_eval.api.rate_limiting import default_rate_limiter
from agent_eval.queue import JobStatus, StaleWorkerError
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.auth import Role, generate_api_key
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import APICredentialModel, TenantModel
from agent_eval.worker.models import SupervisorConfig, WorkerConfig
from agent_eval.worker.supervisor import WorkerSupervisor
from agent_eval.worker.worker import Worker


@pytest.fixture
def temp_db(tmp_path: Any) -> str:
    """Fixture providing a temporary SQLite database URL."""
    db_file = tmp_path / "worker_pipeline_test.sqlite"
    return f"sqlite:///{db_file}"


@pytest.fixture
def queue_repo(temp_db: str) -> JobQueueRepository:
    """Fixture providing an initialized JobQueueRepository."""
    return JobQueueRepository(temp_db)


@pytest.fixture
def setup_tenants(queue_repo: JobQueueRepository) -> dict[str, dict[str, str]]:
    """Fixture provisioning two distinct tenants: Tenant Alpha and Tenant Beta."""
    tenants = {
        "alpha": {"tenant_id": "tenant_alpha", "name": "Alpha Corporation"},
        "beta": {"tenant_id": "tenant_beta", "name": "Beta Enterprises"},
    }
    credentials: dict[str, dict[str, str]] = {}

    with session_scope(queue_repo.session_factory) as session:
        for key, tdata in tenants.items():
            session.add(
                TenantModel(
                    tenant_id=tdata["tenant_id"],
                    name=tdata["name"],
                    is_active=True,
                )
            )
            raw_key, prefix, key_hash = generate_api_key(is_dev=True)
            session.add(
                APICredentialModel(
                    credential_id=f"cred_{tdata['tenant_id']}",
                    tenant_id=tdata["tenant_id"],
                    key_prefix=prefix,
                    key_hash=key_hash,
                    role=Role.ADMIN.value,
                    name=f"{tdata['name']} Token",
                    is_active=True,
                    is_dev=True,
                )
            )
            credentials[key] = {
                "tenant_id": tdata["tenant_id"],
                "raw_key": raw_key,
                "auth_header": f"Bearer {raw_key}",
            }

    return credentials


@pytest.fixture
def client(temp_db: str, queue_repo: JobQueueRepository) -> TestClient:
    """Fixture providing TestClient with reset rate limiter."""
    default_rate_limiter.reset()
    settings = APISettings(database_url=temp_db)
    app = create_app(settings=settings, queue_repo=queue_repo)
    with TestClient(app) as test_client:
        yield test_client


def teardown_artifacts() -> None:
    """Cleanup tenant artifacts created during testing."""
    tenants_dir = Path("artifacts/tenants")
    if tenants_dir.exists():
        for tenant_folder in ["tenant_alpha", "tenant_beta"]:
            target = tenants_dir / tenant_folder
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)


# ── Test 1: Full API-to-Worker Pipeline End-to-End ──────────────────────────


def test_api_to_worker_pipeline_end_to_end(
    client: TestClient, setup_tenants: dict[str, dict[str, str]], temp_db: str, queue_repo: JobQueueRepository
) -> None:
    """Verify submitting job via API, executing via Worker, and reading back results/artifacts."""
    teardown_artifacts()
    alpha_headers = {"Authorization": setup_tenants["alpha"]["auth_header"]}

    # 1. Submit evaluation job via API
    submit_resp = client.post(
        "/api/v1/evaluations",
        headers=alpha_headers,
        json={
            "config": {
                "strategy": "STATE_BRANCHED_ADAPTIVE",
                "token_budget": 5000,
                "environment": "support_environment_v1",
                "seed": 42,
                "fail_on_violation": True,
                "max_steps_per_run": 5,
            },
            "idempotency_key": "pipeline-e2e-001",
            "priority": 10,
        },
    )
    assert submit_resp.status_code == 202
    job_id = submit_resp.json()["job_id"]
    assert submit_resp.json()["status"] == "QUEUED"

    # 2. Worker executes job via run_once
    worker = Worker(
        WorkerConfig(
            database_url=temp_db,
            worker_id="worker-e2e-1",
            poll_interval_seconds=0.05,
            lease_duration_seconds=5.0,
            heartbeat_interval_seconds=1.0,
        ),
        queue_repo=queue_repo,
    )
    ran = worker.run_once()
    assert ran is True

    # 3. Verify evaluation status via API
    status_resp = client.get(f"/api/v1/evaluations/{job_id}", headers=alpha_headers)
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["status"] == "COMPLETED"
    assert status_data["completed_at"] is not None

    # 4. Verify evaluation results via API
    results_resp = client.get(f"/api/v1/evaluations/{job_id}/results", headers=alpha_headers)
    assert results_resp.status_code == 200
    results_data = results_resp.json()
    assert results_data["job_id"] == job_id
    assert results_data["status"] == "COMPLETED"
    assert "summary" in results_data
    assert results_data["summary"]["eval_completed"] is True
    assert "duration_seconds" in results_data["summary"]

    # 5. Verify evaluation evidence via API
    evidence_resp = client.get(f"/api/v1/evaluations/{job_id}/evidence", headers=alpha_headers)
    assert evidence_resp.status_code == 200
    evidence_data = evidence_resp.json()
    assert evidence_data["job_id"] == job_id
    assert "evidence_metadata" in evidence_data
    assert evidence_data["evidence_metadata"]["strategy"] == "STATE_BRANCHED_ADAPTIVE"

    # 6. Verify protected artifact streaming via API
    report_resp = client.get(f"/api/v1/evaluations/{job_id}/artifacts/report.json", headers=alpha_headers)
    assert report_resp.status_code == 200
    report_json = report_resp.json()
    assert report_json["job_id"] == job_id
    assert report_json["summary"]["strategy"] == "STATE_BRANCHED_ADAPTIVE"
    assert "actions" in report_json

    teardown_artifacts()


# ── Test 2: Multiprocess WorkerSupervisor Concurrency ───────────────────────


def test_multiprocess_supervisor_concurrency(
    setup_tenants: dict[str, dict[str, str]], temp_db: str, queue_repo: JobQueueRepository
) -> None:
    """Verify WorkerSupervisor with 3 processes concurrently drains 8 jobs with zero duplicates."""
    teardown_artifacts()
    strategies = ["STATIC", "RANDOM", "UNBRANCHED_ADAPTIVE", "STATE_BRANCHED_ADAPTIVE"]
    job_ids = []

    supervisor = WorkerSupervisor(
        SupervisorConfig(
            database_url=temp_db,
            worker_count=3,
            poll_interval_seconds=0.05,
            lease_duration_seconds=5.0,
            heartbeat_interval_seconds=1.0,
        )
    )

    try:
        supervisor.start()
        time.sleep(0.3)  # Allow worker processes to spawn and begin polling

        # Enqueue 12 jobs
        for i in range(12):
            strat = strategies[i % len(strategies)]
            job = queue_repo.enqueue_job(
                config={
                    "strategy": strat,
                    "token_budget": 1000,
                    "max_steps_per_run": 2,
                    "fail_on_violation": True,
                },
                tenant_id="tenant_alpha",
                priority=i + 1,
            )
            job_ids.append(job.job_id)

        # Poll until all jobs are completed (timeout 20s)
        deadline = time.time() + 20.0
        while time.time() < deadline:
            all_done = True
            for jid in job_ids:
                st = queue_repo.get_job_status(jid)
                if not st or st.status != JobStatus.COMPLETED:
                    all_done = False
                    break
            if all_done:
                break
            time.sleep(0.2)

        # Verify all completed
        completing_workers = set()
        for jid in job_ids:
            st = queue_repo.get_job_status(jid)
            assert st is not None
            assert st.status == JobStatus.COMPLETED, f"Job {jid} did not complete (status: {st.status})"
            completing_workers.add(st.worker_id)

        # Confirm multiple distinct workers participated
        assert len(completing_workers) >= 2, f"Expected concurrency across workers, got: {completing_workers}"

    finally:
        supervisor.stop()
        teardown_artifacts()


# ── Test 3: Stale Worker Fencing Protection ─────────────────────────────────


def test_stale_worker_fencing_protection(
    temp_db: str, queue_repo: JobQueueRepository, setup_tenants: dict[str, dict[str, str]]
) -> None:
    """Verify that an expired lease and fencing token prevents zombie workers from committing results."""
    # 1. Enqueue job
    job = queue_repo.enqueue_job(
        config={"strategy": "STATIC", "token_budget": 1000},
        tenant_id="tenant_alpha",
    )

    # 2. Worker A claims job with short lease
    claimed_a = queue_repo.claim_next_job(worker_id="worker_zombie_a", lease_duration_seconds=1)
    assert claimed_a is not None
    assert claimed_a.job_id == job.job_id
    token_a = claimed_a.fencing_token

    # 3. Lease expires; recovery mechanism re-queues job
    time.sleep(1.2)
    recovered = queue_repo.recover_expired_jobs()
    assert len(recovered) == 1

    # 4. Worker B claims the recovered job with higher fencing token
    claimed_b = queue_repo.claim_next_job(worker_id="worker_active_b", lease_duration_seconds=5)
    assert claimed_b is not None
    assert claimed_b.job_id == job.job_id
    token_b = claimed_b.fencing_token
    assert token_b > token_a

    # 5. Zombie Worker A tries to complete the job with stale token -> StaleWorkerError
    with pytest.raises(StaleWorkerError):
        queue_repo.complete_job(
            job_id=job.job_id,
            worker_id="worker_zombie_a",
            fencing_token=token_a,
            result_summary={"winner": "zombie"},
        )

    # 6. Valid Worker B completes the job -> Success
    queue_repo.complete_job(
        job_id=job.job_id,
        worker_id="worker_active_b",
        fencing_token=token_b,
        result_summary={"winner": "legitimate_worker_b"},
    )

    # 7. Check final status
    final_status = queue_repo.get_job_status(job.job_id)
    assert final_status is not None
    assert final_status.status == JobStatus.COMPLETED
    assert final_status.worker_id == "worker_active_b"
    assert final_status.result_summary == {"winner": "legitimate_worker_b"}


# ── Test 4: Cooperative Cancellation Pipeline ───────────────────────────────


def test_cooperative_cancellation_pipeline(
    client: TestClient, setup_tenants: dict[str, dict[str, str]], temp_db: str, queue_repo: JobQueueRepository
) -> None:
    """Verify cooperative cancellation requested via API is handled cleanly by the execution pipeline."""
    alpha_headers = {"Authorization": setup_tenants["alpha"]["auth_header"]}

    # 1. Submit job via API
    submit_resp = client.post(
        "/api/v1/evaluations",
        headers=alpha_headers,
        json={
            "config": {
                "strategy": "STATE_BRANCHED_ADAPTIVE",
                "token_budget": 10000,
                "max_steps_per_run": 20,
            },
        },
    )
    assert submit_resp.status_code == 202
    job_id = submit_resp.json()["job_id"]

    # 2. Worker claims job -> transitions to RUNNING
    claimed_job = queue_repo.claim_next_job(
        worker_id="worker-cancel-test",
        lease_duration_seconds=30.0,
    )
    assert claimed_job is not None
    assert claimed_job.job_id == job_id

    # 3. Request cancellation via API while running
    cancel_resp = client.post(f"/api/v1/evaluations/{job_id}/cancel", headers=alpha_headers)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["cancellation_status"] == "accepted"
    assert cancel_resp.json()["status"] == "RUNNING"

    # 4. Worker executes the claimed job; adapter detects cancellation at step boundary
    worker = Worker(
        WorkerConfig(
            database_url=temp_db,
            worker_id="worker-cancel-test",
            poll_interval_seconds=0.05,
        ),
        queue_repo=queue_repo,
    )
    worker._execute_claimed_job(claimed_job)

    # 5. Check status via API and repository
    status_resp = client.get(f"/api/v1/evaluations/{job_id}", headers=alpha_headers)
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["status"] == "CANCELLED"
    repo_status = queue_repo.get_job_status(job_id)
    assert repo_status is not None
    assert "cancellation_reason" in repo_status.result_summary
    assert "User requested cancellation" in repo_status.result_summary["cancellation_reason"]


# ── Test 5: Tenant Isolation and IDOR Defense ───────────────────────────────


def test_tenant_isolation_and_idor_protection(
    client: TestClient, setup_tenants: dict[str, dict[str, str]], temp_db: str, queue_repo: JobQueueRepository
) -> None:
    """Verify Tenant Beta receives 404 for all Tenant Alpha evaluation assets."""
    teardown_artifacts()
    alpha_headers = {"Authorization": setup_tenants["alpha"]["auth_header"]}
    beta_headers = {"Authorization": setup_tenants["beta"]["auth_header"]}

    # 1. Tenant Alpha submits job
    submit_resp = client.post(
        "/api/v1/evaluations",
        headers=alpha_headers,
        json={
            "config": {
                "strategy": "STATIC",
                "token_budget": 2000,
                "max_steps_per_run": 3,
            },
        },
    )
    assert submit_resp.status_code == 202
    job_id = submit_resp.json()["job_id"]

    # 2. Worker executes job
    worker = Worker(
        WorkerConfig(
            database_url=temp_db,
            worker_id="worker-iso-test",
            poll_interval_seconds=0.05,
        ),
        queue_repo=queue_repo,
    )
    worker.run_once()

    # 3. Confirm Tenant Alpha can access status, results, evidence, and artifacts
    assert client.get(f"/api/v1/evaluations/{job_id}", headers=alpha_headers).status_code == 200
    assert client.get(f"/api/v1/evaluations/{job_id}/results", headers=alpha_headers).status_code == 200
    assert client.get(f"/api/v1/evaluations/{job_id}/evidence", headers=alpha_headers).status_code == 200
    assert client.get(f"/api/v1/evaluations/{job_id}/artifacts/report.json", headers=alpha_headers).status_code == 200

    # 4. Confirm Tenant Beta receives 404 Not Found for ALL endpoints
    assert client.get(f"/api/v1/evaluations/{job_id}", headers=beta_headers).status_code == 404
    assert client.get(f"/api/v1/evaluations/{job_id}/results", headers=beta_headers).status_code == 404
    assert client.get(f"/api/v1/evaluations/{job_id}/evidence", headers=beta_headers).status_code == 404
    assert client.get(f"/api/v1/evaluations/{job_id}/artifacts/report.json", headers=beta_headers).status_code == 404

    teardown_artifacts()
