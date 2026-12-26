"""Unit tests for ARGUS P5.2 FastAPI service tier and core endpoints."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent_eval.api.app import create_app
from agent_eval.api.config import APISettings
from agent_eval.api.rate_limiting import default_rate_limiter
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.auth import Role, generate_api_key
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import APICredentialModel


@pytest.fixture
def temp_db(tmp_path: Any) -> str:
    """Fixture providing a temporary SQLite database URL."""
    db_file = tmp_path / "test_api.sqlite"
    return f"sqlite:///{db_file}"


@pytest.fixture
def queue_repo(temp_db: str) -> JobQueueRepository:
    """Fixture providing an initialized JobQueueRepository."""
    return JobQueueRepository(temp_db)


@pytest.fixture
def auth_headers(queue_repo: JobQueueRepository) -> dict[str, str]:
    """Fixture creating an admin API credential and returning authorization headers."""
    raw_key, key_prefix, key_hash = generate_api_key(is_dev=True)
    with session_scope(queue_repo.session_factory) as session:
        cred = APICredentialModel(
            credential_id="cred_test_admin",
            tenant_id="default_tenant",
            key_hash=key_hash,
            key_prefix=key_prefix,
            role=Role.ADMIN.value,
            name="Test Admin Credential",
            is_active=True,
            is_dev=True,
        )
        session.add(cred)
    return {"Authorization": f"Bearer {raw_key}"}


@pytest.fixture
def client(temp_db: str, queue_repo: JobQueueRepository, auth_headers: dict[str, str]) -> TestClient:
    """Fixture providing a TestClient configured with a temporary repository and auth headers."""
    default_rate_limiter.reset()
    settings = APISettings(
        database_url=temp_db,
        max_request_payload_bytes=10_000,  # 10KB limit for tests
    )
    app = create_app(settings=settings, queue_repo=queue_repo)
    with TestClient(app, headers=auth_headers) as test_client:
        yield test_client


def test_healthz_endpoint(client: TestClient) -> None:
    """Verify lightweight health probe returns 200 without DB queries."""
    response = client.get("/healthz")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "timestamp" in data


def test_readyz_endpoint(client: TestClient) -> None:
    """Verify readiness probe verifies database connectivity and schema migration."""
    response = client.get("/readyz")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "connected"
    assert data["schema_version"] == "004_security_and_multitenancy"


def test_submit_evaluation_success(client: TestClient) -> None:
    """Verify evaluation submission creates a persistent QUEUED job and returns 202."""
    payload = {
        "config": {
            "strategy": "STATE_BRANCHED_ADAPTIVE",
            "token_budget": 5000,
            "environment": "support_environment_v1",
            "seed": 1001,
            "fail_on_violation": True,
            "max_steps_per_run": 25,
            "strict": True,
            "parameters": {"novelty_weight": 0.3},
        },
        "idempotency_key": "idem-key-001",
        "priority": 20,
        "max_attempts": 3,
    }

    response = client.post("/api/v1/evaluations", json=payload)
    assert response.status_code == 202
    data = response.json()
    assert data["job_id"].startswith("job_")
    assert data["status"] == "QUEUED"
    assert data["idempotency_key"] == "idem-key-001"
    assert "created_at" in data


def test_submit_evaluation_idempotency_duplicate(client: TestClient) -> None:
    """Verify submitting with the same idempotency key and payload returns the original job."""
    payload = {
        "config": {
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 1000,
            "environment": "support_environment_v1",
            "seed": 42,
        },
        "idempotency_key": "idem-key-dedup-01",
        "priority": 10,
    }

    res1 = client.post("/api/v1/evaluations", json=payload)
    assert res1.status_code == 202
    job_id_1 = res1.json()["job_id"]

    res2 = client.post("/api/v1/evaluations", json=payload)
    assert res2.status_code == 202
    job_id_2 = res2.json()["job_id"]

    assert job_id_1 == job_id_2


def test_submit_evaluation_idempotency_conflict(client: TestClient) -> None:
    """Verify submitting with identical idempotency key but conflicting config returns 409 RFC 7807."""
    payload1 = {
        "config": {
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 1000,
            "environment": "support_environment_v1",
            "seed": 42,
        },
        "idempotency_key": "idem-key-conflict-01",
    }
    res1 = client.post("/api/v1/evaluations", json=payload1)
    assert res1.status_code == 202

    payload2 = {
        "config": {
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 5000,  # Changed token_budget
            "environment": "support_environment_v1",
            "seed": 42,
        },
        "idempotency_key": "idem-key-conflict-01",
    }
    res2 = client.post("/api/v1/evaluations", json=payload2)
    assert res2.status_code == 409
    assert res2.headers["content-type"] == "application/problem+json"
    data = res2.json()
    assert data["status"] == 409
    assert "Idempotency Key Conflict" in data["title"]


def test_validation_invalid_strategy(client: TestClient) -> None:
    """Verify invalid exploration strategy triggers 422 Problem Details."""
    payload = {
        "config": {
            "strategy": "SUPER_QUANTUM_SEARCH",  # Invalid
            "token_budget": 1000,
            "environment": "support_environment_v1",
            "seed": 42,
        }
    }
    response = client.post("/api/v1/evaluations", json=payload)
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    data = response.json()
    assert data["status"] == 422
    assert "Request Validation Failed" in data["title"]


def test_validation_negative_budget(client: TestClient) -> None:
    """Verify negative token budget triggers 422 Problem Details."""
    payload = {
        "config": {
            "strategy": "RANDOM",
            "token_budget": -500,  # Invalid
            "environment": "support_environment_v1",
            "seed": 42,
        }
    }
    response = client.post("/api/v1/evaluations", json=payload)
    assert response.status_code == 422
    data = response.json()
    assert data["status"] == 422


def test_validation_extra_forbidden_fields(client: TestClient) -> None:
    """Verify extra forbidden fields on request models trigger 422."""
    payload = {
        "config": {
            "strategy": "RANDOM",
            "token_budget": 1000,
            "environment": "support_environment_v1",
            "seed": 42,
            "injected_unsupported_field": "exploit",
        }
    }
    response = client.post("/api/v1/evaluations", json=payload)
    assert response.status_code == 422


def test_oversized_payload_rejection(client: TestClient) -> None:
    """Verify request exceeding max payload size triggers 413 Problem Details."""
    huge_param = "x" * 20_000  # Exceeds 10KB limit in test fixture
    payload = {
        "config": {
            "strategy": "RANDOM",
            "token_budget": 1000,
            "environment": "support_environment_v1",
            "seed": 42,
            "parameters": {"huge": huge_param},
        }
    }
    response = client.post("/api/v1/evaluations", json=payload)
    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
    data = response.json()
    assert data["status"] == 413
    assert data["title"] == "Payload Too Large"


def test_get_evaluation_detail(client: TestClient) -> None:
    """Verify retrieving job status by ID."""
    submit_res = client.post(
        "/api/v1/evaluations",
        json={
            "config": {
                "strategy": "STATIC",
                "token_budget": 500,
                "environment": "support_environment_v1",
                "seed": 12,
            }
        },
    )
    job_id = submit_res.json()["job_id"]

    res = client.get(f"/api/v1/evaluations/{job_id}")
    assert res.status_code == 200
    data = res.json()
    assert data["job_id"] == job_id
    assert data["status"] == "QUEUED"
    assert data["attempt_count"] == 0
    assert data["cancellation_requested"] is False


def test_get_evaluation_not_found(client: TestClient) -> None:
    """Verify querying non-existent job ID returns 404 Problem Details."""
    res = client.get("/api/v1/evaluations/job_nonexistent_99999")
    assert res.status_code == 404
    assert res.headers["content-type"] == "application/problem+json"
    data = res.json()
    assert data["status"] == 404
    assert data["title"] == "Job Not Found"


def test_list_evaluations_with_pagination_and_filter(client: TestClient) -> None:
    """Verify listing jobs with pagination and status filtering."""
    for i in range(5):
        client.post(
            "/api/v1/evaluations",
            json={
                "config": {
                    "strategy": "RANDOM",
                    "token_budget": 1000,
                    "environment": "support_environment_v1",
                    "seed": i,
                },
                "priority": i + 1,
            },
        )

    res = client.get("/api/v1/evaluations?limit=3&offset=0&status=QUEUED")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 5
    assert len(data["items"]) == 3
    assert data["limit"] == 3
    assert data["offset"] == 0

    # Test invalid status filter
    bad_res = client.get("/api/v1/evaluations?status=NON_EXISTENT_STATUS")
    assert bad_res.status_code == 422


def test_cancel_evaluation_lifecycle(client: TestClient, queue_repo: JobQueueRepository) -> None:
    """Verify evaluation cancellation behaviors across states."""
    # 1. Cancel QUEUED job -> immediate CANCELLED
    res1 = client.post(
        "/api/v1/evaluations",
        json={"config": {"strategy": "STATIC", "token_budget": 100, "environment": "e", "seed": 1}},
    )
    job1_id = res1.json()["job_id"]

    cancel1 = client.post(f"/api/v1/evaluations/{job1_id}/cancel")
    assert cancel1.status_code == 200
    cdata1 = cancel1.json()
    assert cdata1["cancellation_status"] == "accepted"
    assert cdata1["status"] == "CANCELLED"

    # Repeated cancellation on already CANCELLED job
    cancel1_repeat = client.post(f"/api/v1/evaluations/{job1_id}/cancel")
    assert cancel1_repeat.status_code == 200
    assert cancel1_repeat.json()["cancellation_status"] == "already_cancelled"

    # 2. Cancel RUNNING job -> cancellation_requested flag
    res2 = client.post(
        "/api/v1/evaluations",
        json={"config": {"strategy": "STATIC", "token_budget": 100, "environment": "e", "seed": 2}},
    )
    job2_id = res2.json()["job_id"]
    claimed = queue_repo.claim_next_job(worker_id="worker-01")
    assert claimed is not None and claimed.job_id == job2_id

    cancel2 = client.post(f"/api/v1/evaluations/{job2_id}/cancel")
    assert cancel2.status_code == 200
    assert cancel2.json()["cancellation_status"] == "accepted"
    # Status is still RUNNING awaiting worker cooperative acknowledgment
    assert cancel2.json()["status"] == "RUNNING"

    # 3. Cancel COMPLETED job -> already_completed
    queue_repo.complete_job(
        job_id=job2_id,
        worker_id="worker-01",
        fencing_token=claimed.fencing_token,
        result_summary={"violations_detected": 0},
    )
    cancel2_after_comp = client.post(f"/api/v1/evaluations/{job2_id}/cancel")
    assert cancel2_after_comp.status_code == 200
    assert cancel2_after_comp.json()["cancellation_status"] == "already_completed"


def test_get_results_conflict_when_incomplete(client: TestClient) -> None:
    """Verify attempting to get results for an incomplete job yields 409 Problem Details."""
    res = client.post(
        "/api/v1/evaluations",
        json={"config": {"strategy": "STATIC", "token_budget": 100, "environment": "e", "seed": 1}},
    )
    job_id = res.json()["job_id"]

    results_res = client.get(f"/api/v1/evaluations/{job_id}/results")
    assert results_res.status_code == 409
    assert results_res.headers["content-type"] == "application/problem+json"
    data = results_res.json()
    assert data["status"] == 409
    assert "Results Not Ready" in data["title"]


def test_get_results_when_completed(client: TestClient, queue_repo: JobQueueRepository) -> None:
    """Verify completed job returns results summary."""
    res = client.post(
        "/api/v1/evaluations",
        json={"config": {"strategy": "STATIC", "token_budget": 100, "environment": "e", "seed": 1}},
    )
    job_id = res.json()["job_id"]

    claimed = queue_repo.claim_next_job(worker_id="worker-res-01")
    assert claimed is not None

    summary_payload = {
        "violations_detected": 2,
        "tokens_consumed": 750,
        "invariant_outcomes": {"I1": "PASS", "I2": "VIOLATION"},
    }
    queue_repo.complete_job(
        job_id=job_id,
        worker_id="worker-res-01",
        fencing_token=claimed.fencing_token,
        result_summary=summary_payload,
    )

    results_res = client.get(f"/api/v1/evaluations/{job_id}/results")
    assert results_res.status_code == 200
    data = results_res.json()
    assert data["job_id"] == job_id
    assert data["status"] == "COMPLETED"
    assert data["summary"]["violations_detected"] == 2
    assert data["summary"]["tokens_consumed"] == 750


def test_get_evidence_sanitized(client: TestClient, queue_repo: JobQueueRepository) -> None:
    """Verify evidence retrieval scrubs absolute server filesystem paths."""
    res = client.post(
        "/api/v1/evaluations",
        json={
            "config": {
                "strategy": "STATE_BRANCHED_ADAPTIVE",
                "token_budget": 2000,
                "environment": "support_environment_v1",
                "seed": 888,
                "parameters": {"export_path": "/home/krishna/Desktop/argus/secret/path/run.json"},
            }
        },
    )
    job_id = res.json()["job_id"]

    evidence_res = client.get(f"/api/v1/evaluations/{job_id}/evidence")
    assert evidence_res.status_code == 200
    data = evidence_res.json()
    assert data["job_id"] == job_id
    assert "evidence_metadata" in data
    assert "reproducibility_reference" in data

    # Verify no raw '/home/krishna/Desktop' in serialized response text
    raw_text = evidence_res.text
    assert "/home/krishna" not in raw_text
    assert "run.json" in raw_text
