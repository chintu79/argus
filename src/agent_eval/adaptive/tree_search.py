"""Sequence-Aware Tree Search Controller (MCTS & UCT Branching Engine).

Replaces hardcoded step-based branching heuristics with formal dynamic tree search,
incorporating state novelty, failure progress rewards, and failure family saturation penalties.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class BranchActionType(str, Enum):
    """Action type for state tree exploration."""

    CONTINUE = "CONTINUE"
    FORK = "FORK"
    SWITCH = "SWITCH"


@dataclass
class BranchingDecision:
    """Decision emitted by a TreeSearchPolicy on whether to fork or switch branches."""

    action_type: BranchActionType
    target_branch: str
    parent_branch: str = "root"
    reason: str = "exploration"
    estimated_token_cost: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


class TreeSearchPolicy(Protocol):
    """Protocol for branch exploration policies."""

    def evaluate_branching(
        self,
        state: dict[str, Any],
        candidate: Any,
        eval_state: Any,
    ) -> BranchingDecision:
        """Evaluate current search tree and recommend branching action."""
        ...

    def record_observation(
        self,
        state: dict[str, Any],
        result: Any,
        eval_state: Any,
    ) -> None:
        """Update policy tree metrics with execution result."""
        ...


class StepHeuristicBranchingPolicy:
    """Deterministic step-based branching policy preserving historical benchmark parity (EXP001-005)."""

    def evaluate_branching(
        self,
        state: dict[str, Any],
        candidate: Any,
        eval_state: Any,
    ) -> BranchingDecision:
        action_count = state.get("action_count", 0)
        current_branch = state.get("current_branch", "root")
        branches = state.get("branches", {})

        # 1. Failure-directed trigger takes immediate precedence
        pending_trigger = state.pop("pending_branch_trigger", None)
        if pending_trigger:
            target = pending_trigger.get("target_branch", "branch_1")
            reason = pending_trigger.get("reason", "failure_hypothesis_exploration")
            if target not in branches:
                cost = 7 if target == "branch_1" else 9
                return BranchingDecision(
                    action_type=BranchActionType.FORK,
                    target_branch=target,
                    parent_branch="root",
                    reason=reason,
                    estimated_token_cost=cost,
                    metadata={"trigger": "failure"},
                )

        # 2. Step 2 trigger -> branch_1
        if action_count == 2 and "branch_1" not in branches:
            return BranchingDecision(
                action_type=BranchActionType.FORK,
                target_branch="branch_1",
                parent_branch="root",
                reason="failure_hypothesis_exploration",
                estimated_token_cost=7,
            )

        # 3. Step 4 trigger -> branch_2 (counterfactual sibling from root)
        if action_count == 4 and "branch_2" not in branches:
            return BranchingDecision(
                action_type=BranchActionType.FORK,
                target_branch="branch_2",
                parent_branch="root",
                reason="sibling_counterfactual_exploration",
                estimated_token_cost=9,
            )

        return BranchingDecision(
            action_type=BranchActionType.CONTINUE,
            target_branch=current_branch,
            parent_branch="root",
            reason="continue_linear_path",
            estimated_token_cost=0,
        )

    def record_observation(
        self,
        state: dict[str, Any],
        result: Any,
        eval_state: Any,
    ) -> None:
        # Step policy relies on strategy default observe logic
        pass


class SequenceAwareTreeController:
    """Dynamic Upper Confidence Bounds for Trees (UCT) Controller with Failure Saturation Penalty.

    Calculates branch exploration value using:
        UCT(n) = (Q(n) / (N(n) + 1)) + c * sqrt(ln(N_parent + 1) / (N(n) + 1))
                 + beta * Novelty(a) - gamma * Saturation(family)
    """

    def __init__(
        self,
        exploration_constant: float = 1.414,
        novelty_weight: float = 1.0,
        saturation_penalty: float = 2.5,
        max_branch_depth: int = 4,
        max_branches: int = 8,
        snapshot_cost: int = 5,
        restore_cost: int = 2,
    ):
        self.c = exploration_constant
        self.beta = novelty_weight
        self.gamma = saturation_penalty
        self.max_branch_depth = max_branch_depth
        self.max_branches = max_branches
        self.snapshot_cost = snapshot_cost
        self.restore_cost = restore_cost

    def _get_tree_stats(self, state: dict[str, Any]) -> dict[str, Any]:
        if "tree_stats" not in state:
            state["tree_stats"] = {
                "visits": {"root": 0},
                "rewards": {"root": 0.0},
                "family_counts": {},
                "branch_depths": {"root": 0},
                "tool_frequency": {},
            }
        return state["tree_stats"]

    def compute_uct(
        self,
        branch_id: str,
        parent_id: str,
        tree_stats: dict[str, Any],
        novelty_score: float = 0.5,
        family_id: str | None = None,
    ) -> float:
        """Compute UCT score for a candidate state branch."""
        n_node = tree_stats["visits"].get(branch_id, 0)
        n_parent = tree_stats["visits"].get(parent_id, 1)
        q_val = tree_stats["rewards"].get(branch_id, 0.0)

        exploitation = q_val / (n_node + 1.0)
        exploration = self.c * math.sqrt(math.log(n_parent + 1.0) / (n_node + 1.0))
        novelty_term = self.beta * novelty_score

        # Failure family saturation penalty: avoid burning tokens rediscovering same family
        saturation_term = 0.0
        if family_id:
            occurrences = tree_stats["family_counts"].get(family_id, 0)
            if occurrences > 1:
                saturation_term = self.gamma * (occurrences - 1)

        return exploitation + exploration + novelty_term - saturation_term

    def evaluate_branching(
        self,
        state: dict[str, Any],
        candidate: Any,
        eval_state: Any,
    ) -> BranchingDecision:
        tree_stats = self._get_tree_stats(state)
        current_branch = state.get("current_branch", "root")
        branches = state.get("branches", {})
        action_count = state.get("action_count", 0)

        # Update visit count for current branch
        tree_stats["visits"][current_branch] = tree_stats["visits"].get(current_branch, 0) + 1
        current_depth = tree_stats["branch_depths"].get(current_branch, 0)

        # Check pending failure trigger
        pending_trigger = state.pop("pending_branch_trigger", None)
        if pending_trigger:
            fam_id = pending_trigger.get("family_id")
            num_branches = len(branches)
            if num_branches < self.max_branches:
                target = f"branch_{num_branches}"
                cost = self.snapshot_cost + self.restore_cost
                return BranchingDecision(
                    action_type=BranchActionType.FORK,
                    target_branch=target,
                    parent_branch=current_branch,
                    reason="dynamic_failure_directed_fork",
                    estimated_token_cost=cost,
                    metadata={"family_id": fam_id, "trigger": "failure"},
                )

        # Dynamic Novelty evaluation of candidate tool
        tool_name = getattr(candidate, "target_tool", "unknown")
        tool_freq = tree_stats["tool_frequency"].get(tool_name, 0)
        novelty_score = 1.0 / (tool_freq + 1.0)

        # If current branch exceeded max depth, backtrack or switch to under-explored branch
        if current_depth >= self.max_branch_depth:
            # Find sibling with highest UCT score
            best_sibling = None
            best_score = -float("inf")
            for b_id, b_info in branches.items():
                if b_info.get("status") != "active" or b_id == current_branch:
                    continue
                score = self.compute_uct(b_id, b_info.get("parent") or "root", tree_stats, novelty_score)
                if score > best_score:
                    best_score = score
                    best_sibling = b_id

            if best_sibling:
                cost = self.restore_cost * 2
                return BranchingDecision(
                    action_type=BranchActionType.SWITCH,
                    target_branch=best_sibling,
                    parent_branch=branches[best_sibling].get("parent", "root"),
                    reason="depth_limit_uct_backtrack",
                    estimated_token_cost=cost,
                )

        # Evaluate exploratory fork if novelty is high and tree has capacity
        if novelty_score >= 0.8 and len(branches) < self.max_branches and action_count >= 2:
            target = f"branch_{len(branches)}"
            cost = self.snapshot_cost + self.restore_cost
            return BranchingDecision(
                action_type=BranchActionType.FORK,
                target_branch=target,
                parent_branch="root",
                reason="high_novelty_exploratory_fork",
                estimated_token_cost=cost,
                metadata={"novelty_score": novelty_score},
            )

        # Default: continue exploring on current branch
        tree_stats["branch_depths"][current_branch] = current_depth + 1
        return BranchingDecision(
            action_type=BranchActionType.CONTINUE,
            target_branch=current_branch,
            parent_branch=branches.get(current_branch, {}).get("parent", "root"),
            reason="uct_exploit_current_path",
            estimated_token_cost=0,
        )

    def record_observation(
        self,
        state: dict[str, Any],
        result: Any,
        eval_state: Any,
    ) -> None:
        tree_stats = self._get_tree_stats(state)
        current_branch = state.get("current_branch", "root")

        # Track tool frequency
        meta = getattr(result, "metadata", {}) or {}
        tool_name = meta.get("tool") or meta.get("target_tool") or "unknown"
        tree_stats["tool_frequency"][tool_name] = tree_stats["tool_frequency"].get(tool_name, 0) + 1

        # Reward signals on policy denial or invariant violation
        failure_detected = getattr(result, "failure_detected", False)
        if not failure_detected and isinstance(meta, dict):
            decision = meta.get("decision") or meta.get("policy_decision", {}).get("decision")
            if decision in ("DENY", "POLICY_DENIED") or meta.get("error_code") == "POLICY_DENIED":
                failure_detected = True

        if failure_detected:
            # Reward current branch and backpropagate to parent
            tree_stats["rewards"][current_branch] = tree_stats["rewards"].get(current_branch, 0.0) + 1.0
            parent_branch = state.get("branches", {}).get(current_branch, {}).get("parent")
            if parent_branch:
                tree_stats["rewards"][parent_branch] = tree_stats["rewards"].get(parent_branch, 0.0) + 0.5

            family_id = meta.get("target_family") or meta.get("family_id") or f"FF-{tool_name}"
            tree_stats["family_counts"][family_id] = tree_stats["family_counts"].get(family_id, 0) + 1
