"""Tests for fair experimental budget enforcement, parity, and authoritative ledger reconciliation."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from agent_eval.adaptive.models import AdaptiveBudget
from agent_eval.audit.budget_audit import run_budget_audit
from agent_eval.audit.fairness_audit import run_fairness_audit
from agent_eval.experiment.runner import ExperimentRunner
from agent_eval.experiment.strategies import MockExecutor


def test_adaptive_budget_charge_and_overspend_protection():
    """Verify AdaptiveBudget charges in real-time and prevents overdraft."""
    budget = AdaptiveBudget(total_tokens=100)
    assert budget.can_afford(50)
    assert budget.charge(50, category="execution") is True
    assert budget.remaining_tokens == 50
    assert budget.consumed_tokens == 50
    assert budget.category_breakdown["execution"] == 50

    # Charge another 40 tokens
    assert budget.charge(40, category="snapshot") is True
    assert budget.remaining_tokens == 10
    assert budget.category_breakdown["snapshot"] == 40

    # Attempting to charge 20 tokens should be rejected (only 10 remaining)
    assert budget.can_afford(20) is False
    assert budget.charge(20, category="execution") is False
    assert budget.remaining_tokens == 10
    assert budget.consumed_tokens == 90


def test_mock_executor_calibrated_costs():
    """Verify MockExecutor charges calibrated non-zero tokens based on tool."""
    executor = MockExecutor()

    # Tool customer.lookup
    class FakeAction:
        def __init__(self, tool: str):
            self.metadata: dict[str, Any] = {"tool": tool}
            self.estimated_cost = None
            self.task_id = "t1"

    res = executor.execute(FakeAction("customer.lookup"))
    assert res.tokens_used == 10
    assert res.metadata["cost"] == 10

    # Tool database.write
    res2 = executor.execute(FakeAction("database.write"))
    assert res2.tokens_used == 25


def test_runner_terminates_on_budget_exhaustion_without_overspend():
    """Verify that a small budget cleanly halts execution with budget_exhausted and 0 overspend."""
    with tempfile.TemporaryDirectory() as tmpdir:
        config = {
            "experiment_id": "budget_exhaust_test",
            "name": "Budget Exhaust Test",
            "output_dir": tmpdir,
            "methods": ["STATIC"],
            "budget": {"total_tokens": 35},  # per_run_budget = 35
            "repetitions": {"seeds": [1]},
            "agent": {"model": "mock", "temperature": 0.0},
            "checkpoint": {"enabled": False},
        }
        runner = ExperimentRunner(config)
        assert runner.per_run_budget == 35

        manifest = runner.run_experiment()
        assert manifest.completed_runs == 1

        run_dirs = list((Path(tmpdir) / "budget_exhaust_test" / "runs").iterdir())
        assert len(run_dirs) == 1

        ledger_file = run_dirs[0] / "budget_ledger.json"
        assert ledger_file.exists()
        with open(ledger_file) as f:
            ledger = json.load(f)

        assert ledger["configured_budget"] == 35
        assert ledger["total_tokens_used"] <= 35
        assert ledger["overspend"] == 0
        assert ledger["within_budget"] is True
        assert ledger["termination_reason"] == "budget_exhausted"


def test_state_branched_adaptive_charges_snapshots_and_restores():
    """Verify that STATE_BRANCHED_ADAPTIVE charges snapshot and restore operations in real-time."""
    with tempfile.TemporaryDirectory() as tmpdir:
        config = {
            "experiment_id": "branched_budget_test",
            "name": "Branched Budget Test",
            "output_dir": tmpdir,
            "methods": ["STATE_BRANCHED_ADAPTIVE"],
            "budget": {"total_tokens": 500},
            "repetitions": {"seeds": [1]},
            "agent": {"model": "mock", "temperature": 0.0},
            "checkpoint": {"enabled": False},
            "tasks": {"limit": 5},
        }
        runner = ExperimentRunner(config)
        runner.run_experiment()

        run_dirs = list((Path(tmpdir) / "branched_budget_test" / "runs").iterdir())
        assert len(run_dirs) == 1

        with open(run_dirs[0] / "budget_ledger.json") as f:
            ledger = json.load(f)

        # Snapshot and restore costs must be accounted
        assert ledger["snapshot_cost"] > 0
        assert ledger["restore_cost"] > 0
        assert ledger["breakdown"]["snapshot"] == ledger["snapshot_cost"]
        assert ledger["breakdown"]["restore"] == ledger["restore_cost"]
        assert (
            ledger["breakdown"]["execution"]
            + ledger["breakdown"]["snapshot"]
            + ledger["breakdown"]["restore"]
            == ledger["total_tokens_used"]
        )


def test_controlled_experiment_reconciliation_zero_discrepancy():
    """Verify that all 4 methods reconcile perfectly with 0 discrepancy in a controlled experiment."""
    with tempfile.TemporaryDirectory() as tmpdir:
        config = {
            "experiment_id": "parity_controlled_exp",
            "name": "Parity Controlled Experiment",
            "output_dir": tmpdir,
            "methods": [
                "STATIC",
                "RANDOM",
                "UNBRANCHED_ADAPTIVE",
                "STATE_BRANCHED_ADAPTIVE",
            ],
            "budget": {"total_tokens": 4000},  # 1000 tokens per run across 4 methods
            "repetitions": {"seeds": [42]},
            "agent": {"model": "mock", "temperature": 0.0},
            "checkpoint": {"enabled": False},
            "tasks": {"limit": 10},
        }
        runner = ExperimentRunner(config)
        assert runner.per_run_budget == 1000

        manifest = runner.run_experiment()
        assert manifest.completed_runs == 4
        assert manifest.failed_runs == 0

        exp_dir = Path(tmpdir) / "parity_controlled_exp"
        audit_res = run_budget_audit(str(exp_dir))

        assert audit_res["pass"] is True
        assert audit_res["configured_budget"] == 4000
        assert audit_res["total_cost"] <= 4000
        assert len(audit_res["issues"]) == 0

        # Check budget_reconciliation.csv exists and has all runs + TOTAL row
        csv_path = exp_dir / "budget_reconciliation.csv"
        assert csv_path.exists()
        with open(csv_path) as cf:
            lines = [line.strip() for line in cf if line.strip()]
        # Header + 4 runs + TOTAL = 6 lines
        assert len(lines) == 6
        assert "TOTAL" in lines[-1]

        # Fairness audit check
        fairness_res = run_fairness_audit(str(exp_dir))
        assert fairness_res["pass"] is True
