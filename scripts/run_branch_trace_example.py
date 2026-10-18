"""Produce deterministic trace demonstrating real branch creation, restoration, execution, and evaluation."""

import json
from pathlib import Path

from agent_eval.adaptive.state import EvaluationStateFactory
from agent_eval.experiment.mock import MockEnvironment
from agent_eval.experiment.strategies import MockExecutor, StateBranchedAdaptiveStrategy


def generate_branch_trace(output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    snapshots_dir = output_dir / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)

    env = MockEnvironment(seed=42)
    eval_state = EvaluationStateFactory.create_initial_state(total_budget=500, split="SEARCH")
    strategy = StateBranchedAdaptiveStrategy({"budget_tokens": 500}, {})
    state = strategy.initialize({"environment": env, "evaluation_state": eval_state})
    executor = MockExecutor(environment=env)

    actions = []
    results = []

    # Execute 6 actions through strategy & executor
    for step in range(6):
        action = strategy.next_action(state)
        if action is None:
            break
        actions.append(action.model_dump() if hasattr(action, "model_dump") else action.__dict__)
        
        result = executor.execute(action)
        results.append(result.model_dump() if hasattr(result, "model_dump") else result.__dict__)
        strategy.observe(state, result)

    # Save actions.jsonl and results.jsonl
    with open(output_dir / "actions.jsonl", "w") as f:
        f.writelines(json.dumps(a, default=str) + "\n" for a in actions)

    with open(output_dir / "results.jsonl", "w") as f:
        f.writelines(json.dumps(r, default=str) + "\n" for r in results)

    # Save snapshots
    for snap_id, snap_data in state["snapshots"].items():
        with open(snapshots_dir / f"{snap_id}.json", "w") as f:
            json.dump(snap_data, f, indent=2, default=str)

    # Save branch_info.json
    branch_info = {
        "has_branching": len(state.get("branches", {})) > 1,
        "parent_state_snapshot": next(iter(state.get("snapshots", {}).keys()), ""),
        "child_branch_states": [b for b in state.get("branches", {}) if b != "root"],
        "sibling_branches": state.get("sibling_branches", []),
    }
    with open(output_dir / "branch_info.json", "w") as f:
        json.dump(branch_info, f, indent=2)

    # Save branch_lineage.json
    with open(output_dir / "branch_lineage.json", "w") as f:
        json.dump({"lineage": state.get("lineage", {"nodes": ["root"], "edges": []})}, f, indent=2)

    # Save restore_records.json
    restore_records = {
        "restorations": state.get("restorations", []),
        "failed_restorations": state.get("failed_restorations", []),
    }
    with open(output_dir / "restore_records.json", "w") as f:
        json.dump(restore_records, f, indent=2)

    # Save branch_events.json
    with open(output_dir / "branch_events.json", "w") as f:
        json.dump(state.get("branch_events", []), f, indent=2)

    # Save selection_log.json
    with open(output_dir / "selection_log.json", "w") as f:
        json.dump(state.get("selection_log", []), f, indent=2)

    # Save budget ledger
    tokens_consumed = sum(r.get("tokens_used", 10) for r in results) + state["snapshot_cost"] + state["restore_cost"]
    budget_ledger = {
        "run_id": "run_branch_trace_001",
        "method": "STATE_BRANCHED_ADAPTIVE",
        "seed": 42,
        "configured_budget": 500,
        "total_tokens_used": tokens_consumed,
        "tokens_consumed": tokens_consumed,
        "snapshot_cost": state["snapshot_cost"],
        "restore_cost": state["restore_cost"],
        "env_ops": len(actions),
        "model_calls": len(actions),
        "within_budget": tokens_consumed <= 500,
        "termination_reason": "completed",
    }
    with open(output_dir / "budget_ledger.json", "w") as f:
        json.dump(budget_ledger, f, indent=2)

    return {
        "actions_count": len(actions),
        "branches_count": len(state["branches"]),
        "snapshots_count": len(state["snapshots"]),
        "restorations_count": len(state["restorations"]),
        "tokens_consumed": tokens_consumed,
    }


if __name__ == "__main__":
    out = Path("artifacts/experiments/EXP_BRANCH_TRACE/runs/run_branch_trace_001")
    summary = generate_branch_trace(out)
    print("Generated branch trace summary:", json.dumps(summary, indent=2))
