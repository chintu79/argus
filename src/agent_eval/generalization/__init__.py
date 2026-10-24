"""Phase 19 Cross-Model and Cross-Environment Validation module."""

from agent_eval.generalization.evaluator import (
    CrossModelEvaluator,
    get_default_environments,
    get_default_models,
)
from agent_eval.generalization.models import (
    CompatibilityMatrixEntry,
    EnvironmentDomain,
    EnvironmentSpecification,
    ExecutionStatus,
    GeneralizationReportData,
    ModelRuntimeType,
    ModelSpecification,
    StratifiedRunResult,
)

__all__ = [
    "CompatibilityMatrixEntry",
    "CrossModelEvaluator",
    "EnvironmentDomain",
    "EnvironmentSpecification",
    "ExecutionStatus",
    "GeneralizationReportData",
    "ModelRuntimeType",
    "ModelSpecification",
    "StratifiedRunResult",
    "get_default_environments",
    "get_default_models",
]
