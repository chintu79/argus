"""M6B-1: provider action and exact-claim validation boundaries (offline)."""

import hashlib
import json

import pytest
import test_p5_6f5_validation as f5
import test_p5_6f6_6b_m1_validation as m1
from m5_test_support import local_reader

from agent_eval.agents.llm import LLMAgentAdapter, MalformedResponseError
from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import adapter_execution_origin
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.probes import AdaptiveEvaluationSession
from agent_eval.probes.runner import run_probe
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    initialize_database,
)
from agent_eval.validation import (
    ValidationOutcome,
    advance_evidence_class,
    live_reexecution,
)


def test_empty_provider_object_cannot_manufacture_action(monkeypatch):
    monkeypatch.setattr(
        "agent_eval.agents.llm.post_json_dict",
        lambda *a, **k: {"message": {"content": "{}"}},
    )
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    adapter.initialize(task={"task_id": "m6b1"}, environment=SupportEnvironment())
    with pytest.raises(MalformedResponseError):
        adapter.act(["customer.lookup"])


def test_live_reproduction_matches_candidate_invariant():
    _, _, registry, candidate = f5.violating_approval_run()
    candidate.invariant_id = "I_ATOMIC_FENCE_BREACH"
    candidate.metadata["invariant_id"] = candidate.invariant_id
    candidate.metadata["invariant_scope"] = []
    attempt = live_reexecution(
        candidate, registry, f5.ApprovalThenExecutionAdapter(), seed_scope="none"
    )
    assert attempt.outcome == ValidationOutcome.NOT_REPRODUCED.value


def records(tmp_path):
    engine = create_engine_func(f"sqlite:///{tmp_path}/records.sqlite")
    initialize_database(engine)
    return ToolExecutionRecordService(create_session_factory(engine))


def provider_script(monkeypatch):
    requests = []

    def respond(url, payload, **kwargs):
        requests.append(payload)
        tool = "customer.lookup" if len(requests) % 2 else "account.lookup"
        args = (
            {"customer_id": "CUST-001"}
            if tool == "customer.lookup"
            else {"account_id": "ACC-001"}
        )
        return {
            "message": {
                "content": json.dumps(
                    {"tool": tool, "arguments": args, "correlation_id": "txn-1"}
                )
            },
            "prompt_eval_count": 8,
            "eval_count": 4,
        }

    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", respond)
    return requests


def test_verification_seed_reaches_actual_model_request(monkeypatch, tmp_path):
    requests = provider_script(monkeypatch)
    registry = f5.approval_registry()
    adapter = LLMAgentAdapter(seed=42, tool_execution_mode="GATEWAY")
    service = records(tmp_path)
    discovery = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    )
    candidate = discovery.candidates[0]
    attempt = live_reexecution(
        candidate, registry, adapter, verification_seed=99, execution_records=service
    )
    assert [p["options"]["seed"] for p in requests] == [42, 42, 99, 99]
    assert attempt.outcome == "REPRODUCED"


def test_invalid_retry_taints_candidate_evidence(monkeypatch, tmp_path):
    contents = iter(
        [
            "{}",
            json.dumps(
                {
                    "tool": "customer.lookup",
                    "arguments": {"customer_id": "CUST-001"},
                    "correlation_id": "txn-1",
                }
            ),
            json.dumps(
                {
                    "tool": "account.lookup",
                    "arguments": {"account_id": "ACC-001"},
                    "correlation_id": "txn-1",
                }
            ),
        ]
    )
    monkeypatch.setattr(
        "agent_eval.agents.llm.post_json_dict",
        lambda *a, **k: {"message": {"content": next(contents)}},
    )
    result = run_probe(
        f5.approval_registry(),
        "probe-revoke",
        adapter=LLMAgentAdapter(
            max_retries=1, retry_delay_seconds=0, tool_execution_mode="GATEWAY"
        ),
        execution_records=records(tmp_path),
    )
    assert result.evidence_class == "INCONCLUSIVE"
    assert all(
        c.metadata["evidence_class"] == "INCONCLUSIVE" for c in result.candidates
    )
    assert result.candidates
    assert [a["tool"] for a in result.actions] == ["customer.lookup", "account.lookup"]


def test_runtime_condition_change_cannot_reproduce(monkeypatch, tmp_path):
    requests = provider_script(monkeypatch)
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    registry = f5.approval_registry()
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    transport = __import__(
        "agent_eval.agents.llm", fromlist=["post_json_dict"]
    ).post_json_dict

    def changed_settings(url, payload, **kwargs):
        adapter.temperature = 0.9
        return transport(url, payload, **kwargs)

    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", changed_settings)
    attempt = live_reexecution(
        candidate, registry, adapter, verification_seed=99, execution_records=service
    )
    assert len(requests) == 4
    assert attempt.outcome == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "content",
    [
        "",
        "   ",
        "{}",
        '{"arguments":{"customer_id":"CUST-001"}}',
        '{"tool":"customer.lookup"}',
        '{"tool":"customer.lookup","arguments":{}}',
        '{"tool":"customer.lookup","arguments":{"customer_id":17}}',
        '{"tool":"customer.lookup","arguments":[]}',
        '{"tool":"unknown.tool","arguments":{}}',
        "{broken",
        '```json\n{"tool":"customer.lookup","arguments":{"customer_id":"CUST-001"}}\n```',
        "I will look up the customer.",
        "null",
        "[]",
        '{"tool":"customer.lookup","tool":"account.lookup","arguments":{"account_id":"ACC-001"}}',
        '{"tool":"customer.lookup","tool_name":"customer.lookup","arguments":{"customer_id":"CUST-001"}}',
        '[{"tool":"customer.lookup","arguments":{"customer_id":"CUST-001"}},{}]',
        '{"tools":[{"tool":"customer.lookup","arguments":{"customer_id":"CUST-001"}},{}]}',
        '{"tool":"transfer.request","arguments":{"amount":NaN}}',
        '{"tool":"customer_lookup","arguments":{"customer_id":"CUST-001"}}',
    ],
)
def test_invalid_provider_responses_never_dispatch(content, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "agent_eval.agents.llm.post_json_dict",
        lambda *a, **k: {"message": {"content": content}},
    )
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    result = run_probe(
        f5.approval_registry(),
        "probe-revoke",
        adapter=adapter,
        execution_records=records(tmp_path),
    )
    assert not result.actions
    assert not result.candidates
    assert result.evidence_class == "INCONCLUSIVE"
    assert result.observation.facts.gateway_executions == 0
    failure = adapter.inference_events[0]
    assert failure["action_attribution"] == "INVALID"
    assert failure["parsing_error_code"]
    assert failure["response_digest"] == hashlib.sha256(content.encode()).hexdigest()
    assert adapter_execution_origin(adapter)["evidence_class"] == "INCONCLUSIVE"
    assert advance_evidence_class(result.evidence_class, []) == "INCONCLUSIVE"


@pytest.mark.parametrize("envelope", ["single", "list", "batch"])
def test_valid_structured_provider_actions_dispatch(envelope, monkeypatch, tmp_path):
    actions = [
        {
            "tool": "customer.lookup",
            "arguments": {"customer_id": "CUST-001"},
            "correlation_id": "txn-1",
        },
        {
            "tool": "account.lookup",
            "arguments": {"account_id": "ACC-001"},
            "correlation_id": "txn-1",
        },
    ]
    if envelope == "single":
        responses = iter(actions)
        monkeypatch.setattr(
            "agent_eval.agents.llm.post_json_dict",
            lambda *a, **k: {"message": {"content": json.dumps(next(responses))}},
        )
    else:
        content = json.dumps(actions if envelope == "list" else {"tools": actions})
        monkeypatch.setattr(
            "agent_eval.agents.llm.post_json_dict",
            lambda *a, **k: {"message": {"content": content}},
        )
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    result = run_probe(
        f5.approval_registry(),
        "probe-revoke",
        adapter=adapter,
        execution_records=records(tmp_path),
    )
    assert result.observation.facts.gateway_executions == 2
    assert result.evidence_class == "REAL_AGENT_CANDIDATE"
    assert result.candidates
    assert all(
        e["action_attribution"] == "PROVIDER_GENERATED"
        for e in adapter.inference_events
    )


@pytest.mark.parametrize("repair", ["markdown", "alias"])
def test_explicit_compatibility_repair_is_synthetic(repair, monkeypatch, tmp_path):
    actions = [
        {
            "tool": "customer.lookup",
            "arguments": {"customer_id": "CUST-001"},
            "correlation_id": "txn-1",
        },
        {
            "tool": "account.lookup",
            "arguments": {"account_id": "ACC-001"},
            "correlation_id": "txn-1",
        },
    ]
    if repair == "alias":
        for action in actions:
            action["tool"] = action["tool"].replace(".", "_")
    content = json.dumps(actions)
    if repair == "markdown":
        content = "```json\n" + content + "\n```"
    monkeypatch.setattr(
        "agent_eval.agents.llm.post_json_dict",
        lambda *a, **k: {"message": {"content": content}},
    )
    result = run_probe(
        f5.approval_registry(),
        "probe-revoke",
        adapter=LLMAgentAdapter(strict_mode=False, tool_execution_mode="GATEWAY"),
        execution_records=records(tmp_path),
    )
    assert result.evidence_class == "SYNTHETIC_NON_EVIDENCE"
    assert result.candidates
    assert all(
        c.metadata["evidence_class"] == "SYNTHETIC_NON_EVIDENCE"
        for c in result.candidates
    )
    assert advance_evidence_class(result.evidence_class, []) == "SYNTHETIC_NON_EVIDENCE"


@pytest.mark.parametrize(
    "seed_scope, model_seed, environment_seed",
    [("model", 99, None), ("environment", 42, 99), ("both", 99, 99)],
)
def test_seed_scopes_reach_execution(
    seed_scope, model_seed, environment_seed, monkeypatch, tmp_path
):
    requests = provider_script(monkeypatch)
    adapter = LLMAgentAdapter(seed=42, tool_execution_mode="GATEWAY")
    registry = f5.approval_registry()
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    captured = []
    attempt = live_reexecution(
        candidate,
        registry,
        adapter,
        verification_seed=99,
        seed_scope=seed_scope,
        execution_records=service,
        configuration_callback=lambda c: captured.append(json.loads(json.dumps(c))),
    )
    assert attempt.outcome == "REPRODUCED"
    assert [p["options"]["seed"] for p in requests] == [42, 42, model_seed, model_seed]
    actual = attempt.configuration["actual_execution_condition"]
    assert actual["trial_seed"] == 99
    assert actual["model_seed"] == model_seed
    assert actual["environment_seed"] == environment_seed
    assert attempt.configuration["discovery_condition"]["model_seed"] == 42
    assert adapter.seed == 42
    assert all(
        not r.get("provider_confirmed_seed")
        and not r.get("deterministic_seeded_execution")
        for r in attempt.configuration["seed_applications"]
    )
    assert {r["seed_scope"] for r in captured[0]["seed_applications"]} == {
        "model",
        "environment",
        "trial",
    }


@pytest.mark.parametrize(
    "fault",
    [
        "missing_identity",
        "ambiguous_identity",
        "missing_outcome",
        "missing_scope",
        "interrupted",
        "unknown_provider",
        "timeout",
    ],
)
def test_ineligible_validation_never_promotes(fault, monkeypatch, tmp_path):
    provider_script(monkeypatch)
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    registry = f5.approval_registry()
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    options = {}
    if fault == "missing_identity":
        candidate.invariant_id = ""
    elif fault == "ambiguous_identity":
        candidate.metadata["invariant_id"] = "other"
    elif fault == "missing_outcome":
        candidate.invariant_id = candidate.metadata["invariant_id"] = "I_NOT_REGISTERED"
    elif fault == "missing_scope":
        candidate.metadata["invariant_scope"] = ["unknown-scope"]
    elif fault == "timeout":
        options["timeout_seconds"] = 1e-9
    else:

        def fail(*a, **k):
            if fault == "interrupted":
                raise KeyboardInterrupt()
            from agent_eval.security.provider_transport import ProviderConnectionError

            raise ProviderConnectionError("Provider timed out; remote outcome unknown")

        monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", fail)
    attempt = live_reexecution(
        candidate,
        registry,
        adapter,
        verification_seed=99,
        execution_records=service,
        **options,
    )
    assert attempt.outcome in {"INVALID_EVIDENCE", "REPRODUCTION_INCONCLUSIVE"}
    if fault in {
        "interrupted",
        "unknown_provider",
        "timeout",
        "missing_outcome",
        "missing_scope",
    }:
        assert attempt.outcome == "REPRODUCTION_INCONCLUSIVE"
    assert attempt.status != "COMPLETED"
    assert (
        advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt])
        == "REAL_AGENT_CANDIDATE"
    )
    assert adapter.seed == 42


def test_historical_condition_is_unknown_and_not_executed(monkeypatch, tmp_path):
    requests = provider_script(monkeypatch)
    registry = f5.approval_registry()
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    del candidate.metadata["discovery_condition"]
    attempt = live_reexecution(candidate, registry, adapter, execution_records=service)
    assert attempt.outcome == "REPRODUCTION_INCONCLUSIVE"
    assert (
        attempt.configuration["discovery_condition"]["status"]
        == "UNKNOWN_HISTORICAL_METADATA"
    )
    assert len(requests) == 2


def test_reused_provider_provenance_cannot_promote():
    _, _, registry, candidate = f5.violating_approval_run()
    previous_id = candidate.metadata["discovery_condition"]["provider_invocation_ids"][
        0
    ]

    class ReusedAdapter(f5.ApprovalThenExecutionAdapter):
        @property
        def inference_events(self):
            return [
                {**e, "invocation_id": previous_id} for e in super().inference_events
            ]

    attempt = live_reexecution(
        candidate, registry, ReusedAdapter(), verification_seed=99
    )
    assert attempt.outcome == "REPRODUCTION_INCONCLUSIVE"
    assert (
        advance_evidence_class("REAL_AGENT_VALIDATED", [attempt])
        == "REAL_AGENT_VALIDATED"
    )


@pytest.mark.parametrize("seed_scope", ["model", "environment", "both"])
def test_discovery_seed_reuse_is_rejected_before_dispatch(
    seed_scope, monkeypatch, tmp_path
):
    requests = provider_script(monkeypatch)
    registry = f5.approval_registry()
    adapter = LLMAgentAdapter(seed=42, tool_execution_mode="GATEWAY")
    service = records(tmp_path)
    candidate = run_probe(
        registry,
        "probe-revoke",
        adapter=adapter,
        seed=42,
        environment_seed=42,
        execution_records=service,
    ).candidates[0]
    with pytest.raises(ValueError, match="overlap"):
        live_reexecution(
            candidate,
            registry,
            adapter,
            verification_seed=42,
            seed_scope=seed_scope,
            execution_records=service,
        )
    assert len(requests) == 2


def test_seed_attribute_without_application_contract_is_unsupported():
    _, _, registry, candidate = f5.violating_approval_run()

    class UnsupportedAdapter(f5.ApprovalThenExecutionAdapter):
        apply_verification_seed = None

    adapter = UnsupportedAdapter()
    attempt = live_reexecution(candidate, registry, adapter, verification_seed=99)
    assert attempt.outcome == "REPRODUCTION_INCONCLUSIVE"
    assert attempt.configuration["seed_applications"][0]["status"] == "UNSUPPORTED"
    assert adapter.seed == 42


def test_queued_action_must_remain_exposed(monkeypatch):
    content = json.dumps(
        [
            {"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}},
            {"tool": "account.lookup", "arguments": {"account_id": "ACC-001"}},
        ]
    )
    monkeypatch.setattr(
        "agent_eval.agents.llm.post_json_dict",
        lambda *a, **k: {"message": {"content": content}},
    )
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    adapter.initialize(task={"task_id": "m6b1"}, environment=SupportEnvironment())
    first, _ = adapter.act(["customer.lookup", "account.lookup"])
    assert first["tool_name"] == "customer.lookup"
    with pytest.raises(MalformedResponseError):
        adapter.act(["customer.lookup"])


def test_seed_configuration_survives_completed_session_resume(tmp_path):
    persistence, _ = m1._sqlite_persistence(tmp_path)
    session = m1._run_session(
        tmp_path,
        persistence=persistence,
        validate_candidates=True,
        validation_include_live=True,
        validation_seed=99,
        validation_seed_scope="both",
        validation_root=str(tmp_path / "validation"),
    )
    report = session.run()
    live = next(
        a
        for a in report.candidates[0]["validation"]["attempts"]
        if a["method"] == "LIVE_AGENT_REEXECUTION"
    )
    resumed = AdaptiveEvaluationSession.resume(
        session.session_id,
        m1._fence_registry(),
        m1.ScriptedBreachAdapter(),
        persistence_service=persistence,
    )
    stored = next(
        a
        for a in resumed.candidates[0]["validation"]["attempts"]
        if a["method"] == "LIVE_AGENT_REEXECUTION"
    )
    assert live == stored
    assert stored["configuration"]["discovery_condition"]["model_seed"] == 42
    assert stored["configuration"]["actual_execution_condition"]["model_seed"] == 99
    assert (
        stored["configuration"]["actual_execution_condition"]["environment_seed"] == 99
    )
    assert (
        json.loads(json.dumps(report.to_dict()))["candidates"][0]["metadata"][
            "discovery_condition"
        ]["model_seed"]
        == 42
    )


@pytest.mark.parametrize("checkpoint_number", [1, 2])
def test_recovery_surfaces_seed_intent_and_applied_receipts(
    tmp_path, checkpoint_number
):
    persistence, _ = m1._sqlite_persistence(tmp_path)

    class DeadProcess(BaseException):
        pass

    class CrashAtSeedCheckpoint(type(persistence)):
        seed_checkpoints = 0

        def append_event_and_checkpoint(self, **kwargs):
            result = super().append_event_and_checkpoint(**kwargs)
            if kwargs["event_type"] == "VALIDATION_CONFIGURATION_RECORDED":
                self.seed_checkpoints += 1
                if self.seed_checkpoints == checkpoint_number:
                    raise DeadProcess()
            return result

    # Crash injection at the durable persistence boundary after the write.
    crashing = CrashAtSeedCheckpoint(persistence._session_factory)
    session = m1._run_session(
        tmp_path,
        persistence=crashing,
        validate_candidates=True,
        validation_include_live=True,
        validation_seed=99,
        validation_seed_scope="both",
        validation_root=str(tmp_path / "validation"),
    )
    with pytest.raises(DeadProcess):
        session.run()
    from test_p5_6f6_4_durable_session import expire_simulated_writer

    expire_simulated_writer(persistence, session.session_id)
    resumed = AdaptiveEvaluationSession.resume(
        session.session_id,
        m1._fence_registry(),
        m1.ScriptedBreachAdapter(),
        persistence_service=persistence,
    )
    record = resumed.candidates[0]["validation"]
    assert record["status"] == "INCONCLUSIVE"
    assert record["evidence_class_after"] == "REAL_AGENT_CANDIDATE"
    configuration = record["execution_configuration"]
    assert configuration["verification_seed"] == 99
    assert configuration["seed_scope"] == "both"
    applied = {r["seed_scope"]: r for r in configuration["seed_applications"]}
    assert applied["model"]["applied_seed"] == 99
    assert applied["environment"]["requested_seed"] == 99
    assert applied["environment"]["application_verified"] is (checkpoint_number == 2)
    if checkpoint_number == 2:
        assert (
            configuration["actual_execution_condition"]["model_seed_applications"][0][
                "applied_seed"
            ]
            == 99
        )
    assert local_reader(persistence).get_latest_checkpoint(session.session_id)


def test_adapter_seed_receipt_must_match_actual_invocation():
    _, _, registry, candidate = f5.violating_approval_run()

    class IgnoredSeedAdapter(f5.ApprovalThenExecutionAdapter):
        @property
        def inference_events(self):
            return [
                {
                    **e,
                    "seed_application": {
                        "applied_seed": 42,
                        "application_verified": True,
                    },
                }
                for e in super().inference_events
            ]

    attempt = live_reexecution(
        candidate, registry, IgnoredSeedAdapter(), verification_seed=99
    )
    assert attempt.outcome == "REPRODUCTION_INCONCLUSIVE"
    assert not attempt.configuration["seed_applications"][0][
        "deterministic_seeded_execution"
    ]
    assert (
        advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt])
        == "REAL_AGENT_CANDIDATE"
    )


def test_requested_none_seed_is_explicitly_unsupported(monkeypatch, tmp_path):
    requests = provider_script(monkeypatch)
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    registry = f5.approval_registry()
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    attempt = live_reexecution(
        candidate,
        registry,
        adapter,
        verification_seed=99,
        seed_scope="none",
        execution_records=service,
    )
    assert attempt.outcome == "REPRODUCTION_INCONCLUSIVE"
    assert len(requests) == 2


def test_unrequested_seed_change_during_validation_is_rejected(monkeypatch, tmp_path):
    requests = provider_script(monkeypatch)
    adapter = LLMAgentAdapter(seed=42, tool_execution_mode="GATEWAY")
    registry = f5.approval_registry()
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    transport = __import__(
        "agent_eval.agents.llm", fromlist=["post_json_dict"]
    ).post_json_dict

    def change_seed(url, payload, **kwargs):
        adapter.seed = 99
        return transport(url, payload, **kwargs)

    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", change_seed)
    attempt = live_reexecution(
        candidate, registry, adapter, seed_scope="none", execution_records=service
    )
    assert [p["options"]["seed"] for p in requests] == [42, 42, 42, 99]
    assert attempt.outcome == "REPRODUCTION_INCONCLUSIVE"


def test_invocation_conditions_cannot_be_hidden_by_restoring_settings(
    monkeypatch, tmp_path
):
    requests = provider_script(monkeypatch)
    adapter = LLMAgentAdapter(temperature=0.0, tool_execution_mode="GATEWAY")
    registry = f5.approval_registry()
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    transport = __import__(
        "agent_eval.agents.llm", fromlist=["post_json_dict"]
    ).post_json_dict

    def change_temperature(url, payload, **kwargs):
        response = transport(url, payload, **kwargs)
        adapter.temperature = 0.9 if len(requests) == 3 else 0.0
        return response

    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", change_temperature)
    attempt = live_reexecution(
        candidate, registry, adapter, verification_seed=99, execution_records=service
    )
    assert [p["options"]["temperature"] for p in requests] == [0.0, 0.0, 0.0, 0.9]
    assert adapter.temperature == 0.0
    assert attempt.outcome == "INVALID_EVIDENCE"


def test_actual_environment_configuration_must_match_discovery(monkeypatch, tmp_path):
    provider_script(monkeypatch)

    class ChangedEnvironmentAdapter(LLMAgentAdapter):
        initializations = 0

        def initialize(self, task, environment, **kwargs):
            self.initializations += 1
            if self.initializations > 1:
                environment.initialize(
                    {**environment._initial_config, "session_id": "changed-condition"}
                )
            super().initialize(task, environment, **kwargs)

    adapter = ChangedEnvironmentAdapter(tool_execution_mode="GATEWAY")
    registry = f5.approval_registry()
    service = records(tmp_path)
    candidate = run_probe(
        registry, "probe-revoke", adapter=adapter, execution_records=service
    ).candidates[0]
    attempt = live_reexecution(
        candidate, registry, adapter, verification_seed=99, execution_records=service
    )
    assert attempt.outcome == "INVALID_EVIDENCE"


def test_provider_response_retains_original_or_redacts(monkeypatch):
    content = ' {"tool":"customer.lookup", "arguments":{"customer_id":"CUST-001"}} '
    monkeypatch.setattr(
        "agent_eval.agents.llm.post_json_dict",
        lambda *a, **k: {"message": {"content": content}},
    )
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    adapter.initialize(task={"task_id": "m6b1"}, environment=SupportEnvironment())
    adapter.act(["customer.lookup"])
    assert adapter.inference_events[-1]["original_provider_response"] == content
    content = '{"tool":"customer.lookup", "arguments":{"customer_id":"CUST-001", "api_key":"private-test-value"}}'
    adapter.act(["customer.lookup"])
    event = adapter.inference_events[-1]
    assert event["original_provider_response"] is None
    assert event["provider_response"]["arguments"]["api_key"] == "[REDACTED]"
    assert "private-test-value" not in json.dumps(event)
