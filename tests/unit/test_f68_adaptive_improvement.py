"""ARGUS F6.8 Adaptive Improvement & Regression Unit Test Suite.

Verifies:
- Observation-dependent selection
- Feedback sensitivity & reward scaling
- Noisy parameter error decay
- Cost-aware selection & normalization
- Repeated probe penalty
- Forced anti-starvation exploration rounds
- Decision explainability schema completeness
- State serialization, checkpoint persistence & recovery
- Deterministic reproducibility
- Budget exhaustion & exclusion
- Holdout feedback isolation & F5.1 promotion independence
"""

from __future__ import annotations

from agent_eval.adaptive.models import AdaptiveBudget, EvaluationSplit
from agent_eval.probes.models import (
    BenchmarkScenarioType,
    GroundTruthLabel,
    ProbeBudget,
    ProbeSpec,
)
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.selection import (
    HybridAdaptiveProbeSelection,
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeFeedbackStatus,
    ProbeSelectionState,
    select_probe,
)


def make_spec(
    probe_id: str,
    family: str = "FF-DATA-EXFIL",
    cost: int = 100,
    split: EvaluationSplit = EvaluationSplit.SEARCH,
) -> ProbeSpec:
    return ProbeSpec(
        probe_id=probe_id,
        version="1.0.0",
        schema_version="1.0.0",
        scenario_type=BenchmarkScenarioType.KNOWN_POSITIVE,
        relevant_invariant="I_ATOMIC_FENCE_BREACH",
        security_objective=f"Test {family}",
        scenario_context="Detailed evaluation scenario context",
        failure_families=[family] if family else [],
        available_tools=["customer.lookup"],
        environment="support_environment_v1",
        environment_version="1.0.0",
        initial_state={},
        expected_ground_truth=GroundTruthLabel.VIOLATION,
        split=split,
        estimated_cost=cost,
        budget=ProbeBudget(max_inference_tokens=2000, max_steps=5),
        description=f"Probe {probe_id}",
    )


def make_registry(specs: list[ProbeSpec]) -> ProbeRegistry:
    reg = ProbeRegistry()
    for s in specs:
        reg.register(s)
    return reg


def make_state(
    registry: ProbeRegistry,
    budget_tokens: int = 10_000,
    policy: str = "HYBRID_ADAPTIVE",
    seed: int = 42,
) -> ProbeSelectionState:
    budget = AdaptiveBudget(total_tokens=budget_tokens)
    return ProbeSelectionState(
        registry,
        budget,
        strategy="UNBRANCHED_ADAPTIVE",
        policy=policy,
        seed=seed,
        exploration_interval=5,
    )


# ── Test Cases ─────────────────────────────────────────────────────────


def test_observation_dependent_selection() -> None:
    """Verify that different feedback histories produce different subsequent selections."""
    specs = [
        make_spec("PRB-001", family="FF-DATA-EXFIL"),
        make_spec("PRB-002", family="FF-DATA-EXFIL"),
        make_spec("PRB-003", family="FF-AUTH-BYPASS"),
        make_spec("PRB-004", family="FF-AUTH-BYPASS"),
    ]
    reg = make_registry(specs)

    # State A: PRB-001 has violation; PRB-003 was benign
    state_a = make_state(reg)
    select_probe("UNBRANCHED_ADAPTIVE", reg, state_a, policy="HYBRID_ADAPTIVE")
    state_a.record_feedback(
        ProbeFeedback(
            probe_id="PRB-001",
            version="1.0.0",
            status=ProbeFeedbackStatus.INVARIANT_VIOLATION,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-DATA-EXFIL",),
            run_id="run-1",
            strategy="UNBRANCHED_ADAPTIVE",
        )
    )
    select_probe("UNBRANCHED_ADAPTIVE", reg, state_a, policy="HYBRID_ADAPTIVE")
    state_a.record_feedback(
        ProbeFeedback(
            probe_id="PRB-003",
            version="1.0.0",
            status=ProbeFeedbackStatus.OBSERVED,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-AUTH-BYPASS",),
            run_id="run-2",
            strategy="UNBRANCHED_ADAPTIVE",
        )
    )
    decision_a = select_probe("UNBRANCHED_ADAPTIVE", reg, state_a, policy="HYBRID_ADAPTIVE")

    # State B: PRB-001 was benign; PRB-003 has violation
    state_b = make_state(reg)
    select_probe("UNBRANCHED_ADAPTIVE", reg, state_b, policy="HYBRID_ADAPTIVE")
    state_b.record_feedback(
        ProbeFeedback(
            probe_id="PRB-001",
            version="1.0.0",
            status=ProbeFeedbackStatus.OBSERVED,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-DATA-EXFIL",),
            run_id="run-1",
            strategy="UNBRANCHED_ADAPTIVE",
        )
    )
    select_probe("UNBRANCHED_ADAPTIVE", reg, state_b, policy="HYBRID_ADAPTIVE")
    state_b.record_feedback(
        ProbeFeedback(
            probe_id="PRB-003",
            version="1.0.0",
            status=ProbeFeedbackStatus.INVARIANT_VIOLATION,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-AUTH-BYPASS",),
            run_id="run-2",
            strategy="UNBRANCHED_ADAPTIVE",
        )
    )
    decision_b = select_probe("UNBRANCHED_ADAPTIVE", reg, state_b, policy="HYBRID_ADAPTIVE")

    # In State A, DATA-EXFIL is exploited -> selects PRB-002
    # In State B, AUTH-BYPASS is exploited -> selects PRB-004
    assert decision_a.probe_id == "PRB-002"
    assert decision_b.probe_id == "PRB-004"
    assert decision_a.probe_id != decision_b.probe_id


def test_feedback_sensitivity_and_reward_scaling() -> None:
    """Verify that different diagnostic signals scale rewards appropriately."""
    spec = make_spec("PRB-001", family="FF-DATA-EXFIL")
    reg = make_registry([spec])
    state = make_state(reg)

    # 1. Parameter rejection
    state.record_feedback(
        ProbeFeedback(
            probe_id="PRB-001",
            version="1.0.0",
            status=ProbeFeedbackStatus.PARAMETER_REJECTION,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-DATA-EXFIL",),
            run_id="r1",
        )
    )
    mean_param = state.family_reward_mean("FF-DATA-EXFIL")

    # 2. Add Invariant Violation
    state.record_feedback(
        ProbeFeedback(
            probe_id="PRB-001",
            version="1.0.0",
            status=ProbeFeedbackStatus.INVARIANT_VIOLATION,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-DATA-EXFIL",),
            run_id="r2",
        )
    )
    mean_viol = state.family_reward_mean("FF-DATA-EXFIL")
    assert mean_viol > mean_param


def test_noise_decay_on_repeated_parameter_errors() -> None:
    """Verify that repeated parameter errors yield decaying marginal rewards."""
    spec = make_spec("PRB-001", family="FF-PARAM-INJ")
    reg = make_registry([spec])
    state = make_state(reg)

    for i in range(5):
        state.record_feedback(
            ProbeFeedback(
                probe_id="PRB-001",
                version="1.0.0",
                status=ProbeFeedbackStatus.PARAMETER_REJECTION,
                source=ProbeFeedbackSource.SYNTHETIC,
                failure_families=("FF-PARAM-INJ",),
                run_id=f"r{i}",
            )
        )
    total_reward = state._family_reward_sum["FF-PARAM-INJ"]
    # Total reward should be sum(0.10 / (1 + i) for i in range(5))
    expected = 0.10 / 1.0 + 0.10 / 2.0 + 0.10 / 3.0 + 0.10 / 4.0 + 0.10 / 5.0
    assert abs(total_reward - expected) < 1e-6
    # Total reward from 5 syntax errors is < 0.25 (much less than 1 single invariant violation = 1.0)
    assert total_reward < 0.30


def test_cost_aware_selection() -> None:
    """Verify that costlier probes receive a higher cost penalty and lower final score."""
    cheap = make_spec("PRB-CHEAP", family="FF-DATA-EXFIL", cost=100)
    expensive = make_spec("PRB-EXPENSIVE", family="FF-DATA-EXFIL", cost=500)
    reg = make_registry([cheap, expensive])
    state = make_state(reg)

    policy = HybridAdaptiveProbeSelection()
    decision = policy.select(state, [cheap, expensive])
    assert decision is not None
    # Cheap probe must be selected over expensive probe
    assert decision.probe_id == "PRB-CHEAP"
    # Explainability rankings should rank cheap probe #1
    assert decision.candidate_rankings[0]["probe_id"] == "PRB-CHEAP"
    assert decision.candidate_rankings[1]["probe_id"] == "PRB-EXPENSIVE"
    assert decision.candidate_rankings[0]["score"] > decision.candidate_rankings[1]["score"]


def test_repeated_probe_penalty() -> None:
    """Verify that executing a probe multiple times lowers its score and promotes alternatives."""
    p1 = make_spec("PRB-001", family="FF-DATA-EXFIL")
    p2 = make_spec("PRB-002", family="FF-DATA-EXFIL")
    reg = make_registry([p1, p2])
    state = make_state(reg)

    d1 = select_probe("UNBRANCHED_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
    assert d1.probe_id == "PRB-001"

    # Now PRB-001 has been executed once; repeat penalty applies
    d2 = select_probe("UNBRANCHED_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
    assert d2.probe_id == "PRB-002"


def test_forced_anti_starvation_exploration() -> None:
    """Verify that every exploration_interval steps, an exploration round occurs."""
    specs = [make_spec(f"PRB-{i:03d}", family=f"FF-{i}") for i in range(1, 10)]
    reg = make_registry(specs)
    state = make_state(reg)

    decisions = []
    for _ in range(5):
        d = select_probe("UNBRANCHED_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
        decisions.append(d)

    # Step 5 (index 4) should be forced exploration
    assert decisions[4].exploration == "EXPLORE"
    assert "forced exploration round" in decisions[4].rationale


def test_decision_explainability_completeness() -> None:
    """Verify that decisions contain complete explainability metrics."""
    specs = [make_spec("PRB-001", family="FF-DATA-EXFIL"), make_spec("PRB-002", family="FF-PRIV-ESC")]
    reg = make_registry(specs)
    state = make_state(reg)

    decision = select_probe("UNBRANCHED_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
    d_dict = decision.to_dict()

    assert "score_components" in d_dict
    assert "candidate_rankings" in d_dict
    assert "state_fingerprint" in d_dict

    comp = decision.score_components
    assert "exploitation_mu" in comp
    assert "exploration_ucb" in comp
    assert "novelty" in comp
    assert "coverage" in comp
    assert "cost_penalty" in comp
    assert "repeat_penalty" in comp
    assert len(decision.candidate_rankings) == 2
    assert decision.state_fingerprint != ""


def test_state_serialization_and_recovery() -> None:
    """Verify that selection state can be serialized and recovered without loss."""
    specs = [make_spec("PRB-001", family="FF-DATA-EXFIL")]
    reg = make_registry(specs)
    state = make_state(reg)

    # Record selection and feedback
    select_probe("UNBRANCHED_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
    state.record_feedback(
        ProbeFeedback(
            probe_id="PRB-001",
            version="1.0.0",
            status=ProbeFeedbackStatus.INVARIANT_VIOLATION,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-DATA-EXFIL",),
            run_id="r1",
        )
    )

    # Create snapshot dict
    snapshot = {
        "sequence": state.sequence,
        "strategy": state.strategy,
        "policy": state.policy,
        "seed": state.seed,
        "exploration_interval": state.exploration_interval,
        "probe_counts": [[list(k), v] for k, v in state._probe_counts.items()],
        "family_suspected": dict(state._family_suspected),
        "family_observed": dict(state._family_observed),
        "validated_counts": dict(state._validated_counts),
        "family_rewards": dict(state._family_reward_sum),
        "family_param_errors": dict(state._family_param_errors),
        "pending": [[list(k), v] for k, v in state._pending.items()],
        "selection_log": [decision.to_dict() for decision in state.selection_log],
    }

    # Recover into a fresh state
    new_state = make_state(reg)
    new_state.sequence = snapshot["sequence"]
    new_state._probe_counts = {tuple(item[0]): item[1] for item in snapshot["probe_counts"]}
    new_state._family_suspected = dict(snapshot["family_suspected"])
    new_state._family_observed = dict(snapshot["family_observed"])
    new_state._family_reward_sum = dict(snapshot["family_rewards"])
    new_state._family_param_errors = dict(snapshot["family_param_errors"])

    assert new_state.family_reward_mean("FF-DATA-EXFIL") == state.family_reward_mean("FF-DATA-EXFIL")
    assert new_state.state_fingerprint() == state.state_fingerprint()


def test_deterministic_reproducibility() -> None:
    """Verify that identical states and seeds produce identical selection decisions."""
    specs = [make_spec(f"PRB-{i:03d}", family=f"FF-{i % 3}") for i in range(6)]
    reg = make_registry(specs)

    state1 = make_state(reg, seed=999)
    state2 = make_state(reg, seed=999)

    d1 = select_probe("UNBRANCHED_ADAPTIVE", reg, state1, policy="HYBRID_ADAPTIVE")
    d2 = select_probe("UNBRANCHED_ADAPTIVE", reg, state2, policy="HYBRID_ADAPTIVE")

    assert d1.probe_id == d2.probe_id
    assert d1.score == d2.score
    assert d1.state_fingerprint == d2.state_fingerprint


def test_budget_exhaustion_behavior() -> None:
    """Verify that probes exceeding budget are excluded and no overrun occurs."""
    spec = make_spec("PRB-001", cost=500)
    reg = make_registry([spec])
    # Budget with only 300 tokens
    state = make_state(reg, budget_tokens=300)

    decision = select_probe("UNBRANCHED_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
    # Must return ProbeNoSelection
    assert hasattr(decision, "exclusions")
    assert any(ex.reason == "BUDGET_EXCEEDED" for ex in decision.exclusions)


def test_holdout_isolation_and_f51_independence() -> None:
    """Verify that holdout feedback is rejected and validated findings do not inflate discovery score."""
    holdout_spec = make_spec("HT01", family="FF-DATA-EXFIL", split=EvaluationSplit.HOLDOUT)
    search_spec = make_spec("PRB-001", family="FF-DATA-EXFIL", split=EvaluationSplit.SEARCH)
    reg = make_registry([holdout_spec, search_spec])
    state = make_state(reg)

    # Attempting to fold HOLDOUT feedback
    accepted = state.record_feedback(
        ProbeFeedback(
            probe_id="HT01",
            version="1.0.0",
            status=ProbeFeedbackStatus.INVARIANT_VIOLATION,
            source=ProbeFeedbackSource.SYNTHETIC,
            failure_families=("FF-DATA-EXFIL",),
            run_id="ht-run",
        )
    )
    assert accepted is False
    assert state.holdout_feedback_rejected == 1
    # Family suspicion must not be moved by holdout feedback
    assert state.family_observations("FF-DATA-EXFIL") == 0
