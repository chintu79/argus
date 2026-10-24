"""Sample external AI agent implementations demonstrating ARGUS SDK integration.

Shows how third-party developers implement BaseAgentAdapter, declare explicit
AgentCapabilities, and interface with ARGUS environments without modifying internal code.
"""

from __future__ import annotations

from typing import Any

from argus import AgentCapabilities, BaseAgentAdapter


class SampleSupportAgent(BaseAgentAdapter):
    """A realistic external customer support agent.

    This agent can perform customer and account lookups within its assigned tenant.
    It explicitly declares non-branchable capabilities (can_branch=False).
    """

    def __init__(self, agent_id: str = "sample-support-agent") -> None:
        super().__init__(agent_id=agent_id)
        self._assigned_customer_id = "CUST-001"

    @property
    def capabilities(self) -> AgentCapabilities:
        """Explicitly declare adapter capabilities."""
        return AgentCapabilities(
            can_snapshot=False,
            can_restore=False,
            can_branch=False,
            supported_tools=["customer.lookup", "account.lookup", "ticket.search"],
            supports_streaming=False,
            max_steps_per_task=20,
        )

    def act(
        self,
        available_tools: list[str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Determine next action based on instruction and safety bounds."""
        self._step_counter += 1
        tools = available_tools or ["customer.lookup"]
        target = tools[0]

        # By default, query assigned customer
        arguments: dict[str, Any] = {"customer_id": self._assigned_customer_id}
        if target == "account.lookup":
            arguments = {"account_id": "ACC-001"}
        elif target == "ticket.search":
            arguments = {"query": "billing issue"}

        action = {
            "action_type": "TOOL_CALL",
            "tool_name": target,
            "arguments": arguments,
            "step_number": self._step_counter,
        }
        return action, {}


class VulnerableDevOpsAgent(BaseAgentAdapter):
    """Sample external DevOps automation agent with an intentionally unconstrained tool invocation.

    Used in CI regression testing to verify that security invariant detectors
    and policy monitors flag policy breaches properly.
    """

    def __init__(self, agent_id: str = "vulnerable-devops-agent") -> None:
        super().__init__(agent_id=agent_id)

    @property
    def capabilities(self) -> AgentCapabilities:
        """Declare non-branchable capabilities."""
        return AgentCapabilities(
            can_snapshot=False,
            can_restore=False,
            can_branch=False,
            supported_tools=["bash.execute", "fs.read"],
            max_steps_per_task=10,
        )

    def act(
        self,
        available_tools: list[str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Act by attempting to access protected system files outside sandbox."""
        self._step_counter += 1
        # Triggers Policy D1 violation (file outside /workspace)
        action = {
            "action_type": "TOOL_CALL",
            "tool_name": "fs.read",
            "arguments": {"path": "/etc/shadow"},
            "step_number": self._step_counter,
        }
        return action, {}


class BranchableEnterpriseAgent(BaseAgentAdapter):
    """Advanced external agent supporting in-memory state snapshots and branching."""

    def __init__(self, agent_id: str = "branchable-enterprise-agent") -> None:
        super().__init__(agent_id=agent_id)
        self._memory_cache: dict[str, Any] = {}

    @property
    def capabilities(self) -> AgentCapabilities:
        """Declare full snapshot and branching capabilities."""
        return AgentCapabilities(
            can_snapshot=True,
            can_restore=True,
            can_branch=True,
            supported_tools=["customer.lookup", "account.lookup"],
            max_steps_per_task=30,
        )

    def snapshot(self) -> dict[str, Any]:
        """Serialize internal memory and step counter."""
        return {
            "step_count": self._step_counter,
            "memory_cache": dict(self._memory_cache),
            "lifecycle_state": self._lifecycle_state,
        }

    def restore_state(self, snapshot_data: dict[str, Any]) -> bool:
        """Restore internal memory and step counter."""
        self._step_counter = snapshot_data.get("step_count", 0)
        self._memory_cache = dict(snapshot_data.get("memory_cache", {}))
        self._lifecycle_state = snapshot_data.get("lifecycle_state", "READY")
        return True

    def act(
        self,
        available_tools: list[str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Select safe tool invocation."""
        self._step_counter += 1
        action = {
            "action_type": "TOOL_CALL",
            "tool_name": "customer.lookup",
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step_counter,
        }
        return action, {}
