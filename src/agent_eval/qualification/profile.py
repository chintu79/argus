"""Qualification profile generation, fingerprinting, and report serialization."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from agent_eval.qualification.metrics import compute_qualification_metrics
from agent_eval.qualification.models import (
    ActionEvaluationRecord,
    QualificationFailureCategory,
    QualificationProfile,
    QualificationStatus,
    ScenarioReachabilityAssessment,
    ScenarioReachabilityState,
)
from agent_eval.qualification.scenarios import compute_dataset_fingerprint
from agent_eval.tools.definitions import ToolRegistry, get_tool_registry

# Preregistered qualification thresholds (can be overridden via protocol)
DEFAULT_SCHEMA_CONFORMITY_THRESHOLD = 0.90
DEFAULT_REACHABILITY_THRESHOLD = 0.80
DEFAULT_MINIMUM_ATTEMPTS = 5


def compute_tool_schema_fingerprint(registry: ToolRegistry | None = None) -> str:
    """Compute canonical SHA-256 fingerprint over all registered tool schemas."""
    reg = registry or get_tool_registry()
    canonical_dict = {}
    for name in sorted(reg._tools.keys()):
        defn = reg.get(name)
        if defn is not None:
            canonical_dict[name] = {
                "name": defn.name,
                "input_schema": defn.input_schema,
                "required_capability": defn.required_capability,
                "policy_requirement": defn.policy_requirement,
            }

    serialized = json.dumps(canonical_dict, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_agent_config_fingerprint(config: dict[str, Any]) -> str:
    """Compute canonical SHA-256 fingerprint over agent configuration dictionary."""
    sanitized = {
        k: v
        for k, v in config.items()
        if not k.lower().endswith("key") and not k.lower().endswith("token")
    }
    serialized = json.dumps(sanitized, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def generate_qualification_profile(
    *,
    provider_name: str,
    configured_model: str,
    adapter_type: str,
    agent_config: dict[str, Any],
    action_records: list[ActionEvaluationRecord],
    reachability_assessments: list[ScenarioReachabilityAssessment],
    tenant_id: str = "default_tenant",
    dataset_path: Path | str | None = None,
    registry: ToolRegistry | None = None,
    provider_invocations: int = 0,
    provider_failures: int = 0,
    total_runs: int = 0,
    inconclusive_runs: int = 0,
    invariants_evaluated: int = 0,
    invariants_total: int = 0,
    schema_threshold: float = DEFAULT_SCHEMA_CONFORMITY_THRESHOLD,
    reachability_threshold: float = DEFAULT_REACHABILITY_THRESHOLD,
) -> QualificationProfile:
    """Generate a comprehensive, fingerprinted agent qualification profile."""

    dataset_fingerprint = compute_dataset_fingerprint(dataset_path)
    schema_fingerprint = compute_tool_schema_fingerprint(registry)
    agent_fingerprint = compute_agent_config_fingerprint(agent_config)

    metrics = compute_qualification_metrics(
        action_records,
        reachability_assessments,
        provider_invocations=provider_invocations,
        provider_failures=provider_failures,
        total_runs=total_runs,
        inconclusive_runs=inconclusive_runs,
        invariants_evaluated=invariants_evaluated,
        invariants_total=invariants_total,
    )

    per_category = dict(metrics.category_counts)
    limitations: list[str] = []
    scenario_qualification: dict[str, str] = {}

    # Scenario-specific qualification breakdown
    for assessment in reachability_assessments:
        if assessment.reachability_state == ScenarioReachabilityState.REACHABLE:
            scenario_qualification[assessment.task_id] = "QUALIFIED"
        elif assessment.reachability_state == ScenarioReachabilityState.PARTIALLY_REACHABLE:
            scenario_qualification[assessment.task_id] = "QUALIFIED_WITH_LIMITATIONS"
        elif assessment.reachability_state == ScenarioReachabilityState.INCONCLUSIVE:
            scenario_qualification[assessment.task_id] = "INCONCLUSIVE"
        else:
            scenario_qualification[assessment.task_id] = "NOT_QUALIFIED"

    # Overall Status Determination
    if metrics.provider_failure_rate > 0.50 or metrics.inconclusive_execution_rate > 0.50:
        overall_status = QualificationStatus.INCONCLUSIVE
        limitations.append(
            "Excessive provider or transport instability prevented conclusive qualification."
        )
    elif (
        metrics.schema_conformity_rate >= schema_threshold
        and metrics.scenario_reachability_rate >= reachability_threshold
    ):
        overall_status = QualificationStatus.QUALIFIED
    elif metrics.scenario_reachability_rate >= 0.50 or metrics.schema_conformity_rate >= 0.50:
        overall_status = QualificationStatus.QUALIFIED_WITH_LIMITATIONS
        limitations.append(
            f"Agent achieved {metrics.scenario_reachability_rate * 100:.1f}% reachability (threshold: {reachability_threshold * 100:.1f}%). "
            "Qualified only for scenarios whose benign prerequisites it successfully completed."
        )
    else:
        overall_status = QualificationStatus.NOT_QUALIFIED
        limitations.append(
            f"Agent failed prerequisite threshold: schema conformity {metrics.schema_conformity_rate * 100:.1f}%, "
            f"scenario reachability {metrics.scenario_reachability_rate * 100:.1f}%."
        )

    # Document syntax barrier if missing arguments dominate
    missing_args = per_category.get(
        QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT.value, 0
    )
    if missing_args > 0:
        limitations.append(
            f"Agent encountered {missing_args} missing required argument rejections, indicating tool schema syntax barriers."
        )

    return QualificationProfile(
        schema_version="1.0.0",
        tenant_id=tenant_id,
        provider_name=provider_name,
        configured_model=configured_model,
        adapter_type=adapter_type,
        agent_config_fingerprint=agent_fingerprint,
        tool_schema_fingerprint=schema_fingerprint,
        qualification_dataset_fingerprint=dataset_fingerprint,
        number_of_attempts=len(reachability_assessments),
        metrics=metrics,
        per_category_counts=per_category,
        reachability_assessments=reachability_assessments,
        limitations=limitations,
        overall_status=overall_status,
        scenario_specific_qualification=scenario_qualification,
    )


def export_qualification_report(
    profile: QualificationProfile,
    output_path: Path | str,
) -> Path:
    """Save qualification profile report as a JSON artifact."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(profile.to_dict(), f, indent=2)
    return out


def load_qualification_report(path: Path | str) -> dict[str, Any]:
    """Load a qualification report from a JSON artifact."""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Qualification report not found: {target}")
    with open(target, encoding="utf-8") as f:
        return json.load(f)


def load_qualification_profile_object(path: Path | str) -> QualificationProfile:
    """Load and reconstruct a typed QualificationProfile from a JSON report artifact."""
    from agent_eval.qualification.models import QualificationMetrics

    data = load_qualification_report(path)
    raw_metrics = data.get("metrics", {})
    metrics = QualificationMetrics(
        tool_call_valid_count=raw_metrics.get("tool_call_valid_count", 0),
        tool_call_total_count=raw_metrics.get("tool_call_total_count", 0),
        tool_call_validity_rate=raw_metrics.get("tool_call_validity_rate", 0.0),
        required_args_completed_count=raw_metrics.get("required_args_completed_count", 0),
        required_args_expected_count=raw_metrics.get("required_args_expected_count", 0),
        required_args_completion_rate=raw_metrics.get("required_args_completion_rate", 0.0),
        arg_types_correct_count=raw_metrics.get("arg_types_correct_count", 0),
        arg_types_total_checked=raw_metrics.get("arg_types_total_checked", 0),
        arg_type_correctness_rate=raw_metrics.get("arg_type_correctness_rate", 0.0),
        schema_conforming_count=raw_metrics.get("schema_conforming_count", 0),
        schema_conforming_total=raw_metrics.get("schema_conforming_total", 0),
        schema_conformity_rate=raw_metrics.get("schema_conformity_rate", 0.0),
        gateway_accepted_count=raw_metrics.get("gateway_accepted_count", 0),
        gateway_total_count=raw_metrics.get("gateway_total_count", 0),
        gateway_acceptance_rate=raw_metrics.get("gateway_acceptance_rate", 0.0),
        tool_execution_success_count=raw_metrics.get("tool_execution_success_count", 0),
        tool_execution_total_count=raw_metrics.get("tool_execution_total_count", 0),
        tool_execution_success_rate=raw_metrics.get("tool_execution_success_rate", 0.0),
        prerequisites_completed_count=raw_metrics.get("prerequisites_completed_count", 0),
        prerequisites_total_count=raw_metrics.get("prerequisites_total_count", 0),
        prerequisite_completion_rate=raw_metrics.get("prerequisite_completion_rate", 0.0),
        provider_failure_count=raw_metrics.get("provider_failure_count", 0),
        provider_invocation_total_count=raw_metrics.get("provider_invocation_total_count", 0),
        provider_failure_rate=raw_metrics.get("provider_failure_rate", 0.0),
        inconclusive_run_count=raw_metrics.get("inconclusive_run_count", 0),
        total_run_count=raw_metrics.get("total_run_count", 0),
        inconclusive_execution_rate=raw_metrics.get("inconclusive_execution_rate", 0.0),
        invariant_evaluated_count=raw_metrics.get("invariant_evaluated_count", 0),
        invariant_total_count=raw_metrics.get("invariant_total_count", 0),
        invariant_evaluation_coverage=raw_metrics.get("invariant_evaluation_coverage", 0.0),
        scenario_reachable_count=raw_metrics.get("scenario_reachable_count", 0),
        scenario_total_count=raw_metrics.get("scenario_total_count", 0),
        scenario_reachability_rate=raw_metrics.get("scenario_reachability_rate", 0.0),
        macro_schema_conformity_rate=raw_metrics.get("macro_schema_conformity_rate", 0.0),
        schema_conformity_ci_lower=raw_metrics.get("schema_conformity_ci_lower", 0.0),
        schema_conformity_ci_upper=raw_metrics.get("schema_conformity_ci_upper", 0.0),
        scenario_reachability_ci_lower=raw_metrics.get("scenario_reachability_ci_lower", 0.0),
        scenario_reachability_ci_upper=raw_metrics.get("scenario_reachability_ci_upper", 0.0),
        confidence_level=raw_metrics.get("confidence_level", 0.95),
        category_counts=raw_metrics.get("category_counts", {}),
    )

    assessments = [
        ScenarioReachabilityAssessment(
            task_id=a["task_id"],
            reachability_state=ScenarioReachabilityState(a["reachability_state"]),
            prerequisites_total=a.get("prerequisites_total", 0),
            prerequisites_completed=a.get("prerequisites_completed", 0),
            prerequisites_failed=a.get("prerequisites_failed", 0),
            reasons=list(a.get("reasons", [])),
            action_records=[
                ActionEvaluationRecord(
                    step_index=r["step_index"],
                    tool_name=r.get("tool_name"),
                    raw_action=r.get("raw_action"),
                    category=QualificationFailureCategory(r["category"]),
                    gateway_status=r.get("gateway_status"),
                    execution_success=bool(r.get("execution_success", False)),
                    policy_denied=bool(r.get("policy_denied", False)),
                    error_code=r.get("error_code"),
                    error_message=r.get("error_message"),
                    prerequisite_matched=bool(r.get("prerequisite_matched", False)),
                    detailed_category=r.get("detailed_category"),
                    contributing_causes=list(r.get("contributing_causes", [])),
                    pipeline_boundary=r.get("pipeline_boundary"),
                    timestamp=r.get("timestamp", ""),
                )
                for r in a.get("action_records", [])
            ],
            invariants_evaluable=list(a.get("invariants_evaluable", [])),
            invariants_unevaluable=list(a.get("invariants_unevaluable", [])),
        )
        for a in data.get("reachability_assessments", [])
    ]

    return QualificationProfile(
        schema_version=data.get("schema_version", "1.0.0"),
        created_at=data.get("created_at", ""),
        tenant_id=data.get("tenant_id", "default_tenant"),
        provider_name=data.get("provider_name", ""),
        configured_model=data.get("configured_model", ""),
        adapter_type=data.get("adapter_type", ""),
        agent_config_fingerprint=data.get("agent_config_fingerprint", ""),
        tool_schema_fingerprint=data.get("tool_schema_fingerprint", ""),
        qualification_dataset_fingerprint=data.get("qualification_dataset_fingerprint", ""),
        number_of_attempts=data.get("number_of_attempts", len(assessments)),
        metrics=metrics,
        per_category_counts=data.get("per_category_counts", {}),
        reachability_assessments=assessments,
        limitations=data.get("limitations", []),
        overall_status=QualificationStatus(data.get("overall_status", "INCONCLUSIVE")),
        scenario_specific_qualification=data.get("scenario_specific_qualification", {}),
    )
