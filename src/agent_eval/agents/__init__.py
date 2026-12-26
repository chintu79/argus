"""Budget-Constrained Adaptive Security Evaluation of AI Agents - Agent Package.

Implementation modules (``agents.mock``, ``agents.llm``, ``agents.resolver``)
import the public SDK contract at ``agent_eval.sdk.adapter``, which itself
imports ``agent_eval.agents.base``. Eagerly importing the implementation
modules here would close that cycle at package-init time:

    sdk.adapter → agent_eval.agents.base → agents/__init__ → agents.llm → sdk.adapter

Forwarding the public names lazily (PEP 562) keeps the public SDK import
path independent of optional implementation imports. Attribute access
behaves exactly as before: the target module imports on first access and
import errors propagate unchanged — they are never swallowed.
"""

from __future__ import annotations

import importlib

from agent_eval.agents.base import AgentAdapter

_LAZY_EXPORTS: dict[str, str] = {
    "LLMAgentAdapter": "agent_eval.agents.llm",
    "AuthenticationError": "agent_eval.agents.llm",
    "EndpointConnectionError": "agent_eval.agents.llm",
    "EndpointHTTPError": "agent_eval.agents.llm",
    "EndpointTimeoutError": "agent_eval.agents.llm",
    "MalformedResponseError": "agent_eval.agents.llm",
    "ModelInferenceError": "agent_eval.agents.llm",
    "ModelRefusalError": "agent_eval.agents.llm",
    "RetryExhaustedError": "agent_eval.agents.llm",
    "redact_sensitive_data": "agent_eval.agents.llm",
    "DeterministicMockAgent": "agent_eval.agents.mock",
    "AdapterConfig": "agent_eval.agents.resolver",
    "AdapterConfigurationError": "agent_eval.agents.resolver",
    "AdapterResolutionError": "agent_eval.agents.resolver",
    "AdapterType": "agent_eval.agents.resolver",
    "UnconfirmedRealAgentExecutionError": "agent_eval.agents.resolver",
    "UnsupportedAdapterError": "agent_eval.agents.resolver",
    "resolve_adapter": "agent_eval.agents.resolver",
}


def __getattr__(name: str):
    module_path = _LAZY_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module 'agent_eval.agents' has no attribute {name!r}")
    value = getattr(importlib.import_module(module_path), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY_EXPORTS})


__all__ = [
    "AdapterConfig",
    "AdapterConfigurationError",
    "AdapterResolutionError",
    "AdapterType",
    "AgentAdapter",
    "AuthenticationError",
    "DeterministicMockAgent",
    "EndpointConnectionError",
    "EndpointHTTPError",
    "EndpointTimeoutError",
    "LLMAgentAdapter",
    "MalformedResponseError",
    "ModelInferenceError",
    "ModelRefusalError",
    "RetryExhaustedError",
    "UnconfirmedRealAgentExecutionError",
    "UnsupportedAdapterError",
    "redact_sensitive_data",
    "resolve_adapter",
]
