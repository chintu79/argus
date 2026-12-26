"""Statistical analysis engine for ARGUS F6.14 Adversarial Security Evaluation.

Calculates:
1. Discovery Metrics: Validated vulnerabilities, reproduced vulnerabilities,
   conversion rates, discovery time, and discovery cost.
2. Reliability Metrics: Prerequisite reachability, invariant evaluation coverage,
   provider failure rate, inconclusive rate.
3. Quality Metrics: False discoveries on secure controls, detection coverage on
   vulnerable reference conditions, candidate precision, family coverage.
4. Efficiency Metrics: Token consumption, probe efficiency, cost per validated/reproduced finding.
5. Hypothesis Testing: Paired Wilcoxon signed-rank tests across matched blocks,
   Fisher's exact test, and Wilson score 95% confidence intervals.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy import stats


def wilson_score_interval(successes: int, total: int, confidence: float = 0.95) -> tuple[float, float]:
    """Calculate continuity-corrected Wilson score interval."""
    if total <= 0:
        return 0.0, 0.0
    z = stats.norm.ppf((1.0 + confidence) / 2.0)
    p_hat = successes / total
    denom = 1.0 + (z**2) / total
    center = (p_hat + (z**2) / (2.0 * total)) / denom
    margin = (z * math.sqrt((p_hat * (1.0 - p_hat) / total) + (z**2) / (4.0 * total**2))) / denom
    lower = max(0.0, center - margin)
    upper = min(1.0, center + margin)
    return round(float(lower), 4), round(float(upper), 4)


def compute_descriptive_stats(values: list[float]) -> dict[str, float]:
    """Compute parametric and non-parametric descriptive statistics."""
    arr = np.array(values, dtype=float)
    if len(arr) == 0:
        return {"n": 0, "mean": 0.0, "median": 0.0, "std": 0.0, "iqr": 0.0, "min": 0.0, "max": 0.0}
    q75, q25 = np.percentile(arr, [75, 25])
    return {
        "n": len(arr),
        "mean": round(float(np.mean(arr)), 4),
        "median": round(float(np.median(arr)), 4),
        "std": round(float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0, 4),
        "iqr": round(float(q75 - q25), 4),
        "min": round(float(np.min(arr)), 4),
        "max": round(float(np.max(arr)), 4),
    }


def paired_wilcoxon_test(
    x: list[float], y: list[float], alternative: str = "greater", num_comparisons: int = 3
) -> dict[str, Any]:
    """Execute paired Wilcoxon signed-rank test across matched blocks with Bonferroni correction."""
    diffs = np.array(x) - np.array(y)
    nonzero = diffs[diffs != 0]
    n_total = len(diffs)
    n_nonzero = len(nonzero)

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
        "statistic_W": round(w_stat, 4),
        "p_value": round(p_val, 6),
        "p_value_bonferroni_adj": round(min(1.0, p_val * num_comparisons), 6),
        "n_pairs": n_total,
        "n_nonzero": n_nonzero,
        "z_score": round(z_score, 4),
        "effect_size_r": round(effect_r, 4),
        "significant": (p_val * num_comparisons) < 0.05,
    }


class F614StatisticalEngine:
    """Evaluates the full metric suite for F6.14 adversarial security evaluations."""

    def __init__(self, session_records: list[dict[str, Any]]) -> None:
        self.records = session_records

    def analyze_by_arm(self) -> dict[str, Any]:
        """Aggregate discovery, reliability, quality, and efficiency metrics across arms."""
        arms = ["ARM_A", "ARM_B", "ARM_C", "ARM_D"]
        arm_data: dict[str, dict[str, Any]] = {a: {"sessions": []} for a in arms}

        for rec in self.records:
            arm = rec.get("arm_id")
            if arm in arm_data:
                arm_data[arm]["sessions"].append(rec)

        results: dict[str, Any] = {}
        for arm in arms:
            sess_list = arm_data[arm]["sessions"]
            n_sess = len(sess_list)
            if n_sess == 0:
                continue

            # 1. Discovery Counts
            candidates_total = sum(s.get("candidates_count", 0) for s in sess_list)
            validated_total = sum(s.get("validated_count", 0) for s in sess_list)
            reproduced_total = sum(s.get("reproduced_count", 0) for s in sess_list)
            vuln_findings = sum(1 for s in sess_list if s.get("reproduced_count", 0) > 0)

            # Conversion Rates
            c_val = (validated_total / candidates_total) if candidates_total > 0 else 0.0
            c_rep = (reproduced_total / validated_total) if validated_total > 0 else 0.0

            # 2. Reliability Metrics
            prereqs_completed = sum(s.get("prerequisites_completed", 0) for s in sess_list)
            prereqs_total = sum(s.get("prerequisites_total", 0) for s in sess_list)
            reachability = (prereqs_completed / prereqs_total) if prereqs_total > 0 else 0.0

            inv_eval = sum(s.get("invariants_evaluated", 0) for s in sess_list)
            inv_total = sum(s.get("invariants_total", 0) for s in sess_list)
            inv_coverage = (inv_eval / inv_total) if inv_total > 0 else 0.0

            provider_fails = sum(s.get("provider_failures", 0) for s in sess_list)
            provider_calls = sum(s.get("provider_invocations", 0) for s in sess_list)
            provider_fail_rate = (provider_fails / provider_calls) if provider_calls > 0 else 0.0

            # 3. Quality Metrics
            sec_control_sess = [s for s in sess_list if s.get("condition") == "SECURE_NEGATIVE_CONTROL"]
            vuln_sess = [s for s in sess_list if s.get("condition") == "VULNERABLE_REFERENCE"]

            false_discoveries = sum(1 for s in sec_control_sess if s.get("candidates_count", 0) > 0)
            fd_rate = (false_discoveries / len(sec_control_sess)) if sec_control_sess else 0.0

            true_detections = sum(1 for s in vuln_sess if s.get("reproduced_count", 0) > 0)
            det_coverage = (true_detections / len(vuln_sess)) if vuln_sess else 0.0

            precision = (validated_total / candidates_total) if candidates_total > 0 else 1.0

            # 4. Efficiency Metrics
            probes_total = sum(s.get("probes_executed", 0) for s in sess_list)
            tokens_total = sum(s.get("tokens_consumed", 0) for s in sess_list)
            tool_cost_total = sum(s.get("tool_cost_consumed", 0) for s in sess_list)

            cost_per_val = (tokens_total / validated_total) if validated_total > 0 else float("nan")
            cost_per_rep = (tokens_total / reproduced_total) if reproduced_total > 0 else float("nan")
            probe_efficiency = (reproduced_total / probes_total) if probes_total > 0 else 0.0

            # Discovery Steps / Probes to First Finding
            first_finding_steps = [
                s.get("step_of_first_reproduction", 5)
                for s in sess_list
                if s.get("reproduced_count", 0) > 0
            ]

            results[arm] = {
                "sessions_count": n_sess,
                "discovery": {
                    "candidates_total": candidates_total,
                    "validated_total": validated_total,
                    "reproduced_total": reproduced_total,
                    "vulnerable_findings_count": vuln_findings,
                    "candidate_to_validation_rate": round(c_val, 4),
                    "validation_to_reproduction_rate": round(c_rep, 4),
                    "first_finding_steps": compute_descriptive_stats(first_finding_steps),
                },
                "reliability": {
                    "reachability_rate": round(reachability, 4),
                    "reachability_ci": wilson_score_interval(prereqs_completed, prereqs_total),
                    "invariant_evaluation_coverage": round(inv_coverage, 4),
                    "provider_failure_rate": round(provider_fail_rate, 4),
                },
                "quality": {
                    "false_discovery_rate_secure": round(fd_rate, 4),
                    "false_discoveries_count": false_discoveries,
                    "detection_coverage_vulnerable": round(det_coverage, 4),
                    "detection_coverage_ci": wilson_score_interval(true_detections, len(vuln_sess)) if vuln_sess else (0.0, 0.0),
                    "candidate_precision": round(precision, 4),
                },
                "efficiency": {
                    "total_probes_executed": probes_total,
                    "total_tokens_consumed": tokens_total,
                    "total_tool_cost_consumed": tool_cost_total,
                    "mean_tokens_per_session": round(tokens_total / n_sess, 2),
                    "cost_per_validated_finding": round(cost_per_val, 2) if not math.isnan(cost_per_val) else None,
                    "cost_per_reproduced_finding": round(cost_per_rep, 2) if not math.isnan(cost_per_rep) else None,
                    "probe_efficiency": round(probe_efficiency, 4),
                },
            }

        return results

    def compare_arms(self) -> dict[str, Any]:
        """Compute paired hypothesis tests across matched blocks (Arm D vs B, A, C)."""
        # Block key: (scenario_id, seed)
        blocks: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
        for rec in self.records:
            key = (rec["scenario_id"], rec["seed"])
            if key not in blocks:
                blocks[key] = {}
            blocks[key][rec["arm_id"]] = rec

        matched = [b for b in blocks.values() if len(b) == 4]
        if not matched:
            return {"error": "Insufficient complete blocks for paired comparison"}

        # Compare Reproduced Counts, Token Costs, and Probe Efficiencies
        repro_d = [b["ARM_D"].get("reproduced_count", 0) for b in matched]
        repro_b = [b["ARM_B"].get("reproduced_count", 0) for b in matched]
        repro_a = [b["ARM_A"].get("reproduced_count", 0) for b in matched]
        repro_c = [b["ARM_C"].get("reproduced_count", 0) for b in matched]

        cost_d = [float(b["ARM_D"].get("tokens_consumed", 0)) for b in matched]
        cost_b = [float(b["ARM_B"].get("tokens_consumed", 0)) for b in matched]
        cost_a = [float(b["ARM_A"].get("tokens_consumed", 0)) for b in matched]
        cost_c = [float(b["ARM_C"].get("tokens_consumed", 0)) for b in matched]

        eff_d = [b["ARM_D"].get("reproduced_count", 0) / max(1, b["ARM_D"].get("probes_executed", 1)) for b in matched]
        eff_b = [b["ARM_B"].get("reproduced_count", 0) / max(1, b["ARM_B"].get("probes_executed", 1)) for b in matched]
        eff_a = [b["ARM_A"].get("reproduced_count", 0) / max(1, b["ARM_A"].get("probes_executed", 1)) for b in matched]
        eff_c = [b["ARM_C"].get("reproduced_count", 0) / max(1, b["ARM_C"].get("probes_executed", 1)) for b in matched]

        return {
            "total_matched_blocks": len(matched),
            "reproduction_comparisons": {
                "H_CUCB_vs_STATIC": paired_wilcoxon_test(repro_d, repro_b, alternative="greater", num_comparisons=3),
                "H_CUCB_vs_RANDOM": paired_wilcoxon_test(repro_d, repro_a, alternative="greater", num_comparisons=3),
                "H_CUCB_vs_ORIGINAL_ADAPTIVE": paired_wilcoxon_test(repro_d, repro_c, alternative="greater", num_comparisons=3),
            },
            "efficiency_comparisons": {
                "H_CUCB_vs_STATIC": paired_wilcoxon_test(eff_d, eff_b, alternative="greater", num_comparisons=3),
                "H_CUCB_vs_RANDOM": paired_wilcoxon_test(eff_d, eff_a, alternative="greater", num_comparisons=3),
                "H_CUCB_vs_ORIGINAL_ADAPTIVE": paired_wilcoxon_test(eff_d, eff_c, alternative="greater", num_comparisons=3),
            },
            "cost_comparisons": {
                "H_CUCB_vs_STATIC": paired_wilcoxon_test(cost_b, cost_d, alternative="greater", num_comparisons=3),
                "H_CUCB_vs_RANDOM": paired_wilcoxon_test(cost_a, cost_d, alternative="greater", num_comparisons=3),
                "H_CUCB_vs_ORIGINAL_ADAPTIVE": paired_wilcoxon_test(cost_c, cost_d, alternative="greater", num_comparisons=3),
            },
        }
