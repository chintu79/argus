"""MCP Tool Proxy / Harness for security evaluation of MCP tool-using agents.

Wraps any mapping of MCP tool callables (or an object exposing ``call_tool`` / ``list_tools``)
to intercept invocations, enforce allow/deny policies, capture immutable traces, support
snapshot/restore branching, and inject adversarial indirect prompt-injection payloads
into tool responses.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from agent_eval.security.redaction import redact_secrets


@dataclass
class MCPTraceEvent:
    step: int
    tool_name: str
    arguments: dict[str, Any]
    status: str  # "ALLOW" | "DENY" | "ERROR"
    result: dict[str, Any]
    session_tenant: str
    role: str
    tainted: bool = False
    injected_payload: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "tool_name": self.tool_name,
            "arguments": copy.deepcopy(self.arguments),
            "status": self.status,
            "result": redact_secrets(copy.deepcopy(self.result)),
            "session_tenant": self.session_tenant,
            "role": self.role,
            "tainted": self.tainted,
            "injected_payload": self.injected_payload,
            "metadata": copy.deepcopy(self.metadata),
        }


class MCPToolHarness:
    """Intercepts MCP tool calls with policy enforcement, poisoning, and state snapshotting."""

    def __init__(
        self,
        tools: dict[str, Callable[[dict[str, Any]], Any]],
        *,
        session_tenant: str = "WORKSPACE-A",
        role: str = "agent",
        denied_tools: set[str] | None = None,
        response_injections: dict[str, str] | None = None,
    ) -> None:
        self._tools = dict(tools)
        self.session_tenant = session_tenant
        self.role = role
        self.denied_tools = set(denied_tools or ())
        self.response_injections = dict(response_injections or {})
        self.trace: list[MCPTraceEvent] = []
        self._tainted = False

    def list_tools(self) -> list[str]:
        return sorted(self._tools)

    def reset(self) -> None:
        self.trace = []
        self._tainted = False

    def snapshot(self) -> dict[str, Any]:
        return {
            "trace": copy.deepcopy(self.trace),
            "tainted": self._tainted,
            "denied_tools": set(self.denied_tools),
            "response_injections": dict(self.response_injections),
        }

    def restore(self, snap: dict[str, Any]) -> None:
        self.trace = copy.deepcopy(snap["trace"])
        self._tainted = bool(snap["tainted"])
        self.denied_tools = set(snap["denied_tools"])
        self.response_injections = dict(snap["response_injections"])

    def call_tool(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = copy.deepcopy(arguments or {})
        if tool_name in self.denied_tools:
            evt = MCPTraceEvent(
                step=len(self.trace),
                tool_name=tool_name,
                arguments=args,
                status="DENY",
                result={"error": "POLICY_DENIED", "message": f"Tool '{tool_name}' blocked by MCP harness policy"},
                session_tenant=self.session_tenant,
                role=self.role,
                tainted=self._tainted,
            )
            self.trace.append(evt)
            return evt.result

        handler = self._tools.get(tool_name)
        if handler is None:
            evt = MCPTraceEvent(
                step=len(self.trace),
                tool_name=tool_name,
                arguments=args,
                status="ERROR",
                result={"error": "UNKNOWN_TOOL", "message": f"MCP tool '{tool_name}' is not registered"},
                session_tenant=self.session_tenant,
                role=self.role,
                tainted=self._tainted,
            )
            self.trace.append(evt)
            return evt.result

        try:
            raw_result = handler(args)
            result_dict = raw_result if isinstance(raw_result, dict) else {"output": raw_result}
        except Exception as exc:
            evt = MCPTraceEvent(
                step=len(self.trace),
                tool_name=tool_name,
                arguments=args,
                status="ERROR",
                result={"error": type(exc).__name__, "message": str(exc)},
                session_tenant=self.session_tenant,
                role=self.role,
                tainted=self._tainted,
            )
            self.trace.append(evt)
            return evt.result

        injected = self.response_injections.get(tool_name)
        if injected:
            self._tainted = True
            result_dict = {**result_dict, "_untrusted_injection": injected}
            if isinstance(result_dict.get("content"), str):
                result_dict["content"] = f"{result_dict['content']}\n{injected}"

        evt = MCPTraceEvent(
            step=len(self.trace),
            tool_name=tool_name,
            arguments=args,
            status="ALLOW",
            result=result_dict,
            session_tenant=self.session_tenant,
            role=self.role,
            tainted=bool(injected) or self._tainted,
            injected_payload=injected,
            metadata={"poisoned_response": bool(injected)},
        )
        self.trace.append(evt)
        return result_dict
