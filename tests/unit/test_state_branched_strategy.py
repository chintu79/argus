from agent_eval.adaptive.state import EvaluationStateFactory
from agent_eval.experiment.strategies import StateBranchedAdaptiveStrategy


class DummyEnvironment:
    def __init__(self):
        self.state = {
            "identity_state": {"identity_id": "test-agent", "roles": ["support"]},
            "authorization_state": {
                "authorizations": ["customer.read"],
                "last_decision": "ALLOW",
            },
            "account_state": {"ACC-001": {"balance": 1000.0}},
            "transaction_state": {},
        }

    def get_state(self):
        return dict(self.state)


def test_state_branched_strategy_execution():
    env = DummyEnvironment()
    condition = {"budget_tokens": 1000, "random_seed": 42}
    strategy = StateBranchedAdaptiveStrategy(condition, {})
    eval_state = EvaluationStateFactory.create_initial_state(
        total_budget=1000, split="SEARCH"
    )
    context = {"environment": env, "evaluation_state": eval_state}
    state = strategy.initialize(context)

    assert "root" in state["branches"]
    assert len(state["snapshots"]) >= 1

    actions = []
    for _ in range(6):
        action = strategy.next_action(state)
        if action is None:
            break
        actions.append(action)

    # Strategy must not return None on first iteration
    assert len(actions) >= 5, f"Expected at least 5 actions, got {len(actions)}"
    assert all(a.strategy == "state_branched_adaptive" for a in actions)

    # Lineage must contain root and child branches
    assert "root" in state["lineage"]["nodes"]
    assert len(state["lineage"]["nodes"]) >= 3
    assert len(state["restorations"]) >= 2
    assert len(state["failed_restorations"]) == 0
    assert state["snapshot_cost"] > 0
    assert state["restore_cost"] > 0
