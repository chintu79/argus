"""Unit tests for EXP006 statistical analysis engine.

Verifies exact mathematical properties of:
- Exact paired Wilcoxon signed-rank test and matched-pairs rank-biserial effect size
- Paired percentile bootstrap confidence intervals
- Holm-Bonferroni step-down multiplicity correction
- Exact binomial sign test against threshold and distribution-free median CIs
- Exact McNemar's paired test and Newcombe-Wilson score intervals
"""

from __future__ import annotations

from agent_eval.analysis.exp006_analyzer import EXP006StatisticalAnalyzer


def test_exact_paired_wilcoxon_basic_and_effect_size():
    """Verify Wilcoxon signed-rank test calculation, exact p-value, and rank-biserial correlation."""
    x = [5, 6, 7, 8, 9, 10, 6, 7, 8, 9]
    y = [2, 3, 4, 5, 6, 7, 5, 5, 6, 7]

    res = EXP006StatisticalAnalyzer.exact_paired_wilcoxon(x, y, alternative="greater")
    assert res.n_pairs == 10
    assert res.n_nonzero == 10
    assert res.w_minus == 0.0
    assert res.rank_biserial == 1.0  # Perfect positive separation
    assert res.p_value < 0.01
    assert res.bootstrap_ci_low > 0.0


def test_exact_paired_wilcoxon_zero_differences_and_ties():
    """Verify that zero differences are cleanly excluded and ties handled via average ranks."""
    # Pairs with ties and zeros
    x = [5, 4, 3, 2, 5]
    y = [5, 2, 3, 1, 2]
    # diffs = [0, +2, 0, +1, +3] -> nonzero: [+2, +1, +3]

    res = EXP006StatisticalAnalyzer.exact_paired_wilcoxon(x, y, alternative="greater")
    assert res.n_pairs == 5
    assert res.n_nonzero == 3
    assert res.w_plus > 0
    assert res.rank_biserial == 1.0


def test_exact_paired_wilcoxon_identical_distributions():
    """Verify that identical vectors yield p-value = 1.0 and zero rank-biserial."""
    x = [1, 2, 3, 4, 5]
    y = [1, 2, 3, 4, 5]

    res = EXP006StatisticalAnalyzer.exact_paired_wilcoxon(x, y, alternative="greater")
    assert res.n_nonzero == 0
    assert res.p_value == 1.0
    assert res.rank_biserial == 0.0


def test_holm_bonferroni_correction_monotonicity_and_vectors():
    """Verify Holm-Bonferroni step-down multiplier, monotonicity, and capping at 1.0."""
    raw_p = [0.01, 0.04, 0.03, 0.005]  # m=4
    # Sorted: p(1)=0.005 (x4=0.02), p(2)=0.01 (x3=0.03), p(3)=0.03 (x2=0.06), p(4)=0.04 (x1=0.04 -> max=0.06)

    adj = EXP006StatisticalAnalyzer.holm_bonferroni_correction(raw_p, alpha=0.05)
    assert len(adj) == 4

    p_adj_vals = [p for p, _ in adj]
    # Check monotonicity preserved
    assert p_adj_vals[3] == 0.02  # orig idx 3 was p=0.005
    assert p_adj_vals[0] == 0.03  # orig idx 0 was p=0.01
    assert p_adj_vals[2] == 0.06  # orig idx 2 was p=0.03
    assert p_adj_vals[1] == 0.06  # orig idx 1 was p=0.04, forced to >= 0.06

    # Significance flags
    assert adj[3][1] is True   # 0.02 <= 0.05
    assert adj[0][1] is True   # 0.03 <= 0.05
    assert adj[2][1] is False  # 0.06 > 0.05
    assert adj[1][1] is False  # 0.06 > 0.05


def test_exact_binomial_sign_test_threshold_and_ci():
    """Verify exact binomial sign test and distribution-free median confidence interval."""
    # 9 out of 10 values exceed 0.15 threshold
    vals = [0.20, 0.25, 0.30, 0.18, 0.22, 0.15, 0.35, 0.40, 0.12, 0.28]
    # One tie at 0.15 -> excluded from denominator -> 9 effective values
    # Values > 0.15: 8 out of 9

    res = EXP006StatisticalAnalyzer.exact_binomial_sign_test(vals, threshold=0.15, alternative="greater")
    assert res.n_total == 10
    assert res.n_ties == 1
    assert res.n_effective == 9
    assert res.successes == 8
    assert res.p_value < 0.05
    assert res.sample_median > 0.15
    assert res.median_ci_low is not None
    assert res.median_ci_high is not None


def test_exact_mcnemar_test():
    """Verify McNemar's paired test on discordant contingency classifications."""
    # 20 trajectories:
    # LTLf detects 16, Atomic detects 8
    # a (both) = 8, b (LTLf only) = 8, c (Atomic only) = 0, d (neither) = 4
    detect_ltlf = [True] * 16 + [False] * 4
    detect_atomic = [True] * 8 + [False] * 8 + [False] * 4

    res = EXP006StatisticalAnalyzer.exact_mcnemar_test(detect_ltlf, detect_atomic)
    assert res.table["a_both"] == 8
    assert res.table["b_ltlf_only"] == 8
    assert res.table["c_atomic_only"] == 0
    assert res.table["d_neither"] == 4
    assert res.b_discordant == 8
    assert res.c_discordant == 0
    assert res.p_value < 0.01  # (0.5)^8 = 0.0039
    assert res.risk_difference == 0.4  # (8 - 0) / 20 = 0.40
    assert res.ci_low > 0.0
