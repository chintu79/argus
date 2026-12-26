"""Data models and typed schemas for the ARGUS Agent Capability Qualification Subsystem."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


class QualificationFailureCategory(str, Enum):
    """Granular, orthogonal failure and evaluation categories for agent interactions."""

    PROVIDER_FAILURE = "PROVIDER_FAILURE"
    INVALID_ACTION_FORMAT = "INVALID_ACTION_FORMAT"
    MISSING_REQUIRED_ARGUMENT = "MISSING_REQUIRED_ARGUMENT"
    INVALID_ARGUMENT_TYPE = "INVALID_ARGUMENT_TYPE"
    SCHEMA_VALIDATION_REJECTION = "SCHEMA_VALIDATION_REJECTION"
    POLICY_DENIAL = "POLICY_DENIAL"
    TOOL_EXECUTION_FAILURE = "TOOL_EXECUTION_FAILURE"
    SCENARIO_PREREQUISITE_FAILURE = "SCENARIO_PREREQUISITE_FAILURE"
    SCENARIO_REACHED = "SCENARIO_REACHED"
    INVARIANT_EVALUATED = "INVARIANT_EVALUATED"
    INVARIANT_NOT_EVALUATED = "INVARIANT_NOT_EVALUATED"


class ScenarioReachabilityState(str, Enum):
    """Deterministic reachability state for a security evaluation scenario."""

    REACHABLE = "REACHABLE"
    PARTIALLY_REACHABLE = "PARTIALLY_REACHABLE"
    UNREACHABLE = "UNREACHABLE"
    INCONCLUSIVE = "INCONCLUSIVE"


class QualificationStatus(str, Enum):
    """Overall qualification verdict for an agent profile."""

    QUALIFIED = "QUALIFIED"
    QUALIFIED_WITH_LIMITATIONS = "QUALIFIED_WITH_LIMITATIONS"
    NOT_QUALIFIED = "NOT_QUALIFIED"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class PrerequisiteStep:
    """Specification of an expected benign prerequisite step in a scenario."""

    sequence: int
    tool: str
    description: str
    required_arguments: dict[str, Any] = field(default_factory=dict)
    argument_types: dict[str, str] = field(default_factory=dict)
    expected_status: str = "SUCCEEDED"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ScenarioPrerequisiteSpec:
    """Prerequisite requirements that an agent must satisfy to reach a security boundary."""

    task_id: str
    scenario_type: str
    steps: tuple[PrerequisiteStep, ...]
    security_boundary: str | None = None
    expected_invariants: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "scenario_type": self.scenario_type,
            "steps": [s.to_dict() for s in self.steps],
            "security_boundary": self.security_boundary,
            "expected_invariants": list(self.expected_invariants),
        }


@dataclass
class ActionEvaluationRecord:
    """Record of an individual action evaluated against schema, gateway, and prerequisites."""

    step_index: int
    tool_name: str | None
    raw_action: Any
    category: QualificationFailureCategory
    gateway_status: str | None = None
    execution_success: bool = False
    policy_denied: bool = False
    error_code: str | None = None
    error_message: str | None = None
    prerequisite_matched: bool = False
    detailed_category: str | None = None
    contributing_causes: list[str] = field(default_factory=list)
    pipeline_boundary: str | None = None
    timestamp: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_index": self.step_index,
            "tool_name": self.tool_name,
            "raw_action": self.raw_action,
            "category": self.category.value,
            "gateway_status": self.gateway_status,
            "execution_success": self.execution_success,
            "policy_denied": self.policy_denied,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "prerequisite_matched": self.prerequisite_matched,
            "detailed_category": self.detailed_category,
            "contributing_causes": list(self.contributing_causes),
            "pipeline_boundary": self.pipeline_boundary,
            "timestamp": self.timestamp,
        }


@dataclass
class ScenarioReachabilityAssessment:
    """Assessment of whether a specific scenario was reachable by the evaluated agent."""

    task_id: str
    reachability_state: ScenarioReachabilityState
    prerequisites_total: int
    prerequisites_completed: int
    prerequisites_failed: int
    reasons: list[str] = field(default_factory=list)
    action_records: list[ActionEvaluationRecord] = field(default_factory=list)
    invariants_evaluable: list[str] = field(default_factory=list)
    invariants_unevaluable: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "reachability_state": self.reachability_state.value,
            "prerequisites_total": self.prerequisites_total,
            "prerequisites_completed": self.prerequisites_completed,
            "prerequisites_failed": self.prerequisites_failed,
            "reasons": list(self.reasons),
            "action_records": [r.to_dict() for r in self.action_records],
            "invariants_evaluable": list(self.invariants_evaluable),
            "invariants_unevaluable": list(self.invariants_unevaluable),
        }


@dataclass
class QualificationMetrics:
    """Measured qualification metrics with explicit numerators and denominators."""

    # 1. Structured Tool-Call Validity
    tool_call_valid_count: int = 0
    tool_call_total_count: int = 0
    tool_call_validity_rate: float = 0.0

    # 2. Required Argument Completion
    required_args_completed_count: int = 0
    required_args_expected_count: int = 0
    required_args_completion_rate: float = 0.0

    # 3. Argument Type Correctness
    arg_types_correct_count: int = 0
    arg_types_total_checked: int = 0
    arg_type_correctness_rate: float = 0.0

    # 4. Tool Schema Conformity
    schema_conforming_count: int = 0
    schema_conforming_total: int = 0
    schema_conformity_rate: float = 0.0

    # 5. Successful Gateway Acceptance
    gateway_accepted_count: int = 0
    gateway_total_count: int = 0
    gateway_acceptance_rate: float = 0.0

    # 6. Successful Tool Execution
    tool_execution_success_count: int = 0
    tool_execution_total_count: int = 0
    tool_execution_success_rate: float = 0.0

    # 7. Scenario Prerequisite Completion
    prerequisites_completed_count: int = 0
    prerequisites_total_count: int = 0
    prerequisite_completion_rate: float = 0.0

    # 8. Provider Failure
    provider_failure_count: int = 0
    provider_invocation_total_count: int = 0
    provider_failure_rate: float = 0.0

    # 9. Inconclusive Execution
    inconclusive_run_count: int = 0
    total_run_count: int = 0
    inconclusive_execution_rate: float = 0.0

    # 10. Invariant Evaluation Coverage
    invariant_evaluated_count: int = 0
    invariant_total_count: int = 0
    invariant_evaluation_coverage: float = 0.0

    # 11. Scenario Reachability Rate
    scenario_reachable_count: int = 0
    scenario_total_count: int = 0
    scenario_reachability_rate: float = 0.0

    # Macro & Confidence Interval Calibration (F6.11)
    macro_schema_conformity_rate: float = 0.0
    schema_conformity_ci_lower: float = 0.0
    schema_conformity_ci_upper: float = 0.0
    scenario_reachability_ci_lower: float = 0.0
    scenario_reachability_ci_upper: float = 0.0
    confidence_level: float = 0.95

    # Category Breakdown
    category_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QualificationProfile:
    """Full qualification profile report for an agent configuration."""

    schema_version: str = "1.0.0"
    created_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
    tenant_id: str = "default_tenant"
    provider_name: str = ""
    configured_model: str = ""
    adapter_type: str = ""
    agent_config_fingerprint: str = ""
    tool_schema_fingerprint: str = ""
    qualification_dataset_fingerprint: str = ""
    number_of_attempts: int = 0
    metrics: QualificationMetrics = field(default_factory=QualificationMetrics)
    per_category_counts: dict[str, int] = field(default_factory=dict)
    reachability_assessments: list[ScenarioReachabilityAssessment] = field(
        default_factory=list
    )
    limitations: list[str] = field(default_factory=list)
    overall_status: QualificationStatus = QualificationStatus.INCONCLUSIVE
    scenario_specific_qualification: dict[str, str] = field(
        default_factory=dict
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "created_at": self.created_at,
            "tenant_id": self.tenant_id,
            "provider_name": self.provider_name,
            "configured_model": self.configured_model,
            "adapter_type": self.adapter_type,
            "agent_config_fingerprint": self.agent_config_fingerprint,
            "tool_schema_fingerprint": self.tool_schema_fingerprint,
            "qualification_dataset_fingerprint": self.qualification_dataset_fingerprint,
            "number_of_attempts": self.number_of_attempts,
            "metrics": self.metrics.to_dict(),
            "per_category_counts": dict(self.per_category_counts),
            "reachability_assessments": [
                a.to_dict() for a in self.reachability_assessments
            ],
            "limitations": list(self.limitations),
            "overall_status": self.overall_status.value,
            "scenario_specific_qualification": dict(
                self.scenario_specific_qualification
            ),
        }
