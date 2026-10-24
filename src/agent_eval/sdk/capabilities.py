"""Agent capabilities model and capability error types for ARGUS Developer SDK.

Explicitly defines adapter features including state snapshotting, restoration,
and branching. Unsupported features are rejected cleanly without ambiguous fallbacks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agent_eval.domain.common import JSONSerializable


class UnsupportedCapabilityError(Exception):
    """Raised when an evaluation strategy requests a capability not supported by the agent adapter."""

    def __init__(self, message: str, capability: str | None = None, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.capability = capability
        self.details = details or {}


@dataclass
class AgentCapabilities(JSONSerializable):
    """Explicit capability declarations for an external agent adapter.

    Attributes:
        can_snapshot: Whether the agent can serialize its full internal state into an immutable snapshot.
        can_restore: Whether the agent can restore its state exactly from a previous snapshot.
        can_branch: Whether the agent supports exploration along non-linear branch lineages.
                    Requires both can_snapshot and can_restore to be True.
        supported_tools: List of tool names the agent recognizes and can invoke.
        supports_streaming: Whether the agent supports streaming output tokens/actions.
        max_steps_per_task: Upper bound on sequential steps the agent can execute per scenario.
    """

    can_snapshot: bool = False
    can_restore: bool = False
    can_branch: bool = False
    supported_tools: list[str] = field(default_factory=list)
    supports_streaming: bool = False
    max_steps_per_task: int = 50

    def validate_capability_requirements(self, strategy_name: str) -> None:
        """Validate whether this agent adapter satisfies strategy requirements.

        Raises:
            UnsupportedCapabilityError: If the strategy demands capabilities not provided by the agent.
        """
        strat_upper = strategy_name.upper()
        if strat_upper in ("STATE_BRANCHED_ADAPTIVE", "STATE_BRANCHED") or (
            "BRANCH" in strat_upper and "UNBRANCH" not in strat_upper
        ):
            if not self.can_branch:
                raise UnsupportedCapabilityError(
                    f"Agent does not declare branching capability (can_branch=False). "
                    f"Evaluation strategy '{strategy_name}' requires can_branch=True.",
                    capability="can_branch",
                    details={"strategy": strategy_name, "can_branch": False},
                )
            if not self.can_snapshot or not self.can_restore:
                raise UnsupportedCapabilityError(
                    f"Agent declares can_branch=True but lacks snapshot/restore support "
                    f"(can_snapshot={self.can_snapshot}, can_restore={self.can_restore}). "
                    f"State-branched exploration requires full snapshot and restore capabilities.",
                    capability="can_snapshot/can_restore",
                    details={
                        "strategy": strategy_name,
                        "can_snapshot": self.can_snapshot,
                        "can_restore": self.can_restore,
                    },
                )

    def to_dict(self) -> dict[str, Any]:
        """Convert capabilities to a JSON-serializable dictionary."""
        return {
            "can_snapshot": self.can_snapshot,
            "can_restore": self.can_restore,
            "can_branch": self.can_branch,
            "supported_tools": list(self.supported_tools),
            "supports_streaming": self.supports_streaming,
            "max_steps_per_task": self.max_steps_per_task,
        }
