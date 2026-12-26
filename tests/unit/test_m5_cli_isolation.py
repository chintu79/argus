"""M5 adversarial checks using real CLI, persisted identities and legacy rows."""

import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import click
import pytest
from click.testing import CliRunner
from sqlalchemy import select

from agent_eval.cli import cli
from agent_eval.probes.access import SessionAccessService
from agent_eval.probes.persistence import (
    SessionPersistenceService,
    StaleRecoveryOwnerError,
)
from agent_eval.security.auth import generate_api_key
from agent_eval.security.session_access import (
    SessionAccessContext,
    SessionAccessDenied,
    authenticate_cli,
)
from agent_eval.storage.database import immediate_session_scope, session_scope
from agent_eval.storage.models import (
    APICredentialModel,
    AuditEventModel,
    EvaluationJobModel,
    EvaluationSessionModel,
    SessionCheckpointModel,
    SessionEventModel,
    TenantModel,
)


@pytest.fixture
def security_db(tmp_path, monkeypatch):
    monkeypatch.setenv("ARGUS_DEPLOYMENT_MODE", "production")
    monkeypatch.delenv("ARGUS_API_KEY", raising=False)
    monkeypatch.delenv("ARGUS_CLI_ADMIN_PRINCIPALS", raising=False)
    url = f"sqlite:///{tmp_path}/m5.sqlite"
    persistence = SessionPersistenceService.from_database_url(url)
    factory = persistence._session_factory
    keys = {}
    with immediate_session_scope(factory) as db:
        for tenant in ["tenant-a", "tenant-b"]:
            db.add(TenantModel(tenant_id=tenant, name=tenant))
        db.flush()
        for name, tenant, role in [
            ("alice", "tenant-a", "DEVELOPER"),
            ("bob", "tenant-b", "DEVELOPER"),
            ("reader", "tenant-a", "READ_ONLY"),
            ("operator", "tenant-a", "ADMIN"),
        ]:
            key, prefix, digest = generate_api_key()
            keys[name] = key
            db.add(
                APICredentialModel(
                    credential_id=name,
                    tenant_id=tenant,
                    role=role,
                    key_prefix=prefix,
                    key_hash=digest,
                    name=name,
                )
            )
    for sid, tenant, owner in [
        ("owned-a", "tenant-a", "creator"),
        ("owned-b", "tenant-b", "creator"),
        ("owned-local", "default_tenant", "creator"),
        ("legacy", "default_tenant", None),
    ]:
        from m5_test_support import human_context

        persistence.bind_access(human_context(persistence, tenant)).create_session(
            session_id=sid,
            tenant_id=tenant,
            status="RUNNING",
            strategy="STATIC",
            config_dict={"tenant_id": tenant},
            config_fingerprint="original",
            registry_id="test",
            registry_hash="test",
            seed=42,
            total_budget=991,
            remaining_budget=900,
            owner=owner,
        )
    with immediate_session_scope(factory) as db:
        db.add(
            SessionEventModel(
                event_id="legacy-evidence",
                session_id="legacy",
                sequence=1,
                event_type="PROBE_COMPLETED",
                payload_json={"trace": "protected-evidence"},
                prev_digest="original",
                event_digest="unaltered",
            )
        )
    monkeypatch.setenv("ARGUS_DATABASE_URL", url)
    monkeypatch.setenv("ARGUS_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    return url, persistence, keys


def human(security_db, monkeypatch, name="alice"):
    _, persistence, keys = security_db
    monkeypatch.setenv("ARGUS_API_KEY", keys[name])
    context = authenticate_cli(persistence._session_factory)
    return SessionAccessService(persistence._session_factory, context)


def state(security_db):
    with session_scope(security_db[1]._session_factory) as db:
        result = {}
        for model in [
            EvaluationSessionModel,
            SessionEventModel,
            SessionCheckpointModel,
            EvaluationJobModel,
        ]:
            rows = list(
                db.scalars(select(model).order_by(*model.__table__.primary_key.columns))
            )
            result[model.__tablename__] = [
                copy.deepcopy(
                    {c.key: getattr(r, c.key) for c in r.__mapper__.column_attrs}
                )
                for r in rows
            ]
        return result


def invoke(args):
    return CliRunner().invoke(cli, args)


def test_01_listing_without_authentication(security_db):
    before = state(security_db)
    result = invoke(["sessions", "list"])
    assert (
        result.exit_code != 0
        and result.output == "Error: Session access not authorized\n"
    )
    assert state(security_db) == before


def test_02_missing_repository_context(security_db):
    before = state(security_db)
    with pytest.raises(SessionAccessDenied):
        security_db[1].list_sessions()
    assert state(security_db) == before


def test_03_untrusted_tenant_context(security_db):
    with pytest.raises(SessionAccessDenied):
        security_db[1].list_sessions(tenant_id="tenant-a")


def test_04_two_tenant_lists(security_db, monkeypatch):
    for name, expected in [("alice", "owned-a"), ("bob", "owned-b")]:
        service = human(security_db, monkeypatch, name)
        assert [s.session_id for s in service.list_sessions()] == [expected]
        result = invoke(["sessions", "list"])
        assert result.exit_code == 0 and expected in result.output
        assert "legacy" not in result.output and "owned-local" not in result.output


@pytest.mark.parametrize(
    "command,sid",
    [
        ("inspect", "owned-b"),
        ("inspect", "legacy"),
        ("cancel", "owned-b"),
        ("cancel", "legacy"),
        ("resume", "owned-b"),
        ("resume", "legacy"),
    ],
)
def test_05_through_08_cross_tenant_and_legacy_denial(
    security_db, monkeypatch, command, sid
):
    service = human(security_db, monkeypatch)
    before = state(security_db)
    result = invoke(["sessions", command, sid])
    assert (
        result.exit_code != 0
        and result.output == "Error: Session access not authorized\n"
    )
    with pytest.raises(SessionAccessDenied):
        if command == "inspect":
            service.inspect(sid)
        elif command == "cancel":
            service.request_cancellation(sid, reason="denied")
        else:
            service.authorize_resume(sid)
    assert state(security_db) == before


@pytest.mark.parametrize(
    "method",
    ["get_session", "get_events", "get_latest_checkpoint", "verify_event_ledger"],
)
def test_09_direct_repository_read_denial(security_db, method):
    before = state(security_db)
    with pytest.raises(SessionAccessDenied):
        getattr(security_db[1], method)("legacy")
    assert state(security_db) == before


def test_10_forged_capability_and_direct_write(security_db, monkeypatch):
    service = human(security_db, monkeypatch)
    forged = SessionAccessContext(
        service.context.principal,
        service.context.database_identity,
        credential_hash=service.context.credential_hash,
    )
    with pytest.raises(SessionAccessDenied):
        security_db[1].bind_access(forged)
    before = state(security_db)
    for sid in ["legacy", "owned-a"]:
        with pytest.raises(StaleRecoveryOwnerError):
            security_db[1].update_session_status(sid, "CANCELLED")
    assert state(security_db) == before


def test_11_arbitrary_cli_tenant(security_db, monkeypatch):
    human(security_db, monkeypatch)
    before = state(security_db)
    result = invoke(["--tenant-id", "tenant-b", "sessions", "list"])
    assert result.output == "Error: Session access not authorized\n"
    assert state(security_db) == before


def test_12_13_explicit_local_scope(security_db, monkeypatch):
    monkeypatch.setenv("ARGUS_DEPLOYMENT_MODE", "local")
    monkeypatch.setenv("ARGUS_LOCAL_DEV", "1")
    assert "owned-local" in invoke(["sessions", "list"]).output
    assert (
        invoke(["sessions", "inspect", "owned-a"]).output
        == "Error: Session access not authorized\n"
    )
    assert (
        invoke(["sessions", "inspect", "legacy"]).output
        == "Error: Session access not authorized\n"
    )
    assert invoke(["--tenant-id", "tenant-a", "sessions", "list"]).exit_code != 0


def test_14_local_flag_in_production_fails_closed(security_db, monkeypatch):
    monkeypatch.setenv("ARGUS_LOCAL_DEV", "1")
    assert (
        invoke(["sessions", "list"]).output == "Error: Session access not authorized\n"
    )
    with pytest.raises(SessionAccessDenied):
        security_db[1].claim_session_for_resume("owned-local")


def test_15_migration_requires_operator(security_db, monkeypatch):
    for name in ["alice", "operator"]:
        human(security_db, monkeypatch, name)
        before = state(security_db)
        assert (
            invoke(
                [
                    "sessions",
                    "assign-owner",
                    "legacy",
                    "--assigned-tenant",
                    "tenant-a",
                    "--reason",
                    "verified customer",
                ]
            ).exit_code
            != 0
        )
        assert invoke(["sessions", "legacy-list"]).exit_code != 0
        assert state(security_db) == before


def test_16_17_migration_history_idempotence_evidence(security_db, monkeypatch):
    operator = human(security_db, monkeypatch, "operator")
    monkeypatch.setenv("ARGUS_CLI_ADMIN_PRINCIPALS", "operator")
    assert [r.session_id for r in operator.legacy_sessions()] == ["legacy"]
    assert invoke(["sessions", "legacy-list"]).output == "legacy\n"
    result = invoke(
        [
            "sessions",
            "assign-owner",
            "legacy",
            "--assigned-tenant",
            "tenant-a",
            "--reason",
            "verified customer",
        ]
    )
    assert result.exit_code == 0
    before = state(security_db)
    history = operator.migrate_ownership(
        "legacy", assigned_tenant="tenant-a", reason="verified customer"
    )
    assert state(security_db) == before
    assert history["previous_tenant"] == "default_tenant"
    assert (
        history["assigned_tenant"] == "tenant-a"
        and history["administrator"] == "operator"
    )
    assert (
        history["timestamp"]
        and history["reason"]
        and history["previous_config_fingerprint"] == "original"
    )
    with pytest.raises(SessionAccessDenied):
        operator.migrate_ownership(
            "legacy", assigned_tenant="tenant-b", reason="conflicting customer"
        )
    with session_scope(operator.factory) as db:
        event = db.get(SessionEventModel, "legacy-evidence")
        assert event.event_digest == "unaltered" and event.payload_json == {
            "trace": "protected-evidence"
        }
        assert db.get(EvaluationSessionModel, "legacy").recovery_generation == 0
    assert "legacy" in [
        r.session_id for r in human(security_db, monkeypatch).list_sessions()
    ]


def test_18_19_cancellation_audits_idempotence_fencing(security_db, monkeypatch):
    service = human(security_db, monkeypatch)
    before = state(security_db)
    assert invoke(["sessions", "cancel", "owned-a"]).exit_code == 0
    request = service.request_cancellation("owned-a", reason="Cancelled via CLI")
    assert request == service.request_cancellation(
        "owned-a", reason="Cancelled via CLI"
    )
    with pytest.raises(SessionAccessDenied):
        service.request_cancellation("owned-a", reason="conflicting")
    with pytest.raises(SessionAccessDenied):
        service.request_cancellation("owned-b", reason="cross-tenant")
    after = state(security_db)
    for old, new in zip(
        before["evaluation_sessions"], after["evaluation_sessions"], strict=True
    ):
        for key in [
            "recovery_owner",
            "recovery_generation",
            "recovery_lease_expires_at",
            "status",
            "remaining_budget",
        ]:
            assert old[key] == new[key]
    with session_scope(service.factory) as db:
        logs = list(
            db.scalars(
                select(AuditEventModel).where(
                    AuditEventModel.action == "session_cancel"
                )
            )
        )
        assert any(r.status == "SUCCESS" and r.principal_id == "alice" for r in logs)
        assert any(r.status == "DENIED" and r.resource_id == "owned-b" for r in logs)


def test_20_concurrent_cancel_and_inspect(security_db, monkeypatch):
    service = human(security_db, monkeypatch)
    barrier = Barrier(6)

    def operation(index):
        barrier.wait()
        return (
            service.request_cancellation("owned-a", reason="same")
            if index % 2
            else service.inspect("owned-a")[0].session_id
        )

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(operation, range(6)))
    requests = [r for r in results if isinstance(r, dict)]
    assert len({r["request_id"] for r in requests}) == 1


def test_21_cancellation_during_recovery(security_db, monkeypatch):
    from test_p5_6f6_4_durable_session import SafeMockAdapter, make_test_spec

    from agent_eval.probes import (
        AdaptiveEvaluationSession,
        ProbeRegistry,
        SessionConfig,
    )

    service = human(security_db, monkeypatch)
    registry = ProbeRegistry()
    registry.register(make_test_spec("cancel-probe"))
    session = AdaptiveEvaluationSession(
        registry,
        SafeMockAdapter(),
        SessionConfig(tenant_id="tenant-a", budget=1000),
        persistence_service=service.persistence,
    )
    session.step()
    consumed = session.budget.consumed_tokens
    service.request_cancellation(session.session_id, reason="stop during recovery")
    with immediate_session_scope(service.factory) as db:
        db.get(
            EvaluationSessionModel, session.session_id
        ).recovery_lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
    recovered = AdaptiveEvaluationSession.resume(
        session.session_id,
        registry,
        SafeMockAdapter(),
        persistence_service=security_db[1],
        access_context=service.context,
    )
    assert (
        recovered.status.value == "CANCELLED"
        and recovered.budget.consumed_tokens == consumed
    )
    assert recovered.run().termination_reason == "stop during recovery"
    with pytest.raises(StaleRecoveryOwnerError):
        session.persistence.update_session_status(session.session_id, "RUNNING")
    row, events, *_ = service.inspect(session.session_id)
    assert row.metadata_["cancellation_request"]["state"] == "ACKNOWLEDGED"
    assert sum(e.event_type == "SESSION_CANCELLED" for e in events) == 1


@pytest.mark.parametrize(
    "method", ["get_events", "get_latest_checkpoint", "verify_event_ledger"]
)
def test_22_23_protected_history_evidence_budget(security_db, monkeypatch, method):
    service = human(security_db, monkeypatch)
    with pytest.raises(SessionAccessDenied):
        getattr(service.persistence, method)("owned-b")
    result = invoke(["sessions", "inspect", "owned-b"])
    assert "991" not in result.output and "protected-evidence" not in result.output


def test_24_uniform_absent_and_unauthorized(security_db, monkeypatch):
    human(security_db, monkeypatch)
    for command in ["inspect", "cancel", "resume"]:
        assert (
            len(
                {
                    invoke(["sessions", command, sid]).output
                    for sid in ["owned-b", "legacy", "absent"]
                }
            )
            == 1
        )


@pytest.mark.parametrize(
    "change", ["expired", "revoked", "inactive", "rotation", "tenant-inactive", "role"]
)
def test_credential_revalidation(security_db, monkeypatch, change):
    service = human(security_db, monkeypatch)
    with immediate_session_scope(service.factory) as db:
        credential = db.get(APICredentialModel, "alice")
        if change == "expired":
            credential.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        elif change == "revoked":
            credential.revoked_at = datetime.now(UTC)
        elif change == "inactive":
            credential.is_active = False
        elif change == "rotation":
            credential.key_hash = generate_api_key()[2]
        elif change == "tenant-inactive":
            db.get(TenantModel, "tenant-a").is_active = False
        else:
            credential.role = "READ_ONLY"
    before = state(security_db)
    with pytest.raises(SessionAccessDenied):
        service.request_cancellation("owned-a", reason="no permission")
    assert state(security_db) == before


def test_credentials_do_not_leak(security_db, monkeypatch, caplog, tmp_path):
    key = security_db[2]["alice"]
    credential_file = tmp_path / "credential"
    credential_file.write_text(key)
    assert (
        invoke(
            ["--credential-file", str(credential_file), "sessions", "list"]
        ).exit_code
        == 0
    )
    monkeypatch.setenv("ARGUS_API_KEY", key + "bad")
    result = invoke(["sessions", "inspect", "owned-a"])
    assert key not in result.output and key not in caplog.text
    monkeypatch.setenv("ARGUS_DEPLOYMENT_MODE", "local")
    credential_file.write_text("")
    assert (
        invoke(
            ["--credential-file", str(credential_file), "sessions", "list"]
        ).exit_code
        != 0
    )


def test_credential_in_reason_and_identifier_is_redacted(
    security_db, monkeypatch, caplog
):
    caplog.set_level("INFO")
    service = human(security_db, monkeypatch)
    key = security_db[2]["alice"]
    request = service.request_cancellation("owned-a", reason=f"do not print {key}")
    assert key not in request["reason"]
    result = invoke(["sessions", "inspect", key])
    assert key not in result.output and key not in caplog.text
    with session_scope(service.factory) as db:
        assert all(
            key not in (r.resource_id or "")
            for r in db.scalars(select(AuditEventModel))
        )


def test_creation_requires_verified_tenant(security_db, monkeypatch):
    from test_p5_6f6_4_durable_session import SafeMockAdapter

    from agent_eval.probes import (
        AdaptiveEvaluationSession,
        ProbeRegistry,
        SessionConfig,
    )

    before = state(security_db)
    for persistence in [security_db[1], human(security_db, monkeypatch).persistence]:
        monkeypatch.delenv("ARGUS_API_KEY", raising=False)
        with pytest.raises(SessionAccessDenied):
            AdaptiveEvaluationSession(
                ProbeRegistry(),
                SafeMockAdapter(),
                SessionConfig(tenant_id="tenant-b"),
                persistence_service=persistence,
            )
    assert state(security_db) == before


def test_terminal_cancellation_preserves_state(security_db, monkeypatch):
    service = human(security_db, monkeypatch)
    with immediate_session_scope(service.factory) as db:
        db.get(EvaluationSessionModel, "owned-a").status = "COMPLETED"
    before = state(security_db)
    assert (
        service.request_cancellation("owned-a", reason="already complete")["state"]
        == "TERMINAL"
    )
    assert state(security_db) == before


def test_live_owner_acknowledges_cancellation(security_db, monkeypatch):
    from test_p5_6f6_4_durable_session import SafeMockAdapter, make_test_spec

    from agent_eval.probes import (
        AdaptiveEvaluationSession,
        ProbeRegistry,
        SessionConfig,
    )

    service = human(security_db, monkeypatch)
    registry = ProbeRegistry()
    registry.register(make_test_spec("live-cancel"))
    session = AdaptiveEvaluationSession(
        registry,
        SafeMockAdapter(),
        SessionConfig(tenant_id="tenant-a"),
        persistence_service=service.persistence,
    )
    service.request_cancellation(session.session_id, reason="before provider")
    assert session.step() is None
    assert session.status.value == "CANCELLED" and session.budget.consumed_tokens == 0
    assert (
        service.inspect(session.session_id)[0].metadata_["cancellation_request"][
            "state"
        ]
        == "ACKNOWLEDGED"
    )


def test_cancellation_after_recovery_claim(security_db, monkeypatch):
    from test_p5_6f6_4_durable_session import SafeMockAdapter, make_test_spec

    from agent_eval.probes import (
        AdaptiveEvaluationSession,
        ProbeRegistry,
        SessionConfig,
        session_recovery,
    )

    service = human(security_db, monkeypatch)
    registry = ProbeRegistry()
    registry.register(make_test_spec("recovery-cancel"))
    session = AdaptiveEvaluationSession(
        registry,
        SafeMockAdapter(),
        SessionConfig(tenant_id="tenant-a"),
        persistence_service=service.persistence,
    )
    with immediate_session_scope(service.factory) as db:
        db.get(
            EvaluationSessionModel, session.session_id
        ).recovery_lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
    original = session_recovery.recover_operations

    def during_recovery(recovered):
        row = service.inspect(session.session_id)[0]
        assert row.status == "RECOVERING" and row.recovery_generation == 2
        service.request_cancellation(session.session_id, reason="after claim")
        original(recovered)

    monkeypatch.setattr(session_recovery, "recover_operations", during_recovery)
    recovered = AdaptiveEvaluationSession.resume(
        session.session_id,
        registry,
        SafeMockAdapter(),
        persistence_service=service.persistence,
        access_context=service.context,
    )
    assert (
        recovered.status.value == "CANCELLED" and recovered.budget.consumed_tokens == 0
    )


def test_persisted_cli_evaluation_uses_authenticated_tenant(security_db, monkeypatch):
    service = human(security_db, monkeypatch)
    result = invoke(["evaluate", "--persist", "--max-probes", "1", "--budget", "1000"])
    assert result.exit_code == 0, result.output
    assert all(row.tenant_id == "tenant-a" for row in service.list_sessions())


def test_local_cli_initialization_is_explicit_and_scoped(
    security_db, monkeypatch, tmp_path
):
    target = tmp_path / "new-local.sqlite"
    args = [
        "evaluate",
        "--persist",
        "--db-url",
        f"sqlite:///{target}",
        "--max-probes",
        "1",
        "--budget",
        "1000",
    ]
    assert invoke(args).output == "Error: Session access not authorized\n"
    assert not target.exists()
    monkeypatch.setenv("ARGUS_DEPLOYMENT_MODE", "local")
    assert invoke(["--tenant-id", "tenant-b", *args]).exit_code != 0
    assert not target.exists()
    result = invoke(args)
    assert result.exit_code == 0, result.output
    persistence = SessionPersistenceService.from_database_url(f"sqlite:///{target}")
    context = authenticate_cli(persistence._session_factory)
    assert {
        row.tenant_id for row in persistence.bind_access(context).list_sessions()
    } == {"default_tenant"}


@pytest.mark.parametrize(
    "args",
    [
        ["analyze", "--experiment-id", "EXP001"],
        ["audit", "inspect", "--experiment", "EXP001"],
        ["experiment", "status", "--experiment-id", "EXP001"],
        ["experiment", "inspect", "--experiment-id", "EXP001"],
        ["experiment", "validate-results", "--experiment-id", "EXP001"],
        ["experiment", "export", "--experiment-id", "EXP001"],
        ["experiment", "final", "--experiment-id", "EXP001"],
        ["experiment", "resume", "--experiment-id", "EXP001", "--run-id", "run-1"],
        ["experiment", "replay", "--experiment-id", "EXP001"],
        ["metrics", "recompute", "--experiment-id", "EXP001"],
        ["report", "generate", "--experiment-id", "EXP001"],
        ["db", "init"],
        ["db", "status"],
        ["db", "reset", "--yes"],
        ["worker", "start"],
        ["worker", "status"],
        ["worker", "stop"],
    ],
)
def test_registered_sensitive_commands_deny_before_effects(
    security_db, monkeypatch, args
):
    human(security_db, monkeypatch)
    before = state(security_db)
    assert invoke(args).output == "Error: Session access not authorized\n"
    assert state(security_db) == before


def test_read_only_and_database_binding(security_db, monkeypatch, tmp_path):
    service = human(security_db, monkeypatch, "reader")
    assert service.inspect("owned-a")[0].session_id == "owned-a"
    with pytest.raises(SessionAccessDenied):
        service.request_cancellation("owned-a", reason="reader")
    other = SessionPersistenceService.from_database_url(
        f"sqlite:///{tmp_path}/other.sqlite"
    )
    with pytest.raises(SessionAccessDenied):
        other.bind_access(service.context)


def test_protected_artifact_and_admin_cli(security_db, monkeypatch, tmp_path):
    human(security_db, monkeypatch)
    root = tmp_path / "artifacts"
    other = root / "tenants" / "tenant-b" / "session"
    other.mkdir(parents=True)
    (other / "report.json").write_text('{"budget": 991}')
    for args in [
        ["view", "--terminal", "--run-dir", str(other)],
        ["site", "--experiment-dir", str(other), "--export", str(tmp_path / "site")],
        ["db", "status"],
        ["worker", "status"],
        ["security", "verify-integrity", "--artifact-dir", str(other)],
    ]:
        result = invoke(args)
        assert result.output == "Error: Session access not authorized\n"
    own = root / "tenants" / "tenant-a"
    own.mkdir(parents=True)
    (own / "escape").symlink_to(other, target_is_directory=True)
    assert invoke(["view", "--terminal", "--run-dir", str(own)]).exit_code != 0


def test_replay_path_resolution_and_site_supplement_are_scoped(
    security_db, monkeypatch, tmp_path
):
    root = tmp_path / "artifacts"
    root.mkdir()
    monkeypatch.setenv("ARGUS_DEPLOYMENT_MODE", "local")
    monkeypatch.chdir(tmp_path)
    outside = tmp_path / "other-tenant"
    outside.mkdir()
    result = invoke(["experiment", "replay", "--experiment-id", "other-tenant"])
    assert result.output == "Error: Session access not authorized\n"
    human(security_db, monkeypatch)
    own = root / "tenants" / "tenant-a"
    own.mkdir(parents=True)
    assert (
        invoke(
            ["site", "--experiment-dir", str(own), "--export", str(tmp_path / "site")]
        ).output
        == "Error: Session access not authorized\n"
    )


def test_all_43_original_commands_registered_and_help():
    original = {
        "analyze",
        "audit inspect",
        "benchmark run",
        "ci run",
        "compare run",
        "db init",
        "db reset",
        "db status",
        "demo",
        "doctor",
        "evaluate",
        "experiment export",
        "experiment final",
        "experiment followup",
        "experiment generate-smoke",
        "experiment inspect",
        "experiment real-agent",
        "experiment replay",
        "experiment resume",
        "experiment run",
        "experiment smoke",
        "experiment status",
        "experiment validate",
        "experiment validate-results",
        "generalization run",
        "isolation test",
        "judge",
        "metrics recompute",
        "pilot run",
        "report generate",
        "security audit-dependencies",
        "security sbom",
        "security verify-integrity",
        "sessions cancel",
        "sessions inspect",
        "sessions list",
        "sessions resume",
        "site",
        "validate",
        "view",
        "worker start",
        "worker status",
        "worker stop",
    }
    found = set()

    def walk(group, prefix=""):
        for name, command in group.commands.items():
            path = (prefix + " " + name).strip()
            if isinstance(command, click.Group):
                # A group with invoke_without_command is an executable command.
                if command.invoke_without_command:
                    found.add(path)
                walk(command, path)
            else:
                found.add(path)

    walk(cli)
    assert len(original) == 43 and found == original | {
        "sessions legacy-list",
        "sessions assign-owner",
        "evidence export",
        "evidence verify",
        "evidence reconstruct",
        "evaluate preflight",
        "evaluate admission inspect",
        "evaluate readiness",
    }
    for path in found:
        result = invoke([*path.split(), "--help"])
        assert result.exit_code == 0, (path, result.output)
