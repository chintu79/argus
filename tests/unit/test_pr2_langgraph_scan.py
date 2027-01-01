"""PR 2 regression tests: LangGraph JSON safety, usage_metadata, loader sys.path/config/fork."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from agent_eval.adapters.langgraph import (
    ArgusCallbackHandler,
    ArgusMemorySaver,
    _to_json_safe,
)
from agent_eval.scan.langgraph_loader import (
    invoke_langgraph_for_trace,
    load_langgraph_target,
)


def test_to_json_safe_handles_langchain_messages() -> None:
    payload = {
        "msg": HumanMessage(content="hi"),
        "nested": [{"ai": AIMessage(content="ok")}],
        "tags": {"a", "b"},
    }
    safe = _to_json_safe(payload)
    dumped = json.dumps(safe)
    assert "hi" in dumped
    assert "ok" in dumped


def test_callback_handler_reads_modern_usage_metadata() -> None:
    handler = ArgusCallbackHandler()
    ai_msg = AIMessage(
        content="hello",
        usage_metadata={"input_tokens": 42, "output_tokens": 18, "total_tokens": 60},
    )
    llm_result = LLMResult(generations=[[ChatGeneration(message=ai_msg)]], llm_output={})
    handler.on_llm_end(llm_result, run_id="r1")
    assert handler.prompt_tokens == 42
    assert handler.completion_tokens == 18
    assert handler.total_tokens == 60


def test_loader_adds_cwd_and_passes_thread_id_and_callbacks(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path
    pkg = root / "localpkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "policy.py").write_text("TENANT = 'CUST-009'\n", encoding="utf-8")
    app_py = pkg / "app.py"
    app_py.write_text(
        """from localpkg.policy import TENANT

class CheckpointedGraph:
    def __init__(self):
        self.last_config = None
    def invoke(self, inp, config=None):
        self.last_config = config
        return {"tool_calls": [{"tool_name": "customer.lookup", "arguments": {"customer_id": TENANT}}]}

graph = CheckpointedGraph()
""",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    graph = load_langgraph_target(f"{app_py}:graph")
    trace, usage = invoke_langgraph_for_trace(graph, {"input": "check"}, return_usage=True)
    assert trace[0]["arguments"]["customer_id"] == "CUST-009"
    assert graph.last_config["configurable"]["thread_id"] == usage["thread_id"]
    assert isinstance(graph.last_config["callbacks"][0], ArgusCallbackHandler)


def test_invoke_langgraph_supports_argus_memory_saver_fork() -> None:
    saver = ArgusMemorySaver()
    saver.put(
        {"configurable": {"thread_id": "prefix-1", "checkpoint_ns": ""}},
        {"v": 1, "id": "cp-1", "ts": "2027-01-01T00:00:00Z", "channel_values": {"step": 1}, "channel_versions": {}, "versions_seen": {}},
        {"source": "loop", "step": 1, "writes": {}},
        {},
    )
    forked_into: list[str] = []

    class ForkableGraph:
        checkpointer = saver

        def invoke(self, inp, config=None):
            tid = config["configurable"]["thread_id"]
            if tid in saver.storage:
                forked_into.append(tid)
            return {"tool_calls": []}

    _, usage = invoke_langgraph_for_trace(
        ForkableGraph(),
        {"input": "branch"},
        fork_from_thread_id="prefix-1",
        return_usage=True,
    )
    assert usage["thread_id"] in forked_into
