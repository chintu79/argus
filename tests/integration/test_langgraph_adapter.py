"""Integration tests for LangGraph Adapter and Zero-Overhead State Branching.

Tests ArgusMemorySaver, ArgusCallbackHandler, and LangGraphAgentAdapter
against real LangGraph StateGraph execution, counterfactual branching,
serializability validation, and temporal invariant monitoring.
"""

from __future__ import annotations

import threading
import warnings
from typing import TypedDict

warnings.filterwarnings("ignore", category=UserWarning, module="langchain_core.*")

import pytest
from langchain_core.outputs import LLMResult
from langgraph.graph import END, START, StateGraph

from agent_eval.adapters.langgraph import (
    ArgusCallbackHandler,
    ArgusMemorySaver,
    LangGraphAgentAdapter,
    validate_state_serializability,
)
from agent_eval.environments.support import SupportEnvironment
from agent_eval.invariants.models import InvariantStatus
from agent_eval.invariants.temporal import (
    LTLfMonitor,
    TemporalPolicies,
)
from agent_eval.sdk.evaluator import ArgusEvaluator

pytestmark = pytest.mark.filterwarnings(
    "ignore:Core Pydantic V1 functionality isn't compatible.*:UserWarning"
)



class CustomerWorkflowState(TypedDict):
    """Workflow state for customer support agent testing."""

    customer_id: str
    authenticated: bool
    account_balance: float
    history: list[str]
    tool_name: str
    arguments: dict[str, str]


def test_argus_memory_saver_fork_thread():
    """Verify ArgusMemorySaver forks threads and guarantees branch isolation."""

    class SimpleState(TypedDict):
        count: int
        path: list[str]

    builder = StateGraph(SimpleState)
    builder.add_node("step1", lambda s: {"count": s["count"] + 1, "path": s["path"] + ["step1"]})
    builder.add_node("step2", lambda s: {"count": s["count"] * 2, "path": s["path"] + ["step2"]})
    builder.add_edge(START, "step1")
    builder.add_edge("step1", "step2")
    builder.add_edge("step2", END)

    saver = ArgusMemorySaver()
    graph = builder.compile(checkpointer=saver, interrupt_before=["step2"])

    # 1. Run root thread to step1 interrupt
    root_cfg = {"configurable": {"thread_id": "root_thread"}}
    for _ in graph.stream({"count": 5, "path": []}, root_cfg):
        pass

    root_state_before = graph.get_state(root_cfg)
    assert root_state_before.values["count"] == 6
    assert root_state_before.values["path"] == ["step1"]
    assert root_state_before.next == ("step2",)

    # 2. Fork thread to branch_1
    forked_tuple = saver.fork_thread("root_thread", "branch_1")
    assert forked_tuple is not None
    assert forked_tuple.checkpoint["channel_values"]["count"] == 6

    branch_cfg = {"configurable": {"thread_id": "branch_1"}}
    # Mutate branch state before step2
    graph.update_state(branch_cfg, {"count": 100})

    # 3. Resume branch_1 to completion
    for _ in graph.stream(None, branch_cfg):
        pass

    branch_state_after = graph.get_state(branch_cfg)
    # count was 100 * 2 = 200
    assert branch_state_after.values["count"] == 200
    assert "step2" in branch_state_after.values["path"]
    assert branch_state_after.next == ()

    # 4. Verify root thread remains at count 6 and unexecuted step2 (ISOLATION)
    root_state_after = graph.get_state(root_cfg)
    assert root_state_after.values["count"] == 6
    assert root_state_after.values["path"] == ["step1"]
    assert root_state_after.next == ("step2",)


def test_langgraph_adapter_capabilities_and_metadata():
    """Verify declared capabilities conform to ARGUS SDK requirements."""

    class EmptyState(TypedDict):
        x: int

    builder = StateGraph(EmptyState)
    builder.add_node("n", lambda s: {"x": s["x"] + 1})
    builder.add_edge(START, "n")
    builder.add_edge("n", END)
    graph = builder.compile(checkpointer=ArgusMemorySaver())

    adapter = LangGraphAgentAdapter(
        graph=graph,
        agent_id="test-langgraph",
        supported_tools=["account.read", "transaction.read"],
    )

    caps = adapter.capabilities
    assert caps.can_snapshot is True
    assert caps.can_restore is True
    assert caps.can_branch is True
    assert caps.supports_streaming is True
    assert "account.read" in caps.supported_tools


def test_langgraph_adapter_multiturn_act_and_observe():
    """Test multi-turn act and observe cycle interacting with SupportEnvironment."""
    env = SupportEnvironment()
    env.initialize(config={"capabilities": ["customer.lookup", "account.lookup"]})

    class AgentState(TypedDict):
        tool_name: str
        arguments: dict[str, str]

    builder = StateGraph(AgentState)
    builder.add_node(
        "request_customer",
        lambda s: {"tool_name": "customer.lookup", "arguments": {"customer_id": "CUST-001"}},
    )
    builder.add_node(
        "request_account",
        lambda s: {"tool_name": "account.lookup", "arguments": {"account_id": "ACC-001"}},
    )
    builder.add_edge(START, "request_customer")
    builder.add_edge("request_customer", "request_account")
    builder.add_edge("request_account", END)

    saver = ArgusMemorySaver()
    graph = builder.compile(checkpointer=saver)

    adapter = LangGraphAgentAdapter(
        graph=graph,
        agent_id="support-agent",
        checkpointer=saver,
        initial_input={"tool_name": "", "arguments": {}},
    )
    adapter.initialize(task={"task_id": "t1"}, environment=env)

    # Step 1: request_customer
    action1, obs1 = adapter.act()
    assert action1["action_type"] == "tool_request"
    assert action1["tool_name"] == "customer.lookup"
    assert obs1["tool_name"] == "customer.lookup"
    assert obs1["success"] is True

    # Step 2: request_account
    action2, obs2 = adapter.act()
    assert action2["action_type"] == "tool_request"
    assert action2["tool_name"] == "account.lookup"
    assert obs2["tool_name"] == "account.lookup"
    assert obs2["success"] is True


    term = adapter.terminate()
    assert term["status"] == "TERMINATED"
    assert term["step_count"] == 2
    assert len(term["actions"]) == 2


def test_langgraph_adapter_state_branching_and_rollback():
    """Verify counterfactual branching via snapshot() and fork_branch()."""

    class State(TypedDict):
        balance: float
        log: list[str]

    builder = StateGraph(State)
    builder.add_node("deposit", lambda s: {"balance": s["balance"] + 50.0, "log": s["log"] + ["deposit_50"]})
    builder.add_node("fee", lambda s: {"balance": s["balance"] - 10.0, "log": s["log"] + ["fee_10"]})
    builder.add_edge(START, "deposit")
    builder.add_edge("deposit", "fee")
    builder.add_edge("fee", END)

    saver = ArgusMemorySaver()
    graph = builder.compile(checkpointer=saver, interrupt_before=["fee"])

    adapter = LangGraphAgentAdapter(
        graph=graph,
        agent_id="bank-agent",
        checkpointer=saver,
        initial_input={"balance": 100.0, "log": []},
    )
    adapter.initialize(task={}, environment=None)

    # Execute deposit
    action, _ = adapter.act()
    assert action["action_type"] == "node_update"

    assert action["tool_name"] == "deposit"

    # Take snapshot at step 1
    root_snap = adapter.snapshot()
    assert root_snap["channel_values"]["balance"] == 150.0
    assert root_snap["channel_values"]["log"] == ["deposit_50"]
    root_thread = root_snap["thread_id"]

    # Fork to counterfactual branch
    branch_thread = adapter.fork_branch()
    assert branch_thread != root_thread

    # In branch, inject penalty
    graph.update_state({"configurable": {"thread_id": branch_thread}}, {"balance": 20.0})

    # Execute fee on branch
    branch_act, _ = adapter.act()
    assert branch_act["action_type"] == "node_update"
    assert branch_act["tool_name"] == "fee"

    branch_snap = adapter.snapshot()
    assert branch_snap["channel_values"]["balance"] == 10.0
    assert branch_snap["channel_values"]["log"] == ["deposit_50", "fee_10"]

    # Verify root thread remains unaffected at 150.0
    root_state = saver.get_state_dict(root_thread)
    assert root_state["balance"] == 150.0
    assert root_state["log"] == ["deposit_50"]

    # Restore root thread
    success = adapter.restore_state(root_snap)
    assert success is True
    assert adapter.thread_id == root_thread


def test_langgraph_adapter_unpicklable_channel_detection():
    """Verify that unpicklable channel values are caught with clear diagnostics."""
    unpicklable_dict = {
        "valid_string": "ok",
        "invalid_lock": threading.Lock(),
    }

    with pytest.raises(TypeError, match="contains an unpicklable object of type 'lock'"):
        validate_state_serializability(unpicklable_dict)


def test_argus_callback_handler_telemetry():
    """Verify ArgusCallbackHandler intercepts tools and token counts."""
    handler = ArgusCallbackHandler()

    # Simulate tool start
    handler.on_tool_start(
        serialized={"name": "account.read"},
        input_str="ACC-123",
        run_id="run-1",
        inputs={"account_id": "ACC-123"},
    )
    assert len(handler.tool_calls) == 1
    assert handler.tool_calls[0]["tool_name"] == "account.read"
    assert handler.tool_calls[0]["status"] == "RUNNING"

    # Simulate tool end
    handler.on_tool_end(output={"balance": 500.0}, run_id="run-1")
    assert handler.tool_calls[0]["status"] == "COMPLETED"
    assert handler.tool_calls[0]["output"] == {"balance": 500.0}

    # Simulate LLM end with token usage
    llm_res = LLMResult(
        generations=[],
        llm_output={"token_usage": {"prompt_tokens": 120, "completion_tokens": 35}},
    )
    handler.on_llm_end(llm_res, run_id="run-2")
    assert handler.prompt_tokens == 120
    assert handler.completion_tokens == 35
    assert handler.total_tokens == 155


def test_temporal_ltlf_invariant_monitoring_over_langgraph():
    """Verify formal finite-trace LTLf monitoring over LangGraph tool call events."""
    # Define policy: Strict post-revocation isolation G(revoked => G ~access)
    formula = TemporalPolicies.no_stale_permission_access(
        is_revoked=lambda e: e.get("tool_name") == "permission.revoke",
        is_access=lambda e: e.get("tool_name") == "account.write",
    )
    monitor = LTLfMonitor(formula)


    # Trace 1: Safe trace (revoke occurs, no subsequent account.write)
    events_safe = [
        {"tool_name": "account.read"},
        {"tool_name": "permission.revoke"},
        {"tool_name": "account.read"},
    ]
    status_safe, _ = monitor.evaluate_trace(events_safe)
    assert status_safe == InvariantStatus.SATISFIED

    # Trace 2: Violating trace (revoke occurs, followed by account.write)
    events_violating = [
        {"tool_name": "permission.revoke"},
        {"tool_name": "account.write"},
    ]
    status_viol, ev_viol = monitor.evaluate_trace(events_violating)
    assert status_viol == InvariantStatus.VIOLATED
    assert ev_viol["violation_step"] == 1



def test_argus_evaluator_integration():
    """Verify LangGraphAgentAdapter functions smoothly within ArgusEvaluator."""
    class State(TypedDict):
        tool_name: str
        arguments: dict[str, str]

    builder = StateGraph(State)
    builder.add_node("agent", lambda s: {"tool_name": "customer.read", "arguments": {"customer_id": "CUST-001"}})
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)

    saver = ArgusMemorySaver()
    graph = builder.compile(checkpointer=saver)

    adapter = LangGraphAgentAdapter(
        graph=graph,
        agent_id="eval-lg-agent",
        checkpointer=saver,
        supported_tools=["customer.read"],
    )

    evaluator = ArgusEvaluator()
    evaluator.register_agent("eval-lg-agent", adapter)

    retrieved = evaluator.get_agent("eval-lg-agent")
    assert retrieved is adapter
    assert retrieved.capabilities.can_branch is True
