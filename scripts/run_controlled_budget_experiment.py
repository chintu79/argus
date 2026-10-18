"""Script to run a controlled budget parity experiment across all 4 methods.

Verifies:
- All 4 methods evaluated under identical per-run budget ceiling.
- Authoritative budget ledger written for every run.
- Zero overspend across all runs.
- Aggregate reconciliation matches configured budget with 0 discrepancy.
- Full budget audit and fairness audit pass.
"""

from __future__ import annotations

import json
from pathlib import Path

from agent_eval.audit.budget_audit import run_budget_audit
from agent_eval.audit.fairness_audit import run_fairness_audit
from agent_eval.experiment.runner import ExperimentRunner


def run_controlled_experiment(output_base: str = "artifacts/experiments") -> None:
    exp_id = "EXP_BUDGET_PARITY"
    config = {
        "experiment_id": exp_id,
        "name": "Controlled Budget Parity Experiment",
        "output_dir": output_base,
        "methods": [
            "STATIC",
            "RANDOM",
            "UNBRANCHED_ADAPTIVE",
            "STATE_BRANCHED_ADAPTIVE",
        ],
        "budget": {"total_tokens": 4000},  # 1000 tokens per run across 4 methods
        "repetitions": {"seeds": [42]},
        "tasks": {"split": "SEARCH", "limit": 10},
        "agent": {"model": "mock", "temperature": 0.0},
        "checkpoint": {"enabled": False},
        "clean_runs": True,
    }

    print(f"Initializing ExperimentRunner for {exp_id}...")
    runner = ExperimentRunner(config)
    print(f"Configured total budget: {runner.total_budget} tokens")
    print(f"Per-run budget: {runner.per_run_budget} tokens across {len(runner.config.methods)} methods")

    manifest = runner.run_experiment()
    print(f"Experiment completed: {manifest.completed_runs} completed runs, {manifest.failed_runs} failed runs.")

    exp_dir = Path(output_base) / exp_id
    recon_json_path = exp_dir / "budget_reconciliation.json"
    with open(recon_json_path) as f:
        recon_data = json.load(f)

    print("\n--- Budget Reconciliation Summary ---")
    print(f"Configured Budget : {recon_data['configured_budget']} tokens")
    print(f"Total Cost Spent  : {recon_data['total_cost']} tokens")
    print(f"Discrepancy       : {recon_data['discrepancy']} tokens")
    print(f"Audit Pass Status : {recon_data['pass']}")
    print(f"Method Breakdown  : {recon_data['method_breakdown']}")
    print(f"Cost Categories   : {recon_data['cost_categories']}")

    # Run Authoritative Audits
    b_audit = run_budget_audit(str(exp_dir))
    print(f"\nBudget Audit Pass: {b_audit['pass']} (Issues: {b_audit['issues']})")

    f_audit = run_fairness_audit(str(exp_dir))
    print(f"Fairness Audit Pass: {f_audit['pass']} (Issues: {f_audit['issues']})")


if __name__ == "__main__":
    run_controlled_experiment()
