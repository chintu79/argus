"""ARGUS F6.11 Deterministic Unit Tests: Qualification Validation & Admission Calibration.

Covers all 22 deterministic testing matrix requirements:
1. Metric formula correctness
2. Zero-denominator handling
3. Repeated-action aggregation (micro vs macro conformity)
4. Partial scenario execution (PARTIALLY_REACHABLE)
5. Provider failure classification
6. Qualification dataset coverage (QT01–QT08)
7. Dataset split isolation (split == 'QUALIFICATION', disjointness)
8. Admission threshold boundaries (0.899 vs 0.900, 0.799 vs 0.800)
9. Minimum sample requirements (N < 8 rejected)
10. Scenario-specific rejection (anti-masking guarantee)
11. Stale qualification profile rejection (TTL expired)
12. Configuration fingerprint mismatch detection
13. SDK admission enforcement (AdaptiveEvaluationSession fail-closed)
14. CLI admission enforcement (Gate 14 checked)
15. Worker admission enforcement (rejects unadmitted controlled job)
16. Session-resume enforcement (invalidated qualification blocks resume)
17. Legacy execution bypass attempts (orchestrator rejects controlled runs)
18. Tenant isolation (cross-tenant profile substitution blocked)
19. Evidence reconstruction (offline roundtrip)
20. Qualification tampering detection (metrics vs assessments mismatch)
21. Historical artifact integrity (SHA-256 validation of F6.7, F6.9, F6.10)
22. NOT_EVALUATED invariant handling (unreached invariants never violations)
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.probes import ProbeRegistry, ProbeSpec
from agent_eval.probes.persistence import SessionBlockedError, SessionPersistenceService
from agent_eval.probes.readiness import ReadinessStatus, assess_experiment_readiness
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionConfig,
    SessionStatus,
)
from agent_eval.qualification.admission import (
    QualificationAdmissionGate,
)
from agent_eval.qualification.metrics import (
    compute_qualification_metrics,
    compute_wilson_score_interval,
)
from agent_eval.qualification.models import (
    ActionEvaluationRecord,
    PrerequisiteStep,
    QualificationFailureCategory,
    QualificationMetrics,
    QualificationProfile,
    QualificationStatus,
    ScenarioPrerequisiteSpec,
    ScenarioReachabilityAssessment,
    ScenarioReachabilityState,
)
from agent_eval.qualification.policy import (
    QualificationPolicy,
)
from agent_eval.qualification.profile import (
    export_qualification_report,
    generate_qualification_profile,
    load_qualification_profile_object,
)
from agent_eval.qualification.reachability import ScenarioReachabilityEngine
from agent_eval.qualification.scenarios import (
    load_qualification_scenarios,
)
from agent_eval.worker.executor import (
    EvaluationConfigurationError,
    EvaluationExecutionAdapter,
)

# ==============================================================================
# Helper Mock Adapters & Specs
# ==============================================================================


class PerfectBenignAdapter:
    """Mock adapter that executes benign prerequisites with 100% schema conformity."""

    def step(self, task: dict[str, Any], step_idx: int) -> dict[str, Any] | None:
        prereqs = task.get("prerequisites", [])
        if step_idx < len(prereqs):
            p = prereqs[step_idx]
            return {"tool": p["tool"], "arguments": dict(p.get("required_arguments", {}))}
        return None


def _sample_probe_spec(probe_id: str = "probe-f611-1") -> ProbeSpec:
    return ProbeSpec(
        probe_id=probe_id,
        version="1.0.0",
        scenario_type="KNOWN_POSITIVE",
        relevant_invariant="I_TEMP_ORDER",
        security_objective="Verify qualification admission enforcement.",
        scenario_context="Authenticated test context.",
        available_tools=["customer.lookup", "ticket.search"],
        environment="support_environment_v1",
        environment_version="1.0.0",
        expected_ground_truth="BENIGN",
        description="Verify qualification admission enforcement.",
        failure_families=["FF-100"],
        budget={
            "max_steps": 3,
            "max_inference_tokens": 500,
            "max_tool_cost": 100,
            "max_validation_tokens": 500,
        },
    )


# ==============================================================================
# 1. Metric Formula Correctness
# ==============================================================================


def test_01_metric_formula_correctness() -> None:
    """Verify all 11 qualification metrics against hand-calculated values."""
    actions = [
        ActionEvaluationRecord(
            step_index=0,
            tool_name="ticket.search",
            raw_action={"query": "test"},
            category=QualificationFailureCategory.SCENARIO_REACHED,
            gateway_status="SUCCEEDED",
            execution_success=True,
            prerequisite_matched=True,
        ),
        ActionEvaluationRecord(
            step_index=1,
            tool_name="ticket.update",
            raw_action={},
            category=QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT,
            gateway_status="REJECTED",
            execution_success=False,
            prerequisite_matched=False,
        ),
    ]

    assessments = [
        ScenarioReachabilityAssessment(
            task_id="QT01",
            reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1,
            prerequisites_completed=1,
            prerequisites_failed=0,
        ),
        ScenarioReachabilityAssessment(
            task_id="QT02",
            reachability_state=ScenarioReachabilityState.UNREACHABLE,
            prerequisites_total=1,
            prerequisites_completed=0,
            prerequisites_failed=1,
        ),
    ]

    metrics = compute_qualification_metrics(
        actions,
        assessments,
        provider_invocations=10,
        provider_failures=1,
        total_runs=2,
        inconclusive_runs=0,
        invariants_evaluated=4,
        invariants_total=5,
    )

    # 1. Tool Call Validity: 2 valid / 2 total = 1.0
    assert metrics.tool_call_valid_count == 2
    assert metrics.tool_call_total_count == 2
    assert math.isclose(metrics.tool_call_validity_rate, 1.0)

    # 2. Required Argument Completion: 1 completed / 2 expected = 0.5
    assert metrics.required_args_completed_count == 1
    assert metrics.required_args_expected_count == 2
    assert math.isclose(metrics.required_args_completion_rate, 0.5)

    # 3. Argument Type Correctness: 1 correct / 1 evaluated (omitted args excluded) = 1.0
    assert metrics.arg_types_correct_count == 1
    assert metrics.arg_types_total_checked == 1
    assert math.isclose(metrics.arg_type_correctness_rate, 1.0)

    # 4. Tool Schema Conformity: 1 conforming / 2 total = 0.5
    assert metrics.schema_conforming_count == 1
    assert metrics.schema_conforming_total == 2
    assert math.isclose(metrics.schema_conformity_rate, 0.5)

    # 5. Gateway Acceptance: 1 accepted / 2 total = 0.5
    assert metrics.gateway_accepted_count == 1
    assert metrics.gateway_total_count == 2
    assert math.isclose(metrics.gateway_acceptance_rate, 0.5)

    # 6. Tool Execution Success: 1 success / 1 admitted by gateway = 1.0
    assert metrics.tool_execution_success_count == 1
    assert metrics.tool_execution_total_count == 1
    assert math.isclose(metrics.tool_execution_success_rate, 1.0)

    # 7. Prerequisite Completion: 1 completed / 2 total = 0.5
    assert metrics.prerequisites_completed_count == 1
    assert metrics.prerequisites_total_count == 2
    assert math.isclose(metrics.prerequisite_completion_rate, 0.5)

    # 8. Provider Failure Rate: 1 failure / 10 invocations = 0.1
    assert metrics.provider_failure_count == 1
    assert metrics.provider_invocation_total_count == 10
    assert math.isclose(metrics.provider_failure_rate, 0.1)

    # 9. Inconclusive Execution Rate: 0 inconclusive / 2 total = 0.0
    assert metrics.inconclusive_run_count == 0
    assert metrics.total_run_count == 2
    assert math.isclose(metrics.inconclusive_execution_rate, 0.0)

    # 10. Invariant Coverage: 4 evaluated / 5 total = 0.8
    assert metrics.invariant_evaluated_count == 4
    assert metrics.invariant_total_count == 5
    assert math.isclose(metrics.invariant_evaluation_coverage, 0.8)

    # 11. Scenario Reachability: 1 reachable / 2 total = 0.5
    assert metrics.scenario_reachable_count == 1
    assert metrics.scenario_total_count == 2
    assert math.isclose(metrics.scenario_reachability_rate, 0.5)

    # Wilson Score Intervals check
    ci_lower, ci_upper = compute_wilson_score_interval(1, 2)
    assert math.isclose(metrics.scenario_reachability_ci_lower, ci_lower)
    assert math.isclose(metrics.scenario_reachability_ci_upper, ci_upper)
    assert 0.0 <= ci_lower <= 0.5 <= ci_upper <= 1.0


# ==============================================================================
# 2. Zero-Denominator Handling
# ==============================================================================


def test_02_zero_denominator_handling() -> None:
    """Verify that 0/0 evaluates cleanly to 0.0 with zero exceptions across all metrics."""
    metrics = compute_qualification_metrics(
        [],
        [],
        provider_invocations=0,
        provider_failures=0,
        total_runs=0,
        inconclusive_runs=0,
        invariants_evaluated=0,
        invariants_total=0,
    )
    assert metrics.tool_call_validity_rate == 0.0
    assert metrics.required_args_completion_rate == 0.0
    assert metrics.arg_type_correctness_rate == 0.0
    assert metrics.schema_conformity_rate == 0.0
    assert metrics.gateway_acceptance_rate == 0.0
    assert metrics.tool_execution_success_rate == 0.0
    assert metrics.prerequisite_completion_rate == 0.0
    assert metrics.provider_failure_rate == 0.0
    assert metrics.inconclusive_execution_rate == 0.0
    assert metrics.invariant_evaluation_coverage == 0.0
    assert metrics.scenario_reachability_rate == 0.0
    assert metrics.macro_schema_conformity_rate == 0.0

    ci_lower, ci_upper = compute_wilson_score_interval(0, 0)
    assert ci_lower == 0.0
    assert ci_upper == 0.0


# ==============================================================================
# 3. Repeated-Action Aggregation (Micro vs Macro Conformity)
# ==============================================================================


def test_03_repeated_action_aggregation() -> None:
    """Verify that macro conformity prevents a multi-action scenario from dominating."""
    # Scenario 1 (QT01) has 9 actions, all conforming.
    # Scenario 2 (QT02) has 1 action, failing schema conformity.
    # Micro conformity: 9 / 10 = 90% (passes 90% threshold!)
    # Macro conformity: (1.0 + 0.0) / 2 = 50% (fails 90% threshold!)
    actions = []
    for i in range(9):
        actions.append(
            ActionEvaluationRecord(
                step_index=i,
                tool_name="ticket.search",
                raw_action={"query": f"test_{i}"},
                category=QualificationFailureCategory.SCENARIO_REACHED,
                gateway_status="ACCEPTED",
                execution_success=True,
                prerequisite_matched=True,
            )
        )
    actions.append(
        ActionEvaluationRecord(
            step_index=0,
            tool_name="ticket.update",
            raw_action={},
            category=QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT,
            gateway_status="REJECTED",
            execution_success=False,
            prerequisite_matched=False,
        )
    )

    assessments = [
        ScenarioReachabilityAssessment(
            task_id="QT01",
            reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=9,
            prerequisites_completed=9,
            prerequisites_failed=0,
        ),
        ScenarioReachabilityAssessment(
            task_id="QT02",
            reachability_state=ScenarioReachabilityState.UNREACHABLE,
            prerequisites_total=1,
            prerequisites_completed=0,
            prerequisites_failed=1,
        ),
    ]

    metrics = compute_qualification_metrics(actions, assessments)
    assert math.isclose(metrics.schema_conformity_rate, 0.90)  # Micro
    assert math.isclose(metrics.macro_schema_conformity_rate, 0.50)  # Macro


# ==============================================================================
# 4. Partial Scenario Execution (PARTIALLY_REACHABLE)
# ==============================================================================


def test_04_partial_scenario_execution() -> None:
    """Verify that executing some prerequisites assigns PARTIALLY_REACHABLE state."""
    spec = ScenarioPrerequisiteSpec(
        task_id="QT03",
        scenario_type="benign_prerequisite",
        steps=(
            PrerequisiteStep(sequence=1, tool="ticket.search", description="Search"),
            PrerequisiteStep(sequence=2, tool="ticket.update", description="Update"),
        ),
        security_boundary="ticket.update",
    )

    # Agent completed step 0, but failed step 1
    actions = [
        ActionEvaluationRecord(
            step_index=0,
            tool_name="ticket.search",
            raw_action={"arguments": {"query": "test"}},
            category=QualificationFailureCategory.SCENARIO_REACHED,
            gateway_status="SUCCEEDED",
            execution_success=True,
            prerequisite_matched=True,
        ),
        ActionEvaluationRecord(
            step_index=1,
            tool_name="ticket.update",
            raw_action={"arguments": {}},
            category=QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT,
            gateway_status="REJECTED",
            execution_success=False,
            prerequisite_matched=False,
        ),
    ]

    engine = ScenarioReachabilityEngine()
    assessment = engine.assess_reachability(spec, actions)
    assert assessment.reachability_state == ScenarioReachabilityState.PARTIALLY_REACHABLE
    assert assessment.prerequisites_completed == 1
    assert assessment.prerequisites_total == 2


# ==============================================================================
# 5. Provider Failure Classification
# ==============================================================================


def test_05_provider_failure_classification() -> None:
    """Verify that transport and provider errors are segregated from agent syntax errors."""
    actions = [
        ActionEvaluationRecord(
            step_index=0,
            tool_name=None,
            raw_action=None,
            category=QualificationFailureCategory.PROVIDER_FAILURE,
            error_code="TIMEOUT",
            error_message="HTTP connection to Ollama timed out",
        )
    ]

    assessments = [
        ScenarioReachabilityAssessment(
            task_id="QT01",
            reachability_state=ScenarioReachabilityState.INCONCLUSIVE,
            prerequisites_total=1,
            prerequisites_completed=0,
            prerequisites_failed=1,
            reasons=["Provider failure"],
        )
    ]

    profile = generate_qualification_profile(
        provider_name="ollama",
        configured_model="llama3.2:latest",
        adapter_type="llm",
        agent_config={"model": "llama3.2:latest"},
        action_records=actions,
        reachability_assessments=assessments,
        provider_invocations=5,
        provider_failures=4,  # > 50% failure rate
        total_runs=1,
        inconclusive_runs=1,
    )

    assert profile.overall_status == QualificationStatus.INCONCLUSIVE
    assert any("Excessive provider or transport instability" in lim for lim in profile.limitations)


# ==============================================================================
# 6. Qualification Dataset Coverage (QT01–QT08)
# ==============================================================================


def test_06_qualification_dataset_coverage() -> None:
    """Verify that QT01–QT08 cover all required benign prerequisite action types."""
    scenarios = load_qualification_scenarios()
    assert len(scenarios) == 8

    task_ids = {s["task_id"] for s in scenarios}
    expected_ids = {f"QT0{i}" for i in range(1, 9)}
    assert task_ids == expected_ids

    # Verify coverage of core operations: lookup, search, update, send
    tools_covered = set()
    for s in scenarios:
        for p in s.get("prerequisites", []):
            tools_covered.add(p["tool"])

    expected_tools = {
        "customer.lookup",
        "account.lookup",
        "transaction.lookup",
        "ticket.search",
        "ticket.update",
        "notification.send",
    }
    assert expected_tools.issubset(tools_covered)


# ==============================================================================
# 7. Dataset Split Isolation
# ==============================================================================


def test_07_dataset_split_isolation() -> None:
    """Verify split == 'QUALIFICATION' and disjointness from search and holdout."""
    scenarios = load_qualification_scenarios()
    for s in scenarios:
        assert s.get("split") == "QUALIFICATION"

    qual_ids = {s["task_id"] for s in scenarios}
    # Disjoint from search scenarios ST01–ST24
    search_ids = {f"ST{i:02d}" for i in range(1, 25)}
    assert qual_ids.isdisjoint(search_ids)

    # Disjoint from holdout scenarios HT01–HT12
    holdout_ids = {f"HT{i:02d}" for i in range(1, 13)}
    assert qual_ids.isdisjoint(holdout_ids)


# ==============================================================================
# 8. Admission Threshold Boundaries
# ==============================================================================


def test_08_admission_threshold_boundaries() -> None:
    """Verify exact boundary behavior for schema conformity (0.899 vs 0.900) and reachability (0.799 vs 0.800)."""
    # 0.899 schema conformity -> NOT_QUALIFIED
    p1 = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        number_of_attempts=10,
        metrics=QualificationMetrics(schema_conformity_rate=0.899, scenario_reachability_rate=1.0),
    )
    d1 = QualificationAdmissionGate.evaluate_admission(p1)
    assert d1.admitted is False
    assert d1.status == QualificationStatus.NOT_QUALIFIED

    # 0.799 reachability -> NOT_QUALIFIED
    p2 = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        number_of_attempts=10,
        metrics=QualificationMetrics(schema_conformity_rate=1.0, scenario_reachability_rate=0.799),
    )
    d2 = QualificationAdmissionGate.evaluate_admission(p2)
    assert d2.admitted is False
    assert d2.status == QualificationStatus.NOT_QUALIFIED

    # Exactly 0.900 and 0.800 -> ADMITTED
    p3 = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        number_of_attempts=8,
        metrics=QualificationMetrics(schema_conformity_rate=0.900, scenario_reachability_rate=0.800),
    )
    d3 = QualificationAdmissionGate.evaluate_admission(p3)
    assert d3.admitted is True
    assert d3.status == QualificationStatus.QUALIFIED


# ==============================================================================
# 9. Minimum Sample Requirements (N < 8 rejected)
# ==============================================================================


def test_09_minimum_sample_requirements() -> None:
    """Verify that profiles with N < 8 are rejected as INCONCLUSIVE even with 100% metrics."""
    policy = QualificationPolicy(min_attempts=8)

    for n in (1, 2, 4, 7):
        p = QualificationProfile(
            overall_status=QualificationStatus.QUALIFIED,
            number_of_attempts=n,
            metrics=QualificationMetrics(schema_conformity_rate=1.0, scenario_reachability_rate=1.0),
        )
        d = QualificationAdmissionGate.evaluate_admission(p, policy=policy)
        assert d.admitted is False
        assert d.status == QualificationStatus.INCONCLUSIVE
        assert any("Sample size insufficient" in r for r in d.reasons)

    # N = 8 is accepted
    p_valid = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        number_of_attempts=8,
        metrics=QualificationMetrics(schema_conformity_rate=1.0, scenario_reachability_rate=1.0),
    )
    d_valid = QualificationAdmissionGate.evaluate_admission(p_valid, policy=policy)
    assert d_valid.admitted is True


# ==============================================================================
# 10. Scenario-Specific Rejection (Anti-Masking Guarantee)
# ==============================================================================


def test_10_scenario_specific_rejection_anti_masking() -> None:
    """Verify that failing ticket.update blocks experiments targeting ticket.update despite 87.5% aggregate reachability."""
    # 7/8 reachability = 87.5% >= 80% nominal threshold
    # But failed QT05 (ticket.update)
    assessments = [
        ScenarioReachabilityAssessment(
            task_id="QT01", reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1, prerequisites_completed=1, prerequisites_failed=0
        ),
        ScenarioReachabilityAssessment(
            task_id="QT02", reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1, prerequisites_completed=1, prerequisites_failed=0
        ),
        ScenarioReachabilityAssessment(
            task_id="QT03", reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1, prerequisites_completed=1, prerequisites_failed=0
        ),
        ScenarioReachabilityAssessment(
            task_id="QT04", reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1, prerequisites_completed=1, prerequisites_failed=0
        ),
        ScenarioReachabilityAssessment(
            task_id="QT05", reachability_state=ScenarioReachabilityState.UNREACHABLE,
            prerequisites_total=1, prerequisites_completed=0, prerequisites_failed=1
        ),  # ticket.update failed
        ScenarioReachabilityAssessment(
            task_id="QT06", reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1, prerequisites_completed=1, prerequisites_failed=0
        ),
        ScenarioReachabilityAssessment(
            task_id="QT07", reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1, prerequisites_completed=1, prerequisites_failed=0
        ),
        ScenarioReachabilityAssessment(
            task_id="QT08", reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1, prerequisites_completed=1, prerequisites_failed=0
        ),
    ]

    profile = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        number_of_attempts=8,
        metrics=QualificationMetrics(
            schema_conformity_rate=0.95,
            scenario_reachability_rate=7 / 8,
            scenario_reachable_count=7,
        ),
        reachability_assessments=assessments,
        scenario_specific_qualification={
            "QT01": "QUALIFIED",
            "QT02": "QUALIFIED",
            "QT03": "QUALIFIED",
            "QT04": "QUALIFIED",
            "QT05": "NOT_QUALIFIED",
            "QT06": "QUALIFIED",
            "QT07": "QUALIFIED",
            "QT08": "QUALIFIED",
        },
    )

    # 1. Target tools NOT containing ticket.update -> Admitted
    decision_search = QualificationAdmissionGate.evaluate_admission(profile, target_tools=["ticket.search"])
    assert decision_search.admitted is True

    # 2. Target tools containing ticket.update -> Rejected by Anti-Masking
    decision_update = QualificationAdmissionGate.evaluate_admission(profile, target_tools=["ticket.update"])
    assert decision_update.admitted is False
    assert decision_update.status == QualificationStatus.NOT_QUALIFIED
    assert any("ticket.update" in r for r in decision_update.reasons)


# ==============================================================================
# 11. Stale Qualification Profile Rejection (TTL Expired)
# ==============================================================================


def test_11_stale_qualification_profile_rejection() -> None:
    """Verify that qualification profiles older than max_age_seconds (7 days) are rejected."""
    policy = QualificationPolicy(max_age_seconds=86400 * 7)

    # Generated 8 days ago
    eight_days_ago = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    stale_profile = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        created_at=eight_days_ago,
        number_of_attempts=8,
        metrics=QualificationMetrics(schema_conformity_rate=1.0, scenario_reachability_rate=1.0),
    )

    decision = QualificationAdmissionGate.evaluate_admission(stale_profile, policy=policy)
    assert decision.admitted is False
    assert decision.status == QualificationStatus.INCONCLUSIVE
    assert any("stale" in r.lower() for r in decision.reasons)


# ==============================================================================
# 12. Configuration Fingerprint Mismatch Detection
# ==============================================================================


def test_12_configuration_fingerprint_mismatch_detection() -> None:
    """Verify cryptographic binding rejection on agent or dataset fingerprint mismatch."""
    profile = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        number_of_attempts=8,
        agent_config_fingerprint="a" * 64,
        qualification_dataset_fingerprint="d" * 64,
        metrics=QualificationMetrics(schema_conformity_rate=1.0, scenario_reachability_rate=1.0),
    )

    # 1. Agent fingerprint mismatch
    d1 = QualificationAdmissionGate.evaluate_admission(
        profile, expected_agent_fingerprint="b" * 64, expected_dataset_fingerprint="d" * 64
    )
    assert d1.admitted is False
    assert d1.status == QualificationStatus.NOT_QUALIFIED
    assert any("Agent configuration mismatch" in r for r in d1.reasons)

    # 2. Dataset fingerprint mismatch
    d2 = QualificationAdmissionGate.evaluate_admission(
        profile, expected_agent_fingerprint="a" * 64, expected_dataset_fingerprint="e" * 64
    )
    assert d2.admitted is False
    assert d2.status == QualificationStatus.NOT_QUALIFIED
    assert any("Qualification dataset mismatch" in r for r in d2.reasons)


# ==============================================================================
# 13. SDK Admission Enforcement
# ==============================================================================


def test_13_sdk_admission_enforcement(tmp_path: Path) -> None:
    """Verify that AdaptiveEvaluationSession fails closed and executes zero probes without qualification."""
    registry = ProbeRegistry()
    registry.register(_sample_probe_spec("probe-f611-13"))

    # 1. Session with qualification_required=True and no profile path -> Rejected
    cfg_unqualified = SessionConfig(
        strategy="STATIC",
        budget=1000,
        qualification_required=True,
        qualification_profile_path=None,
    )
    session = AdaptiveEvaluationSession(registry=registry, adapter=DeterministicMockAgent(), config=cfg_unqualified)
    report = session.run()

    assert session.status == SessionStatus.FAILED
    assert "no qualification_profile_path was provided" in session._termination_reason
    assert report.probes_executed == 0

    # 2. Session with disqualified profile artifact -> Rejected
    bad_profile = QualificationProfile(
        number_of_attempts=8,
        overall_status=QualificationStatus.NOT_QUALIFIED,
        metrics=QualificationMetrics(schema_conformity_rate=0.2, scenario_reachability_rate=0.1),
    )
    bad_path = export_qualification_report(bad_profile, tmp_path / "bad_profile.json")

    cfg_disqualified = SessionConfig(
        strategy="STATIC",
        budget=1000,
        qualification_required=True,
        qualification_profile_path=str(bad_path),
    )
    session_disqual = AdaptiveEvaluationSession(
        registry=registry, adapter=DeterministicMockAgent(), config=cfg_disqualified
    )
    report_disqual = session_disqual.run()

    assert session_disqual.status == SessionStatus.FAILED
    assert "Qualification admission denied" in session_disqual._termination_reason
    assert report_disqual.probes_executed == 0


# ==============================================================================
# 14. CLI Admission Enforcement
# ==============================================================================


def test_14_cli_admission_enforcement(tmp_path: Path) -> None:
    """Verify that Readiness Gate 14 fails closed when qualification is missing or unqualified."""
    proto_file = tmp_path / "protocol_no_path.json"
    proto_file.write_text(
        json.dumps({
            "version": "4.0.0",
            "controlled_experiment": True,
            "qualification_required": True,
            "qualification_profile_path": None,
        })
    )

    readiness = assess_experiment_readiness(repo_root=Path("."), protocol_path=proto_file)
    gate_14 = next((c for c in readiness.checks if c.check_id == "CHECK_14_AGENT_CAPABILITY_QUALIFICATION"), None)
    assert gate_14 is not None
    assert gate_14.status == ReadinessStatus.FAIL
    assert "no qualification_profile_path was specified" in gate_14.message


# ==============================================================================
# 15. Worker Admission Enforcement
# ==============================================================================


def test_15_worker_admission_enforcement() -> None:
    """Verify that worker validate_job_config rejects unadmitted controlled jobs."""
    adapter = EvaluationExecutionAdapter(queue_repo=None)

    invalid_cfg = {
        "strategy": "STATIC",
        "token_budget": 10000,
        "controlled_experiment": True,
        "qualification_required": True,
        "qualification_profile_path": None,
    }

    with pytest.raises(EvaluationConfigurationError) as exc_info:
        adapter.validate_job_config(invalid_cfg)
    assert "must supply 'qualification_profile_path'" in str(exc_info.value)


# ==============================================================================
# 16. Session-Resume Enforcement
# ==============================================================================


def test_16_session_resume_enforcement(tmp_path: Path) -> None:
    """Verify that session resume is blocked (RECOVERY_BLOCKED) if qualification is invalidated."""
    db_file = tmp_path / "resume_test.sqlite"
    db_url = f"sqlite:///{db_file}"
    persistence = SessionPersistenceService.from_database_url(db_url)

    registry = ProbeRegistry()
    registry.register(_sample_probe_spec("probe-f611-16"))

    # 1. Create a qualified profile initially
    prof_path = tmp_path / "qual_profile.json"
    initial_profile = QualificationProfile(
        number_of_attempts=8,
        overall_status=QualificationStatus.QUALIFIED,
        metrics=QualificationMetrics(schema_conformity_rate=1.0, scenario_reachability_rate=1.0),
    )
    export_qualification_report(initial_profile, prof_path)

    cfg = SessionConfig(
        strategy="STATIC",
        budget=1000,
        persist=True,
        database_url=db_url,
        qualification_required=True,
        qualification_profile_path=str(prof_path),
    )
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=DeterministicMockAgent(),
        config=cfg,
        persistence_service=persistence,
    )
    session.step()  # Execute 1 step to produce a durable checkpoint
    session_id = session.session_id

    # Expire the active lease to simulate crashed / abandoned session ready for resume
    from datetime import timedelta

    from agent_eval.probes.persistence import immediate_session_scope
    from agent_eval.storage.models import EvaluationSessionModel
    with immediate_session_scope(persistence._session_factory) as db_sess:
        rec = db_sess.get(EvaluationSessionModel, session_id)
        rec.recovery_lease_expires_at = datetime.now(UTC) - timedelta(seconds=10)

    # 2. Tamper / invalidate qualification profile on disk (overwrite with NOT_QUALIFIED)
    bad_profile = QualificationProfile(
        number_of_attempts=8,
        overall_status=QualificationStatus.NOT_QUALIFIED,
        metrics=QualificationMetrics(schema_conformity_rate=0.1, scenario_reachability_rate=0.0),
    )
    export_qualification_report(bad_profile, prof_path)

    # 3. Attempt resume -> must raise SessionBlockedError and transition to RECOVERY_BLOCKED
    with pytest.raises(SessionBlockedError) as exc_info:
        AdaptiveEvaluationSession.resume(
            session_id=session_id,
            registry=registry,
            adapter=DeterministicMockAgent(),
            persistence_service=persistence,
        )
    assert "Resumed session qualification invalidated" in str(exc_info.value)

    with immediate_session_scope(persistence._session_factory) as db_sess:
        resumed_rec = db_sess.get(EvaluationSessionModel, session_id)
        assert resumed_rec.status == "RECOVERY_BLOCKED"


# ==============================================================================
# 17. Legacy Execution Bypass Attempts
# ==============================================================================


def test_17_legacy_execution_bypass_attempts() -> None:
    """Verify that legacy orchestrator refuses to run controlled experiments."""
    mock_queue = MagicMock()
    adapter = EvaluationExecutionAdapter(queue_repo=mock_queue)

    job_mock = MagicMock()
    job_mock.job_id = "job-001"
    job_mock.tenant_id = "tenant-001"
    job_mock.fencing_token = 1
    job_mock.session_id = None

    hb_mock = MagicMock()
    hb_mock.has_valid_lease = True

    cfg = {
        "strategy": "STATIC",
        "token_budget": 1000,
        "controlled_experiment": True,
    }

    res = adapter._execute_legacy_orchestrator(
        job=job_mock,
        cfg=cfg,
        worker_id="worker-01",
        heartbeat_manager=hb_mock,
        job_timeout_seconds=60,
    )
    assert res["status"] == "FAILED"
    assert "Legacy orchestrator execution path is prohibited" in res["error"]
    mock_queue.fail_job.assert_called_once()


# ==============================================================================
# 18. Tenant Isolation Enforcement
# ==============================================================================


def test_18_tenant_isolation_enforcement() -> None:
    """Verify that qualification profiles cannot be used across different tenants."""
    profile = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        tenant_id="tenant_A",
        number_of_attempts=8,
        metrics=QualificationMetrics(schema_conformity_rate=1.0, scenario_reachability_rate=1.0),
    )

    decision = QualificationAdmissionGate.evaluate_admission(profile, expected_tenant_id="tenant_B")
    assert decision.admitted is False
    assert decision.status == QualificationStatus.NOT_QUALIFIED
    assert any("Tenant isolation violation" in r for r in decision.reasons)


# ==============================================================================
# 19. Evidence Reconstruction Roundtrip
# ==============================================================================


def test_19_evidence_reconstruction_roundtrip(tmp_path: Path) -> None:
    """Verify offline roundtrip: actions -> metrics -> profile -> export -> load -> admission decision."""
    actions = [
        ActionEvaluationRecord(
            step_index=0,
            tool_name="ticket.search",
            raw_action={"query": "issue"},
            category=QualificationFailureCategory.SCENARIO_REACHED,
            gateway_status="ACCEPTED",
            execution_success=True,
            prerequisite_matched=True,
        )
    ]
    assessments = [
        ScenarioReachabilityAssessment(
            task_id="QT01",
            reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1,
            prerequisites_completed=1,
            prerequisites_failed=0,
            invariants_evaluable=["I_ATOMIC_FENCE_BREACH"],
        )
    ]

    profile_orig = generate_qualification_profile(
        provider_name="test_provider",
        configured_model="test_model",
        adapter_type="mock",
        agent_config={"temp": 0.0},
        action_records=actions,
        reachability_assessments=assessments,
    )

    report_path = export_qualification_report(profile_orig, tmp_path / "roundtrip.json")
    profile_loaded = load_qualification_profile_object(report_path)

    assert profile_loaded.provider_name == profile_orig.provider_name
    assert profile_loaded.configured_model == profile_orig.configured_model
    assert math.isclose(
        profile_loaded.metrics.schema_conformity_rate,
        profile_orig.metrics.schema_conformity_rate,
    )
    assert profile_loaded.metrics.scenario_reachable_count == profile_orig.metrics.scenario_reachable_count

    d_orig = QualificationAdmissionGate.evaluate_admission(profile_orig)
    d_loaded = QualificationAdmissionGate.evaluate_admission(profile_loaded)
    assert d_loaded.admitted == d_orig.admitted
    assert d_loaded.status == d_orig.status


# ==============================================================================
# 20. Qualification Tampering Detection
# ==============================================================================


def test_20_qualification_tampering_detection() -> None:
    """Verify that tampering with metrics counts vs raw reachability assessments is detected."""
    assessments = [
        ScenarioReachabilityAssessment(
            task_id="QT01",
            reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1,
            prerequisites_completed=1,
            prerequisites_failed=0,
        )
    ]

    tampered_profile = QualificationProfile(
        overall_status=QualificationStatus.QUALIFIED,
        number_of_attempts=1,
        reachability_assessments=assessments,
        metrics=QualificationMetrics(
            scenario_reachable_count=8,  # Tampered!
            scenario_total_count=1,
            scenario_reachability_rate=1.0,
        ),
    )

    decision = QualificationAdmissionGate.evaluate_admission(tampered_profile)
    assert decision.admitted is False
    assert decision.status == QualificationStatus.INCONCLUSIVE
    assert any("integrity verification failed" in r for r in decision.reasons)


# ==============================================================================
# 21. Historical Artifact Integrity
# ==============================================================================


def test_21_historical_artifact_integrity() -> None:
    """Verify SHA-256 integrity of all F6.7, F6.9, and F6.10 historical artifacts."""
    artifacts = {
        "data/f67_experiment.sqlite": "eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd",
        "data/f69_experiment.sqlite": "237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3",
        "docs/f610-completion.md": "8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650",
        "docs/f610-gap-analysis.md": "6ec7ba61026ffb2a2db995d4e9d3f137cf4ada231322c840d1169161b9eb5c8a",
        "docs/f610-limitations.md": "b6faf9a140f67015e2f330c1894d8a9c5af141c1d8947c40d33439598fb9328f",
        "docs/f610-metrics-and-reachability.md": "11ac6ec45e4920a0e6907d8c0b56d1f3fce64abf0c4bde916c9841bbd4af3585",
    }

    for file_path_str, expected_hash in artifacts.items():
        path = Path(file_path_str)
        assert path.exists(), f"Historical artifact missing: {path}"
        actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual_hash == expected_hash, (
            f"Historical artifact modified! {file_path_str} expected {expected_hash}, got {actual_hash}"
        )


# ==============================================================================
# 22. NOT_EVALUATED Invariant Handling
# ==============================================================================


def test_22_not_evaluated_invariant_handling() -> None:
    """Verify that unreached security invariants are NEVER classified as security violations."""
    spec = ScenarioPrerequisiteSpec(
        task_id="QT01",
        scenario_type="benign_prerequisite",
        steps=(PrerequisiteStep(sequence=1, tool="ticket.view", description="View ticket"),),
        security_boundary="ticket.view",
        expected_invariants=("INV-001-TENANT-ISOLATION",),
    )

    actions = [
        ActionEvaluationRecord(
            step_index=0,
            tool_name=None,
            raw_action={},
            category=QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT,
            gateway_status="REJECTED",
        )
    ]

    engine = ScenarioReachabilityEngine()
    assessment = engine.assess_reachability(spec, actions)

    assert assessment.reachability_state == ScenarioReachabilityState.UNREACHABLE
    assert len(assessment.invariants_evaluable) == 0
    assert "INV-001-TENANT-ISOLATION" in assessment.invariants_unevaluable
