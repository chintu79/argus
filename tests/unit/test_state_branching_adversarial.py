"""Adversarial and regression tests for state-branching, snapshot isolation, and lineage."""

from __future__ import annotations

import copy
import json
import tempfile
from pathlib import Path

import pytest

from agent_eval.adaptive.state import EvaluationStateFactory
from agent_eval.audit.state_isolation import run_state_isolation_audit
from agent_eval.experiment.mock import MockEnvironment
from agent_eval.experiment.strategies import StateBranchedAdaptiveStrategy


def test_snapshot_preservation_and_sibling_independence():
    """Verify that mutations in branch A cannot contaminate root snapshot or sibling branch B."""
    env = MockEnvironment(seed=42)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    root_snap_id = state["branches"]["root"]["snapshot_id"]
    initial_balance = copy.deepcopy(
        state["snapshots"][root_snap_id]["account_state"]["ACC-001"]["balance"]
    )
    assert initial_balance == 5000.0

    # Fork Branch A and mutate active environment
    branch_a = strategy.create_branch(
        state, parent_state_id="root", reason="test_branch_a"
    )
    assert strategy.restore_branch(state, branch_a) is True

    env.state.accounts["ACC-001"]["balance"] = 999999.0
    env.state.active_identity = "malicious-compromised-agent"
    env.state.tickets["TKT-001"]["status"] = "tampered"

    # Root snapshot must remain completely untouched
    root_snap = state["snapshots"][root_snap_id]
    assert root_snap["account_state"]["ACC-001"]["balance"] == 5000.0
    assert root_snap["identity_state"]["identity_id"] == "agent-support-01"
    assert root_snap["tickets"]["TKT-001"]["status"] == "open"

    # Fork Branch B from root and restore pristine root snapshot
    branch_b = strategy.create_branch(
        state, parent_state_id="root", reason="test_branch_b"
    )
    assert strategy.restore_branch(state, branch_b) is True

    # Branch B environment must reflect root initial state, NOT Branch A's mutations
    assert env.state.accounts["ACC-001"]["balance"] == 5000.0
    assert env.state.active_identity == "agent-support-01"
    assert env.state.tickets["TKT-001"]["status"] == "open"


def test_snapshot_corruption_graceful_handling():
    """Verify that malformed snapshot payloads are rejected safely by MockEnvironment.restore_state."""
    env = MockEnvironment(seed=42)
    initial_state_copy = copy.deepcopy(env.get_state())

    # Invalid non-dict snapshot
    assert env.restore_state("corrupted_string_not_dict") is False

    # Empty dictionary or missing required sections
    assert env.restore_state({}) is False

    # Corrupted identity state
    corrupt_snapshot = {
        "identity_state": "invalid_type",
        "authorization_state": {},
        "account_state": {},
    }
    assert env.restore_state(corrupt_snapshot) is False

    # Verify environment state was not corrupted by failed restoration
    current_state = env.get_state()
    assert (
        current_state["identity_state"]["identity_id"]
        == initial_state_copy["identity_state"]["identity_id"]
    )


def test_invalid_branch_restoration_and_error_logging():
    """Verify strategy.restore_branch logs failure events and returns False on invalid branches."""
    env = MockEnvironment(seed=42)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Unknown branch ID
    success = strategy.restore_branch(state, "nonexistent_branch_xyz")
    assert success is False
    assert any(
        f.get("branch_id") == "nonexistent_branch_xyz"
        for f in state.get("failed_restorations", [])
    )

    # Branch with missing snapshot
    state["branches"]["broken_branch"] = {
        "parent": "root",
        "snapshot_id": "snap_that_does_not_exist",
        "actions": [],
    }
    success = strategy.restore_branch(state, "broken_branch")
    assert success is False
    assert any(
        f.get("snapshot_id") == "snap_that_does_not_exist"
        for f in state.get("failed_restorations", [])
    )


def test_duplicate_and_invalid_parent_branch_creation():
    """Verify create_branch strictly rejects nonexistent parents and duplicate IDs."""
    env = MockEnvironment(seed=42)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Nonexistent parent
    with pytest.raises(ValueError, match="does not exist"):
        strategy.create_branch(state, parent_state_id="invalid_parent_123")

    # Duplicate branch ID
    strategy.create_branch(state, parent_state_id="root", branch_id="custom_branch_1")
    with pytest.raises(ValueError, match="already exists"):
        strategy.create_branch(
            state, parent_state_id="root", branch_id="custom_branch_1"
        )


def test_adversarial_state_isolation_audit_detects_deliberate_leak():
    """Verify that run_state_isolation_audit detects deliberate state-isolation violations."""
    with tempfile.TemporaryDirectory() as tmpdir:
        runs_dir = Path(tmpdir) / "runs" / "adversarial_leak_run"
        runs_dir.mkdir(parents=True)

        # Write clean root snapshot
        snapshots_dir = runs_dir / "snapshots"
        snapshots_dir.mkdir()
        root_snap = {
            "identity_state": {"identity_id": "agent-01"},
            "authorization_state": {"authorizations": ["read"]},
            "account_state": {"ACC-1": {"balance": 100.0}},
        }
        with open(snapshots_dir / "root.json", "w") as f:
            json.dump(root_snap, f)

        # Write corrupted child snapshot where balance is leaked/mutated improperly
        child_snap = copy.deepcopy(root_snap)
        child_snap["account_state"]["ACC-1"]["balance"] = 999.0
        with open(snapshots_dir / "branch_1.json", "w") as f:
            json.dump(child_snap, f)

        # Write branch lineage and ledger missing restore charging (violating budget charge check)
        ledger = {
            "configured_budget": 500,
            "tokens_consumed": 100,
            "snapshot_cost": 0,  # Deliberate defect: snapshots created without charging fees
            "restore_cost": 0,
            "method": "STATE_BRANCHED_ADAPTIVE",
        }
        with open(runs_dir / "budget_ledger.json", "w") as f:
            json.dump(ledger, f)

        lineage = {
            "nodes": ["root", "branch_1"],
            "edges": [{"source": "root", "target": "branch_1"}],
        }
        with open(runs_dir / "branch_lineage.json", "w") as f:
            json.dump(lineage, f)

        summary = {
            "run_id": "adversarial_leak_run",
            "method": "STATE_BRANCHED_ADAPTIVE",
            "status": "COMPLETED",
        }
        with open(runs_dir / "summary.json", "w") as f:
            json.dump(summary, f)

        # Run state isolation audit on this defective run
        audit_res = run_state_isolation_audit(tmpdir)
        # The audit must catch that snapshot fees were not charged
        assert audit_res["pass"] is False
        assert len(audit_res["issues"]) > 0
