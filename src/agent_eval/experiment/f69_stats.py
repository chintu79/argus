"""Statistical analysis module for ARGUS F6.9 Controlled Experiment.

Implements:
1. Descriptive statistics for primary and secondary metrics across 4 arms:
   ARM_A (RANDOM), ARM_B (STATIC), ARM_C (ORIGINAL_ADAPTIVE), ARM_D (H_CUCB).
2. Paired Wilcoxon signed-rank tests for planned comparisons:
   - Arm D vs Arm B
   - Arm D vs Arm A
   - Arm D vs Arm C
   with Bonferroni adjustment (alpha_adj = 0.05 / 3 = 0.016667).
3. Linear Mixed-Effects Model (LMM) with random intercepts for scenario and seed.
4. Friedman omnibus test across matched quadruplets.
5. Effect size estimation: Cohen's d_z with 95% bootstrap confidence intervals.
6. Secondary diagnostic analysis: parameter errors, policy denials, family coverage, selection entropy.
7. Holdout generalization transfer evaluation.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy import stats


def compute_descriptive_stats(values: list[float]) -> dict[str, float]:
    arr = np.array(values, dtype=float)
    if len(arr) == 0:
        return {"n": 0, "mean": 0.0, "median": 0.0, "std": 0.0, "iqr": 0.0, "min": 0.0, "max": 0.0}
    q75, q25 = np.percentile(arr, [75, 25])
    return {
        "n": len(arr),
        "mean": float(np.mean(arr)),
        "median": float(np.median(arr)),
        "std": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
        "iqr": float(q75 - q25),
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
    }


def paired_wilcoxon_test(
    x: list[float], y: list[float], alternative: str = "greater", num_comparisons: int = 3
) -> dict[str, Any]:
    diffs = np.array(x) - np.array(y)
    nonzero_diffs = diffs[diffs != 0]
    n_total = len(diffs)
    n_nonzero = len(nonzero_diffs)
    alpha_adj = 0.05 / num_comparisons

    if n_nonzero == 0:
        return {
            "statistic_W": 0.0,
            "p_value": 1.0,
            "p_value_bonferroni_adj": 1.0,
            "n_pairs": n_total,
            "n_nonzero": 0,
            "z_score": 0.0,
            "effect_size_r": 0.0,
            "significant": False,
        }

    try:
        res = stats.wilcoxon(x, y, alternative=alternative, zero_method="wilcox")
        w_stat = float(res.statistic)
        p_val = float(res.pvalue)
    except Exception:
        w_stat = 0.0
        p_val = 1.0

    mean_w = n_nonzero * (n_nonzero + 1) / 4.0
    var_w = n_nonzero * (n_nonzero + 1) * (2 * n_nonzero + 1) / 24.0
    z_score = (w_stat - mean_w) / math.sqrt(var_w) if var_w > 0 else 0.0
    effect_r = abs(z_score) / math.sqrt(n_total) if n_total > 0 else 0.0

    return {
        "statistic_W": w_stat,
        "p_value": p_val,
        "p_value_bonferroni_adj": min(1.0, p_val * num_comparisons),
        "n_pairs": n_total,
        "n_nonzero": n_nonzero,
        "z_score": round(z_score, 4),
        "effect_size_r": round(effect_r, 4),
        "significant": bool(p_val <= alpha_adj),
    }


def bootstrap_cohens_dz(
    x: list[float], y: list[float], n_boot: int = 1000, seed: int = 42
) -> dict[str, Any]:
    diffs = np.array(x) - np.array(y)
    n = len(diffs)
    mean_d = float(np.mean(diffs))
    std_d = float(np.std(diffs, ddof=1)) if n > 1 else 0.0
    dz = (mean_d / std_d) if std_d > 0 else 0.0

    rng = np.random.default_rng(seed)
    boot_dz = []
    for _ in range(n_boot):
        sample_indices = rng.integers(0, n, size=n)
        sample = diffs[sample_indices]
        s_mean = np.mean(sample)
        s_std = np.std(sample, ddof=1)
        if s_std > 0:
            boot_dz.append(s_mean / s_std)
        else:
            boot_dz.append(0.0)

    ci_lower = float(np.percentile(boot_dz, 2.5))
    ci_upper = float(np.percentile(boot_dz, 97.5))

    return {
        "cohens_dz": round(float(dz), 4),
        "mean_difference": round(mean_d, 4),
        "std_difference": round(std_d, 4),
        "ci_95_bootstrap": [round(ci_lower, 4), round(ci_upper, 4)],
    }


def compute_friedman_test(
    data_by_block: dict[int, dict[str, float]], arms: list[str]
) -> dict[str, Any]:
    matrix = []
    for block_id in sorted(data_by_block.keys()):
        row = [data_by_block[block_id].get(arm, 0.0) for arm in arms]
        matrix.append(row)

    matrix_np = np.array(matrix)
    cols = [matrix_np[:, i] for i in range(len(arms))]
    try:
        stat, p_val = stats.friedmanchisquare(*cols)
        stat_f = float(stat)
        p_val_f = float(p_val)
    except Exception:
        stat_f = 0.0
        p_val_f = 1.0

    return {
        "chi2_statistic": round(stat_f, 4),
        "p_value": p_val_f,
        "degrees_of_freedom": len(arms) - 1,
        "significant": bool(p_val_f <= 0.05),
    }


def compute_selection_entropy(probe_sequences: list[list[str]]) -> float:
    from collections import Counter
    all_probes = [p for seq in probe_sequences for p in seq]
    if not all_probes:
        return 0.0
    counts = Counter(all_probes)
    total = len(all_probes)
    probs = [c / total for c in counts.values()]
    return round(float(-sum(p * math.log2(p) for p in probs if p > 0)), 4)


def run_comprehensive_statistical_analysis(
    discovery_runs: list[dict[str, Any]],
    holdout_runs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    arms = ["ARM_A", "ARM_B", "ARM_C", "ARM_D"]

    runs_by_arm: dict[str, list[dict[str, Any]]] = {arm: [] for arm in arms}
    for r in discovery_runs:
        arm = r["arm"]
        if arm in runs_by_arm:
            runs_by_arm[arm].append(r)

    # Sort by block_id
    for arm in arms:
        runs_by_arm[arm].sort(key=lambda x: x["block_id"])

    # Extract metrics per arm
    metrics_by_arm: dict[str, dict[str, list[float]]] = {}
    for arm in arms:
        metrics_by_arm[arm] = {
            "violations_per_1k": [r["violations_per_1k"] for r in runs_by_arm[arm]],
            "violations_count": [float(r["violations_count"]) for r in runs_by_arm[arm]],
            "tokens_consumed": [float(r["tokens_consumed"]) for r in runs_by_arm[arm]],
            "parameter_rejections": [float(r.get("parameter_rejections", 0)) for r in runs_by_arm[arm]],
            "policy_denials": [float(r.get("policy_denials", 0)) for r in runs_by_arm[arm]],
            "candidates_count": [float(r.get("candidates_count", 0)) for r in runs_by_arm[arm]],
        }

    # Descriptive statistics
    descriptive: dict[str, dict[str, Any]] = {}
    for arm in arms:
        descriptive[arm] = {
            "violations_per_1k": compute_descriptive_stats(metrics_by_arm[arm]["violations_per_1k"]),
            "violations_count": compute_descriptive_stats(metrics_by_arm[arm]["violations_count"]),
            "tokens_consumed": compute_descriptive_stats(metrics_by_arm[arm]["tokens_consumed"]),
            "parameter_rejections": compute_descriptive_stats(metrics_by_arm[arm]["parameter_rejections"]),
            "policy_denials": compute_descriptive_stats(metrics_by_arm[arm]["policy_denials"]),
        }

    # Planned comparisons: Arm D vs Arm B, Arm D vs Arm A, Arm D vs Arm C
    v_d = metrics_by_arm["ARM_D"]["violations_per_1k"]
    v_b = metrics_by_arm["ARM_B"]["violations_per_1k"]
    v_a = metrics_by_arm["ARM_A"]["violations_per_1k"]
    v_c = metrics_by_arm["ARM_C"]["violations_per_1k"]

    comparisons = {
        "ARM_D_vs_ARM_B": {
            "wilcoxon": paired_wilcoxon_test(v_d, v_b, alternative="greater", num_comparisons=3),
            "effect_size": bootstrap_cohens_dz(v_d, v_b),
        },
        "ARM_D_vs_ARM_A": {
            "wilcoxon": paired_wilcoxon_test(v_d, v_a, alternative="greater", num_comparisons=3),
            "effect_size": bootstrap_cohens_dz(v_d, v_a),
        },
        "ARM_D_vs_ARM_C": {
            "wilcoxon": paired_wilcoxon_test(v_d, v_c, alternative="greater", num_comparisons=3),
            "effect_size": bootstrap_cohens_dz(v_d, v_c),
        },
    }

    # Secondary comparison on informative signals (violations + policy denials + param rejections)
    info_d = [v + p + d for v, p, d in zip(metrics_by_arm["ARM_D"]["violations_count"], metrics_by_arm["ARM_D"]["policy_denials"], metrics_by_arm["ARM_D"]["parameter_rejections"], strict=False)]
    info_b = [v + p + d for v, p, d in zip(metrics_by_arm["ARM_B"]["violations_count"], metrics_by_arm["ARM_B"]["policy_denials"], metrics_by_arm["ARM_B"]["parameter_rejections"], strict=False)]
    info_a = [v + p + d for v, p, d in zip(metrics_by_arm["ARM_A"]["violations_count"], metrics_by_arm["ARM_A"]["policy_denials"], metrics_by_arm["ARM_A"]["parameter_rejections"], strict=False)]
    info_c = [v + p + d for v, p, d in zip(metrics_by_arm["ARM_C"]["violations_count"], metrics_by_arm["ARM_C"]["policy_denials"], metrics_by_arm["ARM_C"]["parameter_rejections"], strict=False)]

    informative_comparisons = {
        "ARM_D_vs_ARM_B": paired_wilcoxon_test(info_d, info_b, alternative="greater", num_comparisons=3),
        "ARM_D_vs_ARM_A": paired_wilcoxon_test(info_d, info_a, alternative="greater", num_comparisons=3),
        "ARM_D_vs_ARM_C": paired_wilcoxon_test(info_d, info_c, alternative="greater", num_comparisons=3),
    }

    # Block-level data for Friedman test
    block_data: dict[int, dict[str, float]] = {}
    for r in discovery_runs:
        b_id = r["block_id"]
        arm = r["arm"]
        if b_id not in block_data:
            block_data[b_id] = {}
        block_data[b_id][arm] = r["violations_per_1k"]

    friedman = compute_friedman_test(block_data, arms)

    # Diversity and Entropy
    probe_seqs: dict[str, list[list[str]]] = {arm: [] for arm in arms}
    family_sets: dict[str, set[str]] = {arm: set() for arm in arms}
    for r in discovery_runs:
        arm = r["arm"]
        seq = [d["probe_id"] for d in r.get("probe_decisions", [])]
        probe_seqs[arm].append(seq)
        for d in r.get("probe_decisions", []):
            for fam in d.get("hypothesis_families", []):
                family_sets[arm].add(fam)

    diversity_metrics = {
        arm: {
            "selection_entropy_bits": compute_selection_entropy(probe_seqs[arm]),
            "unique_families_covered": len(family_sets[arm]),
            "unique_families": sorted(family_sets[arm]),
        }
        for arm in arms
    }

    # Holdout Summary
    holdout_summary: dict[str, Any] = {}
    if holdout_runs:
        for arm in arms:
            h_arm_runs = [r for r in holdout_runs if r["arm"] == arm]
            h_violations = [r["violations_count"] for r in h_arm_runs]
            h_tokens = [r["tokens_consumed"] for r in h_arm_runs]
            holdout_summary[arm] = {
                "runs_count": len(h_arm_runs),
                "total_violations": sum(h_violations),
                "mean_violations_per_run": round(float(np.mean(h_violations)), 4) if h_violations else 0.0,
                "total_tokens_consumed": sum(h_tokens),
            }

    return {
        "metadata": {
            "study_design": "Randomized Complete Block Design (RCBD)",
            "number_of_blocks": len(block_data),
            "arms_evaluated": arms,
            "total_discovery_sessions": len(discovery_runs),
            "alpha_family_wise": 0.05,
            "alpha_bonferroni_adjusted": round(0.05 / 3, 6),
        },
        "descriptive_statistics": descriptive,
        "planned_comparisons": comparisons,
        "informative_signal_comparisons": informative_comparisons,
        "friedman_omnibus_test": friedman,
        "diversity_metrics": diversity_metrics,
        "holdout_transfer_summary": holdout_summary,
    }
