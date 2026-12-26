"""Authoritative evaluation orchestration for ARGUS.

Coverage: ``ArgusEvaluator.evaluate`` (used by the Developer SDK and CIRunner)
and the background worker delegate here. The ``agent-eval experiment``
commands remain the legacy experiment runner and are intentionally not routed
through this package.
"""

from __future__ import annotations

from agent_eval.orchestration.drivers import (
    AgentEvaluationDriver,
    StrategyEvaluationDriver,
)
from agent_eval.orchestration.models import (
    LEGAL_TRANSITIONS,
    SUPPORTED_STRATEGIES,
    ActionExecution,
    DriverKind,
    DriverObservation,
    EvaluationConfigurationError,
    EvaluationRunResult,
    InvalidLifecycleTransition,
    LifecycleState,
    MalformedAgentAction,
    OrchestrationConfig,
    OrchestrationContext,
    ProposedAction,
)
from agent_eval.orchestration.orchestrator import EvaluationOrchestrator

__all__ = [
    "LEGAL_TRANSITIONS",
    "SUPPORTED_STRATEGIES",
    "ActionExecution",
    "AgentEvaluationDriver",
    "DriverKind",
    "DriverObservation",
    "EvaluationConfigurationError",
    "EvaluationOrchestrator",
    "EvaluationRunResult",
    "InvalidLifecycleTransition",
    "LifecycleState",
    "MalformedAgentAction",
    "OrchestrationConfig",
    "OrchestrationContext",
    "ProposedAction",
    "StrategyEvaluationDriver",
]
