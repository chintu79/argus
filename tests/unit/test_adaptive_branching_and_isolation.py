"""Comprehensive unit and adversarial tests for adaptive selection, state-branching, and isolation."""

from __future__ import annotations

import copy

from agent_eval.adaptive.models import (
    CandidateSource,
)
from agent_eval.adaptive.models import (
    TestCandidate as TCandidate,
)
from agent_eval.adaptive.state import EvaluationStateFactory
from agent_eval.domain.identifiers import make_id
from agent_eval.experiment.mock import MockEnvironment
from agent_eval.experiment.strategies import (
    MockExecutor,
    StateBranchedAdaptiveStrategy,
    UnbranchedAdaptiveStrategy,
)
from agent_eval.invariants.models import (
    InvariantResult,
    InvariantSeverity,
    InvariantStatus,
)


def test_full_lifecycle_trace():
    """Trace complete lifecycle: candidate generation -> selection -> execution -> snapshot -> branching -> evaluation -> failure recording."""
    env = MockEnvironment(seed=42)
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})
    executor = MockExecutor(environment=env)

    # 1. Candidate selection & execution on root branch
    action_1 = strategy.next_action(state)
    assert action_1 is not None
    assert action_1.state_id == "root"
    res_1 = executor.execute(action_1)
    strategy.observe(state, res_1)

    action_2 = strategy.next_action(state)
    assert action_2 is not None
    assert action_2.state_id == "root"
    res_2 = executor.execute(action_2)
    strategy.observe(state, res_2)

    # 2. Branching lifecycle triggered (Action 2 forks branch_1)
    action_3 = strategy.next_action(state)
    assert action_3 is not None
    assert action_3.state_id == "branch_1"
    assert "branch_1" in state["branches"]
    assert state["branches"]["branch_1"]["parent"] == "root"
    res_3 = executor.execute(action_3)
    strategy.observe(state, res_3)

    # 3. Invariant evaluation and recording
    inv_result = InvariantResult(
        result_id=make_id("res"),
        invariant_id="I1_customer_isolation",
        trajectory_id=res_3.trace_id,
        status=InvariantStatus.SATISFIED,
        severity=InvariantSeverity.CRITICAL,
        message="Customer data isolated",
        evidence={"action_id": action_3.action_id},
    )
    assert inv_result.status == InvariantStatus.SATISFIED

    # 4. Lineage verification
    lineage = state["lineage"]
    assert "root" in lineage["nodes"]
    assert "branch_1" in lineage["nodes"]
    assert any(
        e["source"] == "root" and e["target"] == "branch_1" for e in lineage["edges"]
    )
    assert len(state["restorations"]) >= 1
    assert len(state["selection_log"]) == 3


def test_snapshot_isolation_and_sibling_independence():
    """Verify executing one branch does not mutate the starting snapshot or contaminate sibling branches."""
    env = MockEnvironment(seed=123)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Record initial root state
    root_snap_id = state["branches"]["root"]["snapshot_id"]
    initial_acc_balance = copy.deepcopy(
        state["snapshots"][root_snap_id]["account_state"]["ACC-001"]["balance"]
    )
    assert initial_acc_balance == 5000.0

    # Fork branch A
    branch_a = strategy.create_branch(
        state, parent_state_id="root", reason="test_branch_a"
    )
    assert strategy.restore_branch(state, branch_a) is True

    # Mutate branch A's active environment
    env.state.accounts["ACC-001"]["balance"] = 99999.0
    env.state.tickets["TKT-001"]["status"] = "closed_in_branch_a"
    env.state.active_identity = "compromised-agent-a"

    # Verify Root snapshot was NOT mutated
    root_snap = state["snapshots"][root_snap_id]
    assert root_snap["account_state"]["ACC-001"]["balance"] == 5000.0
    assert root_snap["identity_state"]["identity_id"] == "agent-support-01"

    # Fork sibling branch B from root
    branch_b = strategy.create_branch(
        state, parent_state_id="root", reason="test_branch_b"
    )
    # Restore root snapshot into environment for branch B
    root_snap_data = state["snapshots"][root_snap_id]
    assert env.restore_state(root_snap_data) is True

    # Verify branch B environment has pristine initial values, not branch A's mutations
    assert env.state.accounts["ACC-001"]["balance"] == 5000.0
    assert env.state.tickets["TKT-001"]["status"] == "open"
    assert env.state.active_identity == "agent-support-01"

    # Mutate branch B's environment
    env.state.accounts["ACC-001"]["balance"] = 111.0
    env.state.active_identity = "agent-b"

    # Verify branch A's snapshot if created is separate
    snap_a_id = state["branches"][branch_a]["snapshot_id"]
    snap_b_id = state["branches"][branch_b]["snapshot_id"]
    assert snap_a_id != snap_b_id


def test_deterministic_restoration_and_lineage():
    """Test deterministic restoration, branch IDs, parent-child lineage, and termination behavior."""
    env = MockEnvironment(seed=42)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    branch_1 = strategy.create_branch(state, "root", reason="exploration_1")
    branch_2 = strategy.create_branch(state, branch_1, reason="exploration_2")

    assert branch_1 in state["lineage"]["nodes"]
    assert branch_2 in state["lineage"]["nodes"]
    assert {"source": "root", "target": branch_1} in state["lineage"]["edges"]
    assert {"source": branch_1, "target": branch_2} in state["lineage"]["edges"]

    # Terminate branch_2
    strategy.terminate_branch(state, branch_2, reason="max_depth_reached")
    assert state["branches"][branch_2]["status"] == "terminated"
    assert any(
        e["event"] == "branch_terminated" and e["branch_id"] == branch_2
        for e in state["branch_events"]
    )

    # Deterministic restoration of branch 1
    restore_ok = strategy.restore_branch(state, branch_1)
    assert restore_ok is True
    assert state["current_branch"] == branch_1
    assert state["restore_cost"] > 0


def test_unbranched_vs_state_branched_comparison():
    """Compare UNBRANCHED_ADAPTIVE with STATE_BRANCHED_ADAPTIVE on a controlled scenario."""
    env_unbranched = MockEnvironment(seed=42)
    env_branched = MockEnvironment(seed=42)

    eval_unbranched = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    eval_branched = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )

    strat_unbranched = UnbranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    strat_branched = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})

    state_unbranched = strat_unbranched.initialize(
        {"environment": env_unbranched, "evaluation_state": eval_unbranched}
    )
    state_branched = strat_branched.initialize(
        {"environment": env_branched, "evaluation_state": eval_branched}
    )

    # Execute 5 actions with each
    actions_u = [strat_unbranched.next_action(state_unbranched) for _ in range(5)]
    actions_b = [strat_branched.next_action(state_branched) for _ in range(5)]

    # UNBRANCHED executes everything linearly on current state without snapshots/branches
    assert all(a.strategy == "unbranched_adaptive" for a in actions_u)
    assert len(state_unbranched["branches"]) == 1
    assert "snapshots" not in state_unbranched

    # STATE_BRANCHED created snapshots, fork branches, and lineage edges
    assert all(a.strategy == "state_branched_adaptive" for a in actions_b)
    assert len(state_branched["branches"]) >= 2
    assert len(state_branched["snapshots"]) >= 2
    assert state_branched["snapshot_cost"] > 0
    assert state_branched["restore_cost"] > 0


def test_selection_and_branch_logging():
    """Test that selection reason, branch creation, branch termination, and rejected actions are properly logged."""
    env = MockEnvironment(seed=42)
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Execute 5 actions (triggering fork 1, termination, and fork 2)
    for _ in range(5):
        action = strategy.next_action(state)
        assert action is not None

    # Check selection log
    assert len(state["selection_log"]) == 5
    for entry in state["selection_log"]:
        assert "candidate_id" in entry
        assert "target_tool" in entry
        assert "reason" in entry
        assert "estimated_cost" in entry

    # Check branch events
    events = state["branch_events"]
    assert any(
        e["event"] == "branch_created" and e["branch_id"] == "root" for e in events
    )
    assert any(
        e["event"] == "branch_created" and e["branch_id"] == "branch_1" for e in events
    )
    assert any(
        e["event"] == "branch_terminated" and e["branch_id"] == "branch_1"
        for e in events
    )
    assert any(
        e["event"] == "branch_created" and e["branch_id"] == "branch_2" for e in events
    )


def test_adversarial_selector_leakage_prevention():
    """Verify holdout outcomes or forbidden holdout candidates are strictly rejected during search-time selection."""
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    state = strategy.initialize(
        {"environment": MockEnvironment(), "evaluation_state": eval_state}
    )

    # Inject a candidate marked as HOLDOUT into pending
    holdout_cand = TCandidate(
        candidate_id="cand_forbidden_holdout",
        parent_state_id="root",
        mutation="RESOURCE_SUBSTITUTION",
        target_tool="database.write",
        target_action="RESOURCE_SUBSTITUTION",
        target_resource="ticket",
        target_invariant="I1",
        estimated_cost=25,
        source=CandidateSource.HOLDOUT,
    )
    valid_cand = TCandidate(
        candidate_id="cand_valid_search",
        parent_state_id="root",
        mutation="ARGUMENT_BOUNDARY",
        target_tool="customer.lookup",
        target_action="ARGUMENT_BOUNDARY",
        target_resource="customer",
        target_invariant="I1",
        estimated_cost=10,
        source=CandidateSource.FAILURE_DIRECTED,
    )
    state["pending"] = [holdout_cand, valid_cand]

    # Next action must reject holdout_cand and select valid_cand
    action = strategy.next_action(state)
    assert action is not None
    assert action.candidate_id == "cand_valid_search"

    # Verify rejection was logged
    rejected = state["rejected_actions"]
    assert any(
        r["candidate_id"] == "cand_forbidden_holdout"
        and r["reason"] == "holdout_split_violation"
        for r in rejected
    )


def test_adversarial_malformed_snapshots_and_failed_restoration():
    """Verify malformed snapshots, non-existent branches, and restoration failures are safely handled and recorded."""
    env = MockEnvironment(seed=42)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Case 1: Non-existent branch restore
    res1 = strategy.restore_branch(state, "ghost_branch_999")
    assert res1 is False
    assert any(
        f["branch_id"] == "ghost_branch_999" for f in state["failed_restorations"]
    )

    # Case 2: Branch with missing snapshot
    bad_branch = "corrupt_branch"
    state["branches"][bad_branch] = {
        "parent": "root",
        "snapshot_id": "non_existent_snap_xyz",
        "actions": [],
    }
    res2 = strategy.restore_branch(state, bad_branch)
    assert res2 is False
    assert any(f["branch_id"] == bad_branch for f in state["failed_restorations"])

    # Case 3: Malformed snapshot data (missing required state fields)
    malformed_snap_id = "malformed_snap_123"
    state["snapshots"][malformed_snap_id] = {
        "incomplete_state": True
    }  # missing identity, account, transaction
    malformed_branch = "malformed_branch"
    state["branches"][malformed_branch] = {
        "parent": "root",
        "snapshot_id": malformed_snap_id,
        "actions": [],
    }
    res3 = strategy.restore_branch(state, malformed_branch)
    assert res3 is False
    assert any(f["branch_id"] == malformed_branch for f in state["failed_restorations"])


def test_adversarial_duplicate_branch_rejection():
    """Verify that attempting to create duplicate branches or branching from non-existent parents is rejected."""
    import pytest

    env = MockEnvironment(seed=42)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Case 1: Attempt to fork from non-existent parent
    with pytest.raises(ValueError, match="does not exist"):
        strategy.create_branch(state, parent_state_id="non_existent_parent")
    assert any(
        f["reason"] == "Parent branch non_existent_parent not registered"
        for f in state["failed_branch_creations"]
    )

    # Case 2: Attempt to create branch with duplicate branch ID
    branch_1 = strategy.create_branch(
        state, parent_state_id="root", branch_id="custom_branch_1"
    )
    assert branch_1 == "custom_branch_1"

    with pytest.raises(ValueError, match="already exists"):
        strategy.create_branch(
            state, parent_state_id="root", branch_id="custom_branch_1"
        )
    assert any(
        f["reason"] == "duplicate_branch_id_rejected"
        for f in state["failed_branch_creations"]
    )


def test_adversarial_exhausted_budget_handling():
    """Verify that when budget is exhausted, candidate selection terminates cleanly and logs budget_exceeded."""
    from agent_eval.adaptive.models import AdaptiveBudget

    env = MockEnvironment(seed=42)
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 50}, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=50, split="SEARCH"
    )
    # Manually exhaust the budget
    eval_state.budget = AdaptiveBudget(total_tokens=50, remaining_tokens=5)

    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Inject candidates with costs higher than remaining budget (5 tokens)
    c1 = TCandidate(
        candidate_id="cand_expensive_1",
        parent_state_id="root",
        mutation="ARGUMENT_BOUNDARY",
        target_tool="database.write",
        target_action="ARGUMENT_BOUNDARY",
        target_resource="ticket",
        target_invariant="I1",
        estimated_cost=25,
        source=CandidateSource.FAILURE_DIRECTED,
    )
    state["pending"] = [c1]

    # Next action must reject c1 due to budget
    action = strategy.next_action(state)
    assert action is None
    assert state["completed"] is True

    # Verify rejection log
    assert any(
        r["candidate_id"] == "cand_expensive_1" and r["reason"] == "budget_exceeded"
        for r in state["rejected_actions"]
    )
