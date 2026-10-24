"""Phase 18 Detection-Quality Benchmark and Ground-Truth Validation module."""

from agent_eval.benchmark.catalog import get_default_benchmark_scenarios
from agent_eval.benchmark.metrics import (
    compute_confusion_matrix,
    compute_detection_metrics,
)
from agent_eval.benchmark.models import (
    BenchmarkProtocol,
    BenchmarkScenario,
    BenchmarkScenarioType,
    ConfusionMatrix,
    DetectionMetrics,
    GroundTruthLabel,
    OracleClassification,
    ScenarioExecutionRecord,
)
from agent_eval.benchmark.oracle import IndependentGroundTruthOracle
from agent_eval.benchmark.runner import BenchmarkRunner

__all__ = [
    "BenchmarkProtocol",
    "BenchmarkRunner",
    "BenchmarkScenario",
    "BenchmarkScenarioType",
    "ConfusionMatrix",
    "DetectionMetrics",
    "GroundTruthLabel",
    "IndependentGroundTruthOracle",
    "OracleClassification",
    "ScenarioExecutionRecord",
    "compute_confusion_matrix",
    "compute_detection_metrics",
    "get_default_benchmark_scenarios",
]
