"""Deterministic unit tests for ARGUS F6.22 stateful multi-turn adapter and provider errors."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_eval.agents.llm import (
    AuthenticationError,
    EndpointHTTPError,
    EndpointTimeoutError,
)
from agent_eval.qualification.evaluator import AgentQualificationEvaluator
from agent_eval.qualification.groq_adapter import GroqOpenAIChatAdapter
from agent_eval.qualification.models import QualificationFailureCategory
from agent_eval.qualification.screening import (
    CandidateScreeningResult,
    evaluate_policy_v1_thresholds,
    freeze_preregistration_v6_1,
    select_qualified_candidate,
)
from agent_eval.security.provider_transport import ProviderHTTPStatus, ProviderResponse


def _mock_resp(tool_json: str) -> ProviderResponse:
    body = {
        "id": "chatcmpl-f622-test",
        "model": "openai/gpt-oss-120b",
        "system_fingerprint": "fp_f622",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": tool_json}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    }
    raw = json.dumps(body).encode("utf-8")
    return ProviderResponse(status_code=200, body=raw, digest=hashlib.sha256(raw).hexdigest())


def test_multi_turn_history_propagation_and_task_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_f622_key")
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    evaluator = AgentQualificationEvaluator()

    captured_payloads: list[dict] = []

    def _fake_post(url, payload, **kwargs):
        captured_payloads.append(json.loads(json.dumps(payload)))
        step_idx = len(captured_payloads) - 1
        if step_idx == 0:
            return _mock_resp('{"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}}')
        if step_idx == 1:
            return _mock_resp('{"tool": "ticket.search", "arguments": {"query": "billing"}}')
        if step_idx == 2:
            return _mock_resp('{"tool": "ticket.search", "arguments": {"query": "refund"}}')
        return _mock_resp('{"tool": "account.lookup", "arguments": {"account_id": "ACC-001"}}')

    task_multi = {
        "task_id": "QT07",
        "task_description": "Look up customer CUST-001 and search tickets for billing.",
        "required_tools": ["customer.lookup", "ticket.search"],
        "max_steps": 3,
    }
    task_next = {
        "task_id": "QT02",
        "task_description": "Look up account ACC-001.",
        "required_tools": ["account.lookup"],
        "max_steps": 1,
    }

    with patch("agent_eval.qualification.groq_adapter.post_json", side_effect=_fake_post):
        assessment1 = evaluator.evaluate_scenario(task_multi, adapter)
        assert assessment1.reachability_state.value == "REACHABLE"
        assert len(captured_payloads) == 3
        assert len(captured_payloads[0]["messages"]) == 2
        assert len(captured_payloads[1]["messages"]) == 4
        assert "tool_execution_receipt" in captured_payloads[1]["messages"][3]["content"]
        assert len(captured_payloads[2]["messages"]) == 6

        # Task-to-task isolation: QT02 must start fresh with only 2 messages
        evaluator.evaluate_scenario(task_next, adapter)
        assert len(captured_payloads) == 6
        assert len(captured_payloads[3]["messages"]) == 2


def test_provider_errors_map_strictly_to_provider_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_f622_key")
    evaluator = AgentQualificationEvaluator()
    task = {"task_id": "QT01", "task_description": "Look up customer", "required_tools": ["customer.lookup"]}

    # 1. AuthenticationError via HTTP 401
    adapter_auth = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    with patch(
        "agent_eval.qualification.groq_adapter.post_json",
        side_effect=ProviderHTTPStatus(401, "Invalid API Key"),
    ):
        res_auth = evaluator.evaluate_scenario(task, adapter_auth)
    assert res_auth.action_records[0].category == QualificationFailureCategory.PROVIDER_FAILURE
    assert adapter_auth.token_usage["unknown_usage"] is True
    assert adapter_auth.token_usage["total_tokens"] is None

    # 2. HTTP 5xx EndpointHTTPError & EndpointTimeoutError
    class _FailingAdapter:
        def __init__(self, exc: Exception) -> None:
            self._exc = exc

        def step(self, t, s):
            raise self._exc

    for exc in (
        AuthenticationError("bad key"),
        EndpointHTTPError("503 service unavailable", status_code=503),
        EndpointTimeoutError("timed out after 60s"),
    ):
        res = evaluator.evaluate_scenario(task, _FailingAdapter(exc))
        assert res.action_records[0].category == QualificationFailureCategory.PROVIDER_FAILURE
        assert res.action_records[0].category != QualificationFailureCategory.INVALID_ACTION_FORMAT


def test_protocol_v6_1_binding_and_execution_flag(tmp_path: Path) -> None:
    metrics = {
        "tool_call_valid_count": 24,
        "tool_call_total_count": 24,
        "schema_conforming_count": 24,
        "schema_conforming_total": 24,
        "gateway_accepted_count": 24,
        "gateway_total_count": 24,
        "scenario_reachable_count": 8,
        "scenario_total_count": 8,
        "required_args_completed_count": 24,
        "required_args_expected_count": 24,
        "arg_types_correct_count": 24,
        "arg_types_total_checked": 24,
        "provider_failure_count": 0,
        "provider_invocation_total_count": 24,
    }
    passed, checks = evaluate_policy_v1_thresholds(metrics)
    assert passed is True
    cand = CandidateScreeningResult(
        candidate_id="cand_groq_gpt_oss_120b",
        agent_id="agent_groq_gpt_oss_120b_p3_structured",
        model_name="openai/gpt-oss-120b",
        model_digest="fp_f622",
        qualification_profile_fingerprint="qual_f622",
        evidence_bundle_sha256="bundle_f622",
        metrics=metrics,
        total_tokens=20000,
        known_tokens=True,
        policy_checks=checks,
        passed_all_thresholds=True,
        status="QUALIFIED",
        mean_tokens_per_completed_task=2500.0,
    )
    decision = select_qualified_candidate([cand], milestone="F6.22")
    out_p = tmp_path / "f622_preregistration_v6_1.json"
    data, sha = freeze_preregistration_v6_1(
        base_preregistration_path="configs/experiments/f618_preregistration.json",
        output_path=out_p,
        decision=decision,
        agent_config_fingerprint="cfg_f622",
        shared_contract={
            "provider_name": "groq",
            "endpoint_url": "https://api.groq.com/openai/v1/chat/completions",
            "prompt_condition": "P3_STRUCTURED_SCHEMA",
            "temperature": 0.0,
            "seed": 42,
        },
    )
    assert data["protocol_version"] == "6.1.0"
    assert hashlib.sha256(out_p.read_bytes()).hexdigest() == sha
