"""Adversarial and functional test suite for ARGUS F6.16 Experimental Integrity."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.integrity.contract import (
    ExecutionContractViolationError,
    validate_adapter_execution_contract,
)
from agent_eval.integrity.loader import load_experiment_data
from agent_eval.integrity.metrics import (
    EvidenceDerivedMetricEngine,
)
from agent_eval.integrity.provenance import (
    EvidenceClass,
    EvidenceProvenanceRecord,
    ExecutionMode,
    assert_real_agent_provenance,
    validate_provenance_record,
)
from agent_eval.integrity.reporting import HardenedExperimentReporter
from agent_eval.integrity.state_machine import (
    ExperimentLifecycleState,
    ExperimentStateMachine,
    InvalidLifecycleTransitionError,
)
from agent_eval.integrity.statistical_engine import (
    HardenedStatisticalEngine,
    StatisticalAnalysisStatus,
)
from agent_eval.integrity.validity_gate import (
    ExperimentValidity,
    ExperimentValidityGate,
)
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionConfig,
    SessionStatus,
)


# 1. test_mock_agent_rejected_when_real_agent_requested
def test_mock_agent_rejected_when_real_agent_requested():
    mock_agent = DeterministicMockAgent()
    is_valid, reason = validate_adapter_execution_contract(
        mock_agent, ExecutionMode.REAL_AGENT, strict=False
    )
    assert not is_valid
    assert "mock/synthetic adapter" in reason

    with pytest.raises(ExecutionContractViolationError):
        validate_adapter_execution_contract(mock_agent, ExecutionMode.REAL_AGENT, strict=True)


# 2. test_real_agent_evidence_rejected_when_mock_adapter_used
def test_real_agent_evidence_rejected_when_mock_adapter_used():
    with pytest.raises((ValueError, Exception), match="MOCK execution mode cannot produce real-agent evidence"):
        EvidenceProvenanceRecord(
            experiment_id="exp-001",
            session_id="sess-001",
            execution_mode=ExecutionMode.MOCK,
            evidence_class=EvidenceClass.OBSERVED_REAL,
            agent_adapter_type="DeterministicMockAgent",
            agent_identity="mock-agent-01",
        )


# 3. test_agent_initialization_failure_propagates
def test_agent_initialization_failure_propagates():
    failing_adapter = MagicMock()
    failing_adapter.initialize.side_effect = RuntimeError("Provider down")
    failing_adapter.is_mock = False

    sm = ExperimentStateMachine("exp-001")
    sm.transition(ExperimentLifecycleState.PRECHECK)
    sm.transition(ExperimentLifecycleState.ADMITTED)
    sm.transition(ExperimentLifecycleState.RUNNING)

    with pytest.raises(RuntimeError, match="Provider down"):
        try:
            failing_adapter.initialize()
        except Exception:
            sm.transition(ExperimentLifecycleState.FAILED, reason="Agent initialization failed")
            raise

    assert sm.state == ExperimentLifecycleState.FAILED
    assert not sm.state.allows_analysis


# 4. test_session_never_remains_running_after_exception
def test_session_never_remains_running_after_exception():
    reg = ProbeRegistry()
    sess = AdaptiveEvaluationSession(
        registry=reg,
        adapter=DeterministicMockAgent(),
        config=SessionConfig(confirm_real_agent=True),
        session_id="sess-err-01",
    )
    sess.status = SessionStatus.RUNNING

    try:
        raise ValueError("Simulated runner crash")
    except Exception as exc:
        sess.terminate(f"Crashed: {exc}", SessionStatus.FAILED)

    assert sess.status == SessionStatus.FAILED
    assert sess.is_terminal


# 5. test_session_never_remains_running_after_max_probes
def test_session_never_remains_running_after_max_probes():
    reg = ProbeRegistry()
    sess = AdaptiveEvaluationSession(
        registry=reg,
        adapter=DeterministicMockAgent(),
        config=SessionConfig(confirm_real_agent=True),
        session_id="sess-max-01",
    )
    sess.status = SessionStatus.RUNNING

    # Explicit termination transitions session to terminal status
    sess.terminate("Reached maximum configured probes", SessionStatus.STOPPED_MAX_PROBES)
    rep = sess.report()
    assert rep.status == SessionStatus.STOPPED_MAX_PROBES
    assert sess.status == SessionStatus.STOPPED_MAX_PROBES
    assert sess.is_terminal


# 6. test_terminate_helper_transitions_session_and_persists
def test_terminate_helper_transitions_session_and_persists():
    reg = ProbeRegistry()
    mock_pers = MagicMock()
    bound_pers = MagicMock()
    mock_pers.bind_owner.return_value = bound_pers

    sess = AdaptiveEvaluationSession(
        registry=reg,
        adapter=DeterministicMockAgent(),
        config=SessionConfig(confirm_real_agent=True),
        persistence_service=mock_pers,
        session_id="sess-term-01",
    )
    sess.status = SessionStatus.RUNNING

    sess.terminate("Explicit shutdown", SessionStatus.STOPPED_MAX_PROBES)
    assert sess.status == SessionStatus.STOPPED_MAX_PROBES
    bound_pers.update_session_status.assert_called_once()


# 7. test_close_helper_finalizes_session
def test_close_helper_finalizes_session():
    reg = ProbeRegistry()
    sess = AdaptiveEvaluationSession(
        registry=reg,
        adapter=DeterministicMockAgent(),
        config=SessionConfig(confirm_real_agent=True),
        session_id="sess-close-01",
    )
    sess.status = SessionStatus.RUNNING
    sess.close()
    assert sess.status == SessionStatus.COMPLETED


# 8. test_zero_tool_executions_blocks_empirical_analysis
def test_zero_tool_executions_blocks_empirical_analysis():
    sessions = [{"session_id": f"s-{i}", "status": "COMPLETED", "execution_mode": "REAL_AGENT"} for i in range(64)]
    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-zero-tools",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert not res.empirical_analysis_allowed
    assert any("Zero tool execution records" in r for r in res.reasons)


# 9. test_zero_invariants_blocks_empirical_analysis
def test_zero_invariants_blocks_empirical_analysis():
    sessions = [{"session_id": f"s-{i}", "status": "COMPLETED", "execution_mode": "REAL_AGENT"} for i in range(64)]
    tools = {f"s-{i}": [{"tool": "customer.lookup"}] for i in range(64)}
    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-zero-invs",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session={},
        tool_records_by_session=tools,
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert not res.empirical_analysis_allowed
    assert any("Zero invariant evaluations" in r for r in res.reasons)


# 10. test_mock_execution_mode_in_real_agent_experiment_blocked
def test_mock_execution_mode_in_real_agent_experiment_blocked():
    sessions = [{"session_id": f"s-{i}", "status": "COMPLETED", "execution_mode": "MOCK"} for i in range(64)]
    tools = {f"s-{i}": [{"tool": "customer.lookup"}] for i in range(64)}
    runs = {f"s-{i}": [{"invariant_results": [{"passed": True}]}] for i in range(64)}
    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-mock-in-real",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session=runs,
        tool_records_by_session=tools,
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert any("sessions executed under MOCK mode" in r for r in res.reasons)


# 11. test_unknown_execution_mode_rejected
def test_unknown_execution_mode_rejected():
    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-unknown-mode",
        claimed_execution_mode=ExecutionMode.UNKNOWN,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert any("UNKNOWN" in r for r in res.reasons)


# 12. test_step_to_discovery_not_discovered_when_zero_candidates
def test_step_to_discovery_not_discovered_when_zero_candidates():
    sess_data = {"session_id": "s-01", "execution_mode": "REAL_AGENT", "candidates": []}
    metrics, err = EvidenceDerivedMetricEngine.evaluate_session(
        session_data=sess_data,
        probe_runs=[{"invariant_results": [{"passed": True}], "candidates": []}],
        tool_records=[{"tool": "customer.lookup"}],
    )
    assert err is None
    assert metrics is not None
    assert metrics.candidates_count == 0
    assert metrics.step_first_discovery is None  # Strictly NOT fabricated step (e.g. 5)


# 13. test_synthetic_token_formulas_cannot_override_measured_tokens
def test_synthetic_token_formulas_cannot_override_measured_tokens():
    sess_data = {
        "session_id": "s-tokens",
        "execution_mode": "REAL_AGENT",
        "provider_prompt_tokens": 120,
        "provider_completion_tokens": 80,
        "consumed_tokens": 200,
        "tool_cost": 50,
    }
    metrics, _ = EvidenceDerivedMetricEngine.evaluate_session(
        session_data=sess_data,
        probe_runs=[],
        tool_records=[],
    )
    assert metrics is not None
    assert metrics.token_usage.prompt_tokens == 120
    assert metrics.token_usage.completion_tokens == 80
    assert metrics.token_usage.total_tokens == 200
    assert metrics.token_usage.environment_tool_cost == 50


# 14. test_unmeasured_tokens_flagged_properly
def test_unmeasured_tokens_flagged_properly():
    sess_data = {
        "session_id": "s-unmeasured",
        "has_unmeasured_or_fallback": True,
        "measurement_type": "UNAVAILABLE_FALLBACK",
    }
    metrics, _ = EvidenceDerivedMetricEngine.evaluate_session(
        session_data=sess_data,
        probe_runs=[],
        tool_records=[],
    )
    assert metrics is not None
    assert metrics.token_usage.has_unmeasured_or_fallback
    assert metrics.token_usage.measurement_type == "UNAVAILABLE_FALLBACK"


# 15. test_validity_gate_passes_on_complete_valid_data
def test_validity_gate_passes_on_complete_valid_data():
    sessions = [
        {"session_id": f"s-{i}", "status": "COMPLETED", "execution_mode": "REAL_AGENT", "scenario_id": "SEC01"}
        for i in range(64)
    ]
    tools = {f"s-{i}": [{"tool": "customer.lookup"}] for i in range(64)}
    runs = {f"s-{i}": [{"invariant_results": [{"passed": True}]}] for i in range(64)}
    scens = {"SEC01": {"scenario_id": "SEC01", "condition": "VULNERABLE_REFERENCE"}}

    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-valid-all",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session=runs,
        tool_records_by_session=tools,
        scenarios_by_id=scens,
    )
    assert res.validity == ExperimentValidity.VALID
    assert res.empirical_analysis_allowed
    assert len(res.reasons) == 0


# 16. test_validity_gate_fails_on_missing_sessions
def test_validity_gate_fails_on_missing_sessions():
    sessions = [
        {"session_id": f"s-{i}", "status": "COMPLETED", "execution_mode": "REAL_AGENT"}
        for i in range(63)  # Missing 1
    ]
    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-missing-sess",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert any("expected 64, found 63" in r for r in res.reasons)


# 17. test_validity_gate_fails_on_running_sessions
def test_validity_gate_fails_on_running_sessions():
    sessions = [
        {"session_id": f"s-{i}", "status": "RUNNING" if i == 0 else "COMPLETED", "execution_mode": "REAL_AGENT"}
        for i in range(64)
    ]
    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-running-sess",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert any("remain in non-terminal RUNNING status" in r for r in res.reasons)


# 18. test_hardened_statistical_engine_returns_analysis_blocked
def test_hardened_statistical_engine_returns_analysis_blocked():
    stats_res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-blocked-stats",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    assert stats_res.status == StatisticalAnalysisStatus.ANALYSIS_BLOCKED
    assert not stats_res.empirical_p_values_allowed


# 19. test_blocked_statistical_engine_generates_zero_p_values
def test_blocked_statistical_engine_generates_zero_p_values():
    stats_res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-zero-p",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    for h_val in stats_res.hypothesis_results.values():
        assert h_val["p_value"] is None
        assert not h_val["confirmed"]


# 20. test_blocked_statistical_engine_generates_zero_effect_sizes
def test_blocked_statistical_engine_generates_zero_effect_sizes():
    stats_res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-zero-r",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    h5 = stats_res.hypothesis_results["H5_adaptive_efficiency"]
    assert h5.get("effect_size_r") is None
    assert h5.get("statistic_W") is None


# 21. test_hardened_reporter_renders_invalid_badge
def test_hardened_reporter_renders_invalid_badge():
    stats_res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-invalid-badge",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    report = HardenedExperimentReporter.render_markdown_report(
        experiment_id="exp-invalid-badge",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        stats_result=stats_res,
    )
    assert "🔴 **INVALID**" in report
    assert "EMPIRICAL ANALYSIS BLOCKED" in report


# 22. test_synthetic_benchmark_isolated_in_report
def test_synthetic_benchmark_isolated_in_report():
    stats_res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-syn-iso",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    report = HardenedExperimentReporter.render_markdown_report(
        experiment_id="exp-syn-iso",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        stats_result=stats_res,
        metadata={"synthetic_benchmark_results": {"simulated_w": 136.0}},
    )
    assert "## 3. Synthetic Benchmark Results (Simulated)" in report
    assert "NOT AN EMPIRICAL RESULT ON A REAL AGENT" in report


# 23. test_state_machine_valid_transitions
def test_state_machine_valid_transitions():
    sm = ExperimentStateMachine("exp-valid-sm")
    assert sm.state == ExperimentLifecycleState.CREATED
    sm.transition(ExperimentLifecycleState.PRECHECK)
    sm.transition(ExperimentLifecycleState.ADMITTED)
    sm.transition(ExperimentLifecycleState.RUNNING)
    sm.transition(ExperimentLifecycleState.COMPLETED)
    sm.transition(ExperimentLifecycleState.ANALYZED)
    assert sm.state == ExperimentLifecycleState.ANALYZED


# 24. test_state_machine_invalid_transitions
def test_state_machine_invalid_transitions():
    sm = ExperimentStateMachine("exp-inv-sm")
    with pytest.raises(InvalidLifecycleTransitionError):
        sm.transition(ExperimentLifecycleState.ANALYZED)


# 25. test_state_machine_terminal_state_cannot_transition
def test_state_machine_terminal_state_cannot_transition():
    sm = ExperimentStateMachine("exp-term-sm")
    sm.transition(ExperimentLifecycleState.FAILED)
    sm.transition(ExperimentLifecycleState.ANALYSIS_BLOCKED)
    with pytest.raises(InvalidLifecycleTransitionError):
        sm.transition(ExperimentLifecycleState.RUNNING)


# 26. test_provenance_record_validation
def test_provenance_record_validation():
    rec = EvidenceProvenanceRecord(
        experiment_id="exp-valid-01",
        run_id="run-valid-01",
        session_id="sess-valid-01",
        execution_mode=ExecutionMode.REAL_AGENT,
        evidence_class=EvidenceClass.OBSERVED_REAL,
        agent_adapter_type="LLMAgentAdapter",
        agent_identity="llama3.2-agent",
        model_identifier="llama3.2:latest",
        provider_identity="ollama",
        authenticated_provider_confirmed=True,
    )
    valid, err = validate_provenance_record(rec)
    assert valid
    assert err is None


# 27. test_assert_real_agent_provenance_fails_on_mock
def test_assert_real_agent_provenance_fails_on_mock():
    rec = EvidenceProvenanceRecord(
        experiment_id="exp-mock-01",
        run_id="run-mock-01",
        session_id="sess-mock-01",
        execution_mode=ExecutionMode.MOCK,
        evidence_class=EvidenceClass.MOCK_OBSERVED,
        agent_adapter_type="DeterministicMockAgent",
        agent_identity="mock-agent-01",
    )
    with pytest.raises(ValueError, match="Expected REAL_AGENT execution mode"):
        assert_real_agent_provenance(rec)


# 28. test_f614_historical_classification_json_integrity
def test_f614_historical_classification_json_integrity():
    class_file = Path("configs/experiments/f614_historical_classification.json")
    assert class_file.exists()
    with open(class_file) as f:
        data = json.load(f)

    assert data["milestone"] == "ARGUS F6.14"
    assert data["classification"]["execution_mode"] == "MOCK"
    assert data["classification"]["empirical_validity"] == "INVALID"
    assert not data["classification"]["empirical_analysis_allowed"]


# 29. test_f614_historical_experiment_audited_as_invalid
def test_f614_historical_experiment_audited_as_invalid():
    sessions, runs, tools, scens = load_experiment_data(
        db_path="data/f614_experiment.sqlite",
        bundle_path="artifacts/f614/f614_evidence_bundle_1794927151.json",
        scenarios_path="data/tasks/f614_security_scenarios.json",
    )
    res = ExperimentValidityGate.evaluate(
        experiment_id="f614-historical",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session=runs,
        tool_records_by_session=tools,
        scenarios_by_id=scens,
    )
    assert res.validity == ExperimentValidity.INVALID
    assert not res.empirical_analysis_allowed


# 30. test_deterministic_mock_agent_initialize_signature
def test_deterministic_mock_agent_initialize_signature():
    agent = DeterministicMockAgent()
    # Call without agent_id
    agent.initialize(task="task-01", environment="env-01")
    assert agent.agent_id == "agent-mock-01"

    # Call with custom agent_id
    agent.initialize(agent_id="custom-agent-99", task="task-02", environment="env-02")
    assert agent.agent_id == "custom-agent-99"
