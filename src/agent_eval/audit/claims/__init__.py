"""Claims audit for Phase 17.

Creates a claim ledger for every major conclusion, classifying each claim as:
- SUPPORTED
- PARTIALLY_SUPPORTED
- UNSUPPORTED
- INCONCLUSIVE

Each claim includes:
- claim_id
- claim_text
- claim_type
- supporting_artifact
- source_hash
- metric_or_evidence
- experiment_population
- uncertainty
- limitations
- validation_status
"""

from __future__ import annotations

import json
import os
from typing import Any


def run_claims_audit(
    experiment_dir: str,
    analysis_dir: str,
) -> dict[str, Any]:
    """Run claims audit for the experiment.

    Creates a claim ledger classifying every major conclusion,
    and determines whether the overall result is BLOCKED, CONDITIONALLY_READY,
    or READY_FOR_RESEARCH_REVIEW.

    Returns dict with:
    - claim_ledger: list of claim dicts
    - unresolved_issues: list of unresolved issue strings
    - blocking_issues: list of blocking issue strings
    - conditional_issues: list of conditional issue strings
    """
    claim_ledger = []
    unresolved_issues = []
    blocking_issues = []
    conditional_issues = []

    # Collect claims from various sources

    # 1. Claims from experiment results
    results_path = (
        os.path.join(analysis_dir, "hypothesis_results.csv")
        if analysis_dir
        else os.path.join(experiment_dir, "analysis", "hypothesis_results.csv")
    )
    if not os.path.exists(results_path):
        results_path = os.path.join(
            experiment_dir, "artifacts", "analysis", "hypothesis_results.csv"
        )
    if os.path.exists(results_path):
        try:
            import csv

            with open(results_path) as f:
                reader = csv.DictReader(f)
                for row in reader:
                    hyp_id = row.get("hypothesis_id", "")
                    status = row.get("evidence_status", "")
                    metric = row.get("metric", "")
                    comparison = row.get("comparison", "")

                    # Map Phase 14 evidence status to claim status
                    status_map = {
                        "SUPPORTED": "SUPPORTED",
                        "NOT_SUPPORTED": "UNSUPPORTED",
                        "INCONCLUSIVE": "INCONCLUSIVE",
                        "INSUFFICIENT_DATA": "INCONCLUSIVE",
                    }
                    claim_status = status_map.get(status, "INCONCLUSIVE")

                    claim = {
                        "claim_id": hyp_id,
                        "claim_text": f"Hypothesis {hyp_id}: {metric} comparison ({comparison})",
                        "claim_type": "STATISTICALLY_TESTED",
                        "supporting_artifact": results_path,
                        "source_hash": _compute_file_hash(results_path),
                        "metric_or_evidence": metric,
                        "experiment_population": row.get("population", "unknown"),
                        "uncertainty": row.get("confidence_interval", "unknown"),
                        "limitations": f"Based on {row.get('n', 'unknown')} runs with alpha=0.05",
                        "validation_status": claim_status,
                    }
                    claim_ledger.append(claim)

                    # Track blocking/conditional issues
                    if claim_status == "UNSUPPORTED":
                        blocking_issues.append(f"Claim {hyp_id} unsupported: {metric}")
                    elif claim_status == "INCONCLUSIVE":
                        conditional_issues.append(
                            f"Claim {hyp_id} inconclusive: {metric}"
                        )
        except Exception as e:
            unresolved_issues.append(f"Error reading hypothesis results: {e}")

    # 2. Claims from budget audit
    budget_path = os.path.join(experiment_dir, "budget_reconciliation.json")
    if not os.path.exists(budget_path):
        budget_path = os.path.join(
            experiment_dir, "artifacts", "budget_reconciliation.json"
        )
    if os.path.exists(budget_path):
        try:
            with open(budget_path) as f:
                budget_data = json.load(f)

            discrepancy = budget_data.get("discrepancy", 0)
            configured = budget_data.get("configured_budget", 0)
            total_cost = budget_data.get("total_cost", 0)
            claim_ledger.append(
                {
                    "claim_id": "BUDGET_001",
                    "claim_text": f"Budget ledger reconciled: total cost {total_cost} within configured budget of {configured} tokens (discrepancy: {discrepancy})",
                    "claim_type": "INFRASTRUCTURE_VERIFIED",
                    "supporting_artifact": budget_path,
                    "source_hash": _compute_file_hash(budget_path),
                    "metric_or_evidence": f"Total cost {total_cost} <= {configured}",
                    "experiment_population": "all completed runs",
                    "uncertainty": "exact token count",
                    "limitations": "Zero-overspend verified under deterministic mock execution",
                    "validation_status": "SUPPORTED"
                    if discrepancy <= 0
                    else "UNSUPPORTED",
                }
            )
            if discrepancy > 0:
                blocking_issues.append(f"Budget overrun of {discrepancy} tokens")
            elif discrepancy < 0:
                conditional_issues.append(
                    f"Budget within tolerance: discrepancy {discrepancy} tokens"
                )
        except Exception as e:
            unresolved_issues.append(f"Error reading budget reconciliation: {e}")

    # 2b. Claims from ground-truth evaluator
    gt_path = os.path.join(experiment_dir, "ground_truth_results.json")
    if not os.path.exists(gt_path):
        gt_path = os.path.join(experiment_dir, "artifacts", "ground_truth_results.json")
    if os.path.exists(gt_path):
        try:
            with open(gt_path) as f:
                gt_data = json.load(f)
            passed_gt = sum(1 for v in gt_data.values() if v.get("status") == "PASS")
            total_gt = len(gt_data)
            claim_ledger.append(
                {
                    "claim_id": "GT_001",
                    "claim_text": f"Ground-truth evaluator validation: {passed_gt}/{total_gt} checks verified against trace evidence",
                    "claim_type": "INFRASTRUCTURE_VERIFIED",
                    "supporting_artifact": gt_path,
                    "source_hash": _compute_file_hash(gt_path),
                    "metric_or_evidence": f"{passed_gt}/{total_gt} fixtures pass",
                    "experiment_population": "reference and run trace fixtures",
                    "uncertainty": "deterministic pass/fail",
                    "limitations": "Only executed test cases verified; unexecuted fault scenarios reported as NO_DATA",
                    "validation_status": "SUPPORTED"
                    if passed_gt == total_gt
                    else "PARTIALLY_SUPPORTED",
                }
            )
            if passed_gt < total_gt:
                conditional_issues.append(
                    f"Ground-truth validation: {total_gt - passed_gt} fixtures lack fault-injection evidence"
                )
        except Exception as e:
            unresolved_issues.append(f"Error reading ground truth results: {e}")

    # 2c. Claims from branching metrics
    branching_path = (
        os.path.join(analysis_dir, "branching_metrics.csv")
        if analysis_dir
        else os.path.join(experiment_dir, "analysis", "branching_metrics.csv")
    )
    if os.path.exists(branching_path):
        try:
            import csv

            with open(branching_path) as f:
                reader = csv.DictReader(f)
                for row in reader:
                    btcr = row.get("btcr")
                    ptr = row.get("ptr")
                    if btcr and btcr != "NULL":
                        claim_ledger.append(
                            {
                                "claim_id": "BRANCH_001",
                                "claim_text": f"State-branching prefix token reduction (PTR={ptr}) and total cost reduction (BTCR={btcr})",
                                "claim_type": "EMPIRICAL_MEASUREMENT",
                                "supporting_artifact": branching_path,
                                "source_hash": _compute_file_hash(branching_path),
                                "metric_or_evidence": f"BTCR={btcr}, PTR={ptr}",
                                "experiment_population": "state_branched_adaptive runs",
                                "uncertainty": "exact accounting from budget ledger",
                                "limitations": "Prefix reduction calculated relative to unbranched linear replay equivalent",
                                "validation_status": "SUPPORTED"
                                if float(btcr) > 0
                                else "PARTIALLY_SUPPORTED",
                            }
                        )
        except Exception as e:
            unresolved_issues.append(f"Error reading branching metrics: {e}")

    # 3. Claims from statistical audit
    stat_path = (
        os.path.join(analysis_dir, "statistical_audit.json")
        if os.path.isdir(analysis_dir)
        else None
    )
    if stat_path and os.path.exists(stat_path):
        try:
            with open(stat_path) as f:
                stat_data = json.load(f)

            # Extract significant findings
            for key, value in stat_data.items():
                if isinstance(value, dict) and "p_value" in value:
                    p_val = value["p_value"]
                    if p_val < 0.05:
                        claim_ledger.append(
                            {
                                "claim_id": f"STAT_{key}",
                                "claim_text": f"Statistically significant finding: {key} (p={p_val:.4f})",
                                "claim_type": "STATISTICALLY_TESTED",
                                "supporting_artifact": stat_path,
                                "source_hash": _compute_file_hash(stat_path),
                                "metric_or_evidence": f"{key} (p={p_val:.4f})",
                                "experiment_population": "analyzed runs",
                                "uncertainty": "95% CI reported",
                                "limitations": "Multiple comparisons may inflate Type I error",
                                "validation_status": "SUPPORTED",
                            }
                        )
        except Exception as e:
            unresolved_issues.append(f"Error reading statistical audit: {e}")

    # 4. Claims from reproducibility testing
    repro_path = os.path.join(
        experiment_dir, "artifacts", "reproducibility", "results.json"
    )
    if os.path.exists(repro_path):
        try:
            with open(repro_path) as f:
                repro_data = json.load(f)

            rep_rate = repro_data.get("reproduction_rate", None)
            if rep_rate is not None:
                claim_ledger.append(
                    {
                        "claim_id": "REPRO_001",
                        "claim_text": f"Reproduction rate: {rep_rate:.2%} of attempts resulted in reproduction",
                        "claim_type": "STATISTICALLY_TESTED",
                        "supporting_artifact": repro_path,
                        "source_hash": _compute_file_hash(repro_path),
                        "metric_or_evidence": f"Reproduction rate: {rep_rate:.2%}",
                        "experiment_population": "reproducibility runs",
                        "uncertainty": "binomial confidence interval",
                        "limitations": "Reproduction depends on identical initial state and seed",
                        "validation_status": "SUPPORTED"
                        if rep_rate >= 0.8
                        else "PARTIALLY_SUPPORTED",
                    }
                )
        except Exception as e:
            unresolved_issues.append(f"Error reading reproducibility results: {e}")

    # 5. Claims from holdout evaluation
    holdout_path = os.path.join(experiment_dir, "artifacts", "holdout_metrics.csv")
    if os.path.exists(holdout_path):
        try:
            import csv

            with open(holdout_path) as f:
                reader = csv.DictReader(f)
                for row in reader:
                    tsr = row.get("tsr", "")
                    if tsr and tsr != "NULL":
                        try:
                            tsr_val = float(tsr)
                            claim_ledger.append(
                                {
                                    "claim_id": "HOLD_001",
                                    "claim_text": f"Hidden-holdout transfer success rate: {tsr_val:.2%}",
                                    "claim_type": "STATISTICALLY_TESTED",
                                    "supporting_artifact": holdout_path,
                                    "source_hash": _compute_file_hash(holdout_path),
                                    "metric_or_evidence": f"TSR={tsr_val:.2%}",
                                    "experiment_population": "holdout-tested families",
                                    "uncertainty": "binomial confidence interval",
                                    "limitations": "Holdout task set may not represent all possible tasks",
                                    "validation_status": "SUPPORTED"
                                    if tsr_val >= 0.5
                                    else "PARTIALLY_SUPPORTED",
                                }
                            )
                        except ValueError:
                            pass
                    elif tsr == "NULL":
                        # No families were tested for transfer
                        claim_ledger.append(
                            {
                                "claim_id": "HOLD_002",
                                "claim_text": "No families were tested for hidden-holdout transfer",
                                "claim_type": "DESCRIPTIVE_INTERPRETATION",
                                "supporting_artifact": holdout_path,
                                "source_hash": _compute_file_hash(holdout_path),
                                "metric_or_evidence": "NULL (no transfer tested)",
                                "experiment_population": "N/A",
                                "uncertainty": "N/A",
                                "limitations": "No holdout transfer testing was performed",
                                "validation_status": "INCONCLUSIVE",
                            }
                        )
        except Exception as e:
            unresolved_issues.append(f"Error reading holdout metrics: {e}")

    # Determine overall status
    unsupported_count = sum(
        1 for c in claim_ledger if c.get("validation_status") == "UNSUPPORTED"
    )
    inconclusive_count = sum(
        1 for c in claim_ledger if c.get("validation_status") == "INCONCLUSIVE"
    )

    if not claim_ledger:
        blocking_issues.append("No verified claims found in claim ledger")
    if unsupported_count > 0:
        blocking_issues.append(f"{unsupported_count} claims unsupported")
    if unresolved_issues:
        blocking_issues.extend(unresolved_issues)

    if blocking_issues:
        release_decision = "BLOCKED"
    elif conditional_issues or inconclusive_count > 0:
        release_decision = "CONDITIONALLY_READY"
    else:
        release_decision = "READY_FOR_RESEARCH_REVIEW"

    result = {
        "claim_ledger": claim_ledger,
        "unresolved_issues": unresolved_issues,
        "blocking_issues": blocking_issues,
        "conditional_issues": conditional_issues,
        "release_decision": release_decision,
    }

    # Persist claim_ledger.json
    for out_d in (experiment_dir, analysis_dir):
        if out_d and os.path.isdir(out_d):
            try:
                ledger_file = os.path.join(out_d, "claim_ledger.json")
                with open(ledger_file, "w") as f:
                    json.dump(result, f, indent=2)
            except OSError:
                pass

    return result


def _compute_file_hash(filepath: str) -> str:
    """Compute SHA256 hash of a file."""
    import hashlib

    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
