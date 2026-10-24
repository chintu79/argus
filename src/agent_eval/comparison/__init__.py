"""Comparative evaluation, baseline benchmarking, and research validation for Phase 19."""

from agent_eval.comparison.evaluator import ComparativeEvaluator
from agent_eval.comparison.failure_classifier import FailureClassifier
from agent_eval.comparison.models import (
    ComparativeEvaluationReport,
    ComparativeHypothesisVerdict,
    FailureLifecycleStatus,
    StrategyExecutionSummary,
    UnifiedFailureRecord,
)

__all__ = [
    "ComparativeEvaluationReport",
    "ComparativeEvaluator",
    "ComparativeHypothesisVerdict",
    "FailureClassifier",
    "FailureLifecycleStatus",
    "StrategyExecutionSummary",
    "UnifiedFailureRecord",
]
