"""M4 recovery authorization, fencing and reconciliation regressions."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier

import pytest
from m5_test_support import human_context, local_reader, migrate_fixture, raw_record

from agent_eval.probes.persistence import (
    ConcurrentSessionResumeError,
    PersistenceError,
    SessionPersistenceService,
    StaleRecoveryOwnerError,
)
from agent_eval.security.session_access import SessionAccessDenied
from agent_eval.security.worker_credential import WorkerCredential
from agent_eval.storage.database import immediate_session_scope
from agent_eval.storage.models import EvaluationSessionModel, TenantModel


def create_record(service, session_id="session-test", tenant="default_tenant"):
    with immediate_session_scope(service._session_factory) as db:
        if db.get(TenantModel, tenant) is None:
            db.add(TenantModel(tenant_id=tenant, name=tenant))
    record = service.bind_access(human_context(service, tenant)).create_session(
        session_id=session_id, tenant_id=tenant, status="INTERRUPTED",
        strategy="STATIC", config_dict={}, config_fingerprint="test",
        registry_id="test", registry_hash="test", seed=42,
        total_budget=100, remaining_budget=100,
    )
    migrate_fixture(service, session_id, tenant)
    return record


@pytest.fixture
def persistence(tmp_path):
    return SessionPersistenceService.from_database_url(f"sqlite:///{tmp_path}/m4.sqlite")


def test_omitted_tenant_cannot_claim_other_tenant(persistence, monkeypatch):
    monkeypatch.setenv("ARGUS_LOCAL_DEV", "1")
    create_record(persistence, tenant="tenant-b")
    with pytest.raises(SessionAccessDenied):
        persistence.claim_session_for_resume("session-test")
    assert raw_record(persistence, "session-test").status == "INTERRUPTED"


def test_tenant_string_does_not_authenticate_production_resume(persistence, monkeypatch):
    monkeypatch.delenv("ARGUS_LOCAL_DEV", raising=False)
    create_record(persistence, tenant="tenant-b")
    with pytest.raises(SessionAccessDenied):
        persistence.claim_session_for_resume("session-test", tenant_id="tenant-b")


def test_abandoned_legacy_recovering_record_is_reclaimable(persistence, monkeypatch):
    monkeypatch.setenv("ARGUS_LOCAL_DEV", "1")
    create_record(persistence)
    with immediate_session_scope(persistence._session_factory) as db:
        db.get(EvaluationSessionModel, "session-test").status = "RECOVERING"
    recovered = persistence.claim_session_for_resume("session-test")
    assert recovered.status == "RECOVERING"


@pytest.fixture
def credential(monkeypatch, tmp_path):
    monkeypatch.delenv("ARGUS_LOCAL_DEV", raising=False)
    monkeypatch.setenv("ARGUS_WORKER_KEY", "m4-test-only-credential-material-0000000000")
    monkeypatch.setenv("ARGUS_WORKER_REGISTRY", json.dumps({
        "worker-a": {"tenants": ["tenant-a"]}, "worker-b": {"tenants": ["tenant-b"]},
    }))
    monkeypatch.setenv("ARGUS_REPLAY_DIR", str(tmp_path / "nonces"))
    monkeypatch.setenv("ARGUS_AUDIT_DIR", str(tmp_path / "audit"))
    return WorkerCredential.from_env("worker-a")


def expire(service, sid="session-test"):
    with immediate_session_scope(service._session_factory) as db:
        db.get(EvaluationSessionModel, sid).recovery_lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize("tenant", [None, "tenant-a", "tenant-b"])
def test_m3_credential_cannot_resume_other_tenant(persistence, credential, tenant, tmp_path):
    create_record(persistence, tenant="tenant-b")
    with pytest.raises(PersistenceError, match="Session resume not authorized"):
        persistence.claim_session_for_resume("session-test", tenant_id=tenant, credential=credential)
    record = raw_record(persistence, "session-test")
    assert record.status == "INTERRUPTED" and record.recovery_generation == 0
    assert any(not json.loads(line)["ok"] for line in (tmp_path / "audit" / "worker_operations.jsonl").read_text().splitlines())


def test_authenticated_resume_binds_persisted_tenant(persistence, credential):
    create_record(persistence, tenant="tenant-a")
    record = persistence.claim_session_for_resume("session-test", tenant_id="tenant-a", credential=credential)
    assert record.tenant_id == "tenant-a"
    assert record.recovery_generation == 1
    persistence.bind_owner(record).assert_owner("session-test")


def test_forged_credential_is_rejected(persistence, credential):
    create_record(persistence, tenant="tenant-a")
    forged = WorkerCredential("worker-a", b"untrusted", 1)
    with pytest.raises(PersistenceError, match="Session resume not authorized"):
        persistence.claim_session_for_resume("session-test", tenant_id="tenant-a", credential=forged)


def test_missing_session_and_wrong_tenant_have_identical_denial(persistence, credential):
    create_record(persistence, tenant="tenant-b")
    messages = []
    for sid in ["session-test", "absent"]:
        with pytest.raises(PersistenceError) as error:
            persistence.claim_session_for_resume(sid, tenant_id="tenant-a", credential=credential)
        messages.append(str(error.value))
    assert messages[0] == messages[1]


def test_concurrent_recovery_has_exactly_one_owner(persistence):
    create_record(persistence)
    barrier = Barrier(2)

    def claim():
        barrier.wait()
        try:
            return persistence.claim_session_for_resume("session-test")
        except ConcurrentSessionResumeError:
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: claim(), range(2)))
    assert sum(r is not None for r in results) == 1
    assert raw_record(persistence, "session-test").recovery_generation == 1


@pytest.mark.parametrize("write", ["status", "event", "checkpoint", "renew"])
def test_stale_recovery_owner_cannot_write(persistence, write):
    create_record(persistence)
    first = persistence.claim_session_for_resume("session-test")
    old = persistence.bind_owner(first)
    expire(persistence)
    second = persistence.claim_session_for_resume("session-test")
    current = persistence.bind_owner(second)
    assert second.recovery_generation == first.recovery_generation + 1
    current.append_event_only(session_id="session-test", event_type="NEW_OWNER", payload={})
    with pytest.raises(StaleRecoveryOwnerError):
        if write == "status":
            old.update_session_status("session-test", "COMPLETED")
        elif write == "event":
            old.append_event_only(session_id="session-test", event_type="STALE", payload={})
        elif write == "checkpoint":
            old.append_event_and_checkpoint(session_id="session-test", event_type="STALE", payload={},
                                            state_snapshot={}, budget_snapshot={}, ledger_snapshot={}, selection_snapshot={})
        else:
            old.assert_owner("session-test", renew=True)
    assert [e.event_type for e in current.get_events("session-test")] == ["NEW_OWNER"]
    assert current.verify_event_ledger("session-test") == (True, [])


def test_unbound_legacy_writer_cannot_overwrite_owned_session(persistence):
    create_record(persistence)
    persistence.claim_session_for_resume("session-test")
    with pytest.raises(StaleRecoveryOwnerError):
        persistence.update_session_status("session-test", "RESUMABLE")


def test_inspected_record_is_not_a_resume_capability(persistence):
    create_record(persistence)
    owner_record = persistence.claim_session_for_resume("session-test")
    owner = persistence.bind_owner(owner_record)
    untrusted = SessionPersistenceService(persistence._session_factory)
    inspected = local_reader(untrusted).get_session("session-test")
    with pytest.raises(PersistenceError, match="not authorized"):
        untrusted.bind_owner(inspected)
    with pytest.raises(PersistenceError, match="not authorized"):
        persistence.bind_owner(owner_record)  # A consumed acquisition cannot be rebound.
    owner.assert_owner("session-test")


def test_split_database_is_rejected_before_recovery_claim(persistence, tmp_path):
    other = SessionPersistenceService.from_database_url(f"sqlite:///{tmp_path}/other.sqlite")
    with pytest.raises(PersistenceError, match="share one local SQLite"):
        persistence.require_same_database(other._session_factory)


def test_stale_writer_cannot_complete_tool_record(persistence):
    from agent_eval.execution.execution_record import ToolExecutionRecordService
    create_record(persistence)
    first = persistence.claim_session_for_resume("session-test")
    owner = persistence.bind_owner(first)
    service = owner.guard_execution_records(ToolExecutionRecordService(persistence._session_factory), "session-test")
    record = service.begin_execution(run_id="run-m4", step_id="step", tool_name="customer.lookup",
                                     idempotency_key="m4-idempotency", arguments={}, execution_locus="GATEWAY").record
    expire(persistence)
    persistence.claim_session_for_resume("session-test")
    with pytest.raises(StaleRecoveryOwnerError):
        service.complete_execution(record.record_id, status="SUCCEEDED", result={"done": True})
    from agent_eval.storage.models import ToolExecutionRecordModel
    with persistence._session_factory() as db:
        assert db.get(ToolExecutionRecordModel, record.record_id).status == "PENDING"


def test_unknown_consumption_cannot_be_refunded_or_charged_again():
    from agent_eval.adaptive.models import AdaptiveBudget
    budget = AdaptiveBudget(total_tokens=100)
    res = budget.create_reservation(session_id="s", probe_id="p", probe_version="1", estimated_cost=40)
    budget.mark_unknown_consumption(res.reservation_id)
    budget.mark_unknown_consumption(res.reservation_id)
    assert res.actual_cost is None and res.charged_cost == 40
    assert budget.consumed_tokens == 40
    for operation in [lambda: budget.release_reservation(res.reservation_id),
                      lambda: budget.commit_reservation(res.reservation_id, actual_cost=40)]:
        with pytest.raises(ValueError):
            operation()
    assert budget.consumed_tokens == 40
