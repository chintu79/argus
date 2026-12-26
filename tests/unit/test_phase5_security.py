"""Unit tests for ARGUS P5.3 API Security, Authentication, RBAC, Rate Limiting, and Artifact Access."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent_eval.api.app import create_app
from agent_eval.api.config import APISettings
from agent_eval.api.rate_limiting import RateLimiter, default_rate_limiter
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.audit import SecurityAuditEventType
from agent_eval.security.auth import (
    Role,
    generate_api_key,
    hash_api_key,
    verify_api_key,
)
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import APICredentialModel, AuditEventModel, TenantModel


@pytest.fixture
def temp_db(tmp_path: Any) -> str:
    """Fixture providing a temporary SQLite database URL."""
    db_file = tmp_path / "security_test.sqlite"
    return f"sqlite:///{db_file}"


@pytest.fixture
def queue_repo(temp_db: str) -> JobQueueRepository:
    """Fixture providing an initialized JobQueueRepository."""
    return JobQueueRepository(temp_db)


@pytest.fixture
def test_keys(queue_repo: JobQueueRepository) -> dict[str, str]:
    """Fixture creating ADMIN, DEVELOPER, and READ_ONLY test credentials."""
    keys: dict[str, str] = {}
    with session_scope(queue_repo.session_factory) as session:
        # Admin key
        raw_admin, pfx_admin, hash_admin = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id="cred_admin",
                tenant_id="default_tenant",
                key_prefix=pfx_admin,
                key_hash=hash_admin,
                role=Role.ADMIN.value,
                name="Admin Key",
                is_active=True,
                is_dev=True,
            )
        )
        keys["admin"] = raw_admin

        # Developer key
        raw_dev, pfx_dev, hash_dev = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id="cred_dev",
                tenant_id="default_tenant",
                key_prefix=pfx_dev,
                key_hash=hash_dev,
                role=Role.DEVELOPER.value,
                name="Developer Key",
                is_active=True,
                is_dev=True,
            )
        )
        keys["developer"] = raw_dev

        # Read-Only key
        raw_ro, pfx_ro, hash_ro = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id="cred_ro",
                tenant_id="default_tenant",
                key_prefix=pfx_ro,
                key_hash=hash_ro,
                role=Role.READ_ONLY.value,
                name="Read Only Key",
                is_active=True,
                is_dev=True,
            )
        )
        keys["read_only"] = raw_ro

        # Revoked key
        raw_revoked, pfx_rev, hash_rev = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id="cred_revoked",
                tenant_id="default_tenant",
                key_prefix=pfx_rev,
                key_hash=hash_rev,
                role=Role.DEVELOPER.value,
                name="Revoked Key",
                is_active=False,
                revoked_at=datetime.now(UTC),
                is_dev=True,
            )
        )
        keys["revoked"] = raw_revoked

        # Expired key
        raw_exp, pfx_exp, hash_exp = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id="cred_expired",
                tenant_id="default_tenant",
                key_prefix=pfx_exp,
                key_hash=hash_exp,
                role=Role.DEVELOPER.value,
                name="Expired Key",
                is_active=True,
                expires_at=datetime.now(UTC) - timedelta(days=1),
                is_dev=True,
            )
        )
        keys["expired"] = raw_exp

    return keys


@pytest.fixture
def client(temp_db: str, queue_repo: JobQueueRepository) -> TestClient:
    """Fixture providing TestClient with reset rate limiter."""
    default_rate_limiter.reset()
    settings = APISettings(database_url=temp_db)
    app = create_app(settings=settings, queue_repo=queue_repo)
    with TestClient(app) as test_client:
        yield test_client


# ── Authentication Unit Tests ───────────────────────────────────────────────


def test_api_key_entropy_and_hashing() -> None:
    """Verify API keys have 256 bits of entropy, proper prefixes, and constant-time verification."""
    raw_live, prefix_live, hash_live = generate_api_key(is_dev=False)
    assert raw_live.startswith("argus_live_")
    assert len(raw_live) == len("argus_live_") + 64  # 32 bytes hex = 64 hex chars
    assert prefix_live == raw_live[:16]
    assert hash_live == hash_api_key(raw_live)
    assert verify_api_key(raw_live, hash_live) is True
    assert verify_api_key(raw_live + "tampered", hash_live) is False

    raw_dev, prefix_dev, _ = generate_api_key(is_dev=True)
    assert raw_dev.startswith("argus_dev_")
    assert prefix_dev == raw_dev[:16]


def test_unauthenticated_request_rejected(client: TestClient) -> None:
    """Verify endpoint rejects requests with missing credentials with 401."""
    res = client.get("/api/v1/evaluations")
    assert res.status_code == 401
    problem = res.json()
    assert problem["title"] == "Authentication Required"
    assert "detail" in problem


def test_invalid_api_key_rejected(client: TestClient) -> None:
    """Verify invalid API key yields 401 Invalid Credentials."""
    res = client.get(
        "/api/v1/evaluations",
        headers={"Authorization": "Bearer argus_live_invalidkey00000000000000000000000000000000000000000000000000"},
    )
    assert res.status_code == 401
    assert res.json()["title"] == "Invalid Credentials"


def test_x_api_key_header_support(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify authentication succeeds using X-API-Key header."""
    res = client.get(
        "/api/v1/evaluations",
        headers={"X-API-Key": test_keys["admin"]},
    )
    assert res.status_code == 200


def test_revoked_key_rejected(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify revoked API key is rejected with 401."""
    res = client.get(
        "/api/v1/evaluations",
        headers={"Authorization": f"Bearer {test_keys['revoked']}"},
    )
    assert res.status_code == 401
    assert res.json()["title"] == "Invalid Credentials"


def test_expired_key_rejected(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify expired API key is rejected with 401."""
    res = client.get(
        "/api/v1/evaluations",
        headers={"Authorization": f"Bearer {test_keys['expired']}"},
    )
    assert res.status_code == 401
    assert res.json()["title"] == "Credential Expired"


def test_inactive_tenant_rejected(client: TestClient, queue_repo: JobQueueRepository) -> None:
    """Verify credentials belonging to deactivated tenant are rejected with 403."""
    with session_scope(queue_repo.session_factory) as session:
        # Create deactivated tenant
        session.add(
            TenantModel(
                tenant_id="suspended_corp",
                name="Suspended Corp",
                is_active=False,
            )
        )
        raw_key, prefix, key_hash = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id="cred_suspended",
                tenant_id="suspended_corp",
                key_prefix=prefix,
                key_hash=key_hash,
                role=Role.DEVELOPER.value,
                name="Suspended Credential",
                is_active=True,
            )
        )

    res = client.get(
        "/api/v1/evaluations",
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert res.status_code == 403
    assert res.json()["title"] == "Tenant Inactive"


# ── RBAC Authorization Unit Tests ──────────────────────────────────────────


def test_rbac_admin_full_access(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify ADMIN can create credentials, list credentials, and submit evaluations."""
    admin_headers = {"Authorization": f"Bearer {test_keys['admin']}"}

    # 1. Create new developer credential
    create_res = client.post(
        "/api/v1/credentials",
        headers=admin_headers,
        json={"name": "New Dev Token", "role": "DEVELOPER"},
    )
    assert create_res.status_code == 201
    new_cred = create_res.json()
    assert "raw_api_key" in new_cred
    assert new_cred["role"] == "DEVELOPER"
    new_cred_id = new_cred["credential_id"]

    # 2. List credentials
    list_res = client.get("/api/v1/credentials", headers=admin_headers)
    assert list_res.status_code == 200
    creds = list_res.json()
    assert any(c["credential_id"] == new_cred_id for c in creds)

    # 3. Revoke credential
    del_res = client.delete(f"/api/v1/credentials/{new_cred_id}", headers=admin_headers)
    assert del_res.status_code == 200
    assert del_res.json()["is_active"] is False


def test_rbac_developer_permissions(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify DEVELOPER can submit/read evaluations but CANNOT manage credentials."""
    dev_headers = {"Authorization": f"Bearer {test_keys['developer']}"}

    # Cannot create credential (403)
    cred_res = client.post(
        "/api/v1/credentials",
        headers=dev_headers,
        json={"name": "Hacker Token", "role": "ADMIN"},
    )
    assert cred_res.status_code == 403
    assert cred_res.json()["title"] == "Insufficient Permissions"

    # CAN submit evaluation
    eval_res = client.post(
        "/api/v1/evaluations",
        headers=dev_headers,
        json={
            "config": {
                "strategy": "STATIC",
                "token_budget": 500,
                "environment": "env1",
                "seed": 42,
            }
        },
    )
    assert eval_res.status_code == 202


def test_rbac_read_only_permissions(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify READ_ONLY can query evaluations but CANNOT submit or cancel jobs."""
    ro_headers = {"Authorization": f"Bearer {test_keys['read_only']}"}

    # CAN list evaluations
    list_res = client.get("/api/v1/evaluations", headers=ro_headers)
    assert list_res.status_code == 200

    # CANNOT submit evaluation (403)
    submit_res = client.post(
        "/api/v1/evaluations",
        headers=ro_headers,
        json={
            "config": {
                "strategy": "STATIC",
                "token_budget": 500,
                "environment": "env1",
                "seed": 42,
            }
        },
    )
    assert submit_res.status_code == 403
    assert submit_res.json()["title"] == "Insufficient Permissions"


# ── Rate Limiting Unit Tests ───────────────────────────────────────────────


def test_rate_limiter_sliding_window() -> None:
    """Verify sliding-window rate limiter limits requests and computes Retry-After."""
    limiter = RateLimiter(custom_limits={"test_bucket": (3, 2)})  # 3 requests per 2 seconds

    limiter.check("user1", "test_bucket")
    limiter.check("user1", "test_bucket")
    limiter.check("user1", "test_bucket")

    # 4th request must fail
    with pytest.raises(Exception) as exc_info:
        limiter.check("user1", "test_bucket")

    assert "Rate limit exceeded" in str(exc_info.value)
    assert exc_info.value.retry_after_seconds >= 1


def test_auth_rate_limiting_exceeded_returns_429(client: TestClient) -> None:
    """Verify exceeding authentication attempt threshold yields 429 Too Many Requests."""
    # Auth limit is 10 attempts per minute
    for _ in range(10):
        client.get("/api/v1/evaluations", headers={"Authorization": "Bearer invalid_key"})

    # 11th request triggers 429
    res = client.get("/api/v1/evaluations", headers={"Authorization": "Bearer invalid_key"})
    assert res.status_code == 429
    assert res.json()["title"] == "Rate Limit Exceeded"
    assert "Retry-After" in res.headers


# ── Artifact Access Security Tests ─────────────────────────────────────────


def test_artifact_download_valid(
    client: TestClient, test_keys: dict[str, str], queue_repo: JobQueueRepository, tmp_path: Any
) -> None:
    """Verify authorized principal can download valid whitelisted artifact (.json)."""
    headers = {"Authorization": f"Bearer {test_keys['developer']}"}

    # Submit job
    submit_res = client.post(
        "/api/v1/evaluations",
        headers=headers,
        json={"config": {"strategy": "STATIC", "token_budget": 500, "environment": "e1", "seed": 1}},
    )
    job_id = submit_res.json()["job_id"]

    # Create dummy artifact file in expected location
    artifact_dir = Path("artifacts") / "evaluations" / job_id
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_file = artifact_dir / "report.json"
    artifact_file.write_text('{"eval_success": true}')

    try:
        res = client.get(f"/api/v1/evaluations/{job_id}/artifacts/report.json", headers=headers)
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("application/json")
        assert res.json() == {"eval_success": True}
    finally:
        if artifact_file.exists():
            artifact_file.unlink()
        if artifact_dir.exists():
            artifact_dir.rmdir()


def test_artifact_path_traversal_prevention(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify path traversal sequences are rejected."""
    headers = {"Authorization": f"Bearer {test_keys['developer']}"}

    # Submit job
    submit_res = client.post(
        "/api/v1/evaluations",
        headers=headers,
        json={"config": {"strategy": "STATIC", "token_budget": 500, "environment": "e1", "seed": 1}},
    )
    job_id = submit_res.json()["job_id"]

    # Traversal attempt: ../../etc/passwd
    res = client.get(f"/api/v1/evaluations/{job_id}/artifacts/..%2f..%2fetc%2fpasswd", headers=headers)
    assert res.status_code in (400, 403, 404)


def test_artifact_forbidden_extension_rejected(client: TestClient, test_keys: dict[str, str]) -> None:
    """Verify non-whitelisted artifact file extension is rejected with 403."""
    headers = {"Authorization": f"Bearer {test_keys['developer']}"}

    # Submit job
    submit_res = client.post(
        "/api/v1/evaluations",
        headers=headers,
        json={"config": {"strategy": "STATIC", "token_budget": 500, "environment": "e1", "seed": 1}},
    )
    job_id = submit_res.json()["job_id"]

    res = client.get(f"/api/v1/evaluations/{job_id}/artifacts/script.py", headers=headers)
    assert res.status_code == 400
    assert "extension" in res.json()["detail"].lower()


# ── Audit Logging Verification ─────────────────────────────────────────────


def test_audit_logging_records_events(
    client: TestClient, test_keys: dict[str, str], queue_repo: JobQueueRepository
) -> None:
    """Verify security events are persistently logged to audit_events table."""
    headers = {"Authorization": f"Bearer {test_keys['admin']}"}

    # Trigger credential creation event
    client.post(
        "/api/v1/credentials",
        headers=headers,
        json={"name": "Audit Sample Key", "role": "READ_ONLY"},
    )

    # Check audit log in DB
    with session_scope(queue_repo.session_factory) as session:
        events = session.query(AuditEventModel).all()
        assert len(events) > 0
        event_types = [e.event_type for e in events]
        assert SecurityAuditEventType.AUTH_SUCCESS.value in event_types
