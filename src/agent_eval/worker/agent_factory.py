"""Agent Adapter Factory & SSRF Validator for Remote Worker Execution (P5.6F6.5).

Ensures that remote evaluation workers only connect to authorized, validated external
agent endpoints while blocking SSRF attempts, enforcing explicit confirmation,
and instantiating the appropriate execution adapter.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
from typing import Any
from urllib.parse import urlparse

from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.agents.resolver import UnconfirmedRealAgentExecutionError
from agent_eval.api.schemas.evaluations import AgentConfigRequest, AgentType
from agent_eval.sdk.adapter import BaseAgentAdapter

logger = logging.getLogger("agent_eval.worker.agent_factory")


class SSRFValidationError(Exception):
    """Raised when an agent endpoint violates Server-Side Request Forgery constraints."""


def validate_agent_endpoint(
    url: str,
    allow_localhost: bool | None = None,
) -> None:
    """Validate external agent endpoint URL against SSRF and network access constraints.

    Rules:
    1. Scheme must be http or https.
    2. Hostname must be present and parseable.
    3. Hostname is resolved to IP addresses via DNS.
    4. Link-local (e.g. 169.254.169.254 cloud metadata) is ALWAYS rejected.
    5. Loopback and private IP spaces (127.0.0.0/8, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16)
       are rejected unless `allow_localhost` is explicitly True or ARGUS_ALLOW_LOCALHOST_AGENTS=1.
    """
    if not url or not isinstance(url, str):
        raise SSRFValidationError("Agent endpoint URL must be a non-empty string.")

    try:
        parsed = urlparse(url)
    except Exception as exc:
        raise SSRFValidationError(f"Malformed agent endpoint URL '{url}': {exc}") from exc

    if parsed.scheme not in {"http", "https"}:
        raise SSRFValidationError(
            f"Forbidden URL scheme '{parsed.scheme}'. Only 'http' and 'https' are permitted."
        )

    hostname = parsed.hostname
    if not hostname:
        raise SSRFValidationError(f"Invalid URL '{url}': hostname is missing.")

    # Determine whether local development/test loopback is permitted
    if allow_localhost is None:
        allow_localhost = os.getenv("ARGUS_ALLOW_LOCALHOST_AGENTS", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }

    # Resolve hostname via DNS
    try:
        addr_infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        # If hostname cannot be resolved, check if it's localhost or an IP string directly
        try:
            ip = ipaddress.ip_address(hostname)
            _check_ip_safety(ip, url, allow_localhost)
            return
        except ValueError:
            raise SSRFValidationError(f"Failed to resolve hostname '{hostname}' for endpoint: {exc}") from exc

    resolved_ips = {info[4][0] for info in addr_infos}
    if not resolved_ips:
        raise SSRFValidationError(f"Hostname '{hostname}' did not resolve to any IP addresses.")

    for ip_str in resolved_ips:
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise SSRFValidationError(f"Invalid resolved IP '{ip_str}' for host '{hostname}': {exc}") from exc

        _check_ip_safety(ip, url, allow_localhost)


def _check_ip_safety(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, url: str, allow_localhost: bool) -> None:
    """Evaluate an IP address against safety policies."""
    # Link-local / Cloud metadata (e.g. 169.254.169.254, fe80::/10) is ALWAYS forbidden
    if ip.is_link_local:
        raise SSRFValidationError(
            f"SSRF violation: Endpoint '{url}' resolves to forbidden link-local/cloud metadata IP: {ip}"
        )

    if ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        raise SSRFValidationError(
            f"SSRF violation: Endpoint '{url}' resolves to invalid/reserved IP: {ip}"
        )

    # Loopback or private networks
    if (ip.is_loopback or ip.is_private) and not allow_localhost:
        raise SSRFValidationError(
            f"SSRF violation: Endpoint '{url}' resolves to private/loopback network IP '{ip}'. "
            "Set ARGUS_ALLOW_LOCALHOST_AGENTS=1 to allow local testing endpoints."
        )


def create_agent_adapter(
    agent_config: AgentConfigRequest | dict[str, Any] | None,
    *,
    confirm_real_agent: bool = False,
    allow_localhost: bool | None = None,
    seed: int = 42,
    max_steps: int = 20,
) -> BaseAgentAdapter:
    """Instantiate and configure an execution adapter according to strict safety rules.

    Args:
        agent_config: Agent configuration request model or dict.
        confirm_real_agent: Explicit operator or client confirmation for real agent execution.
        allow_localhost: Whether to permit private/localhost endpoints (SSRF exception for testing).
        seed: Default random seed for mock adapter.
        max_steps: Maximum permitted steps per run.

    Returns:
        Configured BaseAgentAdapter instance.

    Raises:
        SSRFValidationError: If endpoint violates SSRF rules.
        UnconfirmedRealAgentExecutionError: If a real agent was requested without explicit confirmation.
    """
    if agent_config is None:
        return DeterministicMockAgent(seed=seed, max_steps=max_steps)

    if isinstance(agent_config, AgentConfigRequest):
        cfg_dict = agent_config.model_dump()
    elif isinstance(agent_config, dict):
        cfg_dict = dict(agent_config)
    else:
        raise TypeError(f"Invalid agent_config type: {type(agent_config).__name__}")

    raw_agent_type = cfg_dict.get("agent_type", AgentType.MOCK)
    agent_type = raw_agent_type.value if hasattr(raw_agent_type, "value") else str(raw_agent_type).upper()

    if agent_type == AgentType.MOCK.value:
        mock_seed = cfg_dict.get("seed", seed)
        return DeterministicMockAgent(seed=mock_seed, max_steps=max_steps)

    if agent_type in {AgentType.OPENAI_COMPATIBLE.value, AgentType.OLLAMA.value, "LOCAL_LLM"}:
        is_confirmed = confirm_real_agent or bool(cfg_dict.get("confirm_real_agent", False))
        if not is_confirmed:
            raise UnconfirmedRealAgentExecutionError(
                f"Real agent execution with adapter '{agent_type}' requires explicit confirmation "
                "(confirm_real_agent=True). Unconfirmed remote real-agent execution is strictly forbidden."
            )

        endpoint_url = cfg_dict.get("endpoint_url")
        if not endpoint_url:
            raise SSRFValidationError(
                f"Agent type '{agent_type}' requires a non-empty 'endpoint_url'."
            )

        # Enforce SSRF validation
        validate_agent_endpoint(endpoint_url, allow_localhost=allow_localhost)

        # Resolve API key
        api_key = cfg_dict.get("api_key")
        api_key_env = cfg_dict.get("api_key_env")
        if not api_key and api_key_env:
            api_key = os.getenv(api_key_env)

        model_name = cfg_dict.get("model_name", "llama3.2:latest")
        timeout_seconds = float(cfg_dict.get("timeout_seconds", 30.0))
        temperature = float(cfg_dict.get("temperature", 0.0))
        extra_headers = cfg_dict.get("extra_headers") or {}

        # Use LLMAgentAdapter for both OpenAI-compatible and Ollama HTTP backends
        adapter = LLMAgentAdapter(
            model_name=model_name,
            endpoint_url=endpoint_url,
            temperature=temperature,
            max_steps=max_steps,
            timeout_seconds=timeout_seconds,
            api_key=api_key,
            extra_headers=extra_headers,
            seed=seed,
            tool_execution_mode="GATEWAY",
            provider_protocol="OPENAI_CHAT" if agent_type == AgentType.OPENAI_COMPATIBLE.value else "OLLAMA_CHAT",
            max_input_tokens=cfg_dict.get("max_input_tokens", 4096),
            max_output_tokens=cfg_dict.get("max_output_tokens", 256),
            provider_options=cfg_dict.get("provider_options"),
            system_prompt=cfg_dict.get("system_prompt"),
            max_retries=cfg_dict.get("max_retries", 0),
            retry_delay_seconds=cfg_dict.get("retry_delay_seconds", 0.05),
        )
        adapter._confirmed_real_agent = True
        return adapter

    raise ValueError(f"Unsupported agent type '{agent_type}'")
