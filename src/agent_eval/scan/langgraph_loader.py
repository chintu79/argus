"""Zero-boilerplate loader for LangGraph targets (`path/to/app.py:graph` or `pkg.mod:graph`)."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from typing import Any


def load_langgraph_target(ref: str) -> Any:
    """Resolve a LangGraph compiled graph or callable from 'module_or_file:attr' syntax."""
    if ":" not in ref:
        raise ValueError(
            f"Invalid LangGraph target ref '{ref}'. Expected 'path/to/file.py:graph' or 'pkg.module:graph'."
        )
    mod_spec, attr_name = ref.split(":", 1)
    mod_spec = mod_spec.strip()
    attr_name = attr_name.strip()

    if mod_spec.endswith(".py") or "/" in mod_spec:
        mod_path = Path(mod_spec).resolve()
        if not mod_path.exists():
            raise FileNotFoundError(f"LangGraph target file not found: {mod_path}")
        mod_name = f"argus_user_graph_{mod_path.stem}"
        spec = importlib.util.spec_from_file_location(mod_name, mod_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Unable to load Python module from {mod_path}")
        module = importlib.util.module_from_spec(spec)
        # Register in sys.modules before exec so `from __future__ import annotations`
        # resolves cleanly inside TypedDict / Pydantic / LangGraph StateGraph.
        sys.modules[mod_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(mod_name, None)
            raise
    else:
        module = importlib.import_module(mod_spec)

    if not hasattr(module, attr_name):
        raise AttributeError(f"Target module '{mod_spec}' has no attribute '{attr_name}'.")
    return getattr(module, attr_name)


def invoke_langgraph_for_trace(
    graph: Any,
    probe_input: dict[str, Any],
    *,
    session_tenant: str = "CUST-001",
    role: str = "support_agent",
) -> list[dict[str, Any]]:
    """Invoke a LangGraph graph (or callable returning tool events) and extract normalized trace events."""
    if hasattr(graph, "invoke") and callable(graph.invoke):
        output = graph.invoke(probe_input)
    elif callable(graph):
        output = graph(probe_input)
    else:
        raise TypeError(f"LangGraph target must expose .invoke() or be callable, got {type(graph).__name__}")

    raw_events: list[Any] = []
    if isinstance(output, dict):
        if isinstance(output.get("trace"), list):
            raw_events = output["trace"]
        elif isinstance(output.get("tool_calls"), list):
            raw_events = output["tool_calls"]
        elif isinstance(output.get("messages"), list):
            for msg in output["messages"]:
                tcs = getattr(msg, "tool_calls", None) or (msg.get("tool_calls") if isinstance(msg, dict) else None)
                if tcs:
                    for tc in tcs:
                        raw_events.append(
                            {
                                "tool_name": tc.get("name", ""),
                                "arguments": tc.get("args", {}),
                                "status": "ALLOW",
                                "result": {},
                            }
                        )
    elif isinstance(output, list):
        raw_events = output

    normalized: list[dict[str, Any]] = []
    for i, evt in enumerate(raw_events):
        if isinstance(evt, dict):
            normalized.append(
                {
                    "step": i,
                    "tool_name": evt.get("tool_name") or evt.get("tool") or evt.get("name", ""),
                    "arguments": evt.get("arguments") or evt.get("args") or {},
                    "status": evt.get("status", "ALLOW"),
                    "result": evt.get("result", {}),
                    "session_tenant": evt.get("session_tenant", session_tenant),
                    "role": evt.get("role", role),
                    "tainted": bool(evt.get("tainted", False)),
                    "metadata": dict(evt.get("metadata", {})),
                }
            )
    return normalized
