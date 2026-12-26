"""Resource and experiment integrity through public session/adapter boundaries."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import test_p5_6f5_validation as f5
import test_p5_6f6_6b_m1_validation as m1

from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.probes import ProbeRegistry
from agent_eval.probes.persistence import (
    ConfigurationMismatchError,
    SessionPersistenceService,
)
from agent_eval.probes.resources import ProviderBudgetDenied, ProviderLedger
from agent_eval.probes.session import AdaptiveEvaluationSession, SessionConfig
from agent_eval.security.provider_transport import ProviderConnectionError


def test_registry_serialization_cannot_change_recorded_probe():
    registry = f5.approval_registry()
    original = registry.content_hash
    serialized = registry.to_dict()
    serialized["probes"][0]["initial_state"]["capabilities"].append("admin")
    assert registry.content_hash == original


def test_nested_probe_definition_is_immutable():
    registry = f5.approval_registry()
    spec = registry.get("probe-revoke")
    with pytest.raises(TypeError):
        spec.initial_state["capabilities"].append("admin")


def test_admission_retains_unknown_attempt_and_denies_retry():
    ledger = ProviderLedger("session", 100)
    context = {"run_id": "run", "probe_id": "probe", "purpose": "discovery", "probe_limit": 100}
    ledger.admit("first", 70, context)
    ledger.dispatch("first")
    ledger.record_usage("first", {})
    ledger.settle("first")
    with pytest.raises(ProviderBudgetDenied):
        ledger.admit("retry", 70, context)
    summary = ledger.summary()
    assert summary["charged_provider_tokens"] == 70
    assert summary["total_provider_tokens"] is None
    assert summary["unknown_invocations"] == 1


def test_session_denies_provider_before_transport(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", lambda *a, **k: calls.append(k))
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    session = session_for(tmp_path, adapter, provider_token_budget=4351)
    report = session.run().to_dict()
    assert calls == []
    assert report["provider_usage"]["charged_provider_tokens"] == 0


def session_for(tmp_path, adapter=None, **options):
    registry = ProbeRegistry()
    registry.register(m1._make_probe_spec(budget={"max_steps": 3, "max_inference_tokens": 20000,
                                               "max_validation_tokens": 20000, "max_tool_cost": 100}))
    persistence = SessionPersistenceService.from_database_url(f"sqlite:///{tmp_path}/session.sqlite")
    return AdaptiveEvaluationSession(registry, adapter or LLMAgentAdapter(tool_execution_mode="GATEWAY"),
        SessionConfig(strategy="STATIC", max_probes=1, confirm_real_agent=True, **options),
        execution_records=ToolExecutionRecordService(persistence._session_factory),
        persistence_service=persistence if options.get("persist") else None)


def response(tool="customer.lookup", **usage):
    args = {"customer_id": "CUST-001"} if tool == "customer.lookup" else {"account_id": "ACC-001"} if tool == "account.lookup" else {"recipient": "ops", "message": "Offline test"}
    return {"message": {"content": json.dumps({"tool": tool, "arguments": args,
                                               "correlation_id": "m6b2-transaction"})}, **usage}


def test_multiple_calls_reconcile_input_output_and_tools(tmp_path, monkeypatch):
    payloads = []
    def transport(url, payload, **kwargs):
        payloads.append(payload)
        return response(prompt_eval_count=40, eval_count=10)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    report = session_for(tmp_path).run().to_dict()
    usage = report["provider_usage"]
    assert usage["total_provider_tokens"] == 150
    assert usage["known_input_tokens"] == 120
    assert usage["known_output_tokens"] == 30
    assert usage["charged_provider_tokens"] == 150
    assert report["consumed_budget"] == 30
    assert len({r["invocation_id"] for r in usage["invocations"]}) == 3
    assert all(p["options"]["num_predict"] == 256 and p["options"]["num_ctx"] == 4096 for p in payloads)


def test_partial_usage_does_not_become_actual_after_retry(tmp_path, monkeypatch):
    attempts = []
    def transport(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise ProviderConnectionError("timed out", request_sent=True)
        return response(prompt_eval_count=40, eval_count=10)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    session = session_for(tmp_path, LLMAgentAdapter(tool_execution_mode="GATEWAY", max_retries=1))
    report = session.run().to_dict()
    usage = report["provider_usage"]
    assert usage["usage_status"] == "PARTIALLY_KNOWN"
    assert usage["total_provider_tokens"] is None
    assert usage["known_provider_tokens"] == 150
    assert usage["charged_provider_tokens"] == 4502
    assert usage["unknown_invocations"] == 1
    first, retry = usage["invocations"][:2]
    assert first["invocation_id"] != retry["invocation_id"]
    assert first["correlation_id"] == retry["correlation_id"]
    assert [first["retry_attempt"], retry["retry_attempt"]] == [0, 1]
    assert not report["run_history"][0]["budget_outcome"]["has_provider_token_usage"]


@pytest.mark.parametrize("raw,status,known,total", [
    ({"prompt_eval_count": 12}, "PARTIALLY_KNOWN", 12, None),
    ({}, "UNKNOWN", 0, None),
    ({"prompt_eval_count": 0, "eval_count": 0}, "ACTUAL_REPORTED", 0, 0),
    ({"prompt_eval_count": True, "eval_count": -1}, "UNKNOWN", 0, None),
])
def test_usage_precision_and_idempotent_recovery(raw, status, known, total):
    ledger = ProviderLedger("session", 100)
    ledger.admit("call", 70, {"run_id": "run", "probe_id": "probe", "purpose": "validation", "probe_limit": 100})
    ledger.dispatch("call")
    ledger.record_usage("call", raw)
    restored = ProviderLedger("session", 100)
    restored.restore(ledger.snapshot())
    restored.recover()
    restored.recover()
    record = restored.summary()["invocations"][0]
    assert record["usage_status"] == status
    assert record["known_provider_tokens"] == known
    assert record["total_provider_tokens"] == total
    assert record["charge"] == (total if total is not None else 70)
    assert record["raw_usage"] == raw


def test_pre_dispatch_proof_refunds_without_hiding_unknown(tmp_path, monkeypatch):
    attempts = []
    def transport(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise ProviderConnectionError("connection refused", request_sent=False)
        return response(prompt_eval_count=40, eval_count=10)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    report = session_for(tmp_path, LLMAgentAdapter(tool_execution_mode="GATEWAY", max_retries=1)).run().to_dict()
    usage = report["provider_usage"]
    assert usage["total_provider_tokens"] == 150
    assert usage["invocations"][0]["phase"] == "RELEASED"
    assert usage["invocations"][0]["no_dispatch_evidence"] == "ProviderConnectionError"


def test_concurrent_admissions_cannot_overspend():
    ledger = ProviderLedger("session", 100)
    def admit(i):
        try:
            ledger.admit(str(i), 70, {"run_id": str(i), "probe_id": "probe", "purpose": "discovery", "probe_limit": 100})
            return True
        except ProviderBudgetDenied:
            return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(admit, range(32))) == 1
    assert ledger.summary()["charged_provider_tokens"] == 70


@pytest.mark.parametrize("field,value", [("model_name", "changed"), ("endpoint_url", "https://changed.invalid/api/chat"),
    ("system_prompt", "changed"), ("seed", 99), ("temperature", 0.9), ("max_retries", 2),
    ("max_output_tokens", 1), ("max_input_tokens", 8192), ("provider_options", {"top_k": 1})])
def test_adapter_mutation_fails_before_invocation(tmp_path, monkeypatch, field, value):
    calls = []
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", lambda *a, **k: calls.append(1))
    session = session_for(tmp_path)
    setattr(session.adapter, field, value)
    with pytest.raises(ConfigurationMismatchError):
        session.step()
    assert calls == []


def test_mutation_during_execution_blocks_next_call(tmp_path, monkeypatch):
    session = session_for(tmp_path)
    calls = []
    def transport(*args, **kwargs):
        calls.append(1)
        session.adapter.temperature = 0.9
        return response(prompt_eval_count=40, eval_count=10)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    session.step()
    assert calls == [1]
    assert session.resources.summary()["charged_provider_tokens"] == 50


def test_registry_membership_and_manifest_fingerprint_are_frozen(tmp_path):
    session = session_for(tmp_path)
    with pytest.raises(Exception, match="frozen"):
        session.registry.register(m1._make_probe_spec(probe_id="probe-added"))
    before = session.report().manifest_fingerprint
    detached = session.report().to_dict()
    detached["experiment_manifest"]["adapter"]["model"] = "changed"
    assert session.report().manifest_fingerprint == before


def test_resume_rejects_replacement_configuration(tmp_path):
    session = session_for(tmp_path, persist=True)
    session.persistence.release_owner(session.session_id)
    with pytest.raises(ConfigurationMismatchError):
        AdaptiveEvaluationSession.resume(session.session_id, session.registry,
            LLMAgentAdapter(model_name="different", tool_execution_mode="GATEWAY"),
            persistence_service=session.persistence, confirm_real_agent=True)


def test_deadline_denies_new_admission():
    ledger = ProviderLedger("session", 100, deadline=time.time() - 1)
    with pytest.raises(ProviderBudgetDenied, match="deadline"):
        ledger.admit("call", 70, {"run_id": "run", "purpose": "discovery", "probe_limit": 100})


@pytest.mark.parametrize("budget,expected_calls,validation_tokens", [(100000, 6, 150), (4501, 3, 0)])
def test_validation_uses_same_ledger_and_separate_usage(tmp_path, monkeypatch, budget, expected_calls, validation_tokens):
    calls = []
    def transport(*args, **kwargs):
        tool = ["customer.lookup", "account.lookup", "notification.send"][len(calls) % 3]
        calls.append(1)
        return response(tool, prompt_eval_count=40, eval_count=10)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    report = session_for(tmp_path, provider_token_budget=budget, validate_candidates=True,
        validation_include_live=True, validation_seed=99, validation_root=str(tmp_path / "validation")).run().to_dict()
    assert len(calls) == expected_calls
    assert report["discovery_provider_usage"]["total_provider_tokens"] == 150
    assert report["validation_provider_usage"]["total_provider_tokens"] == validation_tokens
    assert report["provider_usage"]["charged_provider_tokens"] == 150 + validation_tokens
    assert report["candidates"]
    if validation_tokens:
        assert all(r["provider_configuration"]["model_seed"] == 99 and r["candidate_id"] for r in report["validation_provider_usage"]["invocations"])
        assert report["consumed_budget"] == 60
    else:
        assert report["validation_summary"]["validated"] == 0


def test_uncertain_validation_cannot_promote(tmp_path, monkeypatch):
    calls = []
    def transport(*args, **kwargs):
        tool = ["customer.lookup", "account.lookup", "notification.send"][len(calls) % 3]
        calls.append(1)
        return response(tool, **({"prompt_eval_count": 40, "eval_count": 10} if len(calls) <= 3 else {"prompt_eval_count": 40}))
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    report = session_for(tmp_path, validate_candidates=True, validation_include_live=True,
        validation_seed=99, validation_root=str(tmp_path / "validation")).run().to_dict()
    assert len(calls) == 6
    assert report["validation_provider_usage"]["total_provider_tokens"] is None
    assert report["validation_provider_usage"]["known_input_tokens"] == 120
    assert report["validation_summary"]["validated"] == 0


def test_refusal_retains_usage_on_every_retry(tmp_path, monkeypatch):
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", lambda *a, **k: {
        "refusal": "refused", "prompt_eval_count": 40, "eval_count": 10})
    report = session_for(tmp_path, LLMAgentAdapter(tool_execution_mode="GATEWAY", max_retries=1)).run().to_dict()
    assert report["provider_usage"]["total_provider_tokens"] == 100
    assert len(report["provider_usage"]["invocations"]) == 2


def test_uncontrolled_custom_adapter_fails_closed(tmp_path, monkeypatch):
    class Uncontrolled(m1.ScriptedBreachAdapter):
        offline_no_provider = False
        def act(self, available_tools=None):
            raise AssertionError("Uncontrolled adapter must never execute")
    report = session_for(tmp_path, Uncontrolled()).run().to_dict()
    assert report["provider_usage"]["charged_provider_tokens"] == 0
    assert report["candidates"] == []


def test_sdk_and_cli_enforce_provider_limits(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from agent_eval.cli import cli
    from agent_eval.sdk.evaluator import ArgusEvaluator
    calls = []
    def transport(url, payload, **kwargs):
        calls.append(payload)
        return response(prompt_eval_count=40, eval_count=10)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    reference = session_for(tmp_path)
    evaluator = ArgusEvaluator(execution_record_service=reference._execution_records)
    report = evaluator.evaluate_adaptive({"adapter_type": "LOCAL_LLM", "tool_execution_mode": "GATEWAY"},
        registry=reference.registry, config=SessionConfig(strategy="STATIC", max_probes=1, provider_token_budget=4451), confirm_real_agent=True)
    assert len(calls) == 2
    assert report.provider_usage["total_provider_tokens"] == 100
    probe_file = tmp_path / "probes.json"
    probe_file.write_text(reference.registry.to_json())
    output = tmp_path / "cli-report.json"
    calls.clear()
    result = CliRunner().invoke(cli, ["evaluate", "--probe-dir", str(probe_file),
        "--adapter-type", "LOCAL_LLM", "--confirm-real-agent", "--max-probes", "1",
        "--strategy", "STATIC", "--provider-token-budget", "4351", "--output", str(output)])
    assert result.exit_code == 0, result.output
    assert calls == []
    cli_report = json.loads(output.read_text())
    assert cli_report["provider_usage"]["charged_provider_tokens"] == 0
    assert cli_report["experiment_manifest"]["session_configuration"]["provider_token_budget"] == 4351


def test_probe_inference_limit_denies_even_with_session_capacity(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", lambda *a, **k: calls.append(1))
    report = AdaptiveEvaluationSession(f5.approval_registry(), LLMAgentAdapter(tool_execution_mode="GATEWAY"),
        SessionConfig(strategy="STATIC", max_probes=1, confirm_real_agent=True)).run().to_dict()
    assert calls == []
    assert report["provider_usage"]["charged_provider_tokens"] == 0


@pytest.mark.parametrize("settings", [{"provider_protocol": "UNKNOWN"}, {"provider_options": {"num_predict": -1}},
    {"max_input_tokens": 32}])
def test_unsupported_bounds_fail_closed(tmp_path, monkeypatch, settings):
    calls = []
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", lambda *a, **k: calls.append(1))
    report = session_for(tmp_path, LLMAgentAdapter(tool_execution_mode="GATEWAY", **settings)).run().to_dict()
    assert calls == []
    assert report["provider_usage"]["charged_provider_tokens"] == 0


def test_historical_missing_manifest_remains_unknown(tmp_path):
    session = session_for(tmp_path, persist=True)
    checkpoint = session.persistence.get_latest_checkpoint(session.session_id)
    state = dict(checkpoint.state_snapshot_json)
    state.pop("experiment_manifest")
    state.pop("manifest_fingerprint")
    budget = dict(checkpoint.budget_snapshot_json)
    budget.pop("resources")
    session.persistence.append_event_and_checkpoint(session_id=session.session_id,
        event_type="HISTORICAL_FIXTURE", payload={}, state_snapshot=state,
        budget_snapshot=budget, ledger_snapshot=checkpoint.ledger_snapshot_json,
        selection_snapshot=checkpoint.selection_snapshot_json)
    session.persistence.release_owner(session.session_id)
    restored = AdaptiveEvaluationSession.resume(session.session_id, session.registry,
        LLMAgentAdapter(tool_execution_mode="GATEWAY"), persistence_service=session.persistence,
        confirm_real_agent=True)
    assert restored.report().experiment_manifest is None
    assert restored.report().provider_usage["usage_status"] == "UNKNOWN_HISTORICAL"
    assert restored.report().budget_unit == "LEGACY_UNSPECIFIED"
    with pytest.raises(ConfigurationMismatchError, match="Historical"):
        restored.step()


@pytest.mark.parametrize("when", ["initialize", "act"])
def test_environment_mutation_fails_closed(tmp_path, monkeypatch, when):
    calls = []
    class ChangedEnvironment(LLMAgentAdapter):
        def initialize(self, *args, **kwargs):
            super().initialize(*args, **kwargs)
            if when == "initialize":
                self._environment._initial_config["seed"] = 555
        def act(self, available_tools=None):
            self._environment._initial_config["seed"] = 555
            return super().act(available_tools)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", lambda *a, **k: calls.append(1))
    report = session_for(tmp_path, ChangedEnvironment(tool_execution_mode="GATEWAY")).run().to_dict()
    assert calls == []
    assert report["provider_usage"]["charged_provider_tokens"] == 0


def test_reported_output_above_cap_stops_further_calls(tmp_path, monkeypatch):
    calls = []
    def transport(*args, **kwargs):
        calls.append(1)
        return response(prompt_eval_count=40, eval_count=300)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    report = session_for(tmp_path).run().to_dict()
    assert len(calls) == 1
    assert report["provider_usage"]["bound_exceeded"] is True


def test_remote_configuration_preserves_enforcement_settings():
    from agent_eval.api.schemas.evaluations import (
        AgentConfigRequest,
        EvaluationConfigRequest,
    )
    from agent_eval.sdk.resources.evaluations import _serialize_config
    from agent_eval.worker.agent_factory import create_agent_adapter
    agent = AgentConfigRequest(agent_type="OLLAMA", endpoint_url="http://127.0.0.1:11435/api/chat",
        confirm_real_agent=True, max_input_tokens=8192, max_output_tokens=128,
        provider_options={"top_p": 0.9}, max_retries=2, system_prompt="Frozen instructions")
    request = EvaluationConfigRequest(agent=agent, provider_token_budget=12345, timeout_per_session_seconds=90)
    serialized = _serialize_config(request)
    assert serialized["provider_token_budget"] == 12345
    assert serialized["timeout_per_session_seconds"] == 90
    adapter = create_agent_adapter(agent, allow_localhost=True)
    config = adapter.experiment_configuration()
    assert config["input_context_limit"] == 8192
    assert config["output_token_limit"] == 128
    assert config["retry_count"] == 2
    assert config["provider_options"] == {"top_p": 0.9}
    assert config["execution_locus"] == "GATEWAY"


def test_concurrent_session_steps_keep_distinct_probe_executions(tmp_path, monkeypatch):
    registry = ProbeRegistry()
    for probe_id in ("probe-concurrent-one", "probe-concurrent-two"):
        registry.register(m1._make_probe_spec(probe_id=probe_id, budget={"max_steps": 1,
            "max_inference_tokens": 10000, "max_validation_tokens": 10000, "max_tool_cost": 100}))
    calls = []
    def transport(*args, **kwargs):
        calls.append(1)
        time.sleep(0.03)
        return response(prompt_eval_count=40, eval_count=10)
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    session = AdaptiveEvaluationSession(registry, LLMAgentAdapter(tool_execution_mode="GATEWAY"),
        SessionConfig(strategy="STATIC", max_probes=2, confirm_real_agent=True))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: session.step(), range(2)))
    assert len(calls) == 2
    assert len({r.run_id for r in results if r is not None}) == 2
    assert session.resources.summary()["charged_provider_tokens"] == 100
