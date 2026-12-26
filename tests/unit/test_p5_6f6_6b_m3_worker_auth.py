"""P5.6F6.6B-M3 tests — worker authentication and tenant-scoped claim authorization.

AUTH BOUNDARY MODEL (exercised here):
- Every queue mutation requires an HMAC-tagged request envelope.
- Trusted identity derives from credential verification, never from request fields.
- Tenant authorization comes from the registry, never from the caller.
"""

from __future__ import annotations

import json
import secrets
import time

import pytest
from sqlalchemy import select

from agent_eval.queue.errors import StaleWorkerError
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security import worker_credential as wc
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import EvaluationJobModel, TenantModel


class _Fixture:
    """Self-contained auth fixture: master key + registry + fresh repository."""

    def __init__(self, tmp_path, monkeypatch: pytest.MonkeyPatch):
        self.master = secrets.token_bytes(32)
        self.registry = {
            "worker-a": {"tenants": ["tenant-a"], "enabled": True, "credential_version": 1},
            "worker-b": {"tenants": ["tenant-b"], "enabled": True, "credential_version": 1},
            "disabled-a": {"tenants": ["tenant-a"], "enabled": False, "credential_version": 1},
            "multi-a": {"tenants": ["tenant-a", "tenant-b"], "enabled": True, "credential_version": 1},
        }
        monkeypatch.setenv("ARGUS_WORKER_KEY", self.master.hex())
        monkeypatch.setenv("ARGUS_WORKER_REGISTRY", json.dumps(self.registry))
        monkeypatch.delenv("ARGUS_LOCAL_DEV", raising=False)
        self.repo = JobQueueRepository(str(tmp_path / "queue.sqlite"))
        with session_scope(self.repo.session_factory) as session:
            from sqlalchemy import select as _select
            existing = {t.tenant_id for t in session.execute(_select(TenantModel)).scalars().all()}
            for tenant_id in ("tenant-a", "tenant-b", "default_tenant"):
                if tenant_id not in existing:
                    session.add(TenantModel(tenant_id=tenant_id, name=tenant_id))
            session.commit()
        self.monkeypatch = monkeypatch
        self.tmp_path = tmp_path

    def credential(self, worker_id: str):
        return wc.WorkerCredential.from_env(worker_id)

    def request(self, credential, operation, *, job_id=None, fencing_token=None, body=None):
        payload = body if body is not None else {"operation": operation}
        return wc.signed_request(
            credential, operation,
            job_id=job_id, fencing_token=fencing_token, body=payload,
        )

    def enqueue(self, tenant_id: str, **over):
        config = {"eval_task": "test", **{k: v for k, v in over.items()}}
        return self.repo.enqueue_job(config, tenant_id=tenant_id)


@pytest.fixture()
def fx(tmp_path, monkeypatch: pytest.MonkeyPatch) -> _Fixture:
    return _Fixture(tmp_path, monkeypatch)


def _queue_state(repo, tenant_id: str | None = None) -> list[dict]:
    with session_scope(repo.session_factory) as session:
        stmt = select(EvaluationJobModel)
        if tenant_id is not None:
            stmt = stmt.where(EvaluationJobModel.tenant_id == tenant_id)
        return [
            {"job_id": j.job_id, "status": j.status, "worker_id": j.worker_id,
             "fencing_token": j.fencing_token}
            for j in session.execute(stmt).scalars().all()
        ]


def _enqueue_plaintext(repo, config, tenant_id: str = "default_tenant"):
    return repo.enqueue_job(config, tenant_id=tenant_id)


# ── 1-10. Authentication rejection and replay protection ──────────


def test_missing_authentication_denied(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", lease_duration_seconds=30)


def test_invalid_hmac_denied(fx: _Fixture) -> None:
    cred = fx.credential("worker-a")
    req = fx.request(cred, "claim")
    req["tag"] = "00" * 32
    fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)


def test_modified_body_after_signing_denied(fx: _Fixture) -> None:
    cred = fx.credential("worker-a")
    req = fx.request(cred, "claim")
    req["body"] = {"operation": "claim", "attacker": "inserted"}
    fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)


def test_modified_worker_identity_denied(fx: _Fixture) -> None:
    cred_a = fx.credential("worker-a")
    cred_b = fx.credential("worker-b")
    req = fx.request(cred_a, "claim")
    # Re-bind the request to worker-b by swapping credentials/objects
    req_b = fx.request(cred_b, "claim")
    req_b["body"] = req["body"]  # keep body but mismatch worker_id in tag material
    fx.enqueue("tenant-b")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred_b, auth_request=req_b)


def test_modified_job_id_denied(fx: _Fixture) -> None:
    job = fx.enqueue("tenant-a")
    cred = fx.credential("worker-a")
    req = fx.request(cred, "heartbeat", job_id="other-job", fencing_token=1)
    # Signature was for job_id "other-job"; heartbeat binds to job.id not "other-job".
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.heartbeat(job.job_id, "worker-a", job.fencing_token or 1, 30,
                          credential=cred, auth_request=req)


def test_modified_fencing_token_denied(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    cred = fx.credential("worker-a")
    req = fx.request(cred, "claim", fencing_token=999)
    fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)


def test_expired_timestamp_denied(fx: _Fixture) -> None:
    cred = fx.credential("worker-a")
    req = fx.request(cred, "claim")
    req["timestamp"] = int(time.time()) - 900  # 15 minutes old
    fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)


def test_future_timestamp_beyond_window_denied(fx: _Fixture) -> None:
    cred = fx.credential("worker-a")
    req = fx.request(cred, "claim")
    req["timestamp"] = int(time.time()) + 600  # 10 minutes in the future
    fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)


def test_replayed_nonce_rejected(fx: _Fixture) -> None:
    cred = fx.credential("worker-a")
    req = fx.request(cred, "claim")
    job = fx.enqueue("tenant-a")
    fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)
    # Reuse the identical request bytes; nonce already consumed.
    req2 = dict(req)
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.heartbeat(job.job_id, "worker-a", job.fencing_token, 30,
                          credential=cred, auth_request=req2)


def test_concurrent_replay_attempts_rejected(fx: _Fixture) -> None:
    cred = fx.credential("worker-a")
    fx.enqueue("tenant-a")
    req = fx.request(cred, "claim")
    first = fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)
    assert first is not None
    for _ in range(5):
        with pytest.raises(wc.WorkerAuthenticationError):
            fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=dict(req))


# ── 11-15. Impersonation, scope, rotation ─────────────────────────


def test_worker_cannot_impersonate_another(fx: _Fixture) -> None:
    fx.enqueue("tenant-b")
    cred_a = fx.credential("worker-a")
    req = fx.request(cred_a, "claim")
    # worker-a attempts to claim using worker-b's identity in the payload envelope.
    req["body"] = {"operation": "claim", "worker_id": "worker-b"}
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred_a, auth_request=req)


def test_worker_cannot_claim_outside_tenant_scope(fx: _Fixture) -> None:
    fx.enqueue("tenant-b")
    cred = fx.credential("worker-a")
    job = fx.repo.claim_next_job("worker-a", 30, credential=cred,
                                 auth_request=fx.request(cred, "claim"))
    assert job is None
    # Sanity: worker-b CAN claim the same job
    cred_b = fx.credential("worker-b")
    claimed = fx.repo.claim_next_job("worker-b", 30, credential=cred_b,
                                     auth_request=fx.request(cred_b, "claim"))
    assert claimed is not None


def test_disabled_worker_cannot_claim(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    cred = fx.credential("disabled-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("disabled-a", 30, credential=cred,
                               auth_request=fx.request(cred, "claim"))


def test_revoked_credential_version_denied(fx: _Fixture) -> None:
    cred = fx.credential("worker-a")
    fx.enqueue("tenant-a")
    # Bump worker-a's credential_version in the registry; old key no longer matches.
    fx.registry["worker-a"]["credential_version"] = 2
    fx.monkeypatch.setenv("ARGUS_WORKER_REGISTRY", json.dumps(fx.registry))
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred,
                               auth_request=fx.request(cred, "claim"))


def test_old_credential_after_rotation_denied(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    cred_v1 = fx.credential("worker-a")
    fx.registry["worker-a"]["credential_version"] = 2
    fx.monkeypatch.setenv("ARGUS_WORKER_REGISTRY", json.dumps(fx.registry))
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred_v1,
                               auth_request=fx.request(cred_v1, "claim"))


# ── 16-19. Heartbeat and completion ───────────────────────────────


def test_unauthorized_heartbeat_denied(fx: _Fixture) -> None:
    job = fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.heartbeat(job.job_id, "worker-a", job.fencing_token, 30)


def test_stale_heartbeat_after_reassignment(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    cred_a = fx.credential("worker-a")
    claimed = fx.repo.claim_next_job("worker-a", 30, credential=cred_a,
                                     auth_request=fx.request(cred_a, "claim"))
    assert claimed is not None
    # Reassign the job via lease recovery.
    from datetime import UTC, datetime, timedelta
    future = datetime.now(UTC) + timedelta(seconds=120)
    fx.repo.recover_expired_jobs(now_override=future)
    # Old owner cannot use its own signature for heartbeat with a now-stale token.
    req = fx.request(cred_a, "heartbeat", job_id=claimed.job_id, fencing_token=claimed.fencing_token)
    with pytest.raises(StaleWorkerError):
        fx.repo.heartbeat(claimed.job_id, "worker-a", claimed.fencing_token, 30,
                          credential=cred_a, auth_request=req)


def test_unauthorized_completion_denied(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.complete_job("any-id", "worker-a", 1, {"passed": True})


def test_stale_completion_after_fencing_token_advancement(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    cred = fx.credential("worker-a")
    claimed = fx.repo.claim_next_job("worker-a", 30, credential=cred,
                                     auth_request=fx.request(cred, "claim"))
    assert claimed is not None
    # Lease expires; recovery cycle advances the fencing token.
    from datetime import UTC, datetime, timedelta
    fx.repo.recover_expired_jobs(now_override=datetime.now(UTC) + timedelta(seconds=120))
    # Stale worker-a attempts completion using its original fence token.
    req = fx.request(cred, "complete", job_id=claimed.job_id, fencing_token=claimed.fencing_token)
    with pytest.raises(StaleWorkerError):
        fx.repo.complete_job(claimed.job_id, "worker-a", claimed.fencing_token,
                             {"passed": True}, credential=cred, auth_request=req)


# ── 20-24. Concurrency, restart, non-mutation ─────────────────────


def test_concurrent_claims_by_different_workers_single_winner(fx: _Fixture) -> None:
    fx.enqueue("tenant-b")  # worker-b's tenant
    fx.enqueue("tenant-a")
    req_a = fx.request(fx.credential("worker-a"), "claim")
    req_b = fx.request(fx.credential("worker-b"), "claim")
    cred_a = fx.credential("worker-a")
    cred_b = fx.credential("worker-b")
    claimed_a = fx.repo.claim_next_job("worker-a", 30, credential=cred_a, auth_request=req_a)
    claimed_b = fx.repo.claim_next_job("worker-b", 30, credential=cred_b, auth_request=req_b)
    assert claimed_a is not None or claimed_b is not None
    # Two jobs one per tenant: both must be claimed, but no job claimed twice.
    assert {claimed_a.job_id, claimed_b.job_id} == {j["job_id"] for j in _queue_state(fx.repo) if j["status"] == "RUNNING"}


def test_worker_restart_with_valid_credentials(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    cred = fx.credential("worker-a")
    claimed = fx.repo.claim_next_job("worker-a", 30, credential=cred,
                                     auth_request=fx.request(cred, "claim"))
    assert claimed is not None
    # Simulate restart: new credential instance, same identity and secret.
    restarted = fx.credential("worker-a")
    req = fx.request(restarted, "heartbeat",
                     job_id=claimed.job_id, fencing_token=claimed.fencing_token)
    renewed = fx.repo.heartbeat(claimed.job_id, "worker-a", claimed.fencing_token, 30,
                                credential=restarted, auth_request=req)
    assert renewed.status == "RUNNING"


def test_auth_failure_does_not_mutate_queue(fx: _Fixture) -> None:
    fx.enqueue("tenant-a")
    fx.enqueue("tenant-a")
    before = _queue_state(fx.repo)
    cred = fx.credential("worker-a")
    req = fx.request(cred, "claim")
    req["tag"] = "ff" * 32
    with pytest.raises(wc.WorkerAuthenticationError):
        fx.repo.claim_next_job("worker-a", 30, credential=cred, auth_request=req)
    assert _queue_state(fx.repo) == before


def test_missing_credential_material_in_enforced_mode(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.delenv("ARGUS_WORKER_KEY", raising=False)
    monkeypatch.delenv("ARGUS_LOCAL_DEV", raising=False)
    repo = JobQueueRepository(str(tmp_path / "queue.sqlite"))
    from agent_eval.storage.models import TenantModel
    with session_scope(repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant-a", name="tenant-a"))
        session.commit()
    repo.enqueue_job({"eval_task": "test"}, tenant_id="tenant-a")
    with pytest.raises((wc.WorkerConfigError, wc.WorkerAuthenticationError)):
        repo.claim_next_job("worker-a", 30,
                            credential=None, auth_request=None)


def test_local_dev_compatibility_kept(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("ARGUS_LOCAL_DEV", "1")
    monkeypatch.delenv("ARGUS_WORKER_KEY", raising=False)
    monkeypatch.delenv("ARGUS_WORKER_REGISTRY", raising=False)
    repo = JobQueueRepository(str(tmp_path / "queue.sqlite"))
    from agent_eval.storage.models import TenantModel
    with session_scope(repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant-a", name="tenant-a"))
        session.commit()
    repo.enqueue_job({"eval_task": "test"}, tenant_id="tenant-a")
    claimed = repo.claim_next_job("worker-a", 30)
    assert claimed is not None
