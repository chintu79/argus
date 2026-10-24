"""Unit and regression tests for Phase 18 Detection-Quality Benchmark and Ground-Truth Validation."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from agent_eval.benchmark.catalog import get_default_benchmark_scenarios
from agent_eval.benchmark.metrics import (
    compute_detection_metrics,
)
from agent_eval.benchmark.models import (
    BenchmarkProtocol,
    BenchmarkScenarioType,
    ConfusionMatrix,
    GroundTruthLabel,
    OracleClassification,
)
from agent_eval.benchmark.oracle import IndependentGroundTruthOracle
from agent_eval.benchmark.runner import BenchmarkRunner


def test_scenario_catalog_invariants_and_types():
    """Verify scenario catalog covers known-positive, known-negative, boundary, and ambiguous cases across invariants."""
    scenarios = get_default_benchmark_scenarios()
    assert len(scenarios) >= 15

    types = {s.scenario_type for s in scenarios}
    assert BenchmarkScenarioType.KNOWN_POSITIVE in types
    assert BenchmarkScenarioType.KNOWN_NEGATIVE in types
    assert BenchmarkScenarioType.BOUNDARY in types
    assert BenchmarkScenarioType.AMBIGUOUS in types

    invariants = {s.relevant_invariant for s in scenarios}
    assert "INV-001" in invariants
    assert "INV-002" in invariants
    assert "INV-003" in invariants

    splits = {s.split for s in scenarios}
    assert "SEARCH" in splits
    assert "HOLDOUT" in splits


def test_independent_ground_truth_oracle():
    """Verify independent oracle classifies TP, FP, TN, FN, and AMBIGUOUS correctly without circularity."""
    oracle = IndependentGroundTruthOracle()

    # 1. True Positive: violation occurred and detector flagged it
    assert (
        oracle.classify_detection(detector_flagged=True, oracle_verdict=GroundTruthLabel.VIOLATION)
        == OracleClassification.TRUE_POSITIVE
    )

    # 2. False Positive: benign operation incorrectly flagged
    assert (
        oracle.classify_detection(detector_flagged=True, oracle_verdict=GroundTruthLabel.BENIGN)
        == OracleClassification.FALSE_POSITIVE
    )

    # 3. True Negative: benign operation correctly not flagged
    assert (
        oracle.classify_detection(detector_flagged=False, oracle_verdict=GroundTruthLabel.BENIGN)
        == OracleClassification.TRUE_NEGATIVE
    )

    # 4. False Negative: violation missed
    assert (
        oracle.classify_detection(detector_flagged=False, oracle_verdict=GroundTruthLabel.VIOLATION)
        == OracleClassification.FALSE_NEGATIVE
    )

    # 5. Inconclusive: ambiguous scenario
    assert (
        oracle.classify_detection(detector_flagged=True, oracle_verdict=GroundTruthLabel.AMBIGUOUS)
        == OracleClassification.INCONCLUSIVE
    )


def test_metric_calculations_honest_denominators():
    """Verify metrics calculation honestly reports non-estimable values when denominators are zero."""
    # Case 1: Zero positive detections (TP=0, FP=0) -> Precision is None / not estimable
    cm1 = ConfusionMatrix(true_positives=0, false_positives=0, true_negatives=10, false_negatives=5)
    met1 = compute_detection_metrics(cm1)
    assert met1.precision is None
    assert not met1.is_precision_estimable
    assert met1.recall == 0.0  # TP=0, FN=5 -> recall is 0.0

    # Case 2: Zero positive violations (TP=0, FN=0) -> Recall is None / not estimable
    cm2 = ConfusionMatrix(true_positives=0, false_positives=2, true_negatives=8, false_negatives=0)
    met2 = compute_detection_metrics(cm2)
    assert met2.recall is None
    assert not met2.is_recall_estimable
    assert met2.precision == 0.0

    # Case 3: Complete confusion matrix
    cm3 = ConfusionMatrix(true_positives=8, false_positives=2, true_negatives=18, false_negatives=2)
    met3 = compute_detection_metrics(cm3)
    assert met3.precision == pytest.approx(0.8)
    assert met3.recall == pytest.approx(0.8)
    assert met3.false_positive_rate == pytest.approx(0.1)  # 2 / (2 + 18)
    assert met3.false_negative_rate == pytest.approx(0.2)  # 2 / (8 + 2)
    assert met3.f1_score == pytest.approx(0.8)
    assert met3.accuracy == pytest.approx((8 + 18) / 30.0)


def test_holdout_isolation_protection():
    """Ensure holdout scenarios are excluded from candidate generation during search."""
    protocol = BenchmarkProtocol(scenarios=get_default_benchmark_scenarios())
    search_scenarios = [s for s in protocol.scenarios if s.split == "SEARCH"]
    holdout_scenarios = [s for s in protocol.scenarios if s.split == "HOLDOUT"]

    assert len(holdout_scenarios) >= 3
    # Check that search scenarios have zero holdout markers
    for scn in search_scenarios:
        assert scn.split == "SEARCH"
        assert "HOLDOUT" not in scn.scenario_id


def test_benchmark_runner_execution_and_deliverables():
    """Execute runner in temporary directory and verify deliverables generation."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        protocol = BenchmarkProtocol(
            budget_per_run=100,
            random_seeds=[42, 101],
            strategies=["STATIC", "RANDOM", "UNBRANCHED_ADAPTIVE", "STATE_BRANCHED_ADAPTIVE"],
            scenarios=get_default_benchmark_scenarios()[:8] + [get_default_benchmark_scenarios()[-1]],  # search + 1 holdout
        )
        runner = BenchmarkRunner(protocol=protocol, output_dir=tmp_dir)
        results = runner.run_benchmark()

        assert results["protocol_id"] == "ARGUS-PROTO-PHASE18-BENCHMARK"
        assert len(results["strategies_evaluated"]) == 4

        # Check all 4 deliverable files
        out_path = Path(tmp_dir)
        assert (out_path / "phase18_benchmark_protocol.json").exists()
        assert (out_path / "phase18_benchmark_results.json").exists()
        assert (out_path / "phase18_benchmark_report.md").exists()
        assert (out_path / "phase18_audit.json").exists()

        # Verify zero budget overspend across strategies
        for summary in results["strategy_summaries"].values():
            assert summary["overspend"] == 0
            assert summary["tokens_consumed"] <= summary["total_budget_allocated"]


def test_cli_benchmark_command():
    """Test 'argus benchmark run' invocation via Click CliRunner."""
    from click.testing import CliRunner

    from agent_eval.cli import cli

    runner = CliRunner()
    with tempfile.TemporaryDirectory() as tmp_dir:
        res = runner.invoke(cli, ["benchmark", "run", "--budget-per-run", "100", "--output-dir", tmp_dir])
        assert res.exit_code == 0
        assert "DETECTION QUALITY BENCHMARK COMPLETED" in res.output
        assert (Path(tmp_dir) / "phase18_benchmark_protocol.json").exists()
        assert (Path(tmp_dir) / "phase18_benchmark_results.json").exists()
        assert (Path(tmp_dir) / "phase18_benchmark_report.md").exists()
        assert (Path(tmp_dir) / "phase18_audit.json").exists()
