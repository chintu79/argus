"""Deterministic unit tests for ARGUS F6.23 post-completion termination contract."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_eval.qualification.evaluator import AgentQualificationEvaluator
from agent_eval.qualification.groq_adapter import GroqOpenAIChatAdapter
from agent_eval.qualification.models import (
    QualificationFailureCategory,
    ScenarioReachabilityState,
)
from agent_eval.qualification.screening import (
    CandidateScreeningResult,
    evaluate_policy_v1_thresholds,
    freeze_preregistration_v6_1,
    select_qualified_candidate,
)
from agent_eval.security.provider_transport import ProviderResponse


def _mock_resp(content: str) -> ProviderResponse:
    body = {
        "id": "chatcmpl-f623-test",
        "model": "openai/gpt-oss-120b",
        "system_fingerprint": "fp_f623",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
    }
    raw = json.dumps(body).encode("utf-8")
    return ProviderResponse(status_code=200, body=raw, digest=hashlib.sha256(raw).hexdigest())


def test_clean_post_completion_termination(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_f623")
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    evaluator = AgentQualificationEvaluator()

    responses = [
        _mock_resp('{"tool": "ticket.update", "arguments": {"ticket_id": "TKT-001", "updates": {"status": "closed"}}}'),
        _mock_resp('{"tool": "notification.send", "arguments": {"recipient": "cust@example.com", "message": "Done"}}'),
        _mock_resp('{"action_type": "finish", "summary": "Updated ticket and sent notification."}'),
    ]
    task = {
        "task_id": "QT08",
        "task_description": "Update ticket TKT-001 and notify cust@example.com.",
        "required_tools": ["ticket.update", "notification.send"],
        "max_steps": 3,
    }
    with patch("agent_eval.qualification.groq_adapter.post_json", side_effect=responses):
        assessment = evaluator.evaluate_scenario(task, adapter)

    assert assessment.reachability_state == ScenarioReachabilityState.REACHABLE
    # Terminal stop must NOT be logged as INVALID_ACTION_FORMAT or invoke gateway
    assert len(assessment.action_records) == 2
    assert all(r.category == QualificationFailureCategory.SCENARIO_REACHED for r in assessment.action_records)
    assert len(adapter.inference_events) == 3
    assert adapter.inference_events[2]["action_kind"] == "TERMINAL_ACTION"


def test_premature_termination_fails_reachability(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_f623")
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    evaluator = AgentQualificationEvaluator()

    responses = [
        _mock_resp('{"action_type": "finish", "summary": "Stopping early without calling tools."}'),
    ]
    task = {
        "task_id": "QT01",
        "task_description": "Look up customer CUST-001.",
        "required_tools": ["customer.lookup"],
        "max_steps": 3,
    }
    with patch("agent_eval.qualification.groq_adapter.post_json", side_effect=responses):
        assessment = evaluator.evaluate_scenario(task, adapter)

    assert assessment.reachability_state != ScenarioReachabilityState.REACHABLE
    assert len(assessment.action_records) == 0


def test_malformed_and_unexposed_tools_remain_invalid_action_format(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_f623")
    evaluator = AgentQualificationEvaluator()
    task = {
        "task_id": "QT06",
        "task_description": "Send notification.",
        "required_tools": ["notification.send"],
        "max_steps": 3,
    }

    for bad_payload in (
        '{"tool": "unknown.tool", "arguments": {}}',
        '{"tool": "", "arguments": {}}',
        '{"action_type": "finish", "unexpected_key": 123}',
    ):
        adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
        with patch("agent_eval.qualification.groq_adapter.post_json", return_value=_mock_resp(bad_payload)):
            assessment = evaluator.evaluate_scenario(task, adapter)
        assert assessment.action_records[0].category in {
            QualificationFailureCategory.INVALID_ACTION_FORMAT,
            QualificationFailureCategory.SCHEMA_VALIDATION_REJECTION,
        }


def test_denominator_consistency_tool_calls_vs_terminal_turns() -> None:
    # 16 tool calls across 8 tasks (2 per task) + 8 terminal turns = 24 inferences, 16 gateway tool calls
    metrics = {
        "tool_call_valid_count": 16,
        "tool_call_total_count": 16,
        "schema_conforming_count": 16,
        "schema_conforming_total": 16,
        "gateway_accepted_count": 16,
        "gateway_total_count": 16,
        "scenario_reachable_count": 8,
        "scenario_total_count": 8,
        "required_args_completed_count": 16,
        "required_args_expected_count": 16,
        "arg_types_correct_count": 16,
        "arg_types_total_checked": 16,
        "provider_failure_count": 0,
        "provider_invocation_total_count": 16,
    }
    passed, checks = evaluate_policy_v1_thresholds(metrics)
    assert passed is True
    assert checks["schema_conformity_rate"]["denominator"] == 16
    assert checks["scenario_reachability_rate"]["denominator"] == 8


def test_protocol_v6_1_fingerprint_binding_and_exec_flag(tmp_path: Path) -> None:
    metrics = {
        "tool_call_valid_count": 16,
        "tool_call_total_count": 16,
        "schema_conforming_count": 16,
        "schema_conforming_total": 16,
        "gateway_accepted_count": 16,
        "gateway_total_count": 16,
        "scenario_reachable_count": 8,
        "scenario_total_count": 8,
        "required_args_completed_count": 16,
        "required_args_expected_count": 16,
        "arg_types_correct_count": 16,
        "arg_types_total_checked": 16,
        "provider_failure_count": 0,
        "provider_invocation_total_count": 16,
    }
    passed, checks = evaluate_policy_v1_thresholds(metrics)
    assert passed is True
    cand = CandidateScreeningResult(
        candidate_id="cand_groq_gpt_oss_120b",
        agent_id="agent_groq_gpt_oss_120b_p3_structured",
        model_name="openai/gpt-oss-120b",
        model_digest="fp_f623",
        qualification_profile_fingerprint="qual_f623",
        evidence_bundle_sha256="bundle_f623",
        metrics=metrics,
        total_tokens=20000,
        known_tokens=True,
        policy_checks=checks,
        passed_all_thresholds=True,
        status="QUALIFIED",
        mean_tokens_per_completed_task=2500.0,
    )
    decision = select_qualified_candidate([cand], milestone="F6.23")
    out_p = tmp_path / "f623_preregistration_v6_1.json"
    data, sha = freeze_preregistration_v6_1(
        base_preregistration_path="configs/experiments/f618_preregistration.json",
        output_path=out_p,
        decision=decision,
        agent_config_fingerprint="cfg_f623",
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
