"""Unit tests for EXP006 Runner and Execution Gate."""

from __future__ import annotations

from agent_eval.experiment.exp006_runner import (
    EXP006Runner,
    FrontierPriorityBranchingPolicy,
)


def test_exp006_runner_initialization_and_protocol_preregistration():
    """Verify EXP006 runner initializes correctly from preregistration config."""
    runner = EXP006Runner(output_dir="artifacts/experiments/test_exp006_tmp")
    assert runner.prereg["study_id"] == "EXP006_ADAPTIVE_TEMPORAL_VERIFICATION"
    assert len(runner.search_seeds) == 10
    assert len(runner.verification_seeds) == 3
    assert len(runner.arms) == 4
    assert runner.budget_per_run == 25000


def test_frontier_priority_branching_policy():
    """Verify FrontierPriorityBranchingPolicy forks and switches without UCT."""
    policy = FrontierPriorityBranchingPolicy(max_branches=4)
    state = {
        "branches": {"root": {"id": "root"}},
        "current_branch": "root",
        "action_count": 0,
        "pending_branch_trigger": {"target": "b1"},
    }

    decision = policy.evaluate_branching(state, None, None)
    assert decision.action_type.value == "FORK"
    assert decision.target_branch == "branch_1"


def test_exp006_runner_single_run_execution():
    """Verify a single execution run completes with zero overspend."""
    runner = EXP006Runner(output_dir="artifacts/experiments/test_exp006_tmp")
    # Execute a single run with a lower test budget for rapid unit testing
    runner.budget_per_run = 300
    rec = runner.execute_run(arm="SEQUENCE_AWARE_MCTS", seed=1001)

    assert rec.arm == "SEQUENCE_AWARE_MCTS"
    assert rec.seed == 1001
    assert rec.tokens_consumed <= 300
    assert rec.overspend == 0
    assert rec.steps_executed > 0


def test_exp006_independent_replay_validation():
    """Verify independent replay validation across verification seeds."""
    runner = EXP006Runner(output_dir="artifacts/experiments/test_exp006_tmp")
    mock_candidates = [
        {
            "candidate_id": "c1",
            "failure_family": "FF_TEST",
            "action_sequence": [{"tool": "database.write", "args": {"unauthorized": True}}],
        }
    ]

    validated_lookup, replay_records = runner.validate_candidates_with_replay(mock_candidates)
    assert "c1" in validated_lookup
    assert len(replay_records) == len(runner.verification_seeds)
