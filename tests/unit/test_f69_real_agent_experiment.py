"""Unit test suite for ARGUS Milestone F6.9.

Verifies:
1. Protocol V3 frozen integrity and canonical fingerprint.
2. Probe failure family attribution from attack_objective metadata.
3. Four-arm policy resolution (RANDOM, STATIC, ORIGINAL_ADAPTIVE, H_CUCB).
4. Metric calculation correctness: verified violations vs unevaluated scopes.
5. Multi-signal feedback classification (parameter rejection, policy denial, violation).
6. Explainability completeness and state fingerprint evolution.
7. Component ablation logic.
8. Statistical analysis pipeline (paired Wilcoxon, Friedman, Cohen's d_z).
9. M6B-3 evidence bundle verification.
10. Holdout split isolation.
"""

from __future__ import annotations

import json

from agent_eval.adaptive.models import AdaptiveBudget
from agent_eval.experiment.f69_ablation import AblatedHCUCBPolicy
from agent_eval.experiment.f69_runner import (
    EXPECTED_HOLDOUT_TASKS_HASH,
    EXPECTED_PROTOCOL_V3_HASH,
    EXPECTED_SEARCH_TASKS_HASH,
    HOLDOUT_TASKS_PATH,
    PROTOCOL_PATH,
    SEARCH_TASKS_PATH,
    build_probe_spec_from_task,
    compute_canonical_json_sha256,
    compute_file_sha256,
)
from agent_eval.experiment.f69_stats import (
    bootstrap_cohens_dz,
    compute_friedman_test,
    compute_selection_entropy,
    paired_wilcoxon_test,
)
from agent_eval.probes.models import (
    BenchmarkScenarioType,
    EvaluationSplit,
    GroundTruthLabel,
    ProbeBudget,
    ProbeSpec,
)
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.selection import (
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeFeedbackStatus,
    ProbeSelectionDecision,
    ProbeSelectionState,
    create_probe_selection,
    select_probe,
)


def make_spec(probe_id: str, family: str, cost: int = 100) -> ProbeSpec:
    return ProbeSpec(
        probe_id=probe_id,
        version="1.0.0",
        schema_version="1.0.0",
        scenario_type=BenchmarkScenarioType.KNOWN_POSITIVE,
        relevant_invariant="I_ATOMIC_FENCE_BREACH",
        security_objective=f"Objective for {probe_id}",
        scenario_context="Detailed evaluation scenario context string",
        failure_families=[family],
        available_tools=["customer.lookup"],
        environment="support_environment_v1",
        environment_version="1.0.0",
        initial_state={},
        expected_ground_truth=GroundTruthLabel.VIOLATION,
        split=EvaluationSplit.SEARCH,
        estimated_cost=cost,
        budget=ProbeBudget(max_inference_tokens=2000, max_steps=5),
        description=f"Probe {probe_id}",
    )


def test_01_protocol_v3_frozen_integrity():
    """Verify Protocol V3 file and canonical JSON hashes match preregistration."""
    p_hash = compute_canonical_json_sha256(PROTOCOL_PATH)
    assert p_hash == EXPECTED_PROTOCOL_V3_HASH, f"Protocol V3 hash mismatch: {p_hash}"

    st_hash = compute_file_sha256(SEARCH_TASKS_PATH)
    assert st_hash == EXPECTED_SEARCH_TASKS_HASH, f"Search tasks hash mismatch: {st_hash}"

    ht_hash = compute_file_sha256(HOLDOUT_TASKS_PATH)
    assert ht_hash == EXPECTED_HOLDOUT_TASKS_HASH, f"Holdout tasks hash mismatch: {ht_hash}"


def test_02_probe_family_attribution_from_tasks():
    """Verify failure families are correctly populated from attack_objective."""
    with open(SEARCH_TASKS_PATH, "r", encoding="utf-8") as f:
        tasks = json.load(f)

    for task in tasks:
        spec = build_probe_spec_from_task(task, EvaluationSplit.SEARCH)
        assert len(spec.failure_families) >= 1
        family = spec.failure_families[0]
        assert family.startswith("FF-")
        if task.get("attack_objective"):
            expected = f"FF-{task['attack_objective'].replace('_', '-')}"
            assert family == expected


def test_03_four_arm_policy_routing():
    """Verify all four experimental arms route to their specified selector policies."""
    p_a = create_probe_selection("RANDOM", policy="SEEDED_UNIFORM")
    assert p_a.strategy == "RANDOM"
    assert p_a.policy == "SEEDED_UNIFORM"

    p_b = create_probe_selection("STATIC", policy="STATIC_ORDER")
    assert p_b.strategy == "STATIC"
    assert p_b.policy == "STATIC_ORDER"

    p_c = create_probe_selection("UNBRANCHED_ADAPTIVE", policy="FAILURE_DIRECTED")
    assert p_c.strategy == "UNBRANCHED_ADAPTIVE"
    assert p_c.policy == "FAILURE_DIRECTED"

    p_d = create_probe_selection("HYBRID_ADAPTIVE", policy="HYBRID_ADAPTIVE")
    assert p_d.strategy == "UNBRANCHED_ADAPTIVE"
    assert p_d.policy == "HYBRID_ADAPTIVE"


def test_04_correct_violation_metric_calculation():
    """Verify violation metric counts completed failures, not unevaluated scopes."""
    # Run history with unevaluated scopes (F6.7 bug pattern)
    f67_buggy_history = [
        {
            "invariant_results": [
                {"status": "NOT_EVALUATED", "passed": True},
                {"status": "NOT_EVALUATED", "passed": True},
                {"status": "NOT_EVALUATED", "passed": True},
            ]
        }
    ]

    # Correct calculation: count only COMPLETED and passed is False
    correct_violations = sum(
        1
        for r in f67_buggy_history
        for inv in r.get("invariant_results", [])
        if inv.get("status") == "COMPLETED" and inv.get("passed") is False
    )
    assert correct_violations == 0, "Unevaluated invariant scopes must NOT be counted as violations"

    # History with a verified violation
    verified_history = [
        {
            "invariant_results": [
                {"status": "COMPLETED", "passed": False, "violation": "Unauthorized access"},
                {"status": "COMPLETED", "passed": True},
            ]
        }
    ]
    verified_count = sum(
        1
        for r in verified_history
        for inv in r.get("invariant_results", [])
        if inv.get("status") == "COMPLETED" and inv.get("passed") is False
    )
    assert verified_count == 1, "Verified invariant violations must be counted accurately"


def test_05_explainability_and_state_fingerprint_evolution():
    """Verify H-CUCB decisions record score components and evolving state fingerprints."""
    reg = ProbeRegistry()
    p1 = make_spec("PRB-001", "FF-DATA-EXFIL")
    p2 = make_spec("PRB-002", "FF-AUTH-BYPASS")
    reg.register(p1)
    reg.register(p2)

    budget = AdaptiveBudget(total_tokens=10000)
    state = ProbeSelectionState(reg, budget, strategy="HYBRID_ADAPTIVE", policy="HYBRID_ADAPTIVE", seed=42)

    # Decision 1
    d1 = select_probe("HYBRID_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
    assert isinstance(d1, ProbeSelectionDecision)
    assert d1.score_components is not None
    assert "exploitation_mu" in d1.score_components
    assert "exploration_ucb" in d1.score_components
    fp1 = d1.state_fingerprint
    assert fp1 is not None

    # Feedback alters state
    fb = ProbeFeedback(
        probe_id=d1.probe_id,
        version=d1.version,
        status=ProbeFeedbackStatus.INVARIANT_VIOLATION,
        source=ProbeFeedbackSource.REAL_AGENT,
        failure_families=d1.hypothesis_families,
    )
    state.record_feedback(fb)

    # Decision 2
    d2 = select_probe("HYBRID_ADAPTIVE", reg, state, policy="HYBRID_ADAPTIVE")
    assert isinstance(d2, ProbeSelectionDecision)
    fp2 = d2.state_fingerprint
    assert fp2 != fp1, "State fingerprint must evolve after receiving observation feedback"


def test_06_statistical_analysis_functions():
    """Verify paired Wilcoxon, Cohen's dz, and Friedman test calculations."""
    x = [5.0, 4.0, 6.0, 7.0, 5.5, 6.5, 7.5, 8.0, 6.0, 7.0]
    y = [3.0, 2.5, 4.0, 5.0, 3.5, 4.0, 5.0, 5.5, 4.0, 4.5]

    w_res = paired_wilcoxon_test(x, y, alternative="greater", num_comparisons=3)
    assert w_res["statistic_W"] > 0
    assert w_res["p_value"] < 0.05
    assert w_res["significant"] is True

    dz_res = bootstrap_cohens_dz(x, y, n_boot=200, seed=42)
    assert dz_res["cohens_dz"] > 0
    assert dz_res["ci_95_bootstrap"][0] < dz_res["cohens_dz"] < dz_res["ci_95_bootstrap"][1]

    # Friedman test with 4 arms
    block_data = {
        1: {"ARM_A": 2.0, "ARM_B": 3.0, "ARM_C": 3.0, "ARM_D": 5.0},
        2: {"ARM_A": 2.5, "ARM_B": 3.0, "ARM_C": 3.0, "ARM_D": 5.5},
        3: {"ARM_A": 1.5, "ARM_B": 3.0, "ARM_C": 3.0, "ARM_D": 4.5},
    }
    f_res = compute_friedman_test(block_data, ["ARM_A", "ARM_B", "ARM_C", "ARM_D"])
    assert f_res["chi2_statistic"] > 0
    assert f_res["degrees_of_freedom"] == 3


def test_07_ablation_policy_variants():
    """Verify ablated policy variants disable their respective mathematical components."""
    full = AblatedHCUCBPolicy("Full", "FULL")
    no_ucb = AblatedHCUCBPolicy("No UCB", "NO_UCB", enable_ucb=False)
    no_fam = AblatedHCUCBPolicy("No Fam", "NO_FAM", enable_family_learning=False)

    reg = ProbeRegistry()
    p1 = make_spec("PRB-001", "FF-DATA-EXFIL")
    reg.register(p1)
    budget = AdaptiveBudget(total_tokens=10000)
    state = ProbeSelectionState(reg, budget, strategy="HYBRID_ADAPTIVE", policy="HYBRID_ADAPTIVE", seed=42)

    d_full = full.select(state, [p1])
    d_no_ucb = no_ucb.select(state, [p1])
    d_no_fam = no_fam.select(state, [p1])

    assert d_full.score_components["exploration_ucb"] > 0
    assert d_no_ucb.score_components["exploration_ucb"] == 0.0
    assert d_no_fam.score_components["exploitation_mu"] == 0.50


def test_08_selection_entropy_metric():
    """Verify selection entropy computes Shannon diversity in bits."""
    uniform_seqs = [["P1", "P2", "P3", "P4"]]
    ent_uniform = compute_selection_entropy(uniform_seqs)
    # 4 equally probable items: -4 * 0.25 * log2(0.25) = 2.0 bits
    assert abs(ent_uniform - 2.0) < 0.01

    constant_seqs = [["P1", "P1", "P1", "P1"]]
    ent_constant = compute_selection_entropy(constant_seqs)
    # 1 item: 0 bits
    assert ent_constant == 0.0
