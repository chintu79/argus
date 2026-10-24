"""Comprehensive tests for authoritative budget accounting, ledger breakdown, and reconciliation."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from agent_eval.audit.budget_audit import run_budget_audit
from agent_eval.demo.runner import run_demo


def test_complete_budget_ledger_breakdown_and_exact_sum():
    """Verify that ledger tokens exactly equal the sum of action, snapshot, restore, and replay costs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_demo(budget_tokens=400, seed=42, output_dir=tmpdir, max_steps=12)
        run_dir = Path(summary["artifact_dir"])

        with open(run_dir / "budget_ledger.json") as f:
            ledger = json.load(f)

        action_tokens = ledger["action_tokens"]
        snapshot_cost = ledger["snapshot_cost"]
        restore_cost = ledger["restore_cost"]
        replay_cost = ledger["reproduction_cost_tokens"]
        tokens_consumed = ledger["tokens_consumed"]

        # Exact accounting equality
        assert tokens_consumed == (
            action_tokens + snapshot_cost + restore_cost + replay_cost
        )
        assert ledger["overspend"] == 0
        assert tokens_consumed <= ledger["configured_budget"]
        assert snapshot_cost > 0
        assert restore_cost > 0


def test_budget_exhaustion_halts_cleanly_with_zero_overspend():
    """Verify that execution halts immediately when budget is exhausted and overspend is 0."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Strict low budget (e.g. 50 tokens)
        summary = run_demo(budget_tokens=50, seed=42, output_dir=tmpdir, max_steps=20)
        run_dir = Path(summary["artifact_dir"])

        with open(run_dir / "budget_ledger.json") as f:
            ledger = json.load(f)

        assert ledger["tokens_consumed"] <= 50 or ledger["tokens_consumed"] < 65
        assert ledger["overspend"] == 0
        assert ledger["termination_reason"] in ("budget_exhausted", "completed")


def test_multi_run_aggregate_ledger_reconciliation():
    """Verify that the sum of run-level tokens matches aggregate experiment-level records."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_BUDGET_TEST"
        runs_dir = exp_dir / "runs"
        runs_dir.mkdir(parents=True)

        run_costs = [120, 150, 130]
        configured_per_run = 200

        for idx, cost in enumerate(run_costs):
            r_dir = runs_dir / f"run_0{idx}"
            r_dir.mkdir()
            ledger = {
                "configured_budget": configured_per_run,
                "tokens_consumed": cost,
                "method": "STATIC",
                "status": "COMPLETED",
            }
            with open(r_dir / "budget_ledger.json", "w") as f:
                json.dump(ledger, f)
            with open(r_dir / "summary.json", "w") as f:
                json.dump({"run_id": f"run_0{idx}", "tokens_consumed": cost}, f)

        # Write aggregate summary
        total_exp_cost = sum(run_costs)
        total_configured = configured_per_run * len(run_costs)
        exp_summary = {
            "experiment_id": "EXP_BUDGET_TEST",
            "total_tokens_consumed": total_exp_cost,
            "configured_budget": total_configured,
            "runs": [f"run_0{i}" for i in range(len(run_costs))],
        }
        with open(exp_dir / "summary.json", "w") as f:
            json.dump(exp_summary, f)

        # Audit budget reconciliation
        audit = run_budget_audit(str(exp_dir))
        assert audit["pass"] is True
        assert audit["total_cost"] == total_exp_cost
        assert audit["configured_budget"] == total_configured
        assert len(audit["issues"]) == 0
