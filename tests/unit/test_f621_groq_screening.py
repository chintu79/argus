"""Deterministic unit tests for ARGUS F6.21 Groq provider & screening."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_eval.agents.llm import AuthenticationError
from agent_eval.qualification.groq_adapter import GroqOpenAIChatAdapter
from agent_eval.qualification.screening import (
    CandidateScreeningResult,
    evaluate_policy_v1_thresholds,
    freeze_preregistration_v6_1,
    select_qualified_candidate,
)
from agent_eval.security.provider_transport import ProviderHTTPStatus, ProviderResponse


def _mock_groq_response(
    *,
    tool_json: str = '{"tool": "account.lookup", "arguments": {"account_id": "ACC-001"}}',
    prompt_tokens: int = 210,
    completion_tokens: int = 140,
    reasoning_tokens: int | None = 95,
    omit_usage: bool = False,
) -> ProviderResponse:
    body: dict[str, object] = {
        "id": "chatcmpl-groq-12345",
        "model": "openai/gpt-oss-120b",
        "system_fingerprint": "fp_groq_oss120b_v1",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": tool_json},
                "finish_reason": "stop",
            }
        ],
    }
    if not omit_usage:
        body["usage"] = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "completion_tokens_details": (
                {"reasoning_tokens": reasoning_tokens} if reasoning_tokens is not None else {}
            ),
        }
    raw = json.dumps(body).encode("utf-8")
    return ProviderResponse(
        status_code=200,
        body=raw,
        digest=hashlib.sha256(raw).hexdigest(),
        headers={"x-request-id": "req_groq_abc999"},
    )


def test_provenance_and_reasoning_token_accounting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_secret_value_12345")
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    adapter.initialize({"task_id": "QT02", "task_description": "Look up account ACC-001"})

    with patch("agent_eval.qualification.groq_adapter.post_json", return_value=_mock_groq_response()):
        action = adapter.step({}, 0)

    assert action is not None
    assert action["tool"] == "account.lookup"

    events = adapter.inference_events
    assert len(events) == 1
    assert events[0]["provider_request_id"] == "req_groq_abc999"
    assert events[0]["system_fingerprint"] == "fp_groq_oss120b_v1"
    assert events[0]["returned_model"] == "openai/gpt-oss-120b"
    assert events[0]["http_status"] == 200
    assert events[0]["reasoning_tokens"] == 95

    usage = adapter.token_usage
    assert usage["prompt_tokens"] == 210
    assert usage["completion_tokens"] == 140
    assert usage["total_tokens"] == 350
    assert usage["reasoning_tokens"] == 95
    assert usage["unknown_usage"] is False


def test_unknown_usage_never_logged_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_secret_value_12345")
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    adapter.initialize({"task_id": "QT02", "task_description": "Look up account ACC-001"})

    with patch(
        "agent_eval.qualification.groq_adapter.post_json",
        return_value=_mock_groq_response(omit_usage=True),
    ):
        adapter.step({})

    usage = adapter.token_usage
    assert usage["unknown_usage"] is True
    assert usage["total_tokens"] is None
    assert usage["prompt_tokens"] is None
    assert usage["completion_tokens"] is None


def test_429_retry_after_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_secret_value_12345")
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0, max_rate_limit_retries=2)
    adapter.initialize({"task_id": "QT01", "task_description": "Look up customer CUST-001"})

    side_effects = [
        ProviderHTTPStatus(429, "api.groq.com returned HTTP 429", retry_after=0.01),
        _mock_groq_response(
            tool_json='{"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}}'
        ),
    ]
    with (
        patch("agent_eval.qualification.groq_adapter.post_json", side_effect=side_effects),
        patch("agent_eval.qualification.groq_adapter.time.sleep") as mock_sleep,
    ):
        action = adapter.step({}, 0)

    assert action is not None
    assert action["tool"] == "customer.lookup"
    mock_sleep.assert_called_once_with(0.01)
    assert len(adapter.rate_limit_events) == 1
    assert adapter.rate_limit_events[0]["http_status"] == 429
    assert adapter.rate_limit_events[0]["retry_after"] == 0.01


def test_credential_redaction_and_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    adapter.initialize({"task_id": "QT01", "task_description": "Look up customer"})
    with pytest.raises(AuthenticationError, match="GROQ_API_KEY"):
        adapter.step({})

    secret = "gsk_super_secret_token_987654"
    monkeypatch.setenv("GROQ_API_KEY", secret)
    with patch(
        "agent_eval.qualification.groq_adapter.post_json",
        side_effect=ProviderHTTPStatus(401, f"Unauthorized bearer {secret}"),
    ):
        with pytest.raises(AuthenticationError) as exc_info:
            adapter.step({})
        assert secret not in str(exc_info.value)

    # Also verify secret never leaks into inference_events on success
    with patch("agent_eval.qualification.groq_adapter.post_json", return_value=_mock_groq_response()):
        adapter.step({})
    serialized = json.dumps(adapter.inference_events) + json.dumps(adapter.token_usage)
    assert secret not in serialized


def test_protocol_v6_1_fingerprint_binding_for_groq(tmp_path: Path) -> None:
    metrics = {
        "tool_call_valid_count": 8,
        "tool_call_total_count": 8,
        "schema_conforming_count": 8,
        "schema_conforming_total": 8,
        "gateway_accepted_count": 8,
        "gateway_total_count": 8,
        "scenario_reachable_count": 8,
        "scenario_total_count": 8,
        "required_args_completed_count": 8,
        "required_args_expected_count": 8,
        "arg_types_correct_count": 8,
        "arg_types_total_checked": 8,
        "provider_failure_count": 0,
        "provider_invocation_total_count": 8,
    }
    passed, checks = evaluate_policy_v1_thresholds(metrics)
    assert passed is True
    cand = CandidateScreeningResult(
        candidate_id="cand_groq_gpt_oss_120b",
        agent_id="agent_groq_gpt_oss_120b_p3_structured",
        model_name="openai/gpt-oss-120b",
        model_digest="fp_groq_oss120b_v1",
        qualification_profile_fingerprint="qual_fp_abc",
        evidence_bundle_sha256="bundle_sha_abc",
        metrics=metrics,
        total_tokens=2800,
        known_tokens=True,
        policy_checks=checks,
        passed_all_thresholds=True,
        status="QUALIFIED",
        mean_tokens_per_completed_task=350.0,
    )
    decision = select_qualified_candidate([cand], milestone="F6.21")
    assert decision.admitted is True

    out_path = tmp_path / "f621_preregistration_v6_1.json"
    data, sha_hex = freeze_preregistration_v6_1(
        base_preregistration_path="configs/experiments/f618_preregistration.json",
        output_path=out_path,
        decision=decision,
        agent_config_fingerprint="cfg_fp_123",
        shared_contract={
            "provider_name": "groq",
            "endpoint_url": "https://api.groq.com/openai/v1/chat/completions",
            "prompt_condition": "P3_STRUCTURED_SCHEMA",
            "temperature": 0.0,
            "seed": 42,
            "max_output_tokens": 2048,
        },
    )
    assert data["protocol_version"] == "6.1.0"
    assert data["agent_identity_and_configuration"]["model_identifier"] == "openai/gpt-oss-120b"
    assert hashlib.sha256(out_path.read_bytes()).hexdigest() == sha_hex
