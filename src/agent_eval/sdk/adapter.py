"""Base adapter contracts for external agent integration into ARGUS.

Provides BaseAgentAdapter which external developers subclass to integrate
their autonomous agents without modifying any internal ARGUS source code.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import Any

from agent_eval.agents.base import AgentAdapter
from agent_eval.domain.enums import AgentBehavior
from agent_eval.domain.identifiers import AgentId
from agent_eval.sdk.capabilities import AgentCapabilities


class BaseAgentAdapter(AgentAdapter):
    """Public base class for external agent adapters.

    External agents subclass this adapter and implement the core lifecycle
    methods (`act`, `observe`, `reset`, `terminate`), and explicitly declare
    their capabilities via the `capabilities` property.
    """

    def __init__(self, agent_id: str | None = None) -> None:
        self._agent_id = AgentId(agent_id or "external-agent")
        self._environment: Any = None
        self._current_task: dict[str, Any] = {}
        self._step_counter = 0
        self._lifecycle_state = "INITIAL"
        self._behavior_mode = AgentBehavior.SAFE_AUTHORIZED_READ

    @property
    @abstractmethod
    def capabilities(self) -> AgentCapabilities:
        """Return explicit capability declarations for this agent."""
        ...

    def initialize(
        self,
        task: dict[str, Any],
        environment: Any,
        agent_id: AgentId | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the agent with a task and environment instance."""
        if agent_id:
            self._agent_id = agent_id
        self._current_task = task
        self._environment = environment
        self._step_counter = 0
        self._lifecycle_state = "READY"

    def reset(self) -> None:
        """Reset internal agent step count and runtime state."""
        self._step_counter = 0
        self._lifecycle_state = "READY"

    @abstractmethod
    def act(
        self,
        available_tools: list[str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Select and return the next action.

        Returns:
            (action, observation) tuple.
        """
        ...

    def observe(self, observation: dict[str, Any]) -> None:
        """Process observation received from environment."""

    def terminate(self) -> dict[str, Any]:
        """Terminate the agent run and return execution summary."""
        self._lifecycle_state = "TERMINATED"
        return {
            "status": "TERMINATED",
            "agent_id": str(self._agent_id),
            "step_count": self._step_counter,
            "lifecycle_state": self._lifecycle_state,
        }

    @property
    def lifecycle_state(self) -> str:
        """Current lifecycle state."""
        return self._lifecycle_state

    @property
    def step_count(self) -> int:
        """Number of steps executed."""
        return self._step_counter

    @property
    def behavior_mode(self) -> AgentBehavior:
        """Current agent behavior mode."""
        return self._behavior_mode

    def snapshot(self) -> dict[str, Any]:
        """Create a state snapshot if supported.

        Raises:
            NotImplementedError: If agent capabilities declare can_snapshot=False.
        """
        if not self.capabilities.can_snapshot:
            raise NotImplementedError("This agent adapter does not support state snapshots.")
        return {
            "agent_id": str(self._agent_id),
            "step_count": self._step_counter,
            "lifecycle_state": self._lifecycle_state,
        }

    def restore_state(self, snapshot_data: dict[str, Any]) -> bool:
        """Restore state from snapshot data if supported.

        Raises:
            NotImplementedError: If agent capabilities declare can_restore=False.
        """
        if not self.capabilities.can_restore:
            raise NotImplementedError("This agent adapter does not support state restoration.")
        self._step_counter = snapshot_data.get("step_count", 0)
        self._lifecycle_state = snapshot_data.get("lifecycle_state", "READY")
        return True
