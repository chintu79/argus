"""Integration test for API persistence, lifecycle restarts, and queue interoperability."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from agent_eval.api.app import create_app
from agent_eval.api.config import APISettings
from agent_eval.api.rate_limiting import default_rate_limiter
from agent_eval.queue.models import JobStatus
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.auth import Role, generate_api_key
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import APICredentialModel


def create_auth_headers(db_url: str, role: Role = Role.ADMIN, tenant_id: str = "default_tenant") -> dict[str, str]:
    """Helper creating a test credential and returning Authorization headers."""
    raw_key, key_prefix, key_hash = generate_api_key(is_dev=True)
    repo = JobQueueRepository(db_url)
    with session_scope(repo.session_factory) as session:
        cred = APICredentialModel(
            credential_id=f"cred_{key_prefix}",
            tenant_id=tenant_id,
            key_hash=key_hash,
            key_prefix=key_prefix,
            role=role.value,
            name="Persistence Test Credential",
            is_active=True,
            is_dev=True,
        )
        session.add(cred)
    return {"Authorization": f"Bearer {raw_key}"}


def test_api_persistence_and_application_restart(tmp_path: Any) -> None:
    """Verify that jobs submitted via API persist across API restarts and integrate with background workers."""
    default_rate_limiter.reset()
    db_file = tmp_path / "persistent_api.sqlite"
    db_url = f"sqlite:///{db_file}"

    auth_headers = create_auth_headers(db_url)

    # 1. Initialize first API app instance
    settings_1 = APISettings(database_url=db_url)
    app_1 = create_app(settings=settings_1)

    with TestClient(app_1, headers=auth_headers) as client_1:
        # Submit evaluation via API
        resp = client_1.post(
            "/api/v1/evaluations",
            json={
                "config": {
                    "strategy": "STATE_BRANCHED_ADAPTIVE",
                    "token_budget": 3000,
                    "environment": "support_environment_v1",
                    "seed": 2026,
                    "fail_on_violation": True,
                    "max_steps_per_run": 15,
                },
                "idempotency_key": "restart-test-key-01",
                "priority": 15,
            },
        )
        assert resp.status_code == 202
        job_id = resp.json()["job_id"]
        assert resp.json()["status"] == "QUEUED"

    # App 1 is now shutdown

    # 2. Independent worker process claims job directly from persistent SQLite queue
    worker_repo = JobQueueRepository(db_url)
    claimed_job = worker_repo.claim_next_job(worker_id="background-worker-node-1")
    assert claimed_job is not None
    assert claimed_job.job_id == job_id
    assert claimed_job.status == JobStatus.RUNNING.value
    assert claimed_job.fencing_token == 1

    # Worker executes task and completes job
    worker_repo.complete_job(
        job_id=job_id,
        worker_id="background-worker-node-1",
        fencing_token=claimed_job.fencing_token,
        result_summary={
            "eval_completed": True,
            "violations_detected": 1,
            "tokens_consumed": 2150,
            "findings": [{"family": "STALE_PERMISSION", "step": 4}],
        },
    )

    # 3. Spin up second API app instance pointing to the same persistent database
    settings_2 = APISettings(database_url=db_url)
    app_2 = create_app(settings=settings_2)

    with TestClient(app_2, headers=auth_headers) as client_2:
        # Query job detail on fresh API instance
        detail_resp = client_2.get(f"/api/v1/evaluations/{job_id}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["job_id"] == job_id
        assert detail["status"] == "COMPLETED"
        assert detail["attempt_count"] == 1
        assert detail["idempotency_key"] == "restart-test-key-01"

        # Query job results on fresh API instance
        results_resp = client_2.get(f"/api/v1/evaluations/{job_id}/results")
        assert results_resp.status_code == 200
        results = results_resp.json()
        assert results["status"] == "COMPLETED"
        assert results["summary"]["violations_detected"] == 1
        assert results["summary"]["tokens_consumed"] == 2150

        # Query evidence metadata on fresh API instance
        evidence_resp = client_2.get(f"/api/v1/evaluations/{job_id}/evidence")
        assert evidence_resp.status_code == 200
        evidence = evidence_resp.json()
        assert evidence["status"] == "COMPLETED"
        assert evidence["evidence_metadata"]["violations_detected"] == 1
        assert evidence["reproducibility_reference"]["seed"] == 2026


def test_api_cancellation_cooperative_worker_flow(tmp_path: Any) -> None:
    """Verify cooperative cancellation initiated through API is observed and acknowledged by worker."""
    default_rate_limiter.reset()
    db_file = tmp_path / "cancel_flow.sqlite"
    db_url = f"sqlite:///{db_file}"

    auth_headers = create_auth_headers(db_url)
    settings = APISettings(database_url=db_url)
    app = create_app(settings=settings)

    with TestClient(app, headers=auth_headers) as client:
        # Submit evaluation
        res = client.post(
            "/api/v1/evaluations",
            json={
                "config": {
                    "strategy": "UNBRANCHED_ADAPTIVE",
                    "token_budget": 1000,
                    "environment": "support_environment_v1",
                    "seed": 55,
                }
            },
        )
        job_id = res.json()["job_id"]

        # Worker claims job
        worker_repo = JobQueueRepository(db_url)
        claimed = worker_repo.claim_next_job(worker_id="coop-worker-1")
        assert claimed is not None

        # User requests cancellation via API while worker is executing
        cancel_resp = client.post(f"/api/v1/evaluations/{job_id}/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["cancellation_status"] == "accepted"
        assert cancel_resp.json()["status"] == "RUNNING"

        # Worker periodically checks status during execution loop
        worker_view = worker_repo.get_job_status(job_id)
        assert worker_view.cancellation_requested is True

        # Worker cleans up and acknowledges cancellation
        worker_repo.acknowledge_cancellation(
            job_id=job_id,
            worker_id="coop-worker-1",
            fencing_token=claimed.fencing_token,
            partial_result={"partial_tokens": 120},
        )

        # API reflects final CANCELLED terminal state
        final_detail = client.get(f"/api/v1/evaluations/{job_id}")
        assert final_detail.status_code == 200
        assert final_detail.json()["status"] == "CANCELLED"
