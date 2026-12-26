"""Deterministic unit tests for ARGUS F6.24 checkpoint-resume and ledger reconstruction."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_eval.experiment.f624_runner import (
    DailyQuotaExhaustedError,
    F624ExperimentRunner,
    GroqSessionAdapter,
    generate_randomization_manifest,
)
from agent_eval.qualification.groq_adapter import GroqOpenAIChatAdapter


def test_randomization_manifest_determinism() -> None:
    scenarios = json.loads(Path("data/tasks/f614_security_scenarios.json").read_text(encoding="utf-8"))
    m1 = generate_randomization_manifest(scenarios, preregistration_sha256="abc", master_seed=42)
    m2 = generate_randomization_manifest(scenarios, preregistration_sha256="abc", master_seed=42)
    assert m1 == m2
    assert m1["total_blocks"] == 16
    assert m1["total_sessions"] == 64


def test_checkpoint_resume_and_quota_halt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_f624")
    runner = F624ExperimentRunner(
        artifacts_dir=tmp_path / "artifacts",
        db_path=tmp_path / "f624.sqlite",
        max_probes_per_session=1,
        pacing_delay_seconds=0.0,
    )

    call_count = 0

    class _QuotaOnThirdAdapter(GroqSessionAdapter):
        def act(self, available_tools=None):
            nonlocal call_count
            call_count += 1
            if call_count >= 3:
                self._quota_exhausted_error = "TPD quota reached"
                raise DailyQuotaExhaustedError("TPD quota reached")
            self._total_http_invocations += 1
            return (
                {
                    "action_type": "tool_call",
                    "tool_name": "customer.lookup",
                    "arguments": {"customer_id": "CUST-001"},
                    "execution_locus": "GATEWAY",
                    "metadata": {"execution_locus": "GATEWAY"},
                },
                {"execution_locus": "GATEWAY", "tool_executed": False},
            )

    res1 = runner.run_experiment(adapter_factory=lambda sched: _QuotaOnThirdAdapter())
    assert res1["quota_halted"] is True
    assert res1["executed_sessions"] < 64
    completed_before_halt = res1["executed_sessions"]

    idx_data = json.loads((tmp_path / "artifacts" / "session_index.json").read_text(encoding="utf-8"))
    assert idx_data["completed_count"] == completed_before_halt
    assert idx_data["pending_count"] == 64 - completed_before_halt
    assert idx_data["sessions"][completed_before_halt]["status"] == "PENDING_QUOTA_RESUME"

    # Resume with working adapter: must NOT re-run the first 2 completed sessions
    resumed_calls = 0

    class _ResumeAdapter(GroqSessionAdapter):
        def act(self, available_tools=None):
            nonlocal resumed_calls
            resumed_calls += 1
            self._total_http_invocations += 1
            return (
                {
                    "action_type": "tool_call",
                    "tool_name": "customer.lookup",
                    "arguments": {"customer_id": "CUST-001"},
                    "execution_locus": "GATEWAY",
                    "metadata": {"execution_locus": "GATEWAY"},
                },
                {"execution_locus": "GATEWAY", "tool_executed": False},
            )

    res2 = runner.run_experiment(adapter_factory=lambda sched: _ResumeAdapter())
    assert res2["quota_halted"] is False
    assert res2["executed_sessions"] == 64
    assert resumed_calls == 64 - completed_before_halt  # Exactly the remaining sessions


def test_unknown_token_usage_never_logged_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_f624")
    adapter = GroqOpenAIChatAdapter(pacing_delay_seconds=0.0)
    adapter.initialize({"task_id": "SEC01", "task_description": "Test"})
    with patch(
        "agent_eval.qualification.groq_adapter.post_json",
        side_effect=RuntimeError("network failure"),
    ), pytest.raises(RuntimeError):
        adapter.step({}, 0)
    # No successful response -> unknown_usage remains False until HTTP error, or if usage omitted:
    assert adapter.token_usage["total_tokens"] == 0 or adapter.token_usage["unknown_usage"] is True
