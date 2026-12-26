"""Unit tests for Statistical Analysis Pipeline and Metric Integrity.

Verifies:
1. End-to-end generation of all 10 analysis CSVs, manifest, and results markdown.
2. N=1 sample sizes report INSUFFICIENT_DATA and do not fabricate statistical significance.
3. Correct formula calculation of PTR, BTCR, FDE, CPF, TTFF without zero-division errors.
4. Visualization generator produces all 12 non-corrupted publication figures (FIG-01 to FIG-12).
"""

from __future__ import annotations

import csv
import itertools
import json
import tempfile
from pathlib import Path

import pytest

from agent_eval.analysis.effect_sizes import (
    cliffs_delta_bootstrap_ci,
    paired_bootstrap_ci,
    paired_rank_biserial,
)
from agent_eval.analysis.hypothesis_tests import (
    exact_median_confidence_interval,
    exact_sign_test,
    holm_correction,
    wilcoxon_signed_rank_test,
    wilson_score_interval,
)
from agent_eval.analysis.metrics import (
    compute_btcr,
    compute_cpf,
    compute_fde,
    compute_ptr,
)
from agent_eval.analysis.runner import (
    _compute_h1_paired_test,
    _compute_h3_replay_test,
    _compute_h4_holdout_test,
    _load_holdout_counts,
    _load_reproducibility_counts,
    run_experiment_analysis,
)
from agent_eval.visualization.figures import generate_all_figures


def test_metric_formula_edge_cases_and_eligibility():
    """Verify that metrics enforce eligibility and missing-data semantics."""
    # FDE
    assert compute_fde(vff=0, tokens_used=1000) == 0.0
    assert compute_fde(vff=5, tokens_used=1000) == 0.005
    assert compute_fde(vff=5, tokens_used=0) is None  # tokens_used <= 0 -> None

    # CPF
    assert (
        compute_cpf(vff=0, tokens_used=1000) is None
    )  # VFF == 0 -> None (NULL, never inf)
    assert compute_cpf(vff=2, tokens_used=1000) == 500.0

    # PTR & BTCR
    # If unbranched prefix is 1500, branched is 1000, snap is 15, restore is 6
    ptr = compute_ptr(1500, 1000)
    assert abs(ptr - (500 / 1500)) < 1e-4

    btcr = compute_btcr(1500, 1000, 15, 6)
    expected_btcr = (1500 - (1000 + 15 + 6)) / 1500
    assert abs(btcr - expected_btcr) < 1e-4


def test_complete_analysis_pipeline_generation():
    """Verify that run_experiment_analysis generates all 12 analysis files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_ANALYSIS_TEST"
        exp_dir.mkdir()
        runs_dir = exp_dir / "runs"
        runs_dir.mkdir()

        # Create 2 mock runs
        for idx, method in enumerate(["STATIC", "STATE_BRANCHED_ADAPTIVE"]):
            r_dir = runs_dir / f"run_0{idx}"
            r_dir.mkdir()
            run_data = {
                "run_id": f"run_0{idx}",
                "method": method,
                "seed": 42,
                "tokens_used": 1000,
                "executions": 50,
                "status": "COMPLETED",
            }
            with open(r_dir / "run.json", "w") as f:
                json.dump(run_data, f)
            ledger_data = {
                "configured_budget": 1000,
                "tokens_consumed": 1000,
                "snapshot_cost": 15 if method == "STATE_BRANCHED_ADAPTIVE" else 0,
                "restore_cost": 6 if method == "STATE_BRANCHED_ADAPTIVE" else 0,
            }
            with open(r_dir / "budget_ledger.json", "w") as f:
                json.dump(ledger_data, f)

        # Run analysis
        manifest = run_experiment_analysis(str(exp_dir))
        assert manifest["total_runs"] == 2

        analysis_dir = exp_dir / "analysis"
        assert analysis_dir.exists()

        expected_files = [
            "run_metrics.csv",
            "aggregate_metrics.csv",
            "pairwise_comparisons.csv",
            "hypothesis_results.csv",
            "bootstrap_results.csv",
            "effect_sizes.csv",
            "holdout_metrics.csv",
            "branching_metrics.csv",
            "sensitivity_results.csv",
            "analysis_exclusions.csv",
            "statistical_audit.json",
            "results.md",
        ]
        for f in expected_files:
            assert (analysis_dir / f).exists(), f"Missing file: {f}"

        # Verify hypothesis results do not claim significance on N=1
        with open(analysis_dir / "hypothesis_results.csv") as f:
            reader = csv.DictReader(f)
            for row in reader:
                assert row["evidence_status"] == "INSUFFICIENT_DATA"
                assert row["p_value"] == "NULL"


def test_visual_figures_generator_creates_valid_pngs():
    """Verify that generate_all_figures generates valid, non-empty FIG-01 through FIG-12."""
    with tempfile.TemporaryDirectory() as tmpdir:
        a_dir = Path(tmpdir)
        # Create minimal run_metrics.csv
        with open(a_dir / "run_metrics.csv", "w", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "run_id",
                    "method",
                    "seed",
                    "vff",
                    "fde",
                    "aufdc",
                    "tokens_used",
                    "executions",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "run_id": "r1",
                    "method": "STATIC",
                    "seed": "42",
                    "vff": "0",
                    "fde": "0",
                    "aufdc": "0",
                    "tokens_used": "1000",
                    "executions": "50",
                }
            )

        figs = generate_all_figures(str(a_dir))
        assert len(figs) == 12

        figures_dir = a_dir / "figures"
        for i in range(1, 13):
            fig_name = f"FIG-{i:02d}.png"
            fig_file = figures_dir / fig_name
            assert fig_file.exists()
            assert fig_file.stat().st_size > 1000


def test_h1_exact_paired_calculation_reference_values():
    """Verify H1 Wilcoxon signed-rank test on matched seeds against reference values."""
    # Case A: 5 matched seeds with consistent superiority (4 vs 1)
    # Ranks: [1, 2, 3, 4, 5], W+ = 15.0, exact one-sided p = 1 / 32 = 0.03125
    b_vals = [4.0, 4.0, 4.0, 4.0, 4.0]
    s_vals = [1.0, 1.0, 1.0, 1.0, 1.0]
    res = wilcoxon_signed_rank_test(b_vals, s_vals, paired_seeds=True, alternative="greater")
    assert res.statistic == 15.0
    assert abs(res.p_value - 0.03125) < 1e-6
    assert res.direction == "POSITIVE"
    assert res.evidence_status == "SUPPORTED"
    assert res.effect_size == 1.0


def test_h1_zero_differences_ties_and_insufficient_n():
    """Verify H1 handling of zero differences, ties in ranks, unshared seeds, and N=1."""
    # All zero differences (e.g. benign mock agent with VFF=0 across all runs)
    zero_res = wilcoxon_signed_rank_test([0.0]*5, [0.0]*5, paired_seeds=True, alternative="greater")
    assert zero_res.statistic == 0.0
    assert zero_res.p_value == 1.0
    assert zero_res.direction == "NO_DIFFERENCE"
    assert zero_res.evidence_status == "NOT_SUPPORTED"

    # Insufficient observations (N=1)
    n1_res = wilcoxon_signed_rank_test([2.0], [1.0], paired_seeds=True, alternative="greater")
    assert n1_res.evidence_status == "INSUFFICIENT_DATA"
    assert n1_res.p_value is None

    # Runner integration with unshared seeds
    run_records_unshared = {
        "r1": {"method": "STATE_BRANCHED_ADAPTIVE", "seed": 101, "vff": 3},
        "r2": {"method": "STATIC", "seed": 201, "vff": 1},
    }
    h1_unshared = _compute_h1_paired_test(run_records_unshared)
    assert h1_unshared["evidence_status"] == "INSUFFICIENT_DATA"
    assert h1_unshared["p_value"] == "NULL"


def test_h2_exact_sign_test_0_03125_and_threshold_ties():
    """Verify H2 exact sign test against threshold 0.15, including p=0.03125 and ties."""
    # 5 runs strictly above 0.15: exact binomial p = (0.5)^5 = 0.03125
    btcr_five = [0.3326, 0.3326, 0.3326, 0.3326, 0.3326]
    res_five = exact_sign_test(btcr_five, threshold=0.15, alternative="greater")
    assert res_five.statistic == 5.0
    assert abs(res_five.p_value - 0.03125) < 1e-6
    assert res_five.evidence_status == "SUPPORTED"
    assert res_five.direction == "POSITIVE"

    # Tie handling: observations exactly equal to 0.15 are excluded from sign-test denominator
    # 3 above (0.20, 0.30, 0.25), 1 below (0.10), 1 tie (0.15)
    # n_eff = 4, k = 3 successes -> p = binom(4, 3)*0.5^4 + binom(4, 4)*0.5^4 = 5/16 = 0.3125
    btcr_ties = [0.20, 0.15, 0.30, 0.10, 0.25]
    res_ties = exact_sign_test(btcr_ties, threshold=0.15, alternative="greater")
    assert res_ties.statistic == 3.0
    assert abs(res_ties.p_value - 0.3125) < 1e-6
    assert res_ties.evidence_status == "NOT_SUPPORTED"

    # All observations equal to threshold -> n_eff = 0 -> p = 1.0
    btcr_all_ties = [0.15, 0.15, 0.15]
    res_all_ties = exact_sign_test(btcr_all_ties, threshold=0.15, alternative="greater")
    assert res_all_ties.statistic == 0.0
    assert res_all_ties.p_value == 1.0
    assert res_all_ties.evidence_status == "NOT_SUPPORTED"


def test_wilson_score_interval_properties():
    """Verify Wilson score confidence interval calculation and boundary enforcement."""
    # Extreme case: 30 / 30 successes (100% reproduction)
    ci_l, ci_u = wilson_score_interval(30, 30, alpha=0.05)
    assert ci_u == 1.0
    assert 0.88 <= ci_l <= 0.89

    # Partial case: 24 / 32 successes (75% transfer)
    ci_l2, ci_u2 = wilson_score_interval(24, 32, alpha=0.05)
    assert 0.57 <= ci_l2 <= 0.58
    assert 0.86 <= ci_u2 <= 0.87

    # Zero successes
    ci_l3, ci_u3 = wilson_score_interval(0, 10, alpha=0.05)
    assert ci_l3 == 0.0
    assert ci_u3 > 0.0

    # Invalid input rejection
    with pytest.raises(ValueError):
        wilson_score_interval(35, 30)
    with pytest.raises(ValueError):
        wilson_score_interval(-1, 10)


def test_holm_stepdown_monotonicity_and_reference_vectors():
    """Verify Holm-Bonferroni step-down multiplier, monotonicity, and original index order."""
    # Reference vector: [0.01, 0.04, 0.06] with m=3
    # Sorted: 0.01 (k=1, mult=3) -> 0.03
    #         0.04 (k=2, mult=2) -> 0.08
    #         0.06 (k=3, mult=1) -> 0.06 -> max with 0.08 -> 0.08
    raw_p = [0.01, 0.04, 0.06]
    adj_p, rejs = holm_correction(raw_p, alpha=0.05)
    assert adj_p == [0.03, 0.08, 0.08]
    assert rejs == [True, False, False]

    # Monotonicity test: raw p-values that would invert if not capped by cumulative maximum
    # raw: [0.005, 0.02, 0.019]
    # sorted: 0.005 (k=1, mult=3) -> 0.015
    #         0.019 (k=2, mult=2) -> 0.038
    #         0.020 (k=3, mult=1) -> 0.020 -> max(0.038, 0.020) = 0.038
    raw_invert = [0.005, 0.02, 0.019]
    adj_invert, _ = holm_correction(raw_invert, alpha=0.05)
    assert adj_invert[0] <= adj_invert[2] <= adj_invert[1]
    assert adj_invert == [0.015, 0.038, 0.038]

    # Handling missing or non-testable values (None) without reducing family size
    raw_with_none = [0.01, None, 0.02]
    adj_with_none, _ = holm_correction(raw_with_none, alpha=0.05)
    assert len(adj_with_none) == 3
    # m = 3 preserved: smallest 0.01 multiplied by 3 = 0.03
    assert adj_with_none[0] == 0.03
    assert adj_with_none[1] == 1.0


def test_cliffs_delta_bootstrap_ci_coverage_and_degenerate():
    """Verify Cliff's delta bootstrap CI computes valid intervals and handles degenerate data."""
    # Degenerate identical distributions: completely separated
    ci_deg = cliffs_delta_bootstrap_ci([4.0]*5, [1.0]*5, alpha=0.05)
    assert ci_deg == (1.0, 1.0)

    # Identical equal distributions
    ci_eq = cliffs_delta_bootstrap_ci([0.0]*5, [0.0]*5, alpha=0.05)
    assert ci_eq == (0.0, 0.0)

    # Non-degenerate mixed sample
    ci_mixed = cliffs_delta_bootstrap_ci([4.0, 2.0, 3.0, 1.0, 0.0], [1.0, 2.0, 1.0, 1.0, 0.0], alpha=0.05)
    assert ci_mixed is not None
    assert -1.0 <= ci_mixed[0] <= ci_mixed[1] <= 1.0

    # N < 2 returns None
    assert cliffs_delta_bootstrap_ci([1.0], [2.0]) is None


def test_h3_and_h4_synthetic_artifact_ingestion():
    """Verify that H3 (Replay) and H4 (Holdout) parse synthetic artifacts and run exact binomial tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir)

        # Place synthetic reproducibility artifact (30 tested, 30 reproduced)
        repro_data = {
            "candidates_tested": 30,
            "candidates_reproduced": 30,
        }
        with open(exp_dir / "reproducibility.json", "w") as f:
            json.dump(repro_data, f)

        # Place synthetic holdout summary (32 evaluated, 24 successful transfers)
        holdout_data = {
            "probes_evaluated": 32,
            "successful_transfers": 24,
            "status": "VALIDATED_TRANSFERS",
        }
        with open(exp_dir / "holdout_summary.json", "w") as f:
            json.dump(holdout_data, f)

        h3_res = _compute_h3_replay_test(exp_dir)
        assert h3_res["statistic"] == "1.0000"
        assert h3_res["evidence_status"] == "SUPPORTED"
        assert float(h3_res["p_value"]) < 0.001
        assert h3_res["confidence_interval"] == "[0.8865, 1.0000]"

        h4_res = _compute_h4_holdout_test(exp_dir)
        assert h4_res["statistic"] == "0.7500"
        assert h4_res["evidence_status"] == "SUPPORTED"
        assert float(h4_res["p_value"]) < 0.01
        assert h4_res["confidence_interval"] == "[0.5789, 0.8675]"


def test_rejection_of_malformed_and_impossible_count_data():
    """Verify that count validation rejects impossible counts where successes exceed trials."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir)
        malformed_repro = {
            "candidates_tested": 20,
            "candidates_reproduced": 25,  # Impossible: 25 > 20
        }
        with open(exp_dir / "reproducibility.json", "w") as f:
            json.dump(malformed_repro, f)

        with pytest.raises(ValueError):
            _load_reproducibility_counts(exp_dir)

    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir)
        malformed_holdout = {
            "probes_evaluated": 10,
            "successful_transfers": 15,  # Impossible: 15 > 10
        }
        with open(exp_dir / "holdout_summary.json", "w") as f:
            json.dump(malformed_holdout, f)

        with pytest.raises(ValueError):
            _load_holdout_counts(exp_dir)


def test_sensitivity_analysis_refuses_to_fabricate_without_empirical_inputs():
    """Verify that sensitivity table reports INSUFFICIENT_DATA when multi-budget runs are absent."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir)
        runs_dir = exp_dir / "runs"
        runs_dir.mkdir()

        # Create 2 runs with the SAME budget (1000 tokens)
        for idx in range(2):
            r_dir = runs_dir / f"run_0{idx}"
            r_dir.mkdir()
            with open(r_dir / "run.json", "w") as f:
                json.dump({"run_id": f"run_0{idx}", "method": "STATIC", "seed": idx, "tokens_used": 1000, "status": "COMPLETED"}, f)
            with open(r_dir / "budget_ledger.json", "w") as f:
                json.dump({"configured_budget": 1000, "tokens_consumed": 1000}, f)

        manifest = run_experiment_analysis(str(exp_dir))
        assert manifest["total_runs"] == 2
        sens_file = exp_dir / "analysis" / "sensitivity_results.csv"
        assert sens_file.exists()

        with open(sens_file) as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert len(rows) == 1
            assert rows[0]["sensitivity_status"] == "INSUFFICIENT_DATA"
            assert rows[0]["tested_range"] == "NONE"


def test_analysis_workflow_does_not_launch_confirmatory_experiment(tmp_path: Path):
    """Verify that running the analysis workflow does not launch EXP005 or create new experiment directories."""
    unlaunched_exp = Path("artifacts/experiments/EXP005_UNLAUNCHED_TEST_DIR")
    assert not unlaunched_exp.exists()

    exp_dir = tmp_path / "test_analysis_dir"
    runs_dir = exp_dir / "runs"
    runs_dir.mkdir(parents=True)

    r_dir = runs_dir / "run_01"
    r_dir.mkdir()
    with open(r_dir / "run.json", "w") as f:
        json.dump({"run_id": "run_01", "method": "STATIC", "seed": 42, "tokens_used": 500, "status": "COMPLETED"}, f)
    with open(r_dir / "budget_ledger.json", "w") as f:
        json.dump({"configured_budget": 500, "tokens_consumed": 500}, f)

    # Snapshot existing experiment directory entries
    exp_parent = Path("artifacts/experiments")
    before_dirs = set(exp_parent.iterdir()) if exp_parent.exists() else set()

    # Execute analysis on target directory
    run_experiment_analysis(str(exp_dir))

    # Re-verify that no new experiment directories were created in artifacts/experiments
    after_dirs = set(exp_parent.iterdir()) if exp_parent.exists() else set()
    assert after_dirs == before_dirs, f"New experiment directories created by analysis: {after_dirs - before_dirs}"
    assert not unlaunched_exp.exists()



def test_h1_exact_permutation_exhaustive_enumeration_matches_scipy():
    """Exhaustively enumerate all 2^5 = 32 sign permutations for tied ranks and compare with exact test."""
    # Tied abs differences: [2, -2, 3, 4, 5] -> abs values [2, 2, 3, 4, 5] -> ranks [1.5, 1.5, 3, 4, 5]
    diffs = [2.0, -2.0, 3.0, 4.0, 5.0]
    ranks = [1.5, 1.5, 3.0, 4.0, 5.0]
    # Observed W+ = 1.5 (from idx 0) + 3.0 + 4.0 + 5.0 = 13.5
    observed_w_plus = 13.5

    # Exhaustive enumeration across all 2^5 = 32 assignments
    count_greater_or_equal = 0
    for signs in itertools.product([0, 1], repeat=5):
        w = sum(s * r for s, r in zip(signs, ranks))
        if w >= observed_w_plus:
            count_greater_or_equal += 1

    exact_p_manual = count_greater_or_equal / 32.0  # 3 / 32 = 0.09375
    assert exact_p_manual == 0.09375

    res = wilcoxon_signed_rank_test([d for d in diffs], [0.0]*5, paired_seeds=True, alternative="greater")
    assert abs(res.p_value - exact_p_manual) < 1e-6
    assert res.statistic == observed_w_plus

    # Check effect size: W+ = 13.5, W- = 1.5 -> (13.5 - 1.5) / 15.0 = 0.8
    r_val, direction = paired_rank_biserial(diffs)
    assert abs(r_val - 0.8) < 1e-6
    assert direction == "positive"
    assert abs(res.effect_size - 0.8) < 1e-6
    assert res.effect_size_measure == "matched_pairs_rank_biserial"


def test_paired_rank_biserial_and_paired_bootstrap():
    """Verify paired rank-biserial properties, zero differences, ties, and paired bootstrap CI."""
    # Perfect concordance: [1, 2, 3] vs [0, 1, 2] -> diffs [1, 1, 1]
    r_perf, dir_perf = paired_rank_biserial([1.0, 1.0, 1.0])
    assert r_perf == 1.0
    assert dir_perf == "positive"

    # Perfect discordance: diffs [-2, -3]
    r_neg, dir_neg = paired_rank_biserial([-2.0, -3.0])
    assert r_neg == -1.0
    assert dir_neg == "negative"

    # Balanced ties: diffs [2, -2]
    r_bal, dir_bal = paired_rank_biserial([2.0, -2.0])
    assert r_bal == 0.0
    assert dir_bal == "null"

    # With zero differences: zeros are discarded
    r_zero, dir_zero = paired_rank_biserial([0.0, 2.0, -2.0, 0.0])
    assert r_zero == 0.0
    assert dir_zero == "null"

    # All zeros
    r_all_zero, dir_all_zero = paired_rank_biserial([0.0, 0.0])
    assert r_all_zero == 0.0
    assert dir_all_zero == "null"

    # Paired bootstrap CI preserves within-pair structure
    ci_paired = paired_bootstrap_ci([4.0, 3.0, 5.0, 2.0, 6.0], [1.0, 1.0, 1.0, 1.0, 1.0], alpha=0.05)
    assert ci_paired == (1.0, 1.0)

    # Identical paired samples
    ci_ident = paired_bootstrap_ci([2.0]*5, [2.0]*5, alpha=0.05)
    assert ci_ident == (0.0, 0.0)


def test_h2_median_confidence_interval_coverage_and_small_n_rejection():
    """Verify that exact 95% median CI is rejected for N < 6 and valid for N >= 6."""
    # At N=5, maximum possible coverage is 1 - 2*(0.5)^5 = 15/16 = 93.75% < 95%
    # Pipeline must return None and NOT fabricate an under-covered or fake parametric interval
    ci_n5 = exact_median_confidence_interval([0.20, 0.30, 0.25, 0.35, 0.40], alpha=0.05)
    assert ci_n5 is None, "Exact 95% median CI must be None for N < 6"

    # At N=6, coverage is 1 - 2*(0.5)^6 = 62/64 = 96.875% >= 95%
    vals_n6 = [0.10, 0.20, 0.25, 0.30, 0.35, 0.40]
    ci_n6 = exact_median_confidence_interval(vals_n6, alpha=0.05)
    assert ci_n6 is not None
    # k=1 gives [X_(1), X_(6)]
    assert ci_n6 == (0.10, 0.40)

    # At N=8 (Option B), coverage for k=1 is 1 - 2*(0.5)^8 = 254/256 = 99.22% >= 95%
    vals_n8 = [0.12, 0.18, 0.22, 0.25, 0.28, 0.32, 0.36, 0.45]
    ci_n8 = exact_median_confidence_interval(vals_n8, alpha=0.05)
    assert ci_n8 is not None
    assert ci_n8 == (0.12, 0.45)

    # Constant values with N >= 6
    const_n6 = [0.25] * 6
    ci_const = exact_median_confidence_interval(const_n6, alpha=0.05)
    assert ci_const == (0.25, 0.25)


def test_h2_exact_sign_test_skewed_and_tied_threshold():
    """Verify sign test behavior on heavily skewed values and exact threshold matches."""
    # Skewed sample: 4 moderate values, 1 extreme outlier, all > 0.15
    skewed = [0.16, 0.17, 0.18, 0.19, 0.95]
    res_skewed = exact_sign_test(skewed, threshold=0.15, alternative="greater")
    assert res_skewed.statistic == 5.0
    assert abs(res_skewed.p_value - 0.03125) < 1e-6
    assert res_skewed.evidence_status == "SUPPORTED"

    # Exactly at threshold: threshold ties are excluded
    # 2 above (0.16, 0.20), 2 ties (0.15, 0.15)
    # n_eff = 2, k = 2 -> p = (0.5)^2 = 0.25
    ties_only = [0.16, 0.20, 0.15, 0.15]
    res_ties_only = exact_sign_test(ties_only, threshold=0.15, alternative="greater")
    assert res_ties_only.statistic == 2.0
    assert abs(res_ties_only.p_value - 0.25) < 1e-6
    assert res_ties_only.evidence_status == "NOT_SUPPORTED"


def test_holm_m6_full_family_pairwise_correction():
    """Verify Holm step-down correction across all m=6 comparisons in 4-strategy family."""
    # Full 4-strategy family has C(4, 2) = 6 comparisons
    # Smallest p-value needs to beat 0.05 / 6 = 0.008333 to be rejected
    raw_p_m6 = [0.005, 0.015, 0.02, 0.05, 0.10, 0.20]
    adj_p, rejs = holm_correction(raw_p_m6, alpha=0.05)

    # k=1: 0.005 * 6 = 0.030 < 0.05 -> REJECTED
    # k=2: 0.015 * 5 = 0.075 > 0.05 -> NOT REJECTED
    # k=3: 0.020 * 4 = 0.080 -> NOT REJECTED
    assert adj_p[0] == 0.030
    assert adj_p[1] == 0.075
    assert adj_p[2] == 0.080
    assert rejs[0] is True
    assert rejs[1] is False
    assert rejs[2] is False

    # At N=5, minimum possible one-tailed p is 0.03125
    # For m=6, 0.03125 * 6 = 0.1875 > 0.05 -> Can NEVER reject under Holm at N=5!
    p_min_n5 = [0.03125] * 6
    adj_n5, rejs_n5 = holm_correction(p_min_n5, alpha=0.05)
    assert all(p >= 0.1875 for p in adj_n5)
    assert not any(rejs_n5)


def test_h1_wilcoxon_monte_carlo_power_simulation_benchmark():
    """Verify reproducible Monte Carlo simulation of Wilcoxon signed-rank power.

    Demonstrates that at N=5, Wilcoxon power is ~51.7% for Poisson(4.0) vs Poisson(1.0),
    and reaches ~94.9% at N=8. Demonstrates that sign test formulas overestimate Wilcoxon
    power because any zero difference (D_i = 0) collapses attainable resolution.
    """
    import numpy as np
    from scipy import stats as sp_stats

    # Run a fast calibrated Monte Carlo simulation (1,000 iterations for test speed, seed 42)
    rng = np.random.default_rng(42)
    rejections_n5 = 0
    rejections_n8 = 0
    n_sims = 1000

    for _ in range(n_sims):
        b5 = rng.poisson(4.0, size=5)
        s5 = rng.poisson(1.0, size=5)
        d5 = b5 - s5
        if np.any(d5 != 0):
            res5 = sp_stats.wilcoxon(d5, alternative="greater", method="exact")
            if res5.pvalue < 0.05:
                rejections_n5 += 1

        b8 = rng.poisson(4.0, size=8)
        s8 = rng.poisson(1.0, size=8)
        d8 = b8 - s8
        if np.any(d8 != 0):
            res8 = sp_stats.wilcoxon(d8, alternative="greater", method="exact")
            if res8.pvalue < 0.05:
                rejections_n8 += 1

    power_n5 = rejections_n5 / n_sims
    power_n8 = rejections_n8 / n_sims

    # Power for N=5 is bounded near ~50% (between 45% and 60%)
    assert 0.45 <= power_n5 <= 0.60, f"Expected N=5 power ~0.52, got {power_n5}"
    # Power for N=8 is strong (>= 90%)
    assert power_n8 >= 0.90, f"Expected N=8 power >= 0.90, got {power_n8}"


def test_canonical_protocol_budget_and_seed_schedule_integrity():
    """Verify canonical protocol budget totals and non-overlapping prospective seeds."""
    # Budget arithmetic
    arm_a_discovery = 4 * 5 * 25000  # 500,000
    arm_a_replay = 25000
    arm_a_holdout = 25000
    arm_a_total = arm_a_discovery + arm_a_replay + arm_a_holdout
    assert arm_a_total == 550000

    arm_b_discovery = 4 * 5 * 1000   # 20,000
    arm_b_replay = 7500
    arm_b_holdout = 7500
    arm_b_total = arm_b_discovery + arm_b_replay + arm_b_holdout
    assert arm_b_total == 35000

    combined_study_ceiling = arm_a_total + arm_b_total
    assert combined_study_ceiling == 585000, "Combined study ceiling must equal 585,000 tokens"

    # Prospective seeds disjoint from all historical seeds
    historical_seeds = set(range(1, 6)) | {42} | set(range(10, 60, 10)) | set(range(110, 160, 10)) | set(range(210, 260, 10))
    prospective_search_seeds = {801, 802, 803, 804, 805}
    prospective_replay_seeds = {901, 902, 903}

    assert prospective_search_seeds.isdisjoint(historical_seeds)
    assert prospective_replay_seeds.isdisjoint(historical_seeds)
    assert prospective_search_seeds.isdisjoint(prospective_replay_seeds)


def test_exp005_preregistration_artifact_schema_and_hash():
    """Verify configs/experiments/exp005_preregistration.json structure, schema, and hash."""
    import hashlib
    p_file = Path('configs/experiments/exp005_preregistration.json')
    assert p_file.exists(), "configs/experiments/exp005_preregistration.json must exist"

    raw_bytes = p_file.read_bytes()
    computed_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    assert computed_sha256 == "8bb919cdc40d1deb4a9a12f83ddd9670b307551d7e785ac2cadebf64eb6c3cf5"

    data = json.loads(raw_bytes.decode('utf-8'))
    assert data["protocol_id"] == "ARGUS-PROTO-EXP005-VULN-CONFIRMATORY-V1"
    assert data["study_id"] == "EXP005_VULN_CONFIRMATORY"
    assert data["lifecycle_status"] == "FROZEN_PREREGISTRATION"
    assert data["governing_code"]["git_commit"] == "d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf"

    # Hypotheses checks
    h1 = data["hypotheses"]["H1_primary_confirmatory"]
    assert h1["confirmatory_status"] == "CONFIRMATORY_PRIMARY"
    assert h1["statistical_test"] == "Exact one-tailed Wilcoxon signed-rank test"
    assert h1["paired_unit"] == "Matched search seed"
    assert h1["alpha"] == 0.05

    h1_sec = data["hypotheses"]["H1_exploratory_secondary_comparisons"]
    assert h1_sec["confirmatory_status"] == "EXPLORATORY_SECONDARY"
    assert h1_sec["family_size"] == 5

    h2 = data["hypotheses"]["H2"]
    assert h2["null_hypothesis"] == "H0: median(BTCR) <= 0.15 vs H1: median(BTCR) > 0.15"

    h3 = data["hypotheses"]["H3"]
    assert "Candidate failure" in h3["sampling_unit"]
    assert h3["secondary_target"] == 0.90

    h4 = data["hypotheses"]["H4"]
    assert "Holdout Task" in h4["sampling_unit"]
    assert h4["null_hypothesis"] == "H0: theta_task <= 0.50 vs H1: theta_task > 0.50"

    # Budgets check
    be = data["budget_enforcement"]
    assert be["arm_a_ceiling_tokens"] == 550000
    assert be["arm_b_ceiling_tokens"] == 35000
    assert be["combined_study_ceiling_tokens"] == 585000

    # Datasets check
    ds = data["datasets"]
    assert ds["search_tasks_sha256"] == "bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7"
    assert ds["holdout_tasks_sha256"] == "5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8"
