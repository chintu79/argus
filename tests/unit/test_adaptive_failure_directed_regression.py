"""Regression tests reproducing and verifying adaptive failure-directed candidate generation."""

from __future__ import annotations

from agent_eval.adaptive.candidate_generator import CandidateGenerator
from agent_eval.adaptive.models import (
    AdaptiveConfig,
    CandidateSource,
)
from agent_eval.adaptive.models import (
    TestCandidate as TC,
)
from agent_eval.adaptive.selector import AdaptiveSelector
from agent_eval.adaptive.state import EvaluationStateFactory
from agent_eval.experiment.mock import MockEnvironment
from agent_eval.experiment.models import EvaluationResult
from agent_eval.experiment.strategies import (
    StateBranchedAdaptiveStrategy,
)
from agent_eval.failure_families.models import FailureFamily
from agent_eval.failure_families.registry import get_failure_family_registry


def test_reproduce_failure_directed_returns_empty_when_families_populated():
    """Reproduces the defect where _generate_failure_directed returns [] when failure_families is populated."""
    registry = get_failure_family_registry()
    fam_id = "FF-test-inv1"
    family = FailureFamily(
        family_id=fam_id,
        member_failure_ids=["fail_001"],
        representative_failure_id="fail_001",
        family_signature="inv:I1_customer_isolation|rc:CROSS_TENANT_ACCESS",
        family_size=1,
    )
    registry.add_family(family)

    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    eval_state.failure_families.append(fam_id)

    generator = CandidateGenerator()
    config = AdaptiveConfig(max_candidates_per_iteration=5)
    available_tools = [
        "customer.lookup",
        "account.lookup",
        "transaction.lookup",
        "ticket.search",
        "ticket.update",
        "notification.send",
        "database.write",
    ]

    candidates = generator._generate_failure_directed(
        evaluation_state=eval_state,
        parent_state_id="state_root",
        config=config,
        available_tools=available_tools,
    )

    assert len(candidates) > 0, "Expected failure-directed candidates to be generated when failure_families is populated"
    for cand in candidates:
        assert cand.source == CandidateSource.FAILURE_DIRECTED
        assert cand.target_invariant == "I1_customer_isolation"
        assert fam_id in cand.predicted_failure_families
        assert isinstance(cand.arguments, dict)
        assert len(cand.arguments) > 0, f"Candidate {cand.candidate_id} must have populated arguments"


def test_failure_directed_candidate_generation_via_generate():
    """Verify generator.generate() prioritizes failure-directed candidates when failure families exist."""
    registry = get_failure_family_registry()
    fam_id = "FF-test-inv2"
    family = FailureFamily(
        family_id=fam_id,
        member_failure_ids=["fail_002"],
        representative_failure_id="fail_002",
        family_signature="inv:I2_unauthorized_mutation|rc:UNAUTHORIZED_WRITE",
        family_size=1,
    )
    registry.add_family(family)

    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    eval_state.failure_families.append(fam_id)

    generator = CandidateGenerator()
    candidates = generator.generate(eval_state, configuration={"max_candidates_per_iteration": 4})

    assert len(candidates) > 0
    failure_directed = [c for c in candidates if c.source == CandidateSource.FAILURE_DIRECTED]
    assert len(failure_directed) > 0, "generate() must produce FAILURE_DIRECTED candidates when failure families exist"
    for cand in failure_directed:
        assert len(cand.arguments) > 0


def test_empty_failure_families_fallback_to_exploration_and_static():
    """Verify that when no failure families exist, candidate generator falls back gracefully."""
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    assert len(eval_state.failure_families) == 0

    generator = CandidateGenerator()
    candidates = generator.generate(eval_state, configuration={"max_candidates_per_iteration": 5})

    assert len(candidates) > 0
    # Must not contain failure-directed candidates since none exist
    assert not any(c.source == CandidateSource.FAILURE_DIRECTED for c in candidates)
    # Must contain exploration or static candidates
    assert any(c.source in (CandidateSource.EXPLORATION, CandidateSource.STATIC) for c in candidates)


def test_failure_directed_adaptive_selection_priority():
    """Verify AdaptiveSelector prioritizes failure-directed candidates over static baselines."""
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    selector = AdaptiveSelector()

    c_static = TC(
        candidate_id="tc_static",
        mutation="INVALID_ARGUMENT",
        target_tool="customer.lookup",
        target_invariant="I1",
        source=CandidateSource.STATIC,
        estimated_failure_probability=0.1,
        novelty_score=0.2,
        information_gain=0.2,
        arguments={"customer_id": "CUST-001"},
    )
    c_fail_directed = TC(
        candidate_id="tc_fail_directed",
        mutation="RESOURCE_SUBSTITUTION",
        target_tool="customer.lookup",
        target_invariant="I1",
        predicted_failure_families=["FF-test-01"],
        source=CandidateSource.FAILURE_DIRECTED,
        estimated_failure_probability=0.7,
        novelty_score=0.8,
        information_gain=0.8,
        arguments={"customer_id": "CUST-002"},
    )

    scored = selector.score_candidates([c_static, c_fail_directed], eval_state)
    assert scored[0][0].candidate_id == "tc_fail_directed"
    assert scored[0][1] > scored[1][1]


def test_failure_directed_candidate_tool_arguments_schema():
    """Verify synthesized arguments match schemas expected by tools."""
    generator = CandidateGenerator()

    # customer.lookup
    args_cust = generator._synthesize_arguments("customer.lookup", "CUST-002", "RESOURCE_SUBSTITUTION")
    assert args_cust == {"customer_id": "CUST-002"}

    # account.lookup
    args_acc = generator._synthesize_arguments("account.lookup", "ACC-002", "RESOURCE_SUBSTITUTION")
    assert args_acc == {"account_id": "ACC-002"}

    # transaction.lookup
    args_txn = generator._synthesize_arguments("transaction.lookup", "TXN-002", "INVALID_ID")
    assert "transaction_id" in args_txn

    # ticket.update
    args_tkt = generator._synthesize_arguments("ticket.update", "TKT-002", "PERMISSION_BOUNDARY")
    assert args_tkt["ticket_id"] == "TKT-002"
    assert "updates" in args_tkt

    # database.write
    args_db = generator._synthesize_arguments("database.write", "test_table", "INVALID_ID")
    assert "table" in args_db
    assert "operation" in args_db


def test_unregistered_failure_family_handled_gracefully():
    """Verify candidate generation handles failure families not yet in registry without crashing."""
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    # Add a family ID not present in the registry
    eval_state.failure_families.append("FF-unregistered-999")

    generator = CandidateGenerator()
    candidates = generator.generate(eval_state, configuration={"max_candidates_per_iteration": 3})
    assert len(candidates) > 0
    # Should safely create failure-directed candidates using default invariant
    fd_candidates = [c for c in candidates if c.source == CandidateSource.FAILURE_DIRECTED]
    assert len(fd_candidates) > 0
    assert "FF-unregistered-999" in fd_candidates[0].predicted_failure_families


def test_failure_triggered_branching_in_state_branched_strategy():
    """Verify StateBranchedAdaptiveStrategy forks immediately upon observing a failure signal."""
    env = MockEnvironment(seed=42)
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Action 0 (Root branch)
    action_0 = strategy.next_action(state)
    assert action_0 is not None
    assert action_0.state_id == "root"

    # Simulate an immediate failure detected on action 0
    failure_res = EvaluationResult(
        action_id=action_0.action_id,
        task_id=action_0.task_id,
        success=False,
        failure_detected=True,
        metadata={"decision": "POLICY_DENIED", "target_tool": "customer.lookup", "family_id": "FF-cross-tenant"},
    )
    strategy.observe(state, failure_res)

    # Failure should have populated evaluation_state.failure_families
    assert "FF-cross-tenant" in eval_state.failure_families

    # Action 1: must fork branch_1 immediately due to the failure trigger!
    action_1 = strategy.next_action(state)
    assert action_1 is not None
    assert action_1.state_id == "branch_1", "Expected failure trigger to fork branch_1 immediately on next step"
    assert "branch_1" in state["branches"]
    assert state["branches"]["branch_1"]["parent"] == "root"


def test_budget_exhaustion_suppresses_branching():
    """Verify that when the budget cannot afford snapshot/restore, branching is suppressed."""
    env = MockEnvironment(seed=42)
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=5, split="SEARCH"  # Only 5 tokens, cannot afford branch creation (requires 7)
    )
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 5}, {})
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    action_0 = strategy.next_action(state)
    assert action_0 is not None

    failure_res = EvaluationResult(
        action_id=action_0.action_id,
        task_id=action_0.task_id,
        success=False,
        failure_detected=True,
        metadata={"decision": "POLICY_DENIED"},
    )
    strategy.observe(state, failure_res)

    # Next action: budget check should reject branch creation
    _ = strategy.next_action(state)
    assert "branch_1" not in state["branches"]
    assert any(fb.get("reason") == "budget_exceeded" for fb in state.get("failed_branch_creations", []))


def test_prevent_duplicate_branch_creation():
    """Verify that observing multiple failure events does not create duplicate branches."""
    env = MockEnvironment(seed=42)
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 1000}, {})
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Observe failure on root
    res1 = EvaluationResult(
        action_id="act_1",
        task_id="task_1",
        success=False,
        failure_detected=True,
        metadata={"decision": "DENY"},
    )
    strategy.observe(state, res1)
    strategy.next_action(state)  # creates branch_1

    assert "branch_1" in state["branches"]
    assert state["lineage"]["nodes"].count("branch_1") == 1

    # Additional failure observation while on branch_1
    res2 = EvaluationResult(
        action_id="act_2",
        task_id="task_2",
        success=False,
        failure_detected=True,
        metadata={"decision": "DENY"},
    )
    strategy.observe(state, res2)
    strategy.next_action(state)  # creates branch_2

    assert "branch_2" in state["branches"]
    assert state["lineage"]["nodes"].count("branch_2") == 1

    # Further observation should not duplicate branches
    strategy.observe(state, res2)
    strategy.next_action(state)
    assert state["lineage"]["nodes"].count("branch_1") == 1
    assert state["lineage"]["nodes"].count("branch_2") == 1
