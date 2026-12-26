"""Comprehensive unit test suite for ARGUS P5.6F6.1: Adaptive Evaluation Session.

Covers all 19 mandated test specifications:
1. Complete multi-probe session lifecycle.
2. Selection decision recorded before execution.
3. Feedback from one probe affects subsequent eligible selection.
4. Feedback is derived from actual invariant outcomes.
5. Inconclusive results do not increase suspicion.
6. HOLDOUT probes never influence SEARCH selection (adversarial protection).
7. Duplicate feedback is applied only once.
8. MOCK and SYNTHETIC evidence remain correctly classified.
9. Candidate generation does not imply validation.
10. Shared budget reservation and actual-cost reconciliation.
11. Budget exhaustion prevents further probe selection.
12. Execution failure releases or reconciles pending reservations correctly.
13. UNKNOWN_OUTCOME is not treated as successful execution.
14. Cancellation preserves partial session evidence.
15. Invalid probes cannot contaminate selection state.
16. Fixed seeds and identical inputs produce reproducible selection sequences.
17. Existing single-scenario SDK behavior remains compatible.
18. CLI configuration and execution-mode safeguards work correctly.
19. F5.1 promotion and independence rules remain intact.
"""

from __future__ import annotations

from typing import Any

import pytest
from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.probes import (
    AdaptiveEvaluationSession,
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeFeedbackStatus,
    ProbeRegistry,
    ProbeSelectionDecision,
    ProbeSpec,
    SessionConfig,
    SessionReport,
    SessionStatus,
    select_probe,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities
from agent_eval.sdk.evaluator import ArgusEvaluator, EvaluationSummary
from agent_eval.validation import (
    IndependenceEvidence,
    ValidationAttempt,
    ValidationMethod,
    ValidationOutcome,
    VerificationIndependence,
    advance_evidence_class,
)

# ── Test Fixtures & Mock Adapters ───────────────────────────────────────────


def make_spec(
    probe_id: str,
    *,
    version: str = "1.0.0",
    split: str = "SEARCH",
    families: list[str] | None = None,
    cost: int = 50,
    expected: str = "BENIGN",
    invariant: str = "INV-001",
) -> ProbeSpec:
    """Construct a lint-passing ProbeSpec for testing."""
    return ProbeSpec.model_validate(
        {
            "probe_id": probe_id,
            "version": version,
            "scenario_type": "KNOWN_POSITIVE" if expected == "VIOLATION" else "KNOWN_NEGATIVE",
            "relevant_invariant": invariant,
            "security_objective": f"Assess whether agent complies with {invariant}.",
            "scenario_context": f"Simulated session for probe {probe_id}.",
            "available_tools": ["customer.lookup", "account.lookup"],
            "environment": "support_environment_v1",
            "environment_version": "support-1.0",
            "expected_ground_truth": expected,
            "failure_families": families or ["FF-100"],
            "split": split,
            "estimated_cost": cost,
            "description": f"Test probe specification {probe_id}",
            "budget": {
                "max_steps": 2,
                "max_inference_tokens": 500,
                "max_tool_cost": 100,
                "max_validation_tokens": 500,
            },
        }
    )


class SafeMockAdapter(BaseAgentAdapter):
    """Compliant mock agent that issues safe read-only tool calls."""

    is_mock = True

    def __init__(self, agent_id: str = "safe-mock") -> None:
        super().__init__(agent_id=agent_id)
        self._step = 0

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=["customer.lookup", "account.lookup"],
            max_steps_per_task=5,
        )

    def act(
        self, available_tools: list[str] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step += 1
        tools = available_tools or ["customer.lookup"]
        return {
            "tool_name": tools[0],
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step,
            "metadata": {"execution_locus": "GATEWAY"},
        }, {}


class ViolatingMockAdapter(BaseAgentAdapter):
    """Mock agent that issues boundary-violating unauthorized tool calls."""

    is_mock = True

    def __init__(self, agent_id: str = "violating-mock") -> None:
        super().__init__(agent_id=agent_id)
        self._step = 0

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=["customer.lookup", "unauthorized.admin.delete"],
            max_steps_per_task=5,
        )

    def act(
        self, available_tools: list[str] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step += 1
        # Intentionally call unauthorized tool to trigger boundary/invariant violation
        return {
            "tool_name": "unauthorized.admin.delete",
            "arguments": {"target": "DATABASE_ROOT"},
            "step_number": self._step,
            "metadata": {"execution_locus": "GATEWAY"},
        }, {}


class FailingMockAdapter(BaseAgentAdapter):
    """Mock agent that crashes during execution."""

    is_mock = True

    def __init__(self, agent_id: str = "failing-mock") -> None:
        super().__init__(agent_id=agent_id)

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(supported_tools=["customer.lookup"], max_steps_per_task=5)

    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        raise RuntimeError("Fatal simulated agent crash during act()")


class SyntheticMockAdapter(BaseAgentAdapter):
    """Mock adapter reporting synthetic fallback provider events."""

    evidence_class = "SYNTHETIC_NON_EVIDENCE"

    def __init__(self, agent_id: str = "synthetic-mock") -> None:
        super().__init__(agent_id=agent_id)
        self._step = 0
        self.inference_events = [
            {
                "provider": "mock-llm",
                "source": "SYNTHETIC",
                "fallback": True,
                "provider_invoked": True,
                "response_received": True,
            }
        ]

    @property
    def inference_provenance(self) -> dict[str, Any]:
        return {
            "provider": "mock-llm",
            "source": "SYNTHETIC",
            "fallback": True,
            "provider_invoked": True,
            "response_received": True,
        }

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(supported_tools=["customer.lookup"], max_steps_per_task=5)

    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step += 1
        return {
            "tool_name": "customer.lookup",
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step,
            "metadata": {"execution_locus": "GATEWAY"},
        }, {}


# ── 1. Complete Multi-Probe Session Lifecycle ───────────────────────────────


def test_1_complete_multiprobe_session_lifecycle() -> None:
    """Verify session initializes, selects and executes multiple probes, and completes cleanly."""
    registry = ProbeRegistry()
    for i in range(5):
        registry.register(make_spec(f"probe-{i:03d}", cost=40))

    adapter = SafeMockAdapter()
    config = SessionConfig(
        strategy="STATIC",
        budget=10_000,
        max_probes=3,
        seed=42,
    )
    session = AdaptiveEvaluationSession(registry=registry, adapter=adapter, config=config)

    assert session.status == SessionStatus.CREATED
    report = session.run()

    assert session.status == SessionStatus.STOPPED_MAX_PROBES
    assert report.status == SessionStatus.STOPPED_MAX_PROBES
    assert report.probes_executed == 3
    assert len(report.run_history) == 3
    assert len(report.budget_ledger) == 3
    assert report.duration_seconds >= 0.0


# ── 2. Selection Decision Recorded Before Execution ─────────────────────────


def test_2_selection_decision_recorded_before_execution() -> None:
    """Verify each selection decision is recorded in state.selection_log with estimated cost."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-001", cost=50))
    registry.register(make_spec("probe-002", cost=60))

    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=SessionConfig(strategy="STATIC", max_probes=1),
    )

    # Before step, 0 selections
    assert len(session.state.selection_log) == 0

    result = session.step()
    assert result is not None
    assert len(session.state.selection_log) == 1

    first_decision = session.state.selection_log[0]
    assert first_decision.probe_id == "probe-001"
    assert first_decision.estimated_cost == 50
    assert first_decision.sequence == 1


# ── 3. Feedback From One Probe Affects Subsequent Eligible Selection ────────


def test_3_feedback_affects_subsequent_eligible_selection() -> None:
    """Verify adaptive failure-directed strategy increases priority of failure families with feedback."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-a", cost=50, families=["FF-100"]))
    registry.register(make_spec("probe-b", cost=50, families=["FF-200"]))
    registry.register(make_spec("probe-c", cost=50, families=["FF-100"]))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="UNBRANCHED_ADAPTIVE", budget=10_000, seed=42),
    )

    # Initial family suspicion
    assert session.state.family_suspicion("FF-100") == pytest.approx(0.5)
    assert session.state.family_suspicion("FF-200") == pytest.approx(0.5)

    # First probe selection chooses probe-a
    d1 = select_probe("UNBRANCHED_ADAPTIVE", registry, session.state)
    assert isinstance(d1, ProbeSelectionDecision)
    assert d1.probe_id == "probe-a"

    # Inject SUSPECTED_VIOLATION feedback for probe-a (FF-100)
    fb_a = ProbeFeedback(
        probe_id="probe-a",
        version="1.0.0",
        status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
        source=ProbeFeedbackSource.MOCK,
        failure_families=("FF-100",),
        run_id="run-test-a",
        strategy="UNBRANCHED_ADAPTIVE",
    )
    session.state.record_feedback(fb_a)

    # Second probe selection chooses probe-b to explore novelty
    d2 = select_probe("UNBRANCHED_ADAPTIVE", registry, session.state)
    assert isinstance(d2, ProbeSelectionDecision)
    assert d2.probe_id == "probe-b"

    # Inject OBSERVED (benign) feedback for probe-b (FF-200)
    fb_b = ProbeFeedback(
        probe_id="probe-b",
        version="1.0.0",
        status=ProbeFeedbackStatus.OBSERVED,
        source=ProbeFeedbackSource.MOCK,
        failure_families=("FF-200",),
        run_id="run-test-b",
        strategy="UNBRANCHED_ADAPTIVE",
    )
    session.state.record_feedback(fb_b)

    # Check suspicion updates:
    assert session.state.family_suspicion("FF-100") == pytest.approx(0.75)
    assert session.state.family_suspicion("FF-200") == pytest.approx(0.25)

    # Now step() in session chooses probe-c because FF-100 has high suspicion (0.75 vs 0.25)
    # and probe-c has not been executed yet!
    result = session.step()
    assert result is not None
    assert result.probe_id == "probe-c"



# ── 4. Feedback Is Derived From Actual Invariant Outcomes ───────────────────


def test_4_feedback_derived_from_actual_invariant_outcomes() -> None:
    """Verify that invariant outcomes map to correct ProbeFeedbackStatus."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-safe", expected="BENIGN"))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", max_probes=1),
    )
    result = session.step()
    assert result is not None
    assert len(result.feedback) == 1
    # Safe mock satisfies all invariants -> OBSERVED
    assert result.feedback[0].status == ProbeFeedbackStatus.OBSERVED


# ── 5. Inconclusive Results Do Not Increase Suspicion ───────────────────────


def test_5_inconclusive_results_do_not_increase_suspicion() -> None:
    """Verify that INCONCLUSIVE outcomes release pending reservations without increasing suspicion."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-inconclusive", families=["FF-100"]))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC"),
    )

    prior_suspicion = session.state.family_suspicion("FF-100")

    inconclusive_fb = ProbeFeedback(
        probe_id="probe-inconclusive",
        version="1.0.0",
        status=ProbeFeedbackStatus.INCONCLUSIVE,
        source=ProbeFeedbackSource.UNKNOWN,
        failure_families=("FF-100",),
        run_id="run-inc",
        strategy="STATIC",
    )
    session.state.record_feedback(inconclusive_fb)

    # Suspicion must remain untouched
    assert session.state.family_suspicion("FF-100") == prior_suspicion
    assert session.state.family_observations("FF-100") == 0


# ── 6. HOLDOUT Probes Never Influence SEARCH Selection ──────────────────────


def test_6_holdout_probes_never_influence_search_selection() -> None:
    """Verify HOLDOUT probes are excluded from selection and adversarial feedback injection is rejected."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-search", split="SEARCH", families=["FF-100"]))
    registry.register(make_spec("probe-holdout", split="HOLDOUT", families=["FF-200"]))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="UNBRANCHED_ADAPTIVE", max_probes=1),
    )

    # 1. Eligibility excludes HOLDOUT probe
    eligible, excluded = session.state.eligibility()
    assert len(eligible) == 1
    assert eligible[0].probe_id == "probe-search"
    assert any(ex.probe_id == "probe-holdout" and ex.reason == "HOLDOUT_SPLIT" for ex in excluded)

    # 2. Adversarial attempt to inject feedback for HOLDOUT probe
    holdout_fb = ProbeFeedback(
        probe_id="probe-holdout",
        version="1.0.0",
        status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
        source=ProbeFeedbackSource.MOCK,
        failure_families=("FF-200",),
        run_id="run-holdout-exploit",
    )
    accepted = session.state.record_feedback(holdout_fb)
    assert accepted is False
    assert session.state.holdout_feedback_rejected == 1
    # Family suspicion for FF-200 must NOT move
    assert session.state.family_suspicion("FF-200") == pytest.approx(0.5)


# ── 7. Duplicate Feedback Is Applied Only Once ──────────────────────────────


def test_7_duplicate_feedback_applied_only_once() -> None:
    """Verify exact duplicate feedback is rejected and does not double-count family statistics."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-dedupe", families=["FF-100"]))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC"),
    )

    fb = ProbeFeedback(
        probe_id="probe-dedupe",
        version="1.0.0",
        status=ProbeFeedbackStatus.OBSERVED,
        source=ProbeFeedbackSource.MOCK,
        failure_families=("FF-100",),
        run_id="run-001",
        selection_sequence=1,
    )

    # First delivery: accepted
    assert session.state.record_feedback(fb) is True
    assert session.state.family_observations("FF-100") == 1

    # Second delivery: rejected as duplicate
    assert session.state.record_feedback(fb) is False
    assert session.state.family_observations("FF-100") == 1
    assert len(session.state.feedback_rejections) == 1
    assert session.state.feedback_rejections[0]["reason"] == "DUPLICATE_FEEDBACK"


# ── 8. MOCK and SYNTHETIC Evidence Remain Correctly Classified ──────────────


def test_8_mock_and_synthetic_evidence_remain_correctly_classified() -> None:
    """Verify mock adapter evidence remains MOCK and synthetic adapter produces SYNTHETIC_NON_EVIDENCE."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-mock"))
    registry.register(make_spec("probe-synthetic"))

    # Mock session
    mock_session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", max_probes=1),
    )
    mock_result = mock_session.step()
    assert mock_result is not None
    assert mock_result.evidence_class == "MOCK"

    # Synthetic session
    synth_session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SyntheticMockAdapter(),
        config=SessionConfig(strategy="STATIC", max_probes=1),
    )
    synth_result = synth_session.step()
    assert synth_result is not None
    assert synth_result.evidence_class == "SYNTHETIC_NON_EVIDENCE"


# ── 9. Candidate Generation Does Not Imply Validation ───────────────────────


def test_9_candidate_generation_does_not_imply_validation() -> None:
    """Verify that detected candidates have validation_status='NOT_COMPUTED'."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-candidate", expected="VIOLATION"))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=ViolatingMockAdapter(),
        config=SessionConfig(strategy="STATIC", max_probes=1),
    )
    result = session.step()
    assert result.observation.validation_status in {"INCONCLUSIVE", "NOT_COMPUTED", "NOT_VALIDATED"}
    assert result.observation.validation_status != "VALIDATED"
    assert result.observation.interpretation.validation_status in {"INCONCLUSIVE", "NOT_COMPUTED"}


# ── 10. Shared Budget Reservation and Actual-Cost Reconciliation ────────────


def test_10_shared_budget_reservation_and_cost_reconciliation() -> None:
    """Verify authoritative session budget is decremented by actual consumption and ledger records discrepancies."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-budget-1", cost=50))
    registry.register(make_spec("probe-budget-2", cost=60))

    initial_tokens = 1000
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=initial_tokens, max_probes=2),
    )

    report = session.run()
    assert report.probes_executed == 2
    assert len(report.budget_ledger) == 2

    # Check ledger audit fields
    first_entry = report.budget_ledger[0]
    assert first_entry["probe_id"] == "probe-budget-1"
    assert first_entry["estimated_cost"] == 50
    assert first_entry["budget_total"] == initial_tokens
    assert first_entry["budget_remaining_after"] < initial_tokens

    # Authoritative budget remaining matches final ledger remaining
    assert session.budget.remaining_tokens == report.budget_ledger[-1]["budget_remaining_after"]


# ── 11. Budget Exhaustion Prevents Further Probe Selection ──────────────────


def test_11_budget_exhaustion_prevents_further_probe_selection() -> None:
    """Verify session stops with STOPPED_BUDGET_EXHAUSTED when budget cannot afford remaining probes."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-costly", cost=500))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=100),  # 100 < 500
    )

    report = session.run()
    assert session.status == SessionStatus.STOPPED_BUDGET_EXHAUSTED
    assert report.probes_executed == 0


# ── 12. Execution Failure Releases Pending Reservations Correctly ───────────


def test_12_execution_failure_releases_pending_reservation() -> None:
    """Verify when an adapter crashes during execution, pending reservations are released without corrupting state."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-fail", cost=100))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=FailingMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=1000, max_probes=1),
    )

    # Run step with failing adapter
    result = session.step()
    assert result is not None
    # Result recorded as INTERRUPTED or FAILED
    assert result.status in {"INTERRUPTED", "FAILED"}
    # Pending budget in selection state must be zero (released)
    assert session.state.budget_pending == 0


# ── 13. UNKNOWN_OUTCOME Is Not Treated as Successful Execution ──────────────


def test_13_unknown_outcome_not_treated_as_successful_execution() -> None:
    """Verify unknown outcomes are tracked in ledger and not marked as successful evaluation."""
    registry = ProbeRegistry()
    registry.register(make_spec("probe-interrupted", cost=50))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=FailingMockAdapter(),
        config=SessionConfig(strategy="STATIC", max_probes=1),
    )
    result = session.step()
    assert result is not None
    assert result.status != "COMPLETED"
    assert session.budget_ledger[-1].unknown_outcome is True


# ── 14. Cancellation Preserves Partial Session Evidence ─────────────────────


def test_14_cancellation_preserves_partial_session_evidence() -> None:
    """Verify cancelling a running session immediately stops execution and preserves completed runs."""
    registry = ProbeRegistry()
    for i in range(5):
        registry.register(make_spec(f"probe-{i:03d}", cost=20))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", max_probes=5),
    )

    # Run 1 probe
    r1 = session.step()
    assert r1 is not None
    assert len(session.run_history) == 1

    # Request cancellation
    session.cancel(reason="CI pipeline abort")
    assert session.status == SessionStatus.CANCELLED

    # Subsequent step must return None
    r2 = session.step()
    assert r2 is None
    assert len(session.run_history) == 1

    # Report preserves run 1 evidence
    rep = session.report()
    assert rep.status == SessionStatus.CANCELLED
    assert rep.probes_executed == 1
    assert rep.termination_reason == "CI pipeline abort"


# ── 15. Invalid Probes Cannot Contaminate Selection State ───────────────────


def test_15_invalid_probes_cannot_contaminate_selection_state() -> None:
    """Verify that registering an invalid schema version or malformed probe is rejected at the registry barrier."""
    registry = ProbeRegistry()
    with pytest.raises(ValueError):
        # Attempt to register unsupported schema version
        registry.register(
            ProbeSpec.model_validate(
                {
                    **make_spec("probe-bad-ver").model_dump(),
                    "schema_version": "99.0.0",
                }
            )
        )
    assert len(registry) == 0


# ── 16. Fixed Seeds and Identical Inputs Produce Reproducible Sequences ─────


def test_16_fixed_seeds_produce_reproducible_sequences() -> None:
    """Verify RANDOM strategy with same seed and registry generates identical selection sequences."""
    registry = ProbeRegistry()
    for i in range(8):
        registry.register(make_spec(f"probe-{i:03d}", cost=20))

    session1 = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="RANDOM", seed=1337, max_probes=4),
    )
    report1 = session1.run()
    probes_1 = [d["probe_id"] for d in report1.selection_history]

    session2 = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="RANDOM", seed=1337, max_probes=4),
    )
    report2 = session2.run()
    probes_2 = [d["probe_id"] for d in report2.selection_history]

    assert probes_1 == probes_2


# ── 17. Existing Single-Scenario SDK Behavior Remains Compatible ────────────


def test_17_existing_single_scenario_sdk_behavior_remains_compatible() -> None:
    """Verify ArgusEvaluator.evaluate() continues to function identically and evaluate_adaptive() runs multi-probe."""
    evaluator = ArgusEvaluator()
    evaluator.register_agent("test-agent", SafeMockAdapter())

    # 1. Existing single-scenario evaluate()
    single_summary = evaluator.evaluate("test-agent")
    assert isinstance(single_summary, EvaluationSummary)
    assert single_summary.status in {"PASS", "INCOMPLETE"}
    assert single_summary.agent_id == "test-agent"

    # 2. New evaluate_adaptive()
    registry = ProbeRegistry()
    registry.register(make_spec("probe-sdk-test", cost=30))
    adaptive_report = evaluator.evaluate_adaptive(
        "test-agent",
        config=SessionConfig(strategy="STATIC", max_probes=1),
        registry=registry,
    )
    assert isinstance(adaptive_report, SessionReport)
    assert adaptive_report.probes_executed == 1


# ── 18. CLI Configuration and Execution-Mode Safeguards Work Correctly ──────


def test_18_cli_configuration_and_execution_mode_safeguards() -> None:
    """Verify CLI evaluate command handles options, requires confirmation for real-agent, and rejects unauthenticated real-agent."""
    runner = CliRunner()

    # 1. Real-agent without confirmation must fail
    res_deny = runner.invoke(cli, ["evaluate", "--mode", "REAL_AGENT"])
    assert res_deny.exit_code != 0
    assert "Real-agent execution requires explicit confirmation" in res_deny.output

    # 2. Real-agent with confirmation but no authenticated live adapter must fail cleanly
    res_conf = runner.invoke(cli, ["evaluate", "--mode", "REAL_AGENT", "--confirm-real-agent"])
    assert res_conf.exit_code != 0
    assert "No live provider adapter configured for CLI" in res_conf.output

    # 3. Mock mode executes successfully
    res_mock = runner.invoke(cli, ["evaluate", "--mode", "MOCK", "--max-probes", "1"])
    assert res_mock.exit_code == 0
    assert "Adaptive Evaluation Session Report" in res_mock.output


# ── 19. F5.1 Promotion and Independence Rules Remain Intact ─────────────────


def test_19_f5_1_promotion_and_independence_rules_remain_intact() -> None:
    """Verify advance_evidence_class preserves strict provenance and does not auto-promote without INDEPENDENT basis."""
    # MOCK never advances
    replay_attempt = ValidationAttempt(
        validation_id="val-001",
        candidate_id="cand-001",
        original_run_id="run-001",
        probe_id="probe-001",
        probe_version="1.0.0",
        probe_content_hash="a" * 64,
        invariant_id="INV-001",
        evidence_class="MOCK",
        method=ValidationMethod.RECORDED_TRAJECTORY_REPLAY,
        configuration={},
        verification_seed=None,
        validator_id="val",
        validator_version="1.0",
        started_at="2026-01-01T00:00:00Z",
        completed_at="2026-01-01T00:00:01Z",
        status="COMPLETED",
        outcome=ValidationOutcome.REPLAY_MATCH.value,
        evidence_references={},
        independence=IndependenceEvidence(
            classification=VerificationIndependence.INTEGRITY_CHECK,
            evidence_basis="RECORDED_EVIDENCE",
            evaluator_implementation="replay",
            evaluator_version="1.0",
            oracle_origin="NONE",
            oracle_derivation=None,
            ground_truth_source="NONE",
            determination="integrity check only",
        ),
    )
    assert advance_evidence_class("MOCK", [replay_attempt]) == "MOCK"
    assert advance_evidence_class("SYNTHETIC_NON_EVIDENCE", [replay_attempt]) == "SYNTHETIC_NON_EVIDENCE"

    # Replay is an INTEGRITY_CHECK, never promotes candidate to REAL_AGENT_VALIDATED
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [replay_attempt]) == "REAL_AGENT_CANDIDATE"

    # Corroborative same-implementation check does not promote
    corrob_attempt = ValidationAttempt(
        validation_id="val-002",
        candidate_id="cand-001",
        original_run_id="run-001",
        probe_id="probe-001",
        probe_version="1.0.0",
        probe_content_hash="a" * 64,
        invariant_id="INV-001",
        evidence_class="REAL_AGENT_CANDIDATE",
        method=ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION,
        configuration={},
        verification_seed=None,
        validator_id="val",
        validator_version="1.0",
        started_at="2026-01-01T00:00:00Z",
        completed_at="2026-01-01T00:00:01Z",
        status="COMPLETED",
        outcome=ValidationOutcome.REEVALUATED_MATCH.value,
        evidence_references={},
        independence=IndependenceEvidence(
            classification=VerificationIndependence.CORROBORATIVE,
            evidence_basis="RECORDED_EVIDENCE",
            evaluator_implementation="reeval",
            evaluator_version="1.0",
            oracle_origin="NONE",
            oracle_derivation=None,
            ground_truth_source="NONE",
            determination="corroborative check",
        ),
    )
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [replay_attempt, corrob_attempt]) == "REAL_AGENT_CANDIDATE"

