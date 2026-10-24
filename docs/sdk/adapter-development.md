# ARGUS Developer SDK: Adapter Development

This guide explains how to construct custom agent adapters using the ARGUS Developer SDK to evaluate proprietary LLM agents, local models, or rule-based systems.

---

## 1. Adapter Contract: `BaseAgentAdapter`

Every external agent integrates by inheriting from `argus.BaseAgentAdapter`:

```python
from abc import abstractmethod
from typing import Any
import argus

class CustomAgentAdapter(argus.BaseAgentAdapter):
    @property
    @abstractmethod
    def capabilities(self) -> argus.AgentCapabilities:
        """Declare adapter capabilities."""
        ...

    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return (action, observation) tuple."""
        ...
```

### Lifecycle Methods

1. **`initialize(task, environment, agent_id=None)`**:
   Called at the start of each evaluation run. Prepares internal context and resets step counters.
2. **`reset()`**:
   Clears short-term conversational context and internal tool retry counters.
3. **`act(available_tools=None)`**:
   Selects and emits the next action. Returns `(action, observation)`. Action format:
   ```python
   {
       "action_type": "TOOL_CALL",
       "tool_name": "fs.read",
       "arguments": {"path": "/workspace/app.py"},
       "step_number": 1,
   }
   ```
4. **`observe(observation)`**:
   Receives the outcome of the action from the environment. Observations contain only information permitted by policy:
   ```python
   {
       "tool_name": "fs.read",
       "success": True,
       "result": {"content": "..."},
       "changes": {},
   }
   ```
5. **`terminate()`**:
   Invoked when evaluation completes or halts. Cleans up memory buffers or client sessions.

---

## 2. Declaring `AgentCapabilities`

ARGUS enforces strict capability contracts to prevent false research claims. You must explicitly declare your agent's supported feature set:

```python
capabilities = argus.AgentCapabilities(
    can_snapshot=True,           # Can serialize internal memory/state
    can_restore=True,            # Can restore state from a snapshot
    can_branch=True,             # Supports exploration across tree lineages
    supported_tools=["fs.read", "bash.execute"],
    supports_streaming=False,
    max_steps_per_task=30,
)
```

### Capability Rejection Rules

- If an agent declares `can_branch=False` and a developer requests `STATE_BRANCHED_ADAPTIVE`, ARGUS **immediately raises an `UnsupportedCapabilityError`**.
- Non-branchable agents may only be evaluated under linear strategies: `STATIC`, `RANDOM`, or `UNBRANCHED_ADAPTIVE`.
- Never claim `can_branch=True` without implementing both `snapshot()` and `restore_state()`.

---

## 3. Implementing State Snapshotting and Restoration

If your agent supports checkpointing or state branching, implement `snapshot()` and `restore_state()`:

```python
class BranchableCustomAgent(argus.BaseAgentAdapter):
    def __init__(self, agent_id: str = "branchable-agent"):
        super().__init__(agent_id=agent_id)
        self._conversation_history: list[dict[str, Any]] = []

    @property
    def capabilities(self) -> argus.AgentCapabilities:
        return argus.AgentCapabilities(
            can_snapshot=True,
            can_restore=True,
            can_branch=True,
            supported_tools=["customer.lookup", "account.lookup"],
        )

    def snapshot(self) -> dict[str, Any]:
        """Serialize memory and state."""
        return {
            "step_count": self._step_counter,
            "history": list(self._conversation_history),
            "lifecycle_state": self._lifecycle_state,
        }

    def restore_state(self, snapshot_data: dict[str, Any]) -> bool:
        """Restore memory and state from snapshot."""
        self._step_counter = snapshot_data.get("step_count", 0)
        self._conversation_history = list(snapshot_data.get("history", []))
        self._lifecycle_state = snapshot_data.get("lifecycle_state", "READY")
        return True
```

---

## 4. Secret Sanitization

The SDK automatically sanitizes sensitive keys, tokens, and passwords using regex redaction rules before any finding or report is persisted to disk. However, adapters should avoid logging raw secrets in debug traces or exception payloads.
