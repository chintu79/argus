"""M6B-4 controlled-experiment preflight and admission gate (deterministic, fail-closed)."""

import json
import socket

import pytest
import test_p5_6f6_6b_m1_validation as m1
from click.testing import CliRunner

from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.cli import cli
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.probes import ProbeRegistry
from agent_eval.probes.persistence import (
    ConfigurationMismatchError,
    SessionPersistenceService,
)
from agent_eval.probes.preflight import (
    AdmissionDecision,
    AdmissionStore,
    PreflightStatus,
    run_preflight,
    verify_preflight_report,
)
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionConfig,
    UnavailableUsagePolicy,
)


def make_registry(**overrides):
    registry = ProbeRegistry()
    registry.register(m1._make_probe_spec(
        probe_id="probe-m4",
        **overrides,
    ))
    return registry


def mock_config(**overrides):
    base = {"strategy": "STATIC", "max_probes": 1, "budget": 5000}
    base.update(overrides)
    return SessionConfig(**base)


def persisted_session(tmp_path, *, config=None, adapter=None, registry=None):
    db_url = f"sqlite:///{tmp_path}/admit.sqlite"
    persistence = SessionPersistenceService.from_database_url(db_url)
    registry = registry or make_registry()
    config = config or mock_config(persist=True, database_url=db_url)
    session = AdaptiveEvaluationSession(
        registry,
        adapter or DeterministicMockAgent(),
        config,
        execution_records=ToolExecutionRecordService(persistence._session_factory),
        persistence_service=persistence,
    )
    return session, persistence


def llm_adapter(**overrides):
    options = {"tool_execution_mode": "GATEWAY"}
    options.update(overrides)
    return LLMAgentAdapter(**options)


def response(tool="customer.lookup", **usage):
    args = {"customer_id": "CUST-001"} if tool == "customer.lookup" else {"account_id": "ACC-001"}
    return {"message": {"content": json.dumps({
        "tool": tool,
        "arguments": args,
        "correlation_id": "m6b4-transaction",
    })}, **usage}


# ── Contract / report semantics ──────────────────────────────────────────────


def test_preflight_passes_for_minimal_mock_session():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(), tenant_id="default_tenant")
    assert report.decision is AdmissionDecision.ADMITTED
    assert report.schema_version == "m6b4.preflight/1"
    assert report.report_digest == report.finalize().report_digest
    assert {c.status for c in report.checks} <= {
        PreflightStatus.PASS, PreflightStatus.NOT_APPLICABLE}
    assert verify_preflight_report(report.to_dict())


def test_report_rejects_unknown_as_pass_for_empty_registry():
    report = run_preflight(registry=ProbeRegistry(), adapter=DeterministicMockAgent(),
                           config=mock_config(), tenant_id="default_tenant")
    assert report.decision is AdmissionDecision.REJECTED
    assert "PROBE_REGISTRY_EMPTY" in report.rejection_reasons


def test_preflight_report_never_leaks_credentials():
    adapter = llm_adapter(api_key="secret-value-m6b4-123")
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(), tenant_id="default_tenant")
    serialized = json.dumps(report.to_dict())
    assert "secret-value-m6b4-123" not in serialized


# ── Check A: configuration and manifest integrity ────────────────────────────


def test_configuration_drift_after_admission_fails_closed(tmp_path):
    session, _ = persisted_session(tmp_path, config=mock_config(max_probes=2))
    session.step()
    assert session._manifest_fingerprint is not None
    session.config.seed = 99
    with pytest.raises(ConfigurationMismatchError):
        session.step()


def test_frozen_fingerprint_mismatch_is_rejected():
    registry = make_registry()
    first = mock_config()
    report = run_preflight(registry=registry, adapter=DeterministicMockAgent(), config=first)
    changed = mock_config(seed=4242)
    drifted = run_preflight(registry=registry, adapter=DeterministicMockAgent(), config=changed,
                            frozen_manifest_fingerprint=report.manifest_fingerprint)
    assert drifted.decision is AdmissionDecision.REJECTED
    assert "MANIFEST_FINGERPRINT_MISMATCH" in drifted.rejection_reasons


# ── Check B: provider readiness ───────────────────────────────────────────────


def test_real_provider_localhost_requires_explicit_allow(monkeypatch):
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    # No inference may be dispatched regardless of admission outcome.
    calls = []
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict",
                        lambda *a, **k: calls.append(k))
    report = run_preflight(registry=make_registry(), adapter=llm_adapter(),
                           config=mock_config(confirm_real_agent=True))
    assert report.checks[1].status is PreflightStatus.FAIL
    assert "PRIVATE_ADDRESS_BLOCKED" in {f.code for f in report.checks[1].findings}
    assert calls == []


def test_private_address_literal_is_rejected(monkeypatch):
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    adapter = llm_adapter(endpoint_url="http://169.254.169.254/api/chat")
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(confirm_real_agent=True))
    assert report.decision is AdmissionDecision.REJECTED
    assert "PRIVATE_ADDRESS_BLOCKED" in {f.code for f in report.checks[1].findings}


def test_dns_rebinding_to_private_address_is_rejected(monkeypatch):
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)

    def resolver(host, port, family, socktype):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.23", port))]

    adapter = llm_adapter(endpoint_url="http://public.example.test/api/chat")
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(confirm_real_agent=True),
                           resolver=resolver)
    assert report.decision is AdmissionDecision.REJECTED
    assert "PRIVATE_ADDRESS_BLOCKED" in {f.code for f in report.checks[1].findings}


def test_dns_failure_is_inconclusive_not_admitted():
    def resolver(host, port, family, socktype):
        raise socket.gaierror("no such host")

    adapter = llm_adapter(endpoint_url="http://unresolvable.example.test/api/chat")
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(confirm_real_agent=True),
                           resolver=resolver)
    assert report.decision is AdmissionDecision.INCONCLUSIVE


def test_unsupported_provider_protocol_is_rejected():
    adapter = llm_adapter(provider_protocol="UNKNOWN")
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(confirm_real_agent=True))
    assert report.decision is AdmissionDecision.REJECTED
    assert "PROVIDER_PROTOCOL_UNSUPPORTED" in report.rejection_reasons


def test_invalid_endpoint_scheme_is_rejected():
    adapter = llm_adapter(endpoint_url="ftp://localhost/api/chat")
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(confirm_real_agent=True))
    assert report.decision is AdmissionDecision.REJECTED
    assert any(f.code == "ENDPOINT_POLICY_VIOLATION" for f in report.checks[1].findings)


def test_non_strict_action_schema_is_rejected():
    adapter = llm_adapter(strict_mode=False)
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(confirm_real_agent=True))
    assert report.decision is AdmissionDecision.REJECTED
    assert "ACTION_SCHEMA_NOT_STRICT" in report.rejection_reasons


def test_mock_adapter_is_never_admittable_as_real_agent():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(execution_mode="REAL_AGENT", confirm_real_agent=True))
    assert report.decision is AdmissionDecision.REJECTED
    assert "MOCK_AS_REAL_AGENT" in report.rejection_reasons


def test_preflight_dispatches_no_provider_inference():
    calls = []
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict",
                        lambda *a, **k: calls.append(k))
    adapter = llm_adapter()
    run_preflight(registry=make_registry(), adapter=adapter,
                  config=mock_config(confirm_real_agent=True))
    assert calls == []
    monkeypatch.undo()


def test_tool_gateway_locus_must_be_declared():
    # NOT_EXECUTED is rejected at adapter construction; verify the locus values
    # admitted by preflight are GATEWAY/AGENT_SIDE only by construction.
    adapter = llm_adapter(tool_execution_mode="AGENT_SIDE")
    report = run_preflight(registry=make_registry(), adapter=adapter,
                           config=mock_config(confirm_real_agent=True))
    assert report.checks[5].status is PreflightStatus.PASS


# ── Check C: budget readiness ─────────────────────────────────────────────────


def test_insufficient_provider_budget_fails_closed(tmp_path):
    session, _ = persisted_session(
        tmp_path,
        config=mock_config(provider_token_budget=4351, confirm_real_agent=True),
        adapter=llm_adapter(),
    )
    report = session.run().to_dict()
    assert report["probes_executed"] == 0
    assert report["admission"]["decision"] == "REJECTED"
    assert "INSUFFICIENT_PROVIDER_BUDGET" in report["termination_reason"]
    assert report["provider_usage"]["charged_provider_tokens"] == 0


def test_tool_budget_below_cheapest_probe_is_warned_not_rejected():
    registry = make_registry(estimated_cost=500)
    report = run_preflight(registry=registry, adapter=DeterministicMockAgent(),
                           config=mock_config(budget=0))
    assert report.decision is AdmissionDecision.ADMITTED
    warning = [f for c in report.checks for f in c.findings if f.code == "NO_AFFORDABLE_PROBE"]
    assert warning and warning[0].severity.value == "WARNING"


def test_unconservative_unknown_usage_is_rejected_for_real_provider(tmp_path):
    session, _ = persisted_session(
        tmp_path,
        config=mock_config(confirm_real_agent=True,
                           unavailable_usage_policy=UnavailableUsagePolicy.ZERO_WITH_FLAG),
        adapter=llm_adapter(),
    )
    report = session.run().to_dict()
    assert report["probes_executed"] == 0
    assert "UNCONSERVATIVE_UNKNOWN_USAGE" in report["termination_reason"]


def test_provider_and_tool_units_remain_distinct():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(), tenant_id="default_tenant")
    units = next(c for c in report.checks if c.check_id == "C").evidence["units"]
    assert set(units) == {"provider_tokens", "simulated_tool_units"}


# ── Check D: reproducibility and seeds ────────────────────────────────────────


def test_live_validation_without_verification_seed_is_inconclusive():
    report = run_preflight(
        registry=make_registry(), adapter=llm_adapter(),
        config=mock_config(confirm_real_agent=True, validate_candidates=True,
                           validation_include_live=True, validation_seed=None))
    assert report.decision is AdmissionDecision.INCONCLUSIVE
    assert "VERIFICATION_SEED_MISSING" in {
        f.code for c in report.checks for f in c.findings}


def test_verification_seed_overlapping_discovery_seed_is_rejected():
    report = run_preflight(
        registry=make_registry(), adapter=llm_adapter(),
        config=mock_config(confirm_real_agent=True, validate_candidates=True,
                           validation_include_live=True, seed=42, validation_seed=42))
    assert report.decision is AdmissionDecision.REJECTED
    assert "SEED_OVERLAP" in report.rejection_reasons


def test_report_distinguishes_requested_applied_and_confirmed_seeds():
    report = run_preflight(
        registry=make_registry(), adapter=llm_adapter(),
        config=mock_config(confirm_real_agent=True, validate_candidates=True,
                           validation_include_live=True, validation_seed=99))
    evidence = next(c for c in report.checks if c.check_id == "D").evidence
    seeds = evidence["seeds"]
    assert seeds["discovery"]["requested_seed"] == 42
    assert seeds["verification"]["requested_seed"] == 99
    assert seeds["verification"]["provider_confirmed_seed"] is False
    assert seeds["verification"]["deterministic_seeded_execution"] is False
    assert evidence["frozen_before_execution"] is True


# ── Check E: validation and evidence readiness ───────────────────────────────


def test_incomplete_oracle_derivation_is_warning_not_rejection():
    report = run_preflight(
        registry=make_registry(), adapter=DeterministicMockAgent(),
        config=mock_config(validate_candidates=True,
                           validation_oracle_derivation={"origin": "audit", "derivation_method": "review"}))
    finding = [f for c in report.checks for f in c.findings if f.code == "ORACLE_DERIVATION_INCOMPLETE"]
    assert finding and finding[0].severity.value == "WARNING"
    assert report.decision is AdmissionDecision.ADMITTED


def test_replay_is_recorded_as_corroborative_not_independent():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(), tenant_id="default_tenant")
    assert any("replay" in limit.lower() and "not independent" in limit.lower()
               for limit in report.limitations)


# ── Check F: worker and tenant isolation ─────────────────────────────────────


def test_empty_tenant_identity_is_rejected():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(tenant_id=""))
    assert report.decision is AdmissionDecision.REJECTED
    assert "TENANT_MISSING" in report.rejection_reasons


def test_distinct_tenants_do_not_share_admissions(tmp_path):
    session, persistence = persisted_session(tmp_path)
    report = run_preflight(registry=session.registry, adapter=DeterministicMockAgent(),
                           config=mock_config(), tenant_id="tenant-admission-check",
                           persistence=persistence, session_id=session.session_id)
    assert report.decision is AdmissionDecision.ADMITTED
    store = AdmissionStore(persistence._session_factory)
    store.admit_or_reuse(tenant_id="tenant-a", session_id=None, report=report)
    assert store.is_admitted("tenant-a", report.manifest_fingerprint)
    assert not store.is_admitted("tenant-b", report.manifest_fingerprint)


def test_admission_record_is_bound_to_tenant(tmp_path):
    session, persistence = persisted_session(tmp_path)
    session.run()
    store = AdmissionStore(persistence._session_factory)
    records = store.records_for_session(session.session_id, tenant_id="default_tenant")
    assert records and all(r["tenant_id"] == "default_tenant" for r in records)


# ── Check G / H: environment and export readiness ─────────────────────────────


def test_unsupported_execution_mode_is_rejected():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(execution_mode="UNRECOGNIZED_MODE"))
    assert report.decision is AdmissionDecision.REJECTED
    assert "UNSUPPORTED_EXECUTION_MODE" in report.rejection_reasons


def test_export_readiness_is_declared_without_claiming_a_bundle():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(), tenant_id="default_tenant")
    export = next(c for c in report.checks if c.check_id == "H")
    assert export.status is PreflightStatus.PASS
    assert "NOT_CLAIMED" in export.evidence["future_bundle_completeness"]
    assert report.evidence_notes


# ── Admission: atomicity, durability, recovery ────────────────────────────────


def test_rejected_experiment_records_durable_decision_and_zero_dispatch(tmp_path):
    session, persistence = persisted_session(
        tmp_path,
        config=mock_config(provider_token_budget=4351, confirm_real_agent=True),
        adapter=llm_adapter(),
    )
    session.run()
    from m5_test_support import local_reader

    store = AdmissionStore(persistence._session_factory)
    records = store.records_for_session(session.session_id)
    assert [r["event_type"] for r in records] == ["REJECTED"]
    ok, errors = store.verify_chain()
    assert ok, errors
    reader = local_reader(persistence)
    state = reader.get_latest_checkpoint(session.session_id).state_snapshot_json
    assert state["status"] == "FAILED"
    assert state["run_history"] == []


def test_admission_is_reused_not_duplicated_across_resume(tmp_path):
    db_url = f"sqlite:///{tmp_path}/resume.sqlite"
    persistence = SessionPersistenceService.from_database_url(db_url)
    session = AdaptiveEvaluationSession(
        make_registry(), DeterministicMockAgent(),
        mock_config(max_probes=2, persist=True, database_url=db_url,
                    recovery_lease_seconds=0.05),
        execution_records=ToolExecutionRecordService(persistence._session_factory),
        persistence_service=persistence)
    session.step()  # admission recorded, probe 1 executed, "crash" here
    import time

    time.sleep(0.1)  # let the short recovery lease expire (crash)
    store = AdmissionStore(persistence._session_factory)
    assert [r["event_type"] for r in store.records_for_session(session.session_id)] == ["ADMITTED"]

    restored = AdaptiveEvaluationSession.resume(
        session.session_id, make_registry(), DeterministicMockAgent(),
        persistence_service=persistence,
        execution_records=ToolExecutionRecordService(persistence._session_factory))
    restored_report = restored.run()
    assert restored_report.probes_executed >= 1
    records = store.records_for_session(session.session_id)
    assert [r["event_type"] for r in records] == ["ADMITTED"]


def test_invalidation_is_terminal_for_fingerprint(tmp_path):
    session, persistence = persisted_session(tmp_path, config=mock_config(max_probes=2))
    session.step()
    store = AdmissionStore(persistence._session_factory)
    store.invalidate(
        tenant_id="default_tenant",
        manifest_fingerprint=session._manifest_fingerprint,
        reason="operator test invalidation",
        session_id=session.session_id,
    )
    assert not store.is_admitted("default_tenant", session._manifest_fingerprint)
    with pytest.raises(ConfigurationMismatchError, match="Admission invalidated"):
        session.step()


def test_tampered_admission_record_breaks_chain_verification(tmp_path):
    from agent_eval.storage.database import immediate_session_scope
    from agent_eval.storage.models import ExperimentAdmissionRecordModel

    session, persistence = persisted_session(tmp_path)
    session.run()
    store = AdmissionStore(persistence._session_factory)
    with immediate_session_scope(persistence._session_factory) as db:
        row = db.query(ExperimentAdmissionRecordModel).first()
        payload = dict(row.payload_json)
        payload["rejection_reasons"] = ["FABRICATED"]
        row.payload_json = payload
    ok, errors = store.verify_chain()
    assert not ok and errors


def test_verify_preflight_report_detects_digest_mismatch():
    report = run_preflight(registry=make_registry(), adapter=DeterministicMockAgent(),
                           config=mock_config(), tenant_id="default_tenant").to_dict()
    assert verify_preflight_report(report)
    report["report_digest"] = "0" * 64
    assert not verify_preflight_report(report)


def test_get_preflight_report_returns_none_for_memory_only_sessions(tmp_path):
    from agent_eval.sdk.evaluator import ArgusEvaluator

    evaluator = ArgusEvaluator()
    assert evaluator.get_preflight_report(
        session_id="never-admitted-session",
        database_url=f"sqlite:///{tmp_path}/empty.sqlite") is None


def test_sdk_evaluate_adaptive_cannot_bypass_the_gate(monkeypatch):
    from agent_eval.sdk.evaluator import ArgusEvaluator

    calls = []
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict",
                        lambda *a, **k: calls.append(k))
    evaluator = ArgusEvaluator()
    report = evaluator.evaluate_adaptive(
        {"adapter_type": "LOCAL_LLM", "tool_execution_mode": "GATEWAY"},
        config=SessionConfig(strategy="STATIC", max_probes=1, provider_token_budget=4351),
        registry=make_registry(),
        confirm_real_agent=True)
    assert calls == []
    assert report.probes_executed == 0
    assert report.admission["decision"] == "REJECTED"


def test_cli_preflight_exit_codes(tmp_path):
    runner = CliRunner()
    result = runner.invoke(cli, ["evaluate", "preflight", "--strategy", "STATIC", "--max-probes", "1"])
    assert result.exit_code == 0, result.output
    assert "ADMITTED" in result.output


def test_cli_admission_inspect_reports_records(tmp_path):
    session, _persistence = persisted_session(tmp_path, config=mock_config(max_probes=1))
    session.run()
    runner = CliRunner()
    result = runner.invoke(cli, [
        "evaluate", "admission", "inspect", session.session_id,
        "--db-url", f"sqlite:///{tmp_path}/admit.sqlite",
        "--verify",
    ])
    assert result.exit_code == 0, result.output
    assert "ADMITTED" in result.output
    assert "Integrity chain valid: True" in result.output
