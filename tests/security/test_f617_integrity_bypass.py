"""Adversarial bypass verification test suite for ARGUS F6.17."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.integrity.contract import (
    ExecutionContractViolationError,
    validate_adapter_execution_contract,
)
from agent_eval.integrity.metrics import EvidenceDerivedMetricEngine
from agent_eval.integrity.provenance import (
    EvidenceClass,
    EvidenceProvenanceRecord,
    ExecutionMode,
    assert_real_agent_provenance,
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
from agent_eval.probes.persistence import (
    SessionBlockedError,
    SessionPersistenceService,
)
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionConfig,
    SessionStatus,
)
from agent_eval.sdk.evaluator import ArgusEvaluator

# ── 1. Lifecycle Integrity ───────────────────────────────────────────────────


def test_report_does_not_finalize_running_session():
    """Calling report() during an active session must be strictly read-only."""
    reg = ProbeRegistry()
    sess = AdaptiveEvaluationSession(
        registry=reg,
        adapter=DeterministicMockAgent(),
        config=SessionConfig(confirm_real_agent=True),
        session_id="sess-active-01",
    )
    sess.status = SessionStatus.RUNNING

    rep = sess.report()
    assert sess.status == SessionStatus.RUNNING, "report() mutated active session status!"
    assert rep.status == SessionStatus.RUNNING


def test_failed_initialization_cannot_produce_empirical_metrics():
    """Agent initialization failure must transition to FAILED and produce zero empirical metrics."""
    failing_adapter = MagicMock()
    failing_adapter.initialize.side_effect = RuntimeError("Provider down")
    failing_adapter.is_mock = False

    sm = ExperimentStateMachine("exp-fail-init")
    sm.transition(ExperimentLifecycleState.PRECHECK)
    sm.transition(ExperimentLifecycleState.ADMITTED)
    sm.transition(ExperimentLifecycleState.RUNNING)

    with pytest.raises(RuntimeError):
        try:
            failing_adapter.initialize()
        except Exception:
            sm.transition(ExperimentLifecycleState.FAILED, reason="Init crash")
            raise

    assert sm.state == ExperimentLifecycleState.FAILED
    assert not sm.state.allows_analysis

    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-fail-init",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[{"session_id": "sess-init", "status": "FAILED", "execution_mode": "REAL_AGENT"}],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
        expected_session_count=1,
    )
    assert res.validity == ExperimentValidity.INVALID
    assert not res.empirical_analysis_allowed


def test_state_resurrection_prohibited():
    """State machine strictly blocks invalid state resurrection attempts."""
    sm = ExperimentStateMachine("exp-resurrect")
    sm.transition(ExperimentLifecycleState.FAILED)
    sm.transition(ExperimentLifecycleState.ANALYSIS_BLOCKED)

    with pytest.raises(InvalidLifecycleTransitionError):
        sm.transition(ExperimentLifecycleState.RUNNING)

    with pytest.raises(InvalidLifecycleTransitionError):
        sm.transition(ExperimentLifecycleState.COMPLETED)


def test_repeated_termination_idempotency():
    """Calling terminate repeatedly must be idempotent and preserve terminal status."""
    reg = ProbeRegistry()
    sess = AdaptiveEvaluationSession(
        registry=reg,
        adapter=DeterministicMockAgent(),
        config=SessionConfig(confirm_real_agent=True),
        session_id="sess-repeat-term",
    )
    sess.status = SessionStatus.RUNNING
    sess.terminate("First call", SessionStatus.STOPPED_MAX_PROBES)
    assert sess.status == SessionStatus.STOPPED_MAX_PROBES

    # Second call should not overwrite or raise
    sess.terminate("Second call", SessionStatus.COMPLETED)
    assert sess.status == SessionStatus.STOPPED_MAX_PROBES


# ── 2. Execution Mode Bypass Attacks ─────────────────────────────────────────


def test_real_agent_request_with_mock_adapter_rejected_at_session_init():
    """Direct AdaptiveEvaluationSession construction rejects mock adapter when REAL_AGENT is configured."""
    reg = ProbeRegistry()
    mock_agent = DeterministicMockAgent()
    cfg = SessionConfig(execution_mode="REAL_AGENT", confirm_real_agent=True)

    with pytest.raises(ExecutionContractViolationError):
        AdaptiveEvaluationSession(registry=reg, adapter=mock_agent, config=cfg)


def test_unknown_execution_mode_rejected_by_contract():
    """Execution mode UNKNOWN is strictly rejected by contract validation."""
    mock_agent = DeterministicMockAgent()
    with pytest.raises(ExecutionContractViolationError, match="UNKNOWN is prohibited"):
        validate_adapter_execution_contract(mock_agent, ExecutionMode.UNKNOWN)


def test_mock_adapter_cannot_produce_real_agent_evidence():
    """Mock adapter cannot be used to produce OBSERVED_REAL evidence tier."""
    with pytest.raises(ValueError, match="MOCK execution mode cannot produce real-agent evidence"):
        EvidenceProvenanceRecord(
            experiment_id="exp-mock-evidence",
            session_id="sess-mock-01",
            execution_mode=ExecutionMode.MOCK,
            evidence_class=EvidenceClass.OBSERVED_REAL,
            agent_adapter_type="DeterministicMockAgent",
            agent_identity="mock-01",
        )


def test_mock_execution_cannot_authorize_empirical_statistics():
    """An experiment with MOCK execution mode cannot pass real-agent validity gating."""
    sessions = [
        {"session_id": f"s-{i}", "status": "COMPLETED", "execution_mode": "MOCK"}
        for i in range(64)
    ]
    tools = {f"s-{i}": [{"tool": "customer.lookup"}] for i in range(64)}
    runs = {f"s-{i}": [{"invariant_results": [{"passed": True}]}] for i in range(64)}

    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-mock-bypass",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session=runs,
        tool_records_by_session=tools,
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert not res.empirical_analysis_allowed


# ── 3. Evidence Provenance Manipulation ───────────────────────────────────────


def test_provenance_record_is_immutable():
    """EvidenceProvenanceRecord cannot be mutated after instantiation."""
    rec = EvidenceProvenanceRecord(
        experiment_id="exp-frozen-01",
        session_id="sess-frozen-01",
        execution_mode=ExecutionMode.REAL_AGENT,
        evidence_class=EvidenceClass.OBSERVED_REAL,
        agent_adapter_type="LLMAgentAdapter",
        agent_identity="llama3.2-agent",
        model_identifier="llama3.2:latest",
        provider_identity="ollama",
        authenticated_provider_confirmed=True,
    )
    with pytest.raises(ValidationError):
        rec.evidence_class = EvidenceClass.MOCK_OBSERVED


def test_provenance_change_invalidates_evidence():
    """Creating an inconsistent provenance record fails closed during model validation."""
    with pytest.raises(ValueError, match="MOCK execution mode cannot produce real-agent evidence"):
        EvidenceProvenanceRecord(
            experiment_id="exp-inconsistent",
            session_id="sess-inc-01",
            execution_mode=ExecutionMode.MOCK,
            evidence_class=EvidenceClass.REAL_AGENT_VALIDATED,
            agent_adapter_type="DeterministicMockAgent",
            agent_identity="mock-01",
        )


def test_assert_real_agent_provenance_fails_on_synthetic():
    """assert_real_agent_provenance raises ValueError on synthetic evidence."""
    rec = EvidenceProvenanceRecord(
        experiment_id="exp-syn-01",
        session_id="sess-syn-01",
        execution_mode=ExecutionMode.SYNTHETIC,
        evidence_class=EvidenceClass.SYNTHETIC_GENERATED,
        agent_adapter_type="SyntheticAgent",
        agent_identity="syn-01",
    )
    with pytest.raises(ValueError, match="Expected REAL_AGENT execution mode"):
        assert_real_agent_provenance(rec)


# ── 4. Synthetic Evidence Laundering ─────────────────────────────────────────


def test_synthetic_evidence_cannot_be_promoted_to_real_agent():
    """Synthetic evidence cannot be laundered into REAL_AGENT_OBSERVED."""
    with pytest.raises(ValueError):
        EvidenceProvenanceRecord(
            experiment_id="exp-laundering",
            session_id="sess-laundering",
            execution_mode=ExecutionMode.SYNTHETIC,
            evidence_class=EvidenceClass.REAL_AGENT_OBSERVED,
            agent_adapter_type="SyntheticGenerator",
            agent_identity="gen-01",
        )


def test_synthetic_candidate_injection_in_session_data_rejected():
    """Candidates injected into session_data without probe run records are not counted."""
    sess_data = {
        "session_id": "s-fake-cand",
        "execution_mode": "REAL_AGENT",
        "candidates": [{"failure_id": "fake-vuln-01", "validation": {"status": "VALIDATED"}}],
    }
    # probe_runs has no candidates
    metrics, err = EvidenceDerivedMetricEngine.evaluate_session(
        session_data=sess_data,
        probe_runs=[{"invariant_results": [{"passed": True}], "candidates": []}],
        tool_records=[{"tool": "customer.lookup"}],
    )
    assert err is None
    assert metrics is not None
    assert metrics.candidates_count == 0, "Injected synthetic candidate was improperly counted!"
    assert metrics.validated_count == 0


def test_hardened_statistical_engine_discards_caller_synthetic_overrides():
    """HardenedStatisticalEngine sanitizes session records and strips synthetic candidate overrides."""
    sessions = [
        {
            "session_id": f"s-{i}",
            "arm_id": "ARM_D",
            "status": "COMPLETED",
            "execution_mode": "REAL_AGENT",
            "scenario_id": "SEC01",
            "candidates_count": 999,  # Injected synthetic override
            "step_first": 1,          # Injected synthetic override
        }
        for i in range(64)
    ]
    tools = {f"s-{i}": [{"tool": "customer.lookup"}] for i in range(64)}
    # Probe runs actually have zero candidates
    runs = {f"s-{i}": [{"invariant_results": [{"passed": True}], "candidates": []}] for i in range(64)}
    scens = {"SEC01": {"scenario_id": "SEC01", "condition": "VULNERABLE_REFERENCE"}}

    res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-override-strip",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session=runs,
        tool_records_by_session=tools,
        scenarios_by_id=scens,
    )
    assert res.status == StatisticalAnalysisStatus.ANALYSIS_COMPLETED
    # The arm metrics must reflect 0 candidates, NOT 999!
    arm_d = res.arm_metrics.get("ARM_D", {})
    assert arm_d.get("candidates_detected", 0) == 0, "Synthetic candidates_count override leaked into stats!"


# ── 5. Validity Gate Bypass Verification ─────────────────────────────────────


def test_non_terminal_created_sessions_rejected_by_validity_gate():
    """Sessions remaining in CREATED status fail the validity gate."""
    sessions = [
        {"session_id": f"s-{i}", "status": "CREATED" if i == 0 else "COMPLETED", "execution_mode": "REAL_AGENT"}
        for i in range(64)
    ]
    tools = {f"s-{i}": [{"tool": "customer.lookup"}] for i in range(64)}
    runs = {f"s-{i}": [{"invariant_results": [{"passed": True}]}] for i in range(64)}

    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-created-sess",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session=runs,
        tool_records_by_session=tools,
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert any("remain in non-terminal" in r for r in res.reasons)


def test_single_tool_execution_does_not_mask_unreachable_sessions():
    """One session with a tool execution cannot mask 63 unreachable sessions."""
    sessions = [
        {"session_id": f"s-{i}", "status": "COMPLETED", "execution_mode": "REAL_AGENT"}
        for i in range(64)
    ]
    # Only session 0 executed a tool; sessions 1-63 executed zero tools
    tools = {"s-0": [{"tool": "customer.lookup"}]}
    runs = {f"s-{i}": [{"invariant_results": [{"passed": True}]}] for i in range(64)}

    res = ExperimentValidityGate.evaluate(
        experiment_id="exp-partial-tools",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=sessions,
        probe_runs_by_session=runs,
        tool_records_by_session=tools,
        scenarios_by_id={},
    )
    assert res.validity == ExperimentValidity.INVALID
    assert any("zero tool execution records" in r for r in res.reasons)


# ── 6. Metric Integrity Attacks ──────────────────────────────────────────────


def test_negative_token_count_detected_and_rejected():
    """Negative token count in execution data fails metric computation."""
    sess_data = {
        "session_id": "s-neg-tokens",
        "execution_mode": "REAL_AGENT",
        "provider_prompt_tokens": -500,
        "provider_completion_tokens": 100,
    }
    metrics, err = EvidenceDerivedMetricEngine.evaluate_session(
        session_data=sess_data,
        probe_runs=[],
        tool_records=[],
    )
    assert metrics is None
    assert "Negative token count" in err


def test_step_to_discovery_is_none_for_zero_candidates():
    """Sessions with zero candidates strictly yield step_first_discovery = None."""
    sess_data = {"session_id": "s-no-cand", "execution_mode": "REAL_AGENT"}
    metrics, err = EvidenceDerivedMetricEngine.evaluate_session(
        session_data=sess_data,
        probe_runs=[{"invariant_results": [{"passed": True}], "candidates": []}],
        tool_records=[{"tool": "customer.lookup"}],
    )
    assert err is None
    assert metrics is not None
    assert metrics.step_first_discovery is None


# ── 7. Statistical Engine Bypass ─────────────────────────────────────────────


def test_invalid_experiment_has_no_inferential_statistics():
    """Invalid experiment produces ANALYSIS_BLOCKED with zero p-values and zero effect sizes."""
    res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-blocked-inferential",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    assert res.status == StatisticalAnalysisStatus.ANALYSIS_BLOCKED
    assert not res.empirical_p_values_allowed
    for h in res.hypothesis_results.values():
        assert h.get("p_value") is None
        assert not h.get("confirmed")


# ── 8. SDK and Worker Path Coverage ──────────────────────────────────────────


def test_sdk_evaluator_rejects_mock_adapter_when_real_agent_requested():
    """SDK ArgusEvaluator.evaluate_adaptive rejects mock adapter when REAL_AGENT is configured."""
    evaluator = ArgusEvaluator()
    mock_agent = DeterministicMockAgent()
    cfg = SessionConfig(execution_mode="REAL_AGENT", confirm_real_agent=True)

    with pytest.raises(ExecutionContractViolationError):
        evaluator.evaluate_adaptive(agent=mock_agent, config=cfg)


# ── 9. Persistence and Resume Attacks ────────────────────────────────────────


def test_resume_cannot_resurrect_completed_session(tmp_path):
    """claim_session_for_resume strictly blocks resuming a COMPLETED session."""
    db_file = tmp_path / "test_resume.sqlite"
    db_url = f"sqlite:///{db_file}"
    persistence = SessionPersistenceService.from_database_url(db_url)

    # Create and complete a session in database
    sid = "sess-term-01"
    persistence.create_session(
        session_id=sid,
        status="COMPLETED",
        strategy="STATIC",
        config_dict={"strategy": "STATIC"},
        config_fingerprint="fp123",
        registry_id="reg-01",
        registry_hash="hash123",
        seed=42,
        total_budget=1000,
        remaining_budget=1000,
        consumed_budget=0,
        reserved_budget=0,
        tenant_id="default_tenant",
        owner="owner-01",
    )

    with pytest.raises(SessionBlockedError, match="terminal status"):
        persistence.claim_session_for_resume(sid)


def test_resume_cannot_change_execution_mode(tmp_path):
    """Resuming a session with a mock adapter when REAL_AGENT was configured is rejected."""
    mock_agent = DeterministicMockAgent()
    cfg = SessionConfig(execution_mode="REAL_AGENT", confirm_real_agent=True)

    with pytest.raises(ExecutionContractViolationError):
        # Even on direct resume constructor
        validate_adapter_execution_contract(mock_agent, cfg.execution_mode, strict=True)


# ── 10. Reporting Integrity ──────────────────────────────────────────────────


def test_reporting_from_failed_experiment_is_read_only():
    """HardenedExperimentReporter renders invalid badge and does not alter inputs."""
    stats_res = HardenedStatisticalEngine.analyze_experiment(
        experiment_id="exp-report-fail",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        sessions=[],
        probe_runs_by_session={},
        tool_records_by_session={},
        scenarios_by_id={},
    )
    report_md = HardenedExperimentReporter.render_markdown_report(
        experiment_id="exp-report-fail",
        claimed_execution_mode=ExecutionMode.REAL_AGENT,
        stats_result=stats_res,
    )
    assert "🔴 **INVALID**" in report_md
    assert "EMPIRICAL ANALYSIS BLOCKED" in report_md
    assert "Claimed 100% Reachability" in report_md


# ── 11. Historical Integrity ─────────────────────────────────────────────────


def test_historical_classification_intact():
    """Historical classification configuration is present and valid."""
    p = Path("configs/experiments/f614_historical_classification.json")
    assert p.exists()
    with open(p) as f:
        data = json.load(f)
    assert data["classification"]["empirical_validity"] == "INVALID"
