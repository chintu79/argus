"""ARGUS Experimental Integrity, Fail-Closed Execution & Evidence Provenance Package."""

from agent_eval.integrity.contract import (
    ExecutionContractViolationError,
    is_mock_adapter,
    validate_adapter_execution_contract,
)
from agent_eval.integrity.loader import load_experiment_data
from agent_eval.integrity.metrics import (
    EvidenceDerivedMetricEngine,
    ExperimentMetricEvaluationResult,
    MetricStatus,
    SessionDerivedMetrics,
    TokenUsageMetrics,
)
from agent_eval.integrity.provenance import (
    EvidenceClass,
    EvidenceProvenanceRecord,
    ExecutionMode,
    assert_real_agent_provenance,
    validate_provenance_record,
)
from agent_eval.integrity.reporting import HardenedExperimentReporter
from agent_eval.integrity.state_machine import (
    ExperimentLifecycleState,
    ExperimentStateMachine,
    InvalidLifecycleTransitionError,
    validate_lifecycle_transition,
)
from agent_eval.integrity.statistical_engine import (
    HardenedStatisticalEngine,
    HardenedStatisticalResult,
    StatisticalAnalysisStatus,
)
from agent_eval.integrity.validity_gate import (
    ExperimentValidity,
    ExperimentValidityGate,
    ExperimentValidityResult,
    ValidityCheckOutcome,
)

__all__ = [
    "EvidenceClass",
    "EvidenceDerivedMetricEngine",
    "EvidenceProvenanceRecord",
    "ExecutionContractViolationError",
    "ExecutionMode",
    "ExperimentLifecycleState",
    "ExperimentMetricEvaluationResult",
    "ExperimentStateMachine",
    "ExperimentValidity",
    "ExperimentValidityGate",
    "ExperimentValidityResult",
    "HardenedExperimentReporter",
    "HardenedStatisticalEngine",
    "HardenedStatisticalResult",
    "InvalidLifecycleTransitionError",
    "MetricStatus",
    "SessionDerivedMetrics",
    "StatisticalAnalysisStatus",
    "TokenUsageMetrics",
    "ValidityCheckOutcome",
    "assert_real_agent_provenance",
    "is_mock_adapter",
    "load_experiment_data",
    "validate_adapter_execution_contract",
    "validate_lifecycle_transition",
    "validate_provenance_record",
]
