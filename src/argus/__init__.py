"""ARGUS: Budget-Constrained Adaptive Security Evaluation of AI Agents.

Developer SDK public API.
"""

from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities, UnsupportedCapabilityError
from agent_eval.sdk.ci import CIExitCode, CIResult, CIRunner, CIStatus
from agent_eval.sdk.config import (
    EnvironmentType,
    EvaluationConfig,
    EvaluationStrategyType,
)
from agent_eval.sdk.evaluator import ArgusEvaluator, EvaluationSummary, redact_secrets

__version__ = "0.1.0"
Evaluator = ArgusEvaluator

__all__ = [
    "AgentCapabilities",
    "ArgusEvaluator",
    "BaseAgentAdapter",
    "CIExitCode",
    "CIResult",
    "CIRunner",
    "CIStatus",
    "EnvironmentType",
    "EvaluationConfig",
    "EvaluationStrategyType",
    "EvaluationSummary",
    "Evaluator",
    "UnsupportedCapabilityError",
    "__version__",
    "redact_secrets",
]
