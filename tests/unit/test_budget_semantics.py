"""Tests for experimental budget semantics and accounting reconciliation."""

import json
import tempfile

from agent_eval.audit.budget_audit import run_budget_audit
from agent_eval.experiment.runner import ExperimentRunner


def test_per_run_budget_partitioning():
    config = {
        "budget": {"total_tokens": 50000},
        "methods": [
            "STATIC",
            "RANDOM",
            "UNBRANCHED_ADAPTIVE",
            "STATE_BRANCHED_ADAPTIVE",
        ],
        "repetitions": {"seeds": [42]},
    }
    runner = ExperimentRunner(config)
    assert runner.per_run_budget == 12500


def test_budget_audit_detects_zero_tokens():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create config.json with total_tokens = 50000
        with open(f"{tmpdir}/config.json", "w") as f:
            json.dump({"budget": {"total_tokens": 50000}}, f)

        # Create a run with 0 tokens spent
        run_dir = f"{tmpdir}/runs/run_001"
        import os

        os.makedirs(run_dir)
        with open(f"{run_dir}/budget_ledger.json", "w") as f:
            json.dump({"total_tokens_used": 0, "configured_budget": 12500}, f)

        res = run_budget_audit(tmpdir)
        assert res["pass"] is False
        assert any("0 tokens" in iss for iss in res["issues"])


def test_budget_audit_passes_valid_reconciliation():
    with tempfile.TemporaryDirectory() as tmpdir:
        with open(f"{tmpdir}/config.json", "w") as f:
            json.dump({"budget": {"total_tokens": 50000}}, f)

        import os

        for i in range(4):
            run_dir = f"{tmpdir}/runs/run_{i:03d}"
            os.makedirs(run_dir)
            with open(f"{run_dir}/budget_ledger.json", "w") as f:
                json.dump(
                    {
                        "total_tokens_used": 12500,
                        "configured_budget": 12500,
                        "breakdown": {
                            "execution": 12000,
                            "snapshot": 300,
                            "restore": 200,
                        },
                    },
                    f,
                )

        res = run_budget_audit(tmpdir)
        assert res["pass"] is True
        assert res["total_cost"] == 50000.0
        assert res["discrepancy"] == 0.0
