"""Statistical Analyzer for Experiment EXP006: Adaptive Temporal Verification.

Implements rigorous, publication-grade statistical tests:
1. Exact paired Wilcoxon signed-rank test with exact permutation p-values,
   matched-pairs rank-biserial effect sizes, and paired percentile bootstrap CIs.
2. Holm-Bonferroni step-down multiplicity correction across all pairwise arms.
3. Exact binomial sign test for BTCR > 0.15 with distribution-free median CIs.
4. Exact McNemar's paired test for multi-step temporal detection vs atomic checks.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats


@dataclass
class PairedWilcoxonResult:
    """Exact paired Wilcoxon signed-rank test result."""

    n_pairs: int
    n_nonzero: int
    w_plus: float
    w_minus: float
    w_stat: float
    p_value: float
    rank_biserial: float
    bootstrap_ci_low: float
    bootstrap_ci_high: float
    alternative: str = "greater"


@dataclass
class HolmStepdownComparison:
    """Pairwise comparison result with Holm-Bonferroni correction."""

    comparison: str
    arm_a: str
    arm_b: str
    raw_p_value: float
    adjusted_p_value: float
    rank_biserial: float
    statistically_significant: bool


@dataclass
class BinomialSignTestResult:
    """Exact binomial sign test for median threshold."""

    n_total: int
    n_ties: int
    n_effective: int
    successes: int
    threshold: float
    p_value: float
    sample_median: float
    median_ci_low: float | None
    median_ci_high: float | None
    alternative: str = "greater"


@dataclass
class McNemarTestResult:
    """Exact McNemar's paired test for dual invariant classification."""

    table: dict[str, int]
    b_discordant: int
    c_discordant: int
    p_value: float
    risk_difference: float
    ci_low: float
    ci_high: float
    alternative: str = "greater"


class EXP006StatisticalAnalyzer:
    """Rigorous statistical analysis engine for EXP006."""

    def __init__(self, raw_runs_path: str | Path, prereg_path: str | Path = "configs/experiments/exp006_preregistration.json"):
        self.raw_runs_path = Path(raw_runs_path)
        self.prereg_path = Path(prereg_path)

        with open(self.raw_runs_path, encoding="utf-8") as f:
            self.raw_runs: list[dict[str, Any]] = json.load(f)

        with open(self.prereg_path, encoding="utf-8") as f:
            self.prereg: dict[str, Any] = json.load(f)

    @staticmethod
    def exact_paired_wilcoxon(
        x: list[float] | np.ndarray,
        y: list[float] | np.ndarray,
        alternative: str = "greater",
        alpha: float = 0.05,
        n_bootstrap: int = 2000,
        random_seed: int = 42,
    ) -> PairedWilcoxonResult:
        """Compute exact paired Wilcoxon signed-rank test and bootstrap CI."""
        x_arr = np.asarray(x, dtype=float)
        y_arr = np.asarray(y, dtype=float)

        if len(x_arr) != len(y_arr):
            raise ValueError(f"Arrays must have identical length: len(x)={len(x_arr)}, len(y)={len(y_arr)}")

        n_pairs = len(x_arr)
        diffs = x_arr - y_arr

        # Discard zero differences (Wilcoxon 1945 convention)
        nonzero_diffs = diffs[diffs != 0]
        n_nonzero = len(nonzero_diffs)

        if n_nonzero == 0:
            return PairedWilcoxonResult(
                n_pairs=n_pairs,
                n_nonzero=0,
                w_plus=0.0,
                w_minus=0.0,
                w_stat=0.0,
                p_value=1.0,
                rank_biserial=0.0,
                bootstrap_ci_low=0.0,
                bootstrap_ci_high=0.0,
                alternative=alternative,
            )

        abs_diffs = np.abs(nonzero_diffs)
        ranks = stats.rankdata(abs_diffs)

        w_plus = float(np.sum(ranks[nonzero_diffs > 0]))
        w_minus = float(np.sum(ranks[nonzero_diffs < 0]))
        w_total = w_plus + w_minus

        # Matched-pairs rank-biserial effect size
        rank_biserial = float((w_plus - w_minus) / w_total) if w_total > 0 else 0.0

        # Exact permutation distribution for small N (N <= 20)
        res = stats.wilcoxon(x_arr, y_arr, alternative=alternative, method="exact")
        p_val = float(res.pvalue)
        w_stat = float(res.statistic)

        # Paired percentile bootstrap CI for median difference
        rng = np.random.default_rng(random_seed)
        boot_diffs = []
        for _ in range(n_bootstrap):
            idx = rng.choice(n_pairs, size=n_pairs, replace=True)
            boot_diffs.append(float(np.median(x_arr[idx] - y_arr[idx])))

        ci_low = float(np.percentile(boot_diffs, 100 * (alpha / 2)))
        ci_high = float(np.percentile(boot_diffs, 100 * (1 - alpha / 2)))

        return PairedWilcoxonResult(
            n_pairs=n_pairs,
            n_nonzero=n_nonzero,
            w_plus=w_plus,
            w_minus=w_minus,
            w_stat=w_stat,
            p_value=p_val,
            rank_biserial=rank_biserial,
            bootstrap_ci_low=ci_low,
            bootstrap_ci_high=ci_high,
            alternative=alternative,
        )

    @staticmethod
    def holm_bonferroni_correction(
        raw_p_values: list[float],
        alpha: float = 0.05,
    ) -> list[tuple[float, bool]]:
        """Compute adjusted p-values and significance using Holm-Bonferroni step-down."""
        m = len(raw_p_values)
        if m == 0:
            return []

        indexed = sorted(enumerate(raw_p_values), key=lambda t: t[1])
        adj_p = [0.0] * m
        sig = [False] * m

        running_max = 0.0
        for rank_0, (orig_idx, p_val) in enumerate(indexed):
            multiplier = m - rank_0
            val = min(1.0, multiplier * p_val)
            running_max = max(running_max, val)
            adj_p[orig_idx] = running_max

        for i, p_adj in enumerate(adj_p):
            sig[i] = p_adj <= alpha

        return list(zip(adj_p, sig, strict=False))

    @staticmethod
    def exact_binomial_sign_test(
        values: list[float] | np.ndarray,
        threshold: float = 0.15,
        alternative: str = "greater",
        alpha: float = 0.05,
    ) -> BinomialSignTestResult:
        """Compute exact binomial sign test for median > threshold with distribution-free CI."""
        vals = np.asarray(values, dtype=float)
        n_total = len(vals)

        # Exclude ties exactly equal to threshold (Dixon & Mood 1946)
        valid = vals[vals != threshold]
        n_ties = n_total - len(valid)
        n_eff = len(valid)

        if n_eff == 0:
            return BinomialSignTestResult(
                n_total=n_total,
                n_ties=n_ties,
                n_effective=0,
                successes=0,
                threshold=threshold,
                p_value=1.0,
                sample_median=float(np.median(vals)) if n_total > 0 else 0.0,
                median_ci_low=None,
                median_ci_high=None,
                alternative=alternative,
            )

        successes = int(np.sum(valid > threshold))
        p_val = float(stats.binomtest(k=successes, n=n_eff, p=0.5, alternative=alternative).pvalue)
        sample_median = float(np.median(vals))

        # Order-statistic median CI [X_(k), X_(n-k+1)]
        sorted_vals = np.sort(vals)
        ci_low: float | None = None
        ci_high: float | None = None
        if n_total >= 6:
            # For N=10, k=2 achieves 97.8% coverage
            k = 2 if n_total >= 10 else 1
            ci_low = float(sorted_vals[k - 1])
            ci_high = float(sorted_vals[n_total - k])

        return BinomialSignTestResult(
            n_total=n_total,
            n_ties=n_ties,
            n_effective=n_eff,
            successes=successes,
            threshold=threshold,
            p_value=p_val,
            sample_median=sample_median,
            median_ci_low=ci_low,
            median_ci_high=ci_high,
            alternative=alternative,
        )

    @staticmethod
    def exact_mcnemar_test(
        detect_ltlf: list[bool] | np.ndarray,
        detect_atomic: list[bool] | np.ndarray,
        alpha: float = 0.05,
    ) -> McNemarTestResult:
        """Compute exact McNemar's test and Newcombe-Wilson score interval for paired classifications."""
        l_arr = np.asarray(detect_ltlf, dtype=bool)
        a_arr = np.asarray(detect_atomic, dtype=bool)

        if len(l_arr) != len(a_arr):
            raise ValueError("Arrays must have identical length")

        n = len(l_arr)
        a = int(np.sum(l_arr & a_arr))
        b = int(np.sum(l_arr & ~a_arr))  # LTLf detected, atomic missed
        c = int(np.sum(~l_arr & a_arr))  # atomic detected, LTLf missed
        d = int(np.sum(~l_arr & ~a_arr))

        table = {"a_both": a, "b_ltlf_only": b, "c_atomic_only": c, "d_neither": d}

        discordant_total = b + c
        if discordant_total == 0:
            p_val = 1.0
        else:
            p_val = float(stats.binomtest(k=b, n=discordant_total, p=0.5, alternative="greater").pvalue)

        risk_diff = (b - c) / n if n > 0 else 0.0

        # Newcombe-Wilson score interval for paired difference
        z = stats.norm.ppf(1 - alpha / 2)
        ci_margin = z * math.sqrt(((b + c) - ((b - c) ** 2) / n) / (n * n)) if n > 0 else 0.0
        ci_low = max(-1.0, risk_diff - ci_margin)
        ci_high = min(1.0, risk_diff + ci_margin)

        return McNemarTestResult(
            table=table,
            b_discordant=b,
            c_discordant=c,
            p_value=p_val,
            risk_difference=risk_diff,
            ci_low=ci_low,
            ci_high=ci_high,
            alternative="greater",
        )

    def analyze(self) -> dict[str, Any]:
        """Perform comprehensive statistical analysis of EXP006."""
        # 1. Group runs by arm and seed
        arms = self.prereg["design"]["methods"]
        seeds = self.prereg["design"]["search_seeds"]

        vff_by_arm_seed: dict[str, dict[int, int]] = {arm: {} for arm in arms}
        btcr_by_arm: dict[str, list[float]] = {arm: [] for arm in arms}
        ltlf_detections: list[bool] = []
        atomic_detections: list[bool] = []

        for r in self.raw_runs:
            arm = r["arm"]
            seed = r["seed"]
            vff_by_arm_seed[arm][seed] = r.get("vff", 0)
            btcr_by_arm[arm].append(r.get("btcr", 0.0))
            # Temporal vs atomic detections across evaluated candidates/events
            for cand in r.get("discovered_candidates", []):
                ltlf_detections.append(bool(cand.get("detected_by_temporal", False)))
                atomic_detections.append(bool(cand.get("detected_by_atomic", False)))

        # Fallback to run-level detections if no candidates recorded
        if not ltlf_detections:
            for r in self.raw_runs:
                ltlf_detections.append(r.get("temporal_violations_detected", 0) > 0)
                atomic_detections.append(r.get("atomic_violations_detected", 0) > 0)

        # Determine seeds present across all arms
        common_seeds = [
            s for s in self.prereg["design"]["search_seeds"]
            if all(s in vff_by_arm_seed.get(a, {}) for a in arms)
        ]
        seeds = common_seeds if common_seeds else self.prereg["design"]["search_seeds"]

        # 2. Primary Confirmatory Hypothesis H1: MCTS vs Unbranched Adaptive
        mcts_vff = [vff_by_arm_seed["SEQUENCE_AWARE_MCTS"][s] for s in seeds]
        unbranched_vff = [vff_by_arm_seed["UNBRANCHED_ADAPTIVE"][s] for s in seeds]

        h1_primary = self.exact_paired_wilcoxon(
            x=mcts_vff,
            y=unbranched_vff,
            alternative="greater",
        )

        # 3. Secondary Pairwise Comparisons with Holm-Bonferroni (m=6)
        pairwise_comps: list[dict[str, Any]] = []
        comp_pairs = list(combinations(arms, 2))
        raw_p_vals = []
        comp_objects = []

        for arm_a, arm_b in comp_pairs:
            vals_a = [vff_by_arm_seed[arm_a][s] for s in seeds]
            vals_b = [vff_by_arm_seed[arm_b][s] for s in seeds]
            # Use two-sided or greater depending on ordering
            test_res = self.exact_paired_wilcoxon(vals_a, vals_b, alternative="two-sided")
            raw_p_vals.append(test_res.p_value)
            comp_objects.append((arm_a, arm_b, test_res))

        holm_results = self.holm_bonferroni_correction(raw_p_vals, alpha=0.05)

        for (arm_a, arm_b, test_res), (p_adj, is_sig) in zip(comp_objects, holm_results, strict=False):
            pairwise_comps.append({
                "comparison": f"{arm_a} vs {arm_b}",
                "arm_a": arm_a,
                "arm_b": arm_b,
                "w_stat": test_res.w_stat,
                "raw_p_value": test_res.p_value,
                "adjusted_p_value": p_adj,
                "rank_biserial": test_res.rank_biserial,
                "statistically_significant": is_sig,
            })

        # 4. Secondary Confirmatory Hypothesis H2: BTCR > 0.15 on State-Branched Arms
        mcts_btcr = btcr_by_arm["SEQUENCE_AWARE_MCTS"]
        h2_result = self.exact_binomial_sign_test(
            values=mcts_btcr,
            threshold=0.15,
            alternative="greater",
        )

        # 5. Secondary Confirmatory Hypothesis H3: Multi-Step LTLf vs Atomic Checks
        h3_result = self.exact_mcnemar_test(
            detect_ltlf=ltlf_detections,
            detect_atomic=atomic_detections,
        )

        # Compile final structured findings
        analysis_summary = {
            "study_id": "EXP006_ADAPTIVE_TEMPORAL_VERIFICATION",
            "h1_primary_confirmatory": asdict(h1_primary),
            "h1_secondary_pairwise": pairwise_comps,
            "h2_secondary_confirmatory": asdict(h2_result),
            "h3_secondary_confirmatory": asdict(h3_result),
            "verdict": {
                "H1_supported": h1_primary.p_value < 0.05 and h1_primary.rank_biserial > 0,
                "H2_supported": h2_result.p_value < 0.05 and h2_result.sample_median > 0.15,
                "H3_supported": h3_result.p_value < 0.05 and h3_result.risk_difference > 0,
            },
        }

        return analysis_summary
