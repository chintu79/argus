"""Integration tests for ARGUS P5.3 Multi-Tenancy, Tenant Isolation, IDOR Prevention, and Checkpointer Isolation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent_eval.api.app import create_app
from agent_eval.api.config import APISettings
from agent_eval.api.rate_limiting import default_rate_limiter
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.auth import Role, generate_api_key
from agent_eval.storage.checkpointer import ArgusSqliteSaver
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import APICredentialModel, TenantModel


@pytest.fixture
def temp_db(tmp_path: Any) -> str:
    """Fixture providing a temporary SQLite database URL."""
    db_file = tmp_path / "multitenant_test.sqlite"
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
                    role=Role.DEVELOPER.value,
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


# ── Multi-Tenant Job and IDOR Isolation Tests ───────────────────────────────


def test_tenant_job_isolation_and_idor_protection(
    client: TestClient, setup_tenants: dict[str, dict[str, str]], queue_repo: JobQueueRepository
) -> None:
    """Verify Tenant Beta receives 404 for all Tenant Alpha resources (IDOR defense)."""
    alpha_headers = {"Authorization": setup_tenants["alpha"]["auth_header"]}
    beta_headers = {"Authorization": setup_tenants["beta"]["auth_header"]}

    # 1. Tenant Alpha submits an evaluation job
    submit_res = client.post(
        "/api/v1/evaluations",
        headers=alpha_headers,
        json={
            "config": {
                "strategy": "STATE_BRANCHED_ADAPTIVE",
                "token_budget": 2500,
                "environment": "support_environment_v1",
                "seed": 777,
            },
            "idempotency_key": "alpha-job-001",
        },
    )
    assert submit_res.status_code == 202
    job_alpha_id = submit_res.json()["job_id"]

    # 2. Tenant Alpha can see its own job
    get_alpha = client.get(f"/api/v1/evaluations/{job_alpha_id}", headers=alpha_headers)
    assert get_alpha.status_code == 200
    assert get_alpha.json()["job_id"] == job_alpha_id

    # 3. Tenant Beta attempts to retrieve Tenant Alpha's job -> MUST return 404 (IDOR prevention)
    get_beta = client.get(f"/api/v1/evaluations/{job_alpha_id}", headers=beta_headers)
    assert get_beta.status_code == 404
    assert get_beta.json()["title"] == "Job Not Found"

    # 4. Tenant Beta attempts to cancel Tenant Alpha's job -> MUST return 404
    cancel_beta = client.post(f"/api/v1/evaluations/{job_alpha_id}/cancel", headers=beta_headers)
    assert cancel_beta.status_code == 404

    # 5. Complete job directly in repository to test results and evidence endpoints
    claimed = queue_repo.claim_next_job(worker_id="w1")
    assert claimed is not None
    queue_repo.complete_job(
        job_id=job_alpha_id,
        worker_id="w1",
        fencing_token=claimed.fencing_token,
        result_summary={"violations_detected": 0, "tokens_consumed": 1500},
    )

    # 6. Tenant Beta attempts to get results -> MUST return 404
    results_beta = client.get(f"/api/v1/evaluations/{job_alpha_id}/results", headers=beta_headers)
    assert results_beta.status_code == 404

    # 7. Tenant Beta attempts to get evidence -> MUST return 404
    evidence_beta = client.get(f"/api/v1/evaluations/{job_alpha_id}/evidence", headers=beta_headers)
    assert evidence_beta.status_code == 404

    # 8. Setup artifact file for job
    artifact_dir = Path("artifacts/tenants") / setup_tenants["alpha"]["tenant_id"] / job_alpha_id
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_file = artifact_dir / "report.json"
    artifact_file.write_text('{"status": "alpha_secure"}')

    try:
        # Tenant Alpha can access artifact
        art_alpha = client.get(f"/api/v1/evaluations/{job_alpha_id}/artifacts/report.json", headers=alpha_headers)
        assert art_alpha.status_code == 200
        assert art_alpha.json() == {"status": "alpha_secure"}

        # Tenant Beta attempts to access Tenant Alpha's artifact -> MUST return 404
        art_beta = client.get(f"/api/v1/evaluations/{job_alpha_id}/artifacts/report.json", headers=beta_headers)
        assert art_beta.status_code == 404
    finally:
        if artifact_file.exists():
            artifact_file.unlink()
        if artifact_dir.exists():
            artifact_dir.rmdir()

    # 9. Tenant Beta lists evaluations -> Alpha's job is completely omitted
    list_beta = client.get("/api/v1/evaluations", headers=beta_headers)
    assert list_beta.status_code == 200
    beta_items = list_beta.json()["items"]
    assert len(beta_items) == 0
    assert not any(item["job_id"] == job_alpha_id for item in beta_items)

    # 10. Tenant Alpha lists evaluations -> Alpha's job is present
    list_alpha = client.get("/api/v1/evaluations", headers=alpha_headers)
    assert list_alpha.status_code == 200
    alpha_items = list_alpha.json()["items"]
    assert any(item["job_id"] == job_alpha_id for item in alpha_items)


def test_tenant_scoped_idempotency_keys(
    client: TestClient, setup_tenants: dict[str, dict[str, str]]
) -> None:
    """Verify same idempotency key can be used across different tenants without collision."""
    alpha_headers = {"Authorization": setup_tenants["alpha"]["auth_header"]}
    beta_headers = {"Authorization": setup_tenants["beta"]["auth_header"]}

    payload = {
        "config": {
            "strategy": "STATIC",
            "token_budget": 1000,
            "environment": "env1",
            "seed": 10,
        },
        "idempotency_key": "shared-idempotency-key-01",
    }

    # Tenant Alpha submits with key
    res_alpha = client.post("/api/v1/evaluations", headers=alpha_headers, json=payload)
    assert res_alpha.status_code == 202
    job_alpha = res_alpha.json()["job_id"]

    # Tenant Beta submits with the same key -> Must NOT collide with Alpha's job
    res_beta = client.post("/api/v1/evaluations", headers=beta_headers, json=payload)
    assert res_beta.status_code == 202
    job_beta = res_beta.json()["job_id"]
    assert job_alpha != job_beta

    # Tenant Alpha submits duplicate -> returns 202 with job_alpha
    res_alpha_dup = client.post("/api/v1/evaluations", headers=alpha_headers, json=payload)
    assert res_alpha_dup.status_code == 202
    assert res_alpha_dup.json()["job_id"] == job_alpha


# ── LangGraph Checkpointer Multi-Tenant Isolation Tests ───────────────────


def test_multitenant_checkpointer_isolation(tmp_path: Any) -> None:
    """Verify ArgusSqliteSaver isolates checkpoints and writes across tenants."""
    db_file = tmp_path / "checkpointer_tenant.sqlite"
    saver = ArgusSqliteSaver(f"sqlite:///{db_file}")

    # Configs for Tenant Alpha and Tenant Beta with the SAME thread_id
    config_alpha = {
        "configurable": {
            "thread_id": "thread_shared_001",
            "checkpoint_ns": "",
            "checkpoint_id": "cp_001",
            "tenant_id": "tenant_alpha",
        }
    }
    config_beta = {
        "configurable": {
            "thread_id": "thread_shared_001",
            "checkpoint_ns": "",
            "checkpoint_id": "cp_001",
            "tenant_id": "tenant_beta",
        }
    }

    checkpoint_data = {
        "v": 1,
        "id": "cp_001",
        "ts": "2026-11-09T00:00:00Z",
        "channel_values": {"messages": ["Secret message for Alpha"]},
        "channel_versions": {"messages": 1},
        "versions_seen": {},
    }
    metadata = {"step": 1, "source": "input"}

    # 1. Tenant Alpha saves checkpoint
    saved_config = saver.put(config_alpha, checkpoint_data, metadata, {"messages": 1})
    assert saved_config["configurable"]["checkpoint_id"] == "cp_001"

    # 2. Tenant Alpha retrieves checkpoint -> succeeds
    alpha_tuple = saver.get_tuple(config_alpha)
    assert alpha_tuple is not None
    assert alpha_tuple.checkpoint["id"] == "cp_001"
    assert alpha_tuple.checkpoint["channel_values"]["messages"] == ["Secret message for Alpha"]

    # 3. Tenant Beta queries the same thread_id and checkpoint_id -> MUST return None
    beta_tuple = saver.get_tuple(config_beta)
    assert beta_tuple is None

    # 4. Tenant Beta lists checkpoints on the thread -> MUST be empty
    beta_list = list(saver.list(config_beta))
    assert len(beta_list) == 0

    # 5. Tenant Alpha lists checkpoints -> contains the checkpoint
    alpha_list = list(saver.list(config_alpha))
    assert len(alpha_list) == 1
    assert alpha_list[0].checkpoint["id"] == "cp_001"
