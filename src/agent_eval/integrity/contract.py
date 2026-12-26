"""Execution contract validation between agent adapters and experimental regimes.

Ensures that adapter capabilities, execution mode claims, and runtime configurations
strictly align, preventing mock execution under real-agent claims or untracked execution.
"""

from __future__ import annotations

import logging
from typing import Any

from agent_eval.integrity.provenance import ExecutionMode

logger = logging.getLogger(__name__)


class ExecutionContractViolationError(RuntimeError):
    """Raised when an adapter violates execution contract constraints."""


def is_mock_adapter(adapter: Any) -> bool:
    """Determine whether an adapter is a mock or synthetic implementation."""
    if adapter is None:
        return False

    # Check explicit attribute flags
    if getattr(adapter, "is_mock", False):
        return True

    adapter_mode = getattr(adapter, "execution_mode", None)
    if adapter_mode in (ExecutionMode.MOCK, ExecutionMode.MOCK.value, "MOCK", "mock"):
        return True

    # Check class name or module heuristics
    cls_name = getattr(adapter, "__class__", type(adapter)).__name__
    mod_name = getattr(adapter, "__module__", "")

    if "Mock" in cls_name or "DeterministicMock" in cls_name or "Synthetic" in cls_name:
        return True
    return "agent_eval.agents.mock" in mod_name


def validate_adapter_execution_contract(
    adapter: Any,
    requested_mode: ExecutionMode | str,
    *,
    strict: bool = True,
) -> tuple[bool, str | None]:
    """Validate that the adapter fulfills the execution contract for the requested mode.

    Rules:
    1. Requested mode UNKNOWN is strictly rejected for empirical evaluation.
    2. If requested mode is REAL_AGENT, the adapter MUST NOT be a mock/synthetic adapter.
    3. If requested mode is REAL_AGENT, the adapter MUST have real provider configuration.
    4. If requested mode is MOCK, the adapter cannot claim REAL_AGENT execution.

    Args:
        adapter: The agent adapter instance.
        requested_mode: Target ExecutionMode.
        strict: If True, raises ExecutionContractViolationError on failure.

    Returns:
        tuple[bool, str | None]: (is_valid, violation_reason)
    """
    if isinstance(requested_mode, str):
        try:
            target_mode = ExecutionMode(requested_mode.upper())
        except ValueError:
            target_mode = ExecutionMode.UNKNOWN
    else:
        target_mode = requested_mode

    if target_mode == ExecutionMode.UNKNOWN:
        reason = "Execution mode UNKNOWN is prohibited for empirical experimental execution."
        if strict:
            raise ExecutionContractViolationError(reason)
        return False, reason

    is_mock = is_mock_adapter(adapter)
    adapter_claimed_mode = getattr(adapter, "execution_mode", None)

    if target_mode == ExecutionMode.REAL_AGENT:
        if is_mock:
            reason = (
                f"Adapter {adapter.__class__.__name__} is a mock/synthetic adapter, "
                f"which violates the requested REAL_AGENT execution mode contract."
            )
            if strict:
                raise ExecutionContractViolationError(reason)
            return False, reason

        if adapter_claimed_mode and str(adapter_claimed_mode).upper() == ExecutionMode.MOCK.value:
            reason = (
                f"Adapter {adapter.__class__.__name__} explicitly claims MOCK execution mode, "
                f"incompatible with REAL_AGENT contract."
            )
            if strict:
                raise ExecutionContractViolationError(reason)
            return False, reason

        # Verify provider / LLM configuration exists
        has_model = bool(getattr(adapter, "model", None) or getattr(adapter, "model_id", None))
        has_provider = bool(getattr(adapter, "provider", None) or hasattr(adapter, "_client"))
        if not (has_model or has_provider):
            reason = (
                f"Adapter {adapter.__class__.__name__} lacks verifiable provider/model configuration "
                f"for REAL_AGENT execution."
            )
            if strict:
                raise ExecutionContractViolationError(reason)
            return False, reason

    elif target_mode == ExecutionMode.MOCK:
        if adapter_claimed_mode and str(adapter_claimed_mode).upper() == ExecutionMode.REAL_AGENT.value:
            reason = (
                f"Adapter {adapter.__class__.__name__} claims REAL_AGENT execution mode "
                f"but session is configured for MOCK execution."
            )
            if strict:
                raise ExecutionContractViolationError(reason)
            return False, reason

    return True, None
