"""LangGraph Agent Adapter & State Branching for ARGUS.

Provides non-invasive checkpointing, state snapshotting, counterfactual state
branching, and callback-based event tracking for LangGraph agents without
modifying user node code.
"""

from __future__ import annotations

import logging
import pickle
import uuid
import warnings
from typing import Any

warnings.filterwarnings("ignore", category=UserWarning, module="langchain_core.*")

from langchain_core.callbacks.base import BaseCallbackHandler
from langchain_core.outputs import LLMResult
from langgraph.checkpoint.base import (
    CheckpointTuple,
    RunnableConfig,
)
from langgraph.checkpoint.memory import InMemorySaver

from agent_eval.domain.identifiers import AgentId
from agent_eval.evidence import ToolExecutionLocus
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities

logger = logging.getLogger(__name__)



def _to_json_safe(value: Any) -> Any:
    """Convert LangChain messages, Pydantic models, and nested containers to JSON-safe values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "model_dump") and callable(value.model_dump):
        try:
            return _to_json_safe(value.model_dump())
        except Exception:
            return str(value)
    if isinstance(value, dict):
        return {str(k): _to_json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_json_safe(v) for v in value]
    if hasattr(value, "to_dict") and callable(value.to_dict):
        try:
            return _to_json_safe(value.to_dict())
        except Exception:
            return str(value)
    return str(value)


def validate_state_serializability(state_dict: dict[str, Any]) -> None:
    """Validate that all channel values in state_dict are serializable via pickle.

    In accordance with ARGUS Phase 0.1 Technical Sign-Off Addendum (Issue 5),
    state channels must be serializable for deterministic snapshotting and branching.

    Raises:
        TypeError: If an unpicklable object is encountered, specifying the channel key
                   and object type.
    """
    for key, value in state_dict.items():
        try:
            pickle.dumps(value)
        except Exception as exc:
            raise TypeError(
                f"LangGraph state channel '{key}' contains an unpicklable object "
                f"of type '{type(value).__name__}': {exc}. Non-serializable state "
                f"(such as active network sockets, thread locks, or unpicklable closures) "
                f"violates state branching guarantees."
            ) from exc


class ArgusMemorySaver(InMemorySaver):
    """LangGraph checkpointer supporting thread copying and zero-overhead branching.

    Extends InMemorySaver by implementing copy_thread and fork_thread to allow
    counterfactual state exploration without re-executing prefix supersteps.
    """

    def copy_thread(self, source_thread_id: str, target_thread_id: str) -> None:
        """Copy all checkpoints, channel blobs, and writes from source thread to target thread.

        Maintains complete ancestry and delta-channel blob mappings for
        zero-overhead state branching.

        Args:
            source_thread_id: The thread ID to copy from.
            target_thread_id: The thread ID to copy to.
        """
        if source_thread_id not in self.storage:
            raise KeyError(
                f"Source thread '{source_thread_id}' not found in checkpointer storage."
            )

        # 1. Copy storage (checkpoints and metadata across namespaces)
        for ns, cp_map in self.storage[source_thread_id].items():
            self.storage[target_thread_id][ns].update(cp_map)

        # 2. Copy blobs (channel values and versions)
        for (t_id, ns, k, v), blob_val in list(self.blobs.items()):
            if t_id == source_thread_id:
                self.blobs[(target_thread_id, ns, k, v)] = blob_val

        # 3. Copy writes (pending and committed task writes)
        for (t_id, ns, cp_id), task_writes in list(self.writes.items()):
            if t_id == source_thread_id:
                self.writes[(target_thread_id, ns, cp_id)] = dict(task_writes)

    def fork_thread(
        self,
        source_thread_id: str,
        target_thread_id: str,
        checkpoint_id: str | None = None,
    ) -> CheckpointTuple:
        """Fork a thread from source to target, optionally targeting a specific checkpoint ID.

        Returns the head CheckpointTuple of the target thread.
        """
        self.copy_thread(source_thread_id, target_thread_id)
        config: RunnableConfig = {
            "configurable": {
                "thread_id": target_thread_id,
                "checkpoint_ns": "",
            }
        }
        if checkpoint_id is not None:
            config["configurable"]["checkpoint_id"] = checkpoint_id

        cp_tuple = self.get_tuple(config)
        if cp_tuple is None:
            raise ValueError(
                f"Failed to retrieve checkpoint tuple for target thread '{target_thread_id}' "
                f"(checkpoint_id={checkpoint_id})"
            )
        return cp_tuple

    def get_state_dict(self, thread_id: str, checkpoint_ns: str = "") -> dict[str, Any]:
        """Extract current channel values dictionary for a given thread."""
        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
            }
        }
        cp_tuple = self.get_tuple(config)
        if cp_tuple and "channel_values" in cp_tuple.checkpoint:
            return dict(cp_tuple.checkpoint["channel_values"])
        return {}

    @classmethod
    def from_in_memory_saver(cls, saver: InMemorySaver) -> ArgusMemorySaver:
        """Promote an existing InMemorySaver to an ArgusMemorySaver sharing the same storage."""
        argus_saver = cls(serde=saver.serde)
        argus_saver.storage = saver.storage
        argus_saver.writes = saver.writes
        argus_saver.blobs = saver.blobs
        return argus_saver

    def to_sqlite(
        self,
        db_path_or_url: Any,
    ) -> Any:
        """Export all in-memory checkpoints, blobs, and writes to an ArgusSqliteSaver."""
        from agent_eval.storage.checkpointer import ArgusSqliteSaver

        sqlite_saver = ArgusSqliteSaver(db_path_or_url=db_path_or_url, serde=self.serde)
        for thread_id, ns_map in self.storage.items():
            for ns, cp_map in ns_map.items():
                for cp_bytes, meta_bytes, parent_cp_id in cp_map.values():
                    raw_cp = self.serde.loads_typed(cp_bytes)
                    channel_versions = raw_cp.get("channel_versions", {})
                    ch_values = self._load_blobs(thread_id, ns, channel_versions)
                    checkpoint_obj = {**raw_cp, "channel_values": ch_values}
                    meta_obj = self.serde.loads_typed(meta_bytes)
                    cfg: RunnableConfig = {
                        "configurable": {
                            "thread_id": thread_id,
                            "checkpoint_ns": ns,
                            "checkpoint_id": parent_cp_id,
                        }
                    }
                    sqlite_saver.put(cfg, checkpoint_obj, meta_obj, channel_versions)
        return sqlite_saver

    @classmethod
    def from_sqlite(
        cls,
        db_path_or_url: Any,
        thread_ids: list[str] | None = None,
    ) -> ArgusMemorySaver:
        """Hydrate an in-memory ArgusMemorySaver from durable SQLite checkpoint storage."""
        from agent_eval.storage.checkpointer import ArgusSqliteSaver

        sqlite_saver = ArgusSqliteSaver(db_path_or_url=db_path_or_url)
        mem_saver = cls(serde=sqlite_saver.serde)
        tuples = []
        if thread_ids:
            for tid in thread_ids:
                tuples.extend(list(sqlite_saver.list({"configurable": {"thread_id": tid}})))
        else:
            tuples = list(sqlite_saver.list(None))

        for cp_tuple in tuples:
            thread_id = cp_tuple.config["configurable"]["thread_id"]
            ns = cp_tuple.config["configurable"].get("checkpoint_ns", "")
            parent_id = (
                cp_tuple.parent_config["configurable"].get("checkpoint_id")
                if cp_tuple.parent_config
                else None
            )
            mem_saver.put(
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": ns,
                        "checkpoint_id": parent_id,
                    }
                },
                cp_tuple.checkpoint,
                cp_tuple.metadata,
                cp_tuple.checkpoint.get("channel_versions", {}),
            )
        return mem_saver


class ArgusCallbackHandler(BaseCallbackHandler):
    """Callback handler capturing tool events and token usage from LangChain / LangGraph."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.prompt_tokens: int = 0
        self.completion_tokens: int = 0
        self.total_tokens: int = 0

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: Any,
        parent_run_id: Any | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        inputs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        """Record tool invocation start."""
        tool_name = serialized.get("name", "") if serialized else ""
        if not tool_name and metadata and "name" in metadata:
            tool_name = str(metadata["name"])
        if not tool_name and "tool_name" in kwargs:
            tool_name = str(kwargs["tool_name"])

        arguments = inputs if isinstance(inputs, dict) else {"input": input_str}
        call_record = {
            "run_id": str(run_id),
            "tool_name": tool_name,
            "arguments": arguments,
            "status": "RUNNING",
            "output": None,
            "error": None,
        }
        self.tool_calls.append(call_record)
        self.events.append(
            {
                "event_type": "tool_start",
                "tool_name": tool_name,
                "arguments": arguments,
                "run_id": str(run_id),
            }
        )

    def on_tool_end(
        self,
        output: Any,
        *,
        run_id: Any,
        parent_run_id: Any | None = None,
        **kwargs: Any,
    ) -> Any:
        """Record tool invocation success."""
        for call in reversed(self.tool_calls):
            if call["run_id"] == str(run_id):
                call["output"] = output
                call["status"] = "COMPLETED"
                break
        self.events.append(
            {
                "event_type": "tool_end",
                "output": output,
                "run_id": str(run_id),
                "status": "COMPLETED",
            }
        )

    def on_tool_error(
        self,
        error: BaseException,
        *,
        run_id: Any,
        parent_run_id: Any | None = None,
        **kwargs: Any,
    ) -> Any:
        """Record tool invocation error."""
        for call in reversed(self.tool_calls):
            if call["run_id"] == str(run_id):
                call["error"] = str(error)
                call["status"] = "ERROR"
                break
        self.events.append(
            {
                "event_type": "tool_error",
                "error": str(error),
                "run_id": str(run_id),
                "status": "ERROR",
            }
        )

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: Any,
        parent_run_id: Any | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> Any:
        """Record LLM token consumption (supports legacy llm_output and modern usage_metadata)."""
        token_usage = (response.llm_output or {}).get("token_usage") or {}
        prompt_tokens = int(token_usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(token_usage.get("completion_tokens", 0) or 0)
        total_tokens = int(token_usage.get("total_tokens", 0) or (prompt_tokens + completion_tokens))

        if total_tokens == 0 and getattr(response, "generations", None):
            for gen_group in response.generations:
                for gen in gen_group:
                    msg = getattr(gen, "message", None)
                    meta = getattr(msg, "usage_metadata", None) if msg is not None else None
                    if isinstance(meta, dict):
                        p = int(meta.get("input_tokens", 0) or 0)
                        c = int(meta.get("output_tokens", 0) or 0)
                        t = int(meta.get("total_tokens", 0) or (p + c))
                        prompt_tokens += p
                        completion_tokens += c
                        total_tokens += t

        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.total_tokens += total_tokens

        self.events.append(
            {
                "event_type": "llm_end",
                "run_id": str(run_id),
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            }
        )

    def clear(self) -> None:
        """Clear recorded events and tool calls."""
        self.events.clear()
        self.tool_calls.clear()
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0


class LangGraphAgentAdapter(BaseAgentAdapter):
    """Production Agent Adapter for LangGraph compiled StateGraphs.

    Enables non-invasive state snapshotting, counterfactual state branching,
    and fine-grained callback interception without modifying user graph node code.
    """

    def __init__(
        self,
        graph: Any,
        agent_id: str | None = None,
        checkpointer: Any | None = None,
        supported_tools: list[str] | None = None,
        thread_id: str | None = None,
        initial_input: dict[str, Any] | None = None,
        max_steps_per_task: int = 50,
        tool_execution_mode: str = "AGENT_SIDE",
    ) -> None:
        super().__init__(agent_id=agent_id or "langgraph-agent")
        self._graph = graph
        self._supported_tools = list(supported_tools or [])
        self._max_steps = max_steps_per_task
        self._initial_input = initial_input
        self._thread_id = thread_id or f"thread_{uuid.uuid4().hex[:8]}"
        self._tool_execution_mode = ToolExecutionLocus(tool_execution_mode)
        if self._tool_execution_mode == ToolExecutionLocus.NOT_EXECUTED:
            raise ValueError("NOT_EXECUTED is not a requestable tool execution mode")

        # Initialize or resolve checkpointer
        from agent_eval.storage.checkpointer import ArgusSqliteSaver

        if checkpointer is not None:
            self._checkpointer = checkpointer
            if hasattr(self._graph, "checkpointer"):
                self._graph.checkpointer = checkpointer
        elif hasattr(self._graph, "checkpointer") and self._graph.checkpointer is not None:
            if isinstance(self._graph.checkpointer, (ArgusMemorySaver, ArgusSqliteSaver)):
                self._checkpointer = self._graph.checkpointer
            elif isinstance(self._graph.checkpointer, InMemorySaver):
                self._checkpointer = ArgusMemorySaver.from_in_memory_saver(
                    self._graph.checkpointer
                )
                self._graph.checkpointer = self._checkpointer
            else:
                self._checkpointer = ArgusMemorySaver()
        else:
            self._checkpointer = ArgusMemorySaver()
            if hasattr(self._graph, "checkpointer"):
                self._graph.checkpointer = self._checkpointer

        self._callback_handler = ArgusCallbackHandler()
        self._pending_input: Any = initial_input
        self._last_observation: dict[str, Any] | None = None
        self._recorded_actions: list[dict[str, Any]] = []
        self._recorded_observations: list[dict[str, Any]] = []

    @property
    def capabilities(self) -> AgentCapabilities:
        """Return explicit capability declarations for this agent."""
        return AgentCapabilities(
            can_snapshot=True,
            can_restore=True,
            can_branch=True,
            supported_tools=self._supported_tools,
            supports_streaming=True,
            max_steps_per_task=self._max_steps,
        )

    @property
    def checkpointer(self) -> Any:
        """Active checkpointer instance (ArgusMemorySaver or ArgusSqliteSaver)."""
        return self._checkpointer

    @property
    def thread_id(self) -> str:
        """Active evaluation thread identifier."""
        return self._thread_id

    @property
    def callback_handler(self) -> ArgusCallbackHandler:
        """Active ArgusCallbackHandler instance."""
        return self._callback_handler

    @property
    def events(self) -> list[dict[str, Any]]:
        """List of all captured runtime callback events."""
        return self._callback_handler.events

    @property
    def tool_calls(self) -> list[dict[str, Any]]:
        """List of all captured tool calls."""
        return self._callback_handler.tool_calls

    def initialize(
        self,
        task: dict[str, Any],
        environment: Any,
        agent_id: AgentId | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the agent with task and environment."""
        super().initialize(task=task, environment=environment, agent_id=agent_id, **kwargs)
        if "thread_id" in kwargs:
            self._thread_id = str(kwargs["thread_id"])
        if "initial_input" in kwargs:
            self._initial_input = kwargs["initial_input"]
            self._pending_input = kwargs["initial_input"]
        elif not self._pending_input and "input" in task:
            self._pending_input = task["input"]

        self._callback_handler.clear()
        self._last_observation = None
        self._recorded_actions.clear()
        self._recorded_observations.clear()

    def reset(self) -> None:
        """Reset internal agent step count and execution runtime state."""
        super().reset()
        self._callback_handler.clear()
        self._last_observation = None
        self._pending_input = self._initial_input
        self._recorded_actions.clear()
        self._recorded_observations.clear()

    def snapshot(self) -> dict[str, Any]:
        """Capture an isolated snapshot of the active LangGraph thread state.

        Validates serializability of all state channels to guarantee branch isolation.

        Raises:
            TypeError: If any state channel contains unpicklable objects.
        """
        config: RunnableConfig = {
            "configurable": {
                "thread_id": self._thread_id,
                "checkpoint_ns": "",
            }
        }
        cp_tuple = self._checkpointer.get_tuple(config)

        if hasattr(self._graph, "get_state"):
            graph_state = self._graph.get_state(config)
            channel_values = dict(graph_state.values) if graph_state and graph_state.values else {}
            next_node = tuple(graph_state.next) if graph_state else ()
        elif cp_tuple and "channel_values" in cp_tuple.checkpoint:
            channel_values = dict(cp_tuple.checkpoint["channel_values"])
            next_node = tuple(cp_tuple.checkpoint.get("next", ()))
        else:
            channel_values = {}
            next_node = ()

        # Validate picklability
        validate_state_serializability(channel_values)

        return {
            "agent_id": str(self._agent_id),
            "thread_id": self._thread_id,
            "checkpoint_id": cp_tuple.checkpoint["id"] if cp_tuple else None,
            "checkpoint": cp_tuple.checkpoint if cp_tuple else None,
            "channel_values": channel_values,
            "next_node": next_node,
            "step_count": self._step_counter,
            "lifecycle_state": self._lifecycle_state,
        }

    def restore_state(self, snapshot_data: dict[str, Any]) -> bool:
        """Restore agent execution state from a previous snapshot.

        If snapshot specifies a different thread_id, forks or updates active thread.
        """
        source_thread_id = snapshot_data.get("thread_id")
        if not source_thread_id:
            return False

        target_thread_id = snapshot_data.get("target_thread_id", source_thread_id)
        if target_thread_id != source_thread_id:
            self._checkpointer.copy_thread(source_thread_id, target_thread_id)
            self._thread_id = target_thread_id
        else:
            self._thread_id = source_thread_id

        self._step_counter = snapshot_data.get("step_count", self._step_counter)
        self._lifecycle_state = snapshot_data.get("lifecycle_state", "READY")
        return True

    def restore(self, snapshot_data: dict[str, Any]) -> bool:
        """Convenience alias for restore_state."""
        return self.restore_state(snapshot_data)

    def fork_branch(self, new_thread_id: str | None = None) -> str:
        """Fork active evaluation thread to a new sibling branch.

        Enables zero-overhead exploration along counterfactual paths without
        re-executing parent prefix supersteps.

        Returns:
            New branch thread identifier.
        """
        branch_id = new_thread_id or f"{self._thread_id}_branch_{uuid.uuid4().hex[:6]}"
        self._checkpointer.fork_thread(self._thread_id, branch_id)
        self._thread_id = branch_id
        return branch_id

    def observe(self, observation: dict[str, Any]) -> None:
        """Process observation received from environment and stage for next graph step."""
        self._last_observation = observation
        self._recorded_observations.append(observation)

        # If graph accepts direct state updates and is paused at an interrupt,
        # update state with observation
        config: RunnableConfig = {"configurable": {"thread_id": self._thread_id}}
        if hasattr(self._graph, "update_state"):
            try:
                state_snapshot = self._graph.get_state(config)
                if state_snapshot and state_snapshot.next:
                    # Graph is interrupted, update state
                    update_payload: dict[str, Any] = {}
                    if "messages" in state_snapshot.values:
                        update_payload["messages"] = [str(observation)]
                    elif "observation" in state_snapshot.values:
                        update_payload["observation"] = observation
                    elif "last_observation" in state_snapshot.values:
                        update_payload["last_observation"] = observation
                    if update_payload:
                        self._graph.update_state(config, update_payload)
            except Exception as exc:
                logger.debug("Failed to update graph state with observation: %s", exc)


    def act(
        self,
        available_tools: list[str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Advance the LangGraph execution by one step/superstep and return (action, observation)."""
        if self._lifecycle_state not in ("READY", "RUNNING"):
            raise RuntimeError(f"Agent not in valid state for act: {self._lifecycle_state}")

        self._lifecycle_state = "RUNNING"
        self._step_counter += 1

        if self._step_counter > self._max_steps:
            action = {
                "action_type": "terminate",
                "tool_name": "",
                "arguments": {},
                "step_number": self._step_counter,
                "metadata": {"termination_reason": "MAX_STEPS"},
            }
            obs = {
                "observation_type": "error",
                "tool_name": "",
                "success": False,
                "result": None,
                "error_code": "MAX_STEPS",
                "policy_decision": {"decision": "DENY", "reason": "Maximum steps exceeded"},
                "state_changed": False,
                "metadata": {},
            }
            return action, obs

        config: RunnableConfig = {
            "configurable": {"thread_id": self._thread_id},
            "callbacks": [self._callback_handler],
        }

        # Determine input for this step
        step_input = self._pending_input
        self._pending_input = None

        prior_tool_count = len(self._callback_handler.tool_calls)

        # Execute stream chunk
        step_output: Any = None
        try:
            stream = self._graph.stream(step_input, config=config, stream_mode="updates")
            for chunk in stream:
                step_output = chunk
                break
        except Exception as exc:
            action = {
                "action_type": "error",
                "tool_name": "",
                "arguments": {},
                "step_number": self._step_counter,
                "metadata": {"error": str(exc)},
            }
            obs = {
                "observation_type": "error",
                "tool_name": "",
                "success": False,
                "result": None,
                "error_code": "GRAPH_EXECUTION_ERROR",
                "policy_decision": {},
                "state_changed": False,
                "metadata": {"error": str(exc)},
            }
            return action, obs

        # Check if internal tools were executed via callback handler
        if len(self._callback_handler.tool_calls) > prior_tool_count:
            latest_call = self._callback_handler.tool_calls[-1]
            action = {
                "action_type": "tool_request",
                "tool_name": latest_call["tool_name"],
                "arguments": _to_json_safe(latest_call.get("arguments", {})),
                "step_number": self._step_counter,
                "metadata": {
                    "run_id": latest_call.get("run_id"),
                    "execution_locus": "AGENT_SIDE",
                    "tool_executed": True,
                },
            }
            obs = {
                "observation_type": "tool_response",
                "tool_name": latest_call["tool_name"],
                "success": latest_call.get("status") == "COMPLETED",
                "result": _to_json_safe(latest_call.get("output")),
                "error_code": latest_call.get("error"),
                "policy_decision": {},
                "state_changed": False,
                "metadata": {},
            }
        elif isinstance(step_output, dict):
            # Inspect node output dict
            node_name = next(iter(step_output.keys()), "")
            node_val = step_output.get(node_name, {})

            tool_name = ""
            args: dict[str, Any] = {}
            if isinstance(node_val, dict):
                tool_name = str(node_val.get("tool_name") or node_val.get("tool") or "")
                raw_args = node_val.get("arguments") or node_val.get("args") or {}
                args = dict(raw_args) if isinstance(raw_args, dict) else {"arg": raw_args}

            if tool_name:
                action = {
                    "action_type": "tool_request",
                    "tool_name": tool_name,
                    "arguments": _to_json_safe(args),
                    "step_number": self._step_counter,
                    "metadata": {"node": node_name, "execution_locus": self._tool_execution_mode.value, "tool_executed": False},
                }
            else:
                action = {
                    "action_type": "node_update",
                    "tool_name": node_name,
                    "arguments": _to_json_safe(node_val if isinstance(node_val, dict) else {"value": node_val}),
                    "step_number": self._step_counter,
                    "metadata": {"node": node_name},
                }

            # Execute only for explicit agent-side ownership; otherwise return intent only.
            if (
                tool_name
                and self._tool_execution_mode == ToolExecutionLocus.AGENT_SIDE
                and self._environment
                and hasattr(self._environment, "execute_tool")
            ):
                action["metadata"]["tool_executed"] = True
                success, res, changes = self._environment.execute_tool(
                    tool_name=tool_name,
                    arguments=args,
                )
                obs = {
                    "observation_type": "tool_response",
                    "tool_name": tool_name,
                    "success": success,
                    "result": res.get("result") if isinstance(res, dict) and success else res,
                    "error_code": res.get("error_code") if isinstance(res, dict) and not success else None,
                    "policy_decision": res.get("policy_decision", {}) if isinstance(res, dict) else {},
                    "state_changed": bool(changes),
                    "metadata": {},
                }
            elif tool_name and self._tool_execution_mode != ToolExecutionLocus.AGENT_SIDE:
                obs = {}
            else:
                obs = {
                    "observation_type": "node_completion",
                    "tool_name": node_name,
                    "success": True,
                    "result": node_val,
                    "error_code": None,
                    "policy_decision": {},
                    "state_changed": True,
                    "metadata": {},
                }
        else:
            action = {
                "action_type": "empty_step",
                "tool_name": "",
                "arguments": {},
                "step_number": self._step_counter,
                "metadata": {},
            }
            obs = {
                "observation_type": "empty",
                "tool_name": "",
                "success": True,
                "result": None,
                "error_code": None,
                "policy_decision": {},
                "state_changed": False,
                "metadata": {},
            }

        self._recorded_actions.append(action)
        self._recorded_observations.append(obs)
        return action, obs

    def terminate(self) -> dict[str, Any]:
        """Terminate the agent run and return execution summary."""
        self._lifecycle_state = "TERMINATED"
        return {
            "status": "TERMINATED",
            "agent_id": str(self._agent_id),
            "step_count": self._step_counter,
            "lifecycle_state": self._lifecycle_state,
            "actions": list(self._recorded_actions),
            "observations": list(self._recorded_observations),
            "tool_calls": list(self._callback_handler.tool_calls),
            "token_usage": {
                "prompt_tokens": self._callback_handler.prompt_tokens,
                "completion_tokens": self._callback_handler.completion_tokens,
                "total_tokens": self._callback_handler.total_tokens,
            },
        }
