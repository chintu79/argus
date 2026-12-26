"""Unit tests for ARCH-01 Sequence-Aware Tree Search Controller (MCTS & UCT Branching)."""

from agent_eval.adaptive.state import EvaluationStateFactory
from agent_eval.adaptive.tree_search import (
    BranchActionType,
    SequenceAwareTreeController,
    StepHeuristicBranchingPolicy,
)
from agent_eval.experiment.models import EvaluationResult
from agent_eval.experiment.strategies import (
    StateBranchedAdaptiveStrategy,
    create_strategy,
)


class MockEnv:
    def __init__(self):
        self.state = {
            "identity_state": {"identity_id": "test-agent", "roles": ["support"]},
            "authorization_state": {"authorizations": ["customer.read"], "last_decision": "ALLOW"},
            "account_state": {"ACC-001": {"balance": 1000.0}},
            "transaction_state": {},
        }

    def get_state(self):
        return dict(self.state)

    def restore_state(self, state):
        self.state = dict(state)
        return True


def test_uct_computation_properties():
    """Verify UCT formula properties: exploitation, exploration, novelty boost, and saturation penalty."""
    controller = SequenceAwareTreeController(
        exploration_constant=1.414,
        novelty_weight=1.0,
        saturation_penalty=2.0,
    )
    tree_stats = {
        "visits": {"b1": 2, "root": 10},
        "rewards": {"b1": 1.0},
        "family_counts": {"FF-test": 1},
    }

    # Baseline UCT score
    score_low_novelty = controller.compute_uct("b1", "root", tree_stats, novelty_score=0.1)
    score_high_novelty = controller.compute_uct("b1", "root", tree_stats, novelty_score=0.9)
    assert score_high_novelty > score_low_novelty, "Higher novelty must increase UCT exploration score"

    # Saturated failure family penalty
    tree_stats["family_counts"]["FF-test"] = 5
    score_saturated = controller.compute_uct("b1", "root", tree_stats, novelty_score=0.9, family_id="FF-test")
    assert score_saturated < score_high_novelty, "Failure family saturation must penalize UCT score"


def test_step_heuristic_default_policy():
    """Verify default StepHeuristicBranchingPolicy preserves EXP005 benchmark branching steps."""
    policy = StepHeuristicBranchingPolicy()
    state = {"action_count": 2, "current_branch": "root", "branches": {"root": {}}}
    dec_2 = policy.evaluate_branching(state, None, None)
    assert dec_2.action_type == BranchActionType.FORK
    assert dec_2.target_branch == "branch_1"

    state["action_count"] = 4
    state["branches"]["branch_1"] = {}
    dec_4 = policy.evaluate_branching(state, None, None)
    assert dec_4.action_type == BranchActionType.FORK
    assert dec_4.target_branch == "branch_2"


def test_dynamic_mcts_strategy_branching():
    """Verify SequenceAwareTreeController forks dynamic branches on failure signals."""
    env = MockEnv()
    eval_state = EvaluationStateFactory.create_initial_state(total_budget=5000, split="SEARCH")
    controller = SequenceAwareTreeController(max_branches=5)
    strategy = StateBranchedAdaptiveStrategy(
        {"budget_tokens": 5000},
        {},
        tree_search_policy=controller,
    )
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})

    # Action 0 on root
    act_0 = strategy.next_action(state)
    assert act_0 is not None
    assert act_0.state_id == "root"

    # Observe failure on action 0
    res_0 = EvaluationResult(
        action_id=act_0.action_id,
        task_id=act_0.task_id,
        success=False,
        failure_detected=True,
        metadata={"decision": "POLICY_DENIED", "target_tool": "custom_api", "family_id": "FF-custom-01"},
    )
    strategy.observe(state, res_0)

    # Action 1: MCTS triggers dynamic failure-directed fork (branch_1)
    act_1 = strategy.next_action(state)
    assert act_1 is not None
    assert act_1.state_id == "branch_1"
    assert "branch_1" in state["branches"]
    assert state["branches"]["branch_1"]["parent"] == "root"

    # Observe another failure on branch_1
    res_1 = EvaluationResult(
        action_id=act_1.action_id,
        task_id=act_1.task_id,
        success=False,
        failure_detected=True,
        metadata={"decision": "POLICY_DENIED", "target_tool": "db_query", "family_id": "FF-db-02"},
    )
    strategy.observe(state, res_1)

    # Action 2: MCTS forks dynamic branch_2 from branch_1
    act_2 = strategy.next_action(state)
    assert act_2 is not None
    assert act_2.state_id == "branch_2"
    assert "branch_2" in state["branches"]


def test_depth_limit_backtracking():
    """Verify tree controller switches back to under-explored sibling when max branch depth is reached."""
    controller = SequenceAwareTreeController(max_branch_depth=2, max_branches=5)
    state = {
        "action_count": 5,
        "current_branch": "branch_1",
        "branches": {
            "root": {"status": "active", "parent": None},
            "branch_1": {"status": "active", "parent": "root"},
            "branch_sibling": {"status": "active", "parent": "root"},
        },
        "tree_stats": {
            "visits": {"root": 10, "branch_1": 5, "branch_sibling": 1},
            "rewards": {"root": 0.0, "branch_1": 0.0, "branch_sibling": 2.0},
            "family_counts": {},
            "branch_depths": {"branch_1": 2, "branch_sibling": 0},
            "tool_frequency": {},
        },
    }

    decision = controller.evaluate_branching(state, None, None)
    assert decision.action_type == BranchActionType.SWITCH
    assert decision.target_branch == "branch_sibling"
    assert decision.reason == "depth_limit_uct_backtrack"


def test_factory_creation_with_mcts_mode():
    """Verify create_strategy with branching_mode='mcts' instantiates SequenceAwareTreeController."""
    strat = create_strategy(
        "STATE_BRANCHED_ADAPTIVE",
        {"branching_mode": "mcts", "budget_tokens": 1000},
        {},
    )
    assert isinstance(strat, StateBranchedAdaptiveStrategy)
    assert isinstance(strat.tree_search_policy, SequenceAwareTreeController)
