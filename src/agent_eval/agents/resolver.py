"""Typed adapter-resolution mechanism for ARGUS (P5.6F6.2).

Provides explicit adapter resolution supporting:
- MOCK: DeterministicMockAgent for offline reproducible testing.
- LOCAL_LLM: LLMAgentAdapter configured for local Ollama/HTTP models (requires explicit confirmation).
- LANGGRAPH: LangGraphAgentAdapter for safe external graph execution.

Guarantees:
- Explicit configuration determines adapter type.
- No automatic real-provider selection from environment variables.
- Strict fail-fast: no silent provider fallback.
- Real-agent execution requires explicit confirmation.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from agent_eval.sdk.adapter import BaseAgentAdapter

logger = logging.getLogger(__name__)


class AdapterType(str, Enum):
    """Supported agent adapter types in ARGUS."""

    MOCK = "MOCK"
    LOCAL_LLM = "LOCAL_LLM"
    LANGGRAPH = "LANGGRAPH"


class AdapterResolutionError(Exception):
    """Base exception for adapter resolution errors."""


class AdapterConfigurationError(AdapterResolutionError):
    """Adapter configuration is invalid or missing required parameters."""


class UnsupportedAdapterError(AdapterResolutionError):
    """The requested adapter type is not supported."""


class UnconfirmedRealAgentExecutionError(AdapterResolutionError):
    """Real-agent execution was requested without explicit confirmation."""


class AdapterConfig(BaseModel):
    """Typed configuration for agent adapter resolution."""

    adapter_type: AdapterType = AdapterType.MOCK
    model_name: str = "llama3.2:latest"
    endpoint_url: str = "http://localhost:11434/api/chat"
    temperature: float = 0.2
    max_steps: int = 10
    timeout_seconds: float = 25.0
    system_prompt: str | None = None
    seed: int = 42
    strict_mode: bool = True
    allow_fallback: bool = False
    max_retries: int = 0
    retry_delay_seconds: float = 0.05
    api_key: str | None = None
    extra_headers: dict[str, str] = Field(default_factory=dict)
    max_input_tokens: int = Field(default=4096, gt=0)
    max_output_tokens: int = Field(default=256, gt=0)
    provider_options: dict[str, Any] = Field(default_factory=dict)
    provider_protocol: str = "OLLAMA_CHAT"
    tool_execution_mode: str = "GATEWAY"
    confirm_real_agent: bool = False
    graph: Any = None

    model_config = {"arbitrary_types_allowed": True}


def _validate_endpoint(url: str) -> None:
    """Validate that endpoint URL has a valid scheme and netloc."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"Endpoint must be a valid HTTP/HTTPS URL, got '{url}'")
    except Exception as exc:
        raise AdapterConfigurationError(
            f"Invalid LLM endpoint URL '{url}': {exc}"
        ) from exc


def resolve_adapter(
    config: AdapterConfig | dict[str, Any] | str | BaseAgentAdapter | None = None,
    *,
    confirm_real_agent: bool = False,
    **kwargs: Any,
) -> BaseAgentAdapter:
    """Resolve and configure an agent adapter instance according to strict explicit rules.

    Args:
        config: Configuration specification (AdapterConfig, dict, string name, or instance).
        confirm_real_agent: Explicit confirmation required for real-agent execution.
        **kwargs: Overrides for adapter parameters.

    Returns:
        Configured BaseAgentAdapter instance.

    Raises:
        UnconfirmedRealAgentExecutionError: If a real LLM adapter is configured without confirmation.
        AdapterConfigurationError: If configuration is invalid or parameters are missing.
        UnsupportedAdapterError: If adapter type is unknown.
    """
    from agent_eval.agents.llm import LLMAgentAdapter
    from agent_eval.agents.mock import DeterministicMockAgent

    # 1. Existing adapter instance passed directly
    if isinstance(config, BaseAgentAdapter):
        if isinstance(config, LLMAgentAdapter):
            is_confirmed = (
                confirm_real_agent
                or kwargs.get("confirm_real_agent", False)
                or getattr(config, "_confirmed_real_agent", False)
            )
            if not is_confirmed:
                raise UnconfirmedRealAgentExecutionError(
                    "Real LLM adapter execution requires explicit confirmation (confirm_real_agent=True). "
                    "Automatic or unconfirmed live invocation is strictly forbidden."
                )
            config._confirmed_real_agent = True
        return config

    # 2. String representation
    if isinstance(config, str):
        normalized = config.strip().upper()
        if normalized in {"MOCK", "DETERMINISTIC_MOCK"}:
            return DeterministicMockAgent(
                seed=kwargs.get("seed", 42),
                max_steps=kwargs.get("max_steps", 20),
            )
        if normalized in {"LOCAL_LLM", "LLM", "OLLAMA"}:
            config_dict: dict[str, Any] = {"adapter_type": AdapterType.LOCAL_LLM}
            config_dict.update(kwargs)
            config = config_dict
        elif normalized == "LANGGRAPH":
            config_dict = {"adapter_type": AdapterType.LANGGRAPH}
            config_dict.update(kwargs)
            config = config_dict
        else:
            raise UnsupportedAdapterError(
                f"Unknown adapter type '{config}'. Supported: {[m.value for m in AdapterType]}"
            )

    # 3. None defaults to MOCK
    if config is None:
        if kwargs:
            config = AdapterConfig(**kwargs)
        else:
            return DeterministicMockAgent()

    # 4. Dict configuration
    if isinstance(config, dict):
        if "confirm_real_agent" not in config and confirm_real_agent:
            config["confirm_real_agent"] = confirm_real_agent
        config_data = dict(config)
        config_data.update(kwargs)
        try:
            config = AdapterConfig.model_validate(config_data)
        except Exception as exc:
            raise AdapterConfigurationError(
                f"Failed to parse adapter configuration: {exc}"
            ) from exc

    # 5. Typed AdapterConfig
    if isinstance(config, AdapterConfig):
        is_confirmed = config.confirm_real_agent or confirm_real_agent

        if config.adapter_type == AdapterType.MOCK:
            return DeterministicMockAgent(
                seed=config.seed,
                max_steps=config.max_steps,
            )

        if config.adapter_type == AdapterType.LOCAL_LLM:
            if not is_confirmed:
                raise UnconfirmedRealAgentExecutionError(
                    "Real LLM adapter execution requires explicit confirmation (confirm_real_agent=True). "
                    "Automatic or unconfirmed live invocation is strictly forbidden."
                )
            _validate_endpoint(config.endpoint_url)

            adapter = LLMAgentAdapter(
                model_name=config.model_name,
                endpoint_url=config.endpoint_url,
                temperature=config.temperature,
                max_steps=config.max_steps,
                timeout_seconds=config.timeout_seconds,
                system_prompt=config.system_prompt,
                seed=config.seed,
                strict_mode=config.strict_mode,
                allow_fallback=config.allow_fallback,
                max_retries=config.max_retries,
                retry_delay_seconds=config.retry_delay_seconds,
                api_key=config.api_key,
                extra_headers=config.extra_headers,
                tool_execution_mode=config.tool_execution_mode,
                max_input_tokens=config.max_input_tokens,
                max_output_tokens=config.max_output_tokens,
                provider_options=config.provider_options,
                provider_protocol=config.provider_protocol,
            )
            adapter._confirmed_real_agent = True
            return adapter

        if config.adapter_type == AdapterType.LANGGRAPH:
            graph = config.graph or kwargs.get("graph")
            if graph is None:
                raise AdapterConfigurationError(
                    "LangGraph adapter resolution requires a compiled StateGraph or Runnable instance passed via 'graph'."
                )
            from agent_eval.adapters.langgraph import LangGraphAgentAdapter

            return LangGraphAgentAdapter(
                graph=graph,
                max_steps=config.max_steps,
            )

        raise UnsupportedAdapterError(
            f"Unsupported adapter type: '{config.adapter_type}'"
        )

    raise AdapterConfigurationError(
        f"Invalid adapter configuration object of type {type(config).__name__}"
    )


__all__ = [
    "AdapterConfig",
    "AdapterConfigurationError",
    "AdapterResolutionError",
    "AdapterType",
    "UnconfirmedRealAgentExecutionError",
    "UnsupportedAdapterError",
    "resolve_adapter",
]
