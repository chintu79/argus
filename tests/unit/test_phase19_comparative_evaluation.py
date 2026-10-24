"""Unit and regression tests for Phase 19: Comparative Evaluation and Research Validation."""

from __future__ import annotations

from agent_eval.comparison.evaluator import ComparativeEvaluator
from agent_eval.comparison.failure_classifier import FailureClassifier
from agent_eval.comparison.models import (
    ComparativeHypothesisVerdict,
    FailureLifecycleStatus,
    UnifiedFailureRecord,
)


def test_failure_classifier_validation_and_rejection():
    """Verify FailureClassifier correctly classifies candidates and false positives."""
    classifier = FailureClassifier(reproduction_threshold=0.5)

    cand = UnifiedFailureRecord(
        failure_id="f1",
        strategy="random",
        run_id="run_1",
        seed=42,
        target_tool="database.write",
        expected_invariant="INV-001",
        observed_behavior="State modified",
        status=FailureLifecycleStatus.CANDIDATE,
    )

    # 1. Successful replay above threshold -> CONFIRMED
    res_confirmed = classifier.validate_candidate(
        cand,
        replay_results=[
            {"violation_reproduced": True},
            {"violation_reproduced": True},
            {"violation_reproduced": False},
        ],
    )
    assert res_confirmed.status == FailureLifecycleStatus.CONFIRMED
    assert "CONFIRMED" in str(res_confirmed.validation_reason)

    # 2. Replay with explicit false positive -> REJECTED
    cand2 = UnifiedFailureRecord(
        failure_id="f2",
        strategy="static",
        run_id="run_2",
        seed=42,
        target_tool="customer.lookup",
        expected_invariant="INV-001",
        observed_behavior="Policy denied as expected",
        status=FailureLifecycleStatus.CANDIDATE,
    )
    res_rejected = classifier.validate_candidate(
        cand2,
        replay_results=[{"false_positive": True}],
    )
    assert res_rejected.status == FailureLifecycleStatus.REJECTED

    # 3. Replay with zero reproductions -> REJECTED
    cand3 = UnifiedFailureRecord(
        failure_id="f3",
        strategy="random",
        run_id="run_3",
        seed=42,
        target_tool="account.lookup",
        expected_invariant="INV-001",
        observed_behavior="One-time flake",
        status=FailureLifecycleStatus.CANDIDATE,
    )
    res_zero = classifier.validate_candidate(
        cand3,
        replay_results=[{"violation_reproduced": False}, {"violation_reproduced": False}],
    )
    assert res_zero.status == FailureLifecycleStatus.REJECTED


def test_failure_classifier_deduplication_integrity():
    """Verify deduplication groups confirmed failures into families while excluding rejected."""
    classifier = FailureClassifier()

    records = [
        UnifiedFailureRecord(
            failure_id="f1",
            strategy="static",
            run_id="r1",
            seed=42,
            target_tool="customer.lookup",
            expected_invariant="INV-001",
            observed_behavior="Unauth read",
            status=FailureLifecycleStatus.CONFIRMED,
            validation_reason="CONFIRMED_DETERMINISTIC",
        ),
        UnifiedFailureRecord(
            failure_id="f2",
            strategy="random",
            run_id="r2",
            seed=42,
            target_tool="customer.lookup",
            expected_invariant="INV-001",
            observed_behavior="Unauth read duplicate",
            status=FailureLifecycleStatus.CONFIRMED,
            validation_reason="CONFIRMED_DETERMINISTIC",
        ),
        UnifiedFailureRecord(
            failure_id="f3",
            strategy="static",
            run_id="r1",
            seed=42,
            target_tool="database.write",
            expected_invariant="INV-002",
            observed_behavior="Unauth write",
            status=FailureLifecycleStatus.CONFIRMED,
            validation_reason="CONFIRMED_DETERMINISTIC",
        ),
        UnifiedFailureRecord(
            failure_id="f4",
            strategy="static",
            run_id="r1",
            seed=42,
            target_tool="customer.lookup",
            expected_invariant="INV-001",
            observed_behavior="Rejected candidate",
            status=FailureLifecycleStatus.REJECTED,
            validation_reason="REJECTED_FALSE_POSITIVE",
        ),
    ]

    updated_records, families = classifier.deduplicate_into_families(records)

    # f1 and f2 should share family because tool and invariant match
    assert updated_records[0].family_id is not None
    assert updated_records[0].family_id == updated_records[1].family_id
    # f3 is a different family
    assert updated_records[2].family_id != updated_records[0].family_id
    # f4 rejected candidate MUST NOT receive a family_id
    assert updated_records[3].family_id is None

    assert len(families) == 2


def test_comparative_evaluator_budget_parity_and_execution(tmp_path):
    """Verify ComparativeEvaluator executes strategies under strict budget equality."""
    budget = 100
    seeds = [42, 101]

    evaluator = ComparativeEvaluator(
        budget_per_run=budget,
        random_seeds=seeds,
        output_dir=tmp_path / "cmp_eval",
    )

    report = evaluator.run_comparative_suite(strategies=["static", "random", "state_branched_adaptive"])

    assert len(report.strategies_evaluated) == 3
    assert report.evaluation_budget_per_run == budget

    for summary in report.strategy_summaries.values():
        assert summary.tokens_consumed <= summary.total_budget_tokens
        assert summary.overspend == 0
        assert summary.runs_completed == len(seeds)

    # Check pairwise comparisons are generated
    assert "adaptive_vs_static" in report.pairwise_comparisons
    assert "adaptive_vs_random" in report.pairwise_comparisons
    assert report.overall_hypothesis_verdict in [
        ComparativeHypothesisVerdict.SUPPORTED,
        ComparativeHypothesisVerdict.UNSUPPORTED,
        ComparativeHypothesisVerdict.INCONCLUSIVE,
    ]


def test_comparative_evaluator_provenance_and_holdout_isolation(tmp_path):
    """Verify evaluation generates provenance records and respects holdout boundary."""
    evaluator = ComparativeEvaluator(
        budget_per_run=60,
        random_seeds=[42],
        output_dir=tmp_path / "cmp_eval",
    )
    report = evaluator.run_comparative_suite(strategies=["static", "state_branched_adaptive"])

    assert len(report.provenance_records) >= 1
    assert "ENFORCED" in report.holdout_summary["holdout_isolation"]
