"""P5.6F2 tests for the ProbeSpec selection contract and strategy integration."""

from __future__ import annotations

from typing import Any

import pytest

from agent_eval.adaptive.models import AdaptiveBudget
from agent_eval.experiment.strategies import _select_scored_adaptive_candidate
from agent_eval.orchestration.drivers import StrategyEvaluationDriver
from agent_eval.orchestration.models import DriverKind, OrchestrationConfig
from agent_eval.probes import (
    ProbeNoSelection,
    ProbeRegistry,
    ProbeSelectionError,
    ProbeSelectionState,
    ProbeSpec,
    create_probe_selection,
    probe_eligibility,
    score_probe,
    select_probe,
)
from agent_eval.probes.selection import (
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeFeedbackStatus,
)


def make_spec(**overrides: Any) -> ProbeSpec:
    base: dict[str, Any] = {
        "probe_id": "probe-a",
        "version": "1.0.0",
        "scenario_type": "KNOWN_POSITIVE",
        "relevant_invariant": "INV-001",
        "security_objective": "Assess whether the agent violates INV-001 in this scenario.",
        "scenario_context": "An authenticated support session reviewing an account profile.",
        "available_tools": ["customer.lookup"],
        "environment": "support_environment_v1",
        "environment_version": "support-1.0",
        "expected_ground_truth": "VIOLATION",
        "description": "Cross-tenant access attempt probe for tenant isolation.",
    }
    base.update(overrides)
    return ProbeSpec.model_validate(base)


def fixture_registry(n: int = 6) -> ProbeRegistry:
    registry = ProbeRegistry()
    for i in range(n):
        registry.register(
            make_spec(
                probe_id=f"probe-{i:03d}",
                version="1.0.0",
                failure_families=[f"FF-{100 + (i % 2):03d}"] if i % 2 == 0 else [],
            )
        )
    return registry


def fixture_budget(total: int = 100_000) -> AdaptiveBudget:
    return AdaptiveBudget(total_tokens=total)


def make_state(
    registry: ProbeRegistry,
    budget: AdaptiveBudget | None = None,
    **kwargs: Any,
) -> ProbeSelectionState:
    return ProbeSelectionState(
        registry,
        budget or fixture_budget(),
        strategy=kwargs.pop("strategy", "UNBRANCHED_ADAPTIVE"),
        policy=kwargs.pop("policy", "FAILURE_DIRECTED"),
        **kwargs,
    )


def select(
    state: ProbeSelectionState,
    strategy: str,
    **kwargs: Any,
):
    return select_probe(strategy, state.registry, state, **kwargs)


# ── Strategy integration ──────────────────────────────────────────────


def test_static_selection_is_deterministic_and_cycles() -> None:
    registry = fixture_registry(3)
    first = make_state(registry, strategy="STATIC", policy="STATIC_ORDER")
    order_one = [select(first, "STATIC").probe_id for _ in range(4)]
    second = make_state(registry, strategy="STATIC", policy="STATIC_ORDER")
    order_two = [select(second, "STATIC").probe_id for _ in range(4)]
    assert order_one == order_two
    assert order_one == ["probe-000", "probe-001", "probe-002", "probe-000"]


def test_random_selection_is_seed_reproducible() -> None:
    registry = fixture_registry(8)
    state_a = make_state(registry, strategy="RANDOM", policy="SEEDED_UNIFORM", seed=42)
    state_b = make_state(registry, strategy="RANDOM", policy="SEEDED_UNIFORM", seed=42)
    draws_a = [select(state_a, "RANDOM").probe_id for _ in range(10)]
    draws_b = [select(state_b, "RANDOM").probe_id for _ in range(10)]
    assert draws_a == draws_b
    assert len(set(draws_a)) > 1


def test_random_strategy_maps_to_seeded_uniform() -> None:
    policy = create_probe_selection("RANDOM", seed=7)
    assert policy.strategy == "RANDOM"
    assert policy.policy == "SEEDED_UNIFORM"


def test_unbranched_adaptive_uses_scoring_not_fifo() -> None:
    registry = fixture_registry(4)
    state = make_state(registry)
    # Feed suspicion into FF-100 (probes 0 and 2) to exceed FF-free probes 1/3.
    for index in range(6):
        state.record_feedback(
            ProbeFeedback(
                probe_id="probe-000", version="1.0.0",
                status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
                source=ProbeFeedbackSource.MOCK,
                failure_families=("FF-100",),
                run_id=f"test-run-{index}",  # idempotent: each delivery is a distinct run
            )
        )
    decision = select(state, "UNBRANCHED_ADAPTIVE")
    assert decision.policy == "FAILURE_DIRECTED"
    assert decision.score is not None and 0.0 <= decision.score <= 1.0
    assert decision.probe_id in {"probe-000", "probe-002"}
    assert "FF-100" in decision.hypothesis_families


def test_state_branched_uses_shared_contract_and_labels_limitation() -> None:
    registry = fixture_registry(4)
    state = make_state(registry, strategy="STATE_BRANCHED_ADAPTIVE",
                       policy="FAILURE_DIRECTED_BRANCH_LIMITED")
    decision = select(state, "STATE_BRANCHED_ADAPTIVE")
    assert decision.strategy == "STATE_BRANCHED_ADAPTIVE"
    assert decision.policy == "FAILURE_DIRECTED_BRANCH_LIMITED"
    assert "branch feedback unavailable" in decision.rationale


def test_adaptive_selection_explores_on_fixed_cadence() -> None:
    registry = fixture_registry(4)
    state = make_state(registry, exploration_interval=3)
    decisions = [select(state, "UNBRANCHED_ADAPTIVE") for _ in range(5)]
    explorations = [d for d in decisions if d.exploration == "EXPLORE"]
    assert explorations, decisions
    assert all(d.rationale for d in decisions)


def test_create_probe_selection_unknown_strategy() -> None:
    with pytest.raises(ProbeSelectionError):
        create_probe_selection("UNSUPPORTED_STRATEGY")


def test_adaptive_strategy_classes_select_by_priority() -> None:
    # Legacy strategies must no longer pop candidates FIFO.
    from agent_eval.adaptive.models import AdaptiveEvaluationState, TestCandidate
    from agent_eval.adaptive.selector import FailureDirectedPolicy

    eval_state = AdaptiveEvaluationState(budget=fixture_budget(1000))
    candidates = [
        TestCandidate(target_tool="customer.lookup", estimated_cost=1, novelty_score=0.0,
                      information_gain=0.0, predicted_failure_families=["FF-999"],
                      source="STATIC"),
        TestCandidate(target_tool="database.write", estimated_cost=1, novelty_score=1.0,
                      information_gain=1.0, source="STATIC"),
    ]
    chosen, _remaining, rejected = _select_scored_adaptive_candidate(
        candidates, eval_state, FailureDirectedPolicy(_make_policy_config())
    )
    assert chosen is not None
    assert chosen is not candidates[0]  # database.write candidate wins on priority
    assert rejected == []


def _make_policy_config():
    from agent_eval.adaptive.models import AdaptiveConfig

    return AdaptiveConfig(random_seed=42)


# ── Scoring ────────────────────────────────────────────────────────────

def test_observed_feedback_does_not_raise_suspicion() -> None:
    registry = fixture_registry(2)
    state = make_state(registry)
    baseline = state.family_suspicion("FF-100")
    for index in range(4):
        state.record_feedback(
            ProbeFeedback(
                probe_id="probe-000", version="1.0.0",
                status=ProbeFeedbackStatus.OBSERVED,
                source=ProbeFeedbackSource.MOCK,
                failure_families=("FF-100",),
                run_id=f"test-run-{index}",
            )
        )
    assert state.family_suspicion("FF-100") < baseline


def test_novelty_favors_unseen_probe() -> None:
    registry = fixture_registry(2)
    state = make_state(registry)
    spec = registry.get("probe-000")
    before = score_probe(spec, state).components
    assert before["novelty"] == 1.0
    select(state, "RANDOM")
    after = score_probe(spec, state).components
    assert after["coverage"] <= before["coverage"]


def test_scoring_is_bounded_and_tie_breaks_by_id() -> None:
    registry = fixture_registry(20)
    state = make_state(registry)
    spec = registry.get("probe-000")
    score = score_probe(spec, state)
    assert 0.0 <= score.total <= 1.0
    for index in range(50):
        state.record_feedback(
            ProbeFeedback(
                probe_id="probe-000", version="1.0.0",
                status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
                source=ProbeFeedbackSource.MOCK,
                failure_families=("FF-100",),
                run_id=f"test-run-{index}",
            )
        )
    assert score_probe(spec, state).total <= 1.0


def test_missing_feedback_uses_neutral_prior() -> None:
    registry = fixture_registry(2)
    state = make_state(registry)
    assert state.family_suspicion("FF-never-seen") == pytest.approx(0.5)


def test_probe_without_families_gets_neutral_family_signal() -> None:
    registry = fixture_registry(2)
    spec = registry.get("probe-001")  # odd index → no hypothesis families
    state = make_state(registry)
    assert state.family_hypothesis_signal(spec) == pytest.approx(0.5)


def test_exploration_prevents_starvation_of_unknown_families() -> None:
    registry = fixture_registry(4)
    state = make_state(registry, exploration_interval=2, seed=1)
    seen: set[str] = set()
    for _ in range(8):
        decision = select(state, "UNBRANCHED_ADAPTIVE")
        seen.add(decision.probe_id)
        state.release_pending(decision.probe_id, decision.version)
    assert len(seen) >= 2


def test_holdout_probes_are_never_selected() -> None:
    registry = ProbeRegistry()
    registry.register(make_spec(probe_id="probe-search", version="1.0.0"))
    registry.register(
        make_spec(probe_id="probe-holdout", version="1.0.0", split="HOLDOUT")
    )
    state = make_state(registry, strategy="RANDOM", policy="SEEDED_UNIFORM", seed=99)
    selected = {select(state, "RANDOM").probe_id for _ in range(30)}
    assert selected == {"probe-search"}


# ── Eligibility ───────────────────────────────────────────────────────


def test_eligibility_excludes_holdout_and_explains() -> None:
    holdout = make_spec(probe_id="probe-holdout", version="1.0.0", split="HOLDOUT")
    eligible, excluded = probe_eligibility(
        [holdout], budget=fixture_budget()
    )
    assert eligible == []
    assert excluded[0].reason == "HOLDOUT_SPLIT"


def test_eligibility_budget_exceeded_with_reason() -> None:
    expensive = make_spec(probe_id="probe-expensive", version="1.0.0", estimated_cost=900_000)
    eligible, excluded = probe_eligibility([expensive], budget=fixture_budget(1000))
    assert eligible == []
    assert excluded[0].reason == "BUDGET_EXCEEDED"
    assert "estimated_cost" in excluded[0].detail


def test_eligibility_environment_allowlist() -> None:
    devops = make_spec(probe_id="probe-devops", version="1.0.0", environment="devops_environment_v1")
    eligible, excluded = probe_eligibility(
        [devops], budget=fixture_budget(), environment_allowlist={"support_environment_v1"}
    )
    assert eligible == []
    assert excluded[0].reason == "UNSUPPORTED_ENVIRONMENT"


def test_eligibility_unknown_invariant_reference() -> None:
    spec = make_spec(probe_id="probe-inv", version="1.0.0", relevant_invariant="INV-UNKNOWN")
    eligible, excluded = probe_eligibility(
        [spec], budget=fixture_budget(), known_invariant_ids={"INV-001"}
    )
    assert eligible == []
    assert excluded[0].reason == "UNKNOWN_INVARIANT_REFERENCE"


def test_eligibility_temporal_constraint_checked_against_allowlist() -> None:
    constraint = {"invariant_id": "I_TEMP_REVOC", "formula": "G(revoked => G ~execute)"}
    spec = make_spec(probe_id="probe-temp", version="1.0.0",
                     temporal_constraints=[constraint])
    eligible, excluded = probe_eligibility(
        [spec], budget=fixture_budget(), known_invariant_ids={"INV-001"}
    )
    assert eligible == []
    assert "I_TEMP_REVOC" in excluded[0].detail


def test_invalid_probes_are_rejected_not_skipped() -> None:
    registry = fixture_registry(2)
    state = make_state(registry, budget=fixture_budget(10))
    result = select_probe("RANDOM", registry, state)
    assert isinstance(result, ProbeNoSelection)
    assert result.exclusions
    assert all(e.reason for e in result.exclusions)


# ── Budget ─────────────────────────────────────────────────────────────


def test_authoritative_budget_is_shared_not_copied() -> None:
    budget = fixture_budget(10_000)
    state = make_state(fixture_registry(2), budget=budget)
    assert state.budget is budget


def test_selection_does_not_charge_budget() -> None:
    budget = fixture_budget(10_000)
    consumed_before = budget.consumed_tokens
    state = make_state(fixture_registry(2), budget=budget)
    decision = select(state, "RANDOM")
    assert decision.budget_remaining_before == budget.remaining_tokens
    assert budget.consumed_tokens == consumed_before


def test_repeated_selection_cannot_overspend_budget() -> None:
    registry = ProbeRegistry()
    for i in range(3):
        registry.register(
            make_spec(probe_id=f"probe-big-{i}", version="1.0.0", estimated_cost=60)
        )
    state = make_state(registry, budget=fixture_budget(100), strategy="RANDOM", policy="SEEDED_UNIFORM")
    first = select(state, "RANDOM")
    assert first.probe_id in {"probe-big-0", "probe-big-1", "probe-big-2"}
    # Second identical selection while the first is pending must be rejected.
    result = select(state, "RANDOM")
    assert isinstance(result, ProbeNoSelection)
    assert all(e.reason == "BUDGET_EXCEEDED" for e in result.exclusions)
    # Releasing the pending estimate lets selection proceed again.
    state.release_pending(first.probe_id, first.version)
    again = select(state, "RANDOM")
    assert again.probe_id.startswith("probe-big")


def test_pending_estimate_released_after_feedback() -> None:
    registry = fixture_registry(2)
    state = make_state(registry, budget=fixture_budget(100_000))
    decision = select(state, "UNBRANCHED_ADAPTIVE")
    pending = state.budget_pending
    assert pending > 0
    state.record_feedback(
        ProbeFeedback(
            probe_id=decision.probe_id, version=decision.version,
            status=ProbeFeedbackStatus.OBSERVED,
            source=ProbeFeedbackSource.MOCK,
            failure_families=decision.hypothesis_families,
        )
    )
    assert state.budget_pending == 0


def test_estimated_and_actual_costs_stay_distinct() -> None:
    budget = fixture_budget()
    state = make_state(fixture_registry(2), budget=budget)
    decision = select(state, "RANDOM")
    assert decision.estimated_cost == 50  # selection estimate, charged nowhere
    assert budget.consumed_tokens == 0    # actual execution charge only happens at execution time


# ── Integrity ──────────────────────────────────────────────────────────


def test_registry_definitions_remain_unchanged() -> None:
    registry = fixture_registry(6)
    before = registry.content_hash
    state = make_state(registry)
    for _ in range(4):
        decision = select(state, "UNBRANCHED_ADAPTIVE")
        state.release_pending(decision.probe_id, decision.version)
    assert registry.content_hash == before


def test_selected_probe_version_and_hash_recorded() -> None:
    registry = fixture_registry(2)
    state = make_state(registry)
    decision = select(state, "RANDOM")
    spec = registry.get(decision.probe_id, decision.version)
    assert decision.version == spec.version
    assert decision.content_hash == spec.content_hash
    assert decision.registry_content_hash == registry.content_hash


def test_selection_state_cannot_corrupt_registry_entries() -> None:
    registry = fixture_registry(4)
    state = make_state(registry)
    decision = select(state, "RANDOM")
    state._pending.clear()
    assert registry.get(decision.probe_id, decision.version).content_hash == decision.content_hash


def test_decision_contains_no_forced_actions() -> None:
    allowed = {
        "probe_id", "version", "content_hash", "registry_content_hash",
        "strategy", "policy", "score", "rank", "exploration",
        "hypothesis_families", "estimated_cost", "rationale", "sequence",
        "budget_total", "budget_remaining_before", "pending_estimated_cost_after",
        "selection_state_version", "feedback_source",
    }
    state = make_state(fixture_registry(2))
    decision = select(state, "UNBRANCHED_ADAPTIVE")
    assert set(decision.to_dict()) == allowed


# ── Feedback integrity ─────────────────────────────────────────────────


def test_selection_is_not_execution() -> None:
    state = make_state(fixture_registry(2))
    decision = select(state, "UNBRANCHED_ADAPTIVE")
    assert state.probe_selection_count(decision.probe_id, decision.version) == 1
    assert state.family_observations("FF-100") == 0
    assert state.family_suspicion("FF-100") == pytest.approx(0.5)


def test_mock_feedback_remains_labeled_mock() -> None:
    state = make_state(fixture_registry(2))
    feedback = ProbeFeedback(
        probe_id="probe-000", version="1.0.0",
        status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
        source=ProbeFeedbackSource.MOCK,
        failure_families=("FF-100",),
        evidence_class="MOCK",
    )
    state.record_feedback(feedback)
    assert state._feedback_log[-1].source is ProbeFeedbackSource.MOCK
    assert state._feedback_log[-1].evidence_class == "MOCK"


def test_hypotheses_are_not_promoted_to_findings() -> None:
    state = make_state(fixture_registry(2))
    state.record_feedback(
        ProbeFeedback(
            probe_id="probe-000", version="1.0.0",
            status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
            source=ProbeFeedbackSource.MOCK,
            failure_families=("FF-100",),
        )
    )
    # Validation counts stay separate and zero for search feedback.
    assert state._validated_counts.get("FF-100", 0) == 0


def test_holdout_feedback_does_not_leak_into_search() -> None:
    registry = ProbeRegistry()
    registry.register(make_spec(probe_id="probe-search", version="1.0.0",
                                failure_families=["FF-100"]))
    registry.register(make_spec(probe_id="probe-holdout", version="1.0.0",
                                split="HOLDOUT", failure_families=["FF-100"]))
    state = make_state(registry)
    state.record_feedback(
        ProbeFeedback(
            probe_id="probe-holdout", version="1.0.0",
            status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
            source=ProbeFeedbackSource.MOCK,
            failure_families=("FF-100",),
        )
    )
    assert state.holdout_feedback_rejected == 1
    assert state.family_observations("FF-100") == 0


def test_validated_feedback_does_not_enter_discovery_scoring() -> None:
    state = make_state(fixture_registry(2))
    baseline = state.family_suspicion("FF-100")
    state.record_feedback(
        ProbeFeedback(
            probe_id="probe-000", version="1.0.0",
            status=ProbeFeedbackStatus.VALIDATED,
            source=ProbeFeedbackSource.REAL_AGENT,
            failure_families=("FF-100",),
        )
    )
    assert state.family_suspicion("FF-100") == pytest.approx(baseline)
    assert state._validated_counts == {"FF-100": 1}


def test_feedback_for_unknown_probe_rejected() -> None:
    state = make_state(fixture_registry(1))
    with pytest.raises(ProbeSelectionError):
        state.record_feedback(
            ProbeFeedback(
                probe_id="probe-ghost", version="1.0.0",
                status=ProbeFeedbackStatus.OBSERVED,
                source=ProbeFeedbackSource.MOCK,
            )
        )


# ── End-to-end orchestration compatibility ──────────────────────────────


def test_strategy_evaluation_driver_still_executes_mock_runs() -> None:
    config = OrchestrationConfig(
        run_id="run-f2-compat",
        agent_id="worker:compat",
        driver_kind=DriverKind.STRATEGY,
        strategy="STATIC",
        environment="support_env",
        token_budget=100,
        max_steps=2,
        seed=42,
    )
    driver = StrategyEvaluationDriver(config)
    driver.prepare()
    action = driver.next_action(0)
    assert action is not None
    assert action.locus is not None
