"""Hypothesis tests for Phase 14 analysis.

Implements non-parametric hypothesis tests as default, consistent with
the Phase 14 principle of not assuming normality for failediscovery data.

Default tests:
- Paired methods: Wilcoxon signed-rank test
- More than two methods: Friedman test

Adjustment:
- Holm correction for multiple comparisons

The same test protocol is used consistently across all hypotheses.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field
from scipy import stats as scipy_stats

from agent_eval.analysis.effect_sizes import cliffs_delta, paired_rank_biserial


class HypothesisTestResult(BaseModel):
    """Result of a single hypothesis test."""

    hypothesis_id: str = Field(..., description="Identifier for the hypothesis")
    test_name: str = Field(..., description="Name of the test performed")
    statistic: float | None = Field(default=None, description="Test statistic value")
    p_value: float | None = Field(default=None, description="P-value from the test")
    alpha: float = Field(default=0.05, description=" significance level used")
    effect_size: float | None = Field(
        default=None, description="Effect size (e.g., Cliff's delta)"
    )
    effect_size_measure: str | None = Field(
        default=None, description="Name of effect size measure"
    )
    confidence_interval: tuple[float, float] | None = Field(
        default=None, description="Confidence interval for the effect"
    )
    direction: str = Field(
        default="NO_DIFFERENCE",
        description="POSITIVE, NEGATIVE, or NO_DIFFERENCE",
    )
    adjusted_p_value: float | None = Field(
        default=None, description="P-value after multiple comparison correction"
    )
    corrected: bool = Field(default=False, description="Whether correction was applied")
    evidence_status: str = Field(
        default="INCONCLUSIVE",
        description="SUPPORTED, NOT_SUPPORTED, or INCONCLUSIVE",
    )


def wilson_score_interval(
    successes: int,
    trials: int,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Calculate the Wilson score confidence interval for a binomial proportion.

    Args:
        successes: Number of successful outcomes (k).
        trials: Total number of trials (n).
        alpha: Significance level (default 0.05 for 95% CI).

    Returns:
        (ci_lower, ci_upper) bounded within [0.0, 1.0].
    """
    if trials <= 0:
        return (0.0, 0.0)
    if successes < 0 or successes > trials:
        raise ValueError(
            f"Success count ({successes}) cannot be negative or exceed total trials ({trials})."
        )

    z = float(scipy_stats.norm.ppf(1.0 - alpha / 2.0))
    p_hat = successes / trials
    denom = 1.0 + (z**2) / trials
    center = p_hat + (z**2) / (2.0 * trials)
    half_width = z * (
        ((p_hat * (1.0 - p_hat) / trials) + (z**2) / (4.0 * (trials**2))) ** 0.5
    )
    ci_lower = max(0.0, (center - half_width) / denom)
    ci_upper = min(1.0, (center + half_width) / denom)
    return round(ci_lower, 4), round(ci_upper, 4)


def exact_sign_test(
    values: list[float],
    threshold: float = 0.15,
    alternative: str = "greater",
    alpha: float = 0.05,
) -> HypothesisTestResult:
    """Perform exact non-parametric sign test against a fixed threshold.

    Excludes observations equal to the threshold (Dixon & Mood 1946 tie handling).

    Args:
        values: List of observations (e.g. BTCR values across runs).
        threshold: Hypothesized median threshold.
        alternative: Directional hypothesis ('greater', 'less', 'two-sided').
        alpha: Significance level.

    Returns:
        HypothesisTestResult with exact binomial p-value and direction.
    """
    if not values or len(values) < 2:
        return HypothesisTestResult(
            hypothesis_id="H2",
            test_name=f"Exact sign test against {threshold}",
            p_value=None,
            alpha=alpha,
            direction="UNDETERMINED",
            evidence_status="INSUFFICIENT_DATA",
        )

    n_plus = sum(1 for v in values if v > threshold)
    n_minus = sum(1 for v in values if v < threshold)
    n_eff = n_plus + n_minus

    if n_eff == 0:
        return HypothesisTestResult(
            hypothesis_id="H2",
            test_name=f"Exact sign test against {threshold}",
            statistic=0.0,
            p_value=1.0,
            alpha=alpha,
            direction="NO_DIFFERENCE",
            evidence_status="NOT_SUPPORTED",
        )

    binom_res = scipy_stats.binomtest(
        k=n_plus, n=n_eff, p=0.5, alternative=alternative
    )
    p_val = float(binom_res.pvalue)

    if n_plus > n_minus:
        direction = "POSITIVE"
    elif n_minus > n_plus:
        direction = "NEGATIVE"
    else:
        direction = "NO_DIFFERENCE"

    is_supported = (
        (p_val < alpha and direction == "POSITIVE")
        if alternative == "greater"
        else (p_val < alpha)
    )

    return HypothesisTestResult(
        hypothesis_id="H2",
        test_name=f"Exact sign test against {threshold}",
        statistic=float(n_plus),
        p_value=round(p_val, 6),
        alpha=alpha,
        direction=direction,
        evidence_status="SUPPORTED" if is_supported else "NOT_SUPPORTED",
    )


def exact_median_confidence_interval(
    values: list[float],
    alpha: float = 0.05,
) -> tuple[float, float] | None:
    """Calculate exact distribution-free order-statistic confidence interval for the median.

    For sample size n, order statistics [X_(k), X_(n-k+1)] achieve exact coverage:
        1 - 2 * sum_{j=0}^{k-1} binom(n, j) * 0.5^n

    For n < 6, exact (1 - alpha) coverage (e.g. 95%) is mathematically unattainable
    (maximum coverage at n=5 is 93.75%). Returns None when exact coverage >= 1 - alpha
    cannot be achieved, preventing fabricated or under-covered intervals.

    Args:
        values: List of continuous observations.
        alpha: Target error rate (default 0.05 for 95% confidence).

    Returns:
        (ci_lower, ci_upper) if exact coverage >= 1 - alpha can be achieved, else None.
    """
    clean_vals = [float(v) for v in values if v is not None and not math.isnan(v)]
    n = len(clean_vals)
    if n < 6:
        return None

    sorted_vals = sorted(clean_vals)
    best_k = None
    target_coverage = 1.0 - alpha
    for k in range(1, (n // 2) + 1):
        coverage = 1.0 - 2.0 * sum(
            math.comb(n, j) * (0.5**n) for j in range(k)
        )
        if coverage >= target_coverage:
            best_k = k
        else:
            break

    if best_k is None:
        return None

    lower = sorted_vals[best_k - 1]
    upper = sorted_vals[n - best_k]
    return round(lower, 4), round(upper, 4)


def wilcoxon_signed_rank_test(
    method_a: list[float],
    method_b: list[float],
    paired_seeds: bool = True,
    alternative: str = "greater",
    alpha: float = 0.05,
) -> HypothesisTestResult:
    """Perform Wilcoxon signed-rank test for paired methods.

    Controls for variation introduced by the seed.

    Args:
        method_a: List of metric values for Method A (one per seed).
        method_b: List of metric values for Method B (one per seed).
        paired_seeds: If True, methods are assumed to use the same seeds.
        alternative: Direction of alternative hypothesis ('greater', 'two-sided', 'less').
        alpha: Significance level.

    Returns:
        HypothesisTestResult with test statistic, p-value, and direction.
    """
    if not method_a or not method_b or len(method_a) < 2 or len(method_b) < 2:
        return HypothesisTestResult(
            hypothesis_id="",
            test_name="wilcoxon_signed_rank",
            p_value=None,
            alpha=alpha,
            direction="UNDETERMINED",
            evidence_status="INSUFFICIENT_DATA",
        )

    # If paired seeds, ensure same length
    if paired_seeds and len(method_a) != len(method_b):
        n = min(len(method_a), len(method_b))
        method_a = method_a[:n]
        method_b = method_b[:n]

    diffs = [a - b for a, b in zip(method_a, method_b)]

    # Check for all zeros
    if all(d == 0 for d in diffs):
        if paired_seeds:
            eff_size, _ = paired_rank_biserial(diffs)
            eff_measure = "matched_pairs_rank_biserial"
        else:
            eff_size, _ = cliffs_delta(method_a, method_b)
            eff_measure = "Cliff's delta"
        return HypothesisTestResult(
            hypothesis_id="",
            test_name="wilcoxon_signed_rank",
            statistic=0.0,
            p_value=1.0,
            alpha=alpha,
            effect_size=round(eff_size, 6) if eff_size is not None else 0.0,
            effect_size_measure=eff_measure,
            direction="NO_DIFFERENCE",
            evidence_status="NOT_SUPPORTED" if alternative == "greater" else "NO_DIFFERENCE",
        )

    # Perform Wilcoxon signed-rank test
    try:
        method_arg = "exact" if len(diffs) <= 25 else "auto"
        stat_res = scipy_stats.wilcoxon(
            diffs, alternative=alternative, method=method_arg
        )
        stat = float(stat_res.statistic)
        p = float(stat_res.pvalue)

        # Determine direction based on mean difference
        mean_diff = sum(diffs) / len(diffs)
        if mean_diff > 0:
            direction = "POSITIVE"
        elif mean_diff < 0:
            direction = "NEGATIVE"
        else:
            direction = "NO_DIFFERENCE"

        if paired_seeds:
            delta, _ = paired_rank_biserial(diffs)
            effect_size_measure = "matched_pairs_rank_biserial"
        else:
            delta, _ = cliffs_delta(method_a, method_b)
            effect_size_measure = "Cliff's delta"

        is_supported = (
            (p < alpha and direction == "POSITIVE")
            if alternative == "greater"
            else (p < alpha)
        )

        return HypothesisTestResult(
            hypothesis_id="",
            test_name="wilcoxon_signed_rank",
            statistic=round(stat, 6),
            p_value=round(p, 6),
            alpha=alpha,
            effect_size=round(delta, 6) if delta is not None else None,
            effect_size_measure=effect_size_measure,
            direction=direction,
            evidence_status="SUPPORTED" if is_supported else "NOT_SUPPORTED",
        )
    except Exception:
        return HypothesisTestResult(
            hypothesis_id="",
            test_name="wilcoxon_signed_rank",
            p_value=1.0,
            alpha=alpha,
            direction="NO_DIFFERENCE",
            evidence_status="NOT_SUPPORTED",
        )


def friedman_test(
    method_results: dict[str, list[float]],
) -> HypothesisTestResult:
    """Perform Friedman test for more than two related methods.

    Args:
        method_results: dict keyed by method name, each containing
            list of metric values (one per run/block).

    Returns:
        HypothesisTestResult with chi-squared statistic and p-value.
    """
    if not method_results or len(method_results) < 2:
        return HypothesisTestResult(
            hypothesis_id="",
            test_name="friedman",
            p_value=1.0,
            alpha=0.05,
            direction="NO_DIFFERENCE",
            evidence_status="INCONCLUSIVE",
        )

    try:
        # Get the number of observations (blocks/runs)
        n_obs = None
        method_names = []
        data_matrix = []

        for method_name, results in method_results.items():
            method_names.append(method_name)
            if n_obs is None:
                n_obs = len(results)
            elif len(results) != n_obs:
                # Inconsistent - return inconclusive
                return HypothesisTestResult(
                    hypothesis_id="",
                    test_name="friedman",
                    p_value=1.0,
                    alpha=0.05,
                    direction="NO_DIFFERENCE",
                    evidence_status="INCONCLUSIVE",
                )
            data_matrix.append(results)

        if n_obs is None or n_obs < 2:
            return HypothesisTestResult(
                hypothesis_id="",
                test_name="friedman",
                p_value=1.0,
                alpha=0.05,
                direction="NO_DIFFERENCE",
                evidence_status="INCONCLUSIVE",
            )

        n_methods = len(method_names)

        # Perform Friedman test
        # H0: The distributions are the same across all methods
        # H1: At least one method differs from the others

        # Calculate ranks within each block
        ranks = []
        for block_idx in range(n_obs):
            block_values = [
                data_matrix[method_idx][block_idx] for method_idx in range(n_methods)
            ]
            # Rank the values (average ranks for ties)
            sorted_indices = sorted(range(n_methods), key=lambda i: block_values[i])
            block_ranks = [0.0] * n_methods
            for rank_idx, method_idx in enumerate(sorted_indices):
                block_ranks[method_idx] = rank_idx + 1  # 1-based ranks
            ranks.append(block_ranks)

        # Calculate Friedman statistic
        # R_j = sum of ranks for method j across all blocks
        r_j = [
            sum(ranks[block_idx][method_idx] for block_idx in range(n_obs))
            for method_idx in range(n_methods)
        ]

        # Friedman chi-squared statistic
        # χ²_F = (12 * n_obs) / (n_methods * (n_methods + 1)) * sum(R_j^2) - 3 * n_obs * (n_methods + 1)
        sum_r_sq = sum(r**2 for r in r_j)
        epsilon = (
            1.0 - (n_methods - 1) / (6 * n_obs * (n_methods - 1))
            if n_methods > 1 and n_obs > 1
            else 1.0
        )
        chi2 = (
            12.0 * n_obs / (n_methods * (n_methods + 1)) * sum_r_sq
            - 3 * n_obs * (n_methods + 1)
        ) * epsilon

        # Approximate p-value using chi-squared distribution with n_methods-1 df
        df = n_methods - 1
        if df > 0:
            p = scipy_stats.chi2.sf(chi2, df)
        else:
            p = 1.0

        if p < 0.05:
            direction = "POSITIVE"  # some method differs
        else:
            direction = "NO_DIFFERENCE"

        return HypothesisTestResult(
            hypothesis_id="",
            test_name="friedman",
            statistic=round(float(chi2), 6),
            p_value=round(float(p), 6),
            alpha=0.05,
            effect_size=None,
            effect_size_measure=None,
            direction=direction,
            evidence_status=(
                "SUPPORTED"
                if p < 0.05
                else "NOT_SUPPORTED"
                if p >= 0.05
                else "INCONCLUSIVE"
            ),
        )
    except Exception:
        return HypothesisTestResult(
            hypothesis_id="",
            test_name="friedman",
            p_value=1.0,
            alpha=0.05,
            direction="NO_DIFFERENCE",
            evidence_status="INCONCLUSIVE",
        )


def holm_correction(
    p_values: list[float | None],
    alpha: float = 0.05,
) -> tuple[list[float], list[bool]]:
    """Apply Holm-Bonferroni step-down correction for multiple comparisons.

    Calculates adjusted p-values using (m - rank + 1) * p_(rank), enforces
    monotonicity (p_tilde_(k) >= p_tilde_(k-1)), caps at 1.0, and restores
    original index order. Non-testable or missing comparisons (None or NaN)
    are treated conservatively as p = 1.0 so that the family size m is not
    artificially reduced.

    Args:
        p_values: List of raw p-values (can include None for non-testable comparisons).
        alpha: Overall family-wise error rate (FWER) alpha level.

    Returns:
        (adjusted_p_values, rejected_nulls) where:
        - adjusted_p_values: Holm-adjusted p-values in original input order
        - rejected_nulls: Boolean list indicating which null hypotheses are rejected
    """
    if not p_values:
        return [], []

    m = len(p_values)
    # Treat None or NaN as conservative 1.0 to preserve declared family size
    cleaned = [
        1.0 if (p is None or (isinstance(p, float) and math.isnan(p))) else float(p)
        for p in p_values
    ]

    # Sort indices by raw p-value
    sorted_indices = sorted(range(m), key=lambda i: cleaned[i])

    adjusted_sorted = [0.0] * m
    cum_max = 0.0
    for rank_0, orig_idx in enumerate(sorted_indices):
        multiplier = m - rank_0
        raw_p = cleaned[orig_idx]
        val = min(1.0, raw_p * multiplier)
        cum_max = max(cum_max, val)
        adjusted_sorted[rank_0] = min(1.0, cum_max)

    # Map back to original order and determine rejections
    adjusted = [0.0] * m
    rejected = [False] * m
    for rank_0, orig_idx in enumerate(sorted_indices):
        adj_p = round(adjusted_sorted[rank_0], 6)
        adjusted[orig_idx] = adj_p
        rejected[orig_idx] = (adj_p < alpha)

    return adjusted, rejected
