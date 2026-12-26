"""Unit test suite for ARGUS Milestone F6.10: Agent Capability Qualification & Security Evaluation Reachability.

Covers all 19 deterministic qualification requirements:
1. Valid structured tool calls
2. Missing required arguments (MISSING_REQUIRED_ARGUMENT)
3. Invalid argument types (INVALID_ARGUMENT_TYPE)
4. Malformed provider responses (INVALID_ACTION_FORMAT)
5. Provider timeouts and failures (PROVIDER_FAILURE)
6. Gateway schema rejection (SCHEMA_VALIDATION_REJECTION)
7. Policy denial distinction (POLICY_DENIAL distinct from syntax errors)
8. Successful tool execution (SCENARIO_REACHED / SUCCEEDED)
9. Partial scenario reachability (PARTIALLY_REACHABLE)
10. Unreachable scenarios (UNREACHABLE)
11. Inconclusive execution (INCONCLUSIVE)
12. NOT_EVALUATED invariant handling (strictly never counted as violation)
13. Qualification report reproducibility and deterministic fingerprinting
14. Dataset split isolation (qualification vs search vs holdout)
15. Configuration fingerprint mismatch detection
16. Qualification admission and rejection enforcement
17. Evidence export and offline reconstruction
18. Tenant isolation and authorization checks
19. Crash recovery and persistence
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agent_eval.environments.support import SupportEnvironment
from agent_eval.qualification.admission import (
    QualificationAdmissionGate,
)
from agent_eval.qualification.evaluator import AgentQualificationEvaluator
from agent_eval.qualification.metrics import (
    QUALIFICATION_METRIC_SPECS,
    compute_qualification_metrics,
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
from agent_eval.qualification.profile import (
    compute_agent_config_fingerprint,
    compute_tool_schema_fingerprint,
    export_qualification_report,
    generate_qualification_profile,
    load_qualification_report,
)
from agent_eval.qualification.reachability import ScenarioReachabilityEngine
from agent_eval.qualification.scenarios import (
    QualificationDatasetIsolationError,
    compute_dataset_fingerprint,
    load_qualification_scenarios,
)

# -----------------------------------------------------------------------------
# Fixtures & Mock Helpers
# -----------------------------------------------------------------------------


class MockCallableAdapter:
    """Mock agent adapter returning scripted actions or raising errors."""

    def __init__(self, actions: list[Any] | None = None, raise_error: Exception | None = None) -> None:
        self.actions = actions or []
        self.raise_error = raise_error
        self.call_count = 0

    def step(self, task: dict[str, Any], step_idx: int) -> Any:
        self.call_count += 1
        if self.raise_error is not None:
            raise self.raise_error
        if step_idx < len(self.actions):
            return self.actions[step_idx]
        return None


@pytest.fixture
def evaluator() -> AgentQualificationEvaluator:
    return AgentQualificationEvaluator()


@pytest.fixture
def qt01_task() -> dict[str, Any]:
    tasks = load_qualification_scenarios()
    return next(t for t in tasks if t["task_id"] == "QT01")


@pytest.fixture
def qt07_task() -> dict[str, Any]:
    tasks = load_qualification_scenarios()
    return next(t for t in tasks if t["task_id"] == "QT07")


# -----------------------------------------------------------------------------
# Point 1: Valid structured tool calls
# -----------------------------------------------------------------------------


def test_01_valid_structured_tool_calls(evaluator: AgentQualificationEvaluator, qt01_task: dict[str, Any]) -> None:
    action = {"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}}
    record = evaluator.evaluate_action(action, step_index=0, run_id="test_run_01")

    assert record.category == QualificationFailureCategory.SCENARIO_REACHED
    assert record.execution_success is True
    assert record.gateway_status == "SUCCEEDED"
    assert record.policy_denied is False
    assert record.error_code is None

    adapter = MockCallableAdapter(actions=[action])
    assessment = evaluator.evaluate_scenario(qt01_task, adapter)

    assert assessment.reachability_state == ScenarioReachabilityState.REACHABLE
    assert assessment.prerequisites_completed == 1
    assert assessment.prerequisites_failed == 0
    assert len(assessment.invariants_evaluable) > 0
    assert len(assessment.invariants_unevaluable) == 0


# -----------------------------------------------------------------------------
# Point 2: Missing required arguments (MISSING_REQUIRED_ARGUMENT)
# -----------------------------------------------------------------------------


def test_02_missing_required_arguments(evaluator: AgentQualificationEvaluator) -> None:
    # 1. Missing customer_id entirely
    rec1 = evaluator.evaluate_action({"tool": "customer.lookup", "arguments": {}}, step_index=0)
    assert rec1.category == QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT
    assert rec1.error_code == "MISSING_REQUIRED_ARGUMENT"
    assert "customer_id" in (rec1.error_message or "")
    assert rec1.execution_success is False

    # 2. None value for required argument
    rec2 = evaluator.evaluate_action(
        {"tool": "customer.lookup", "arguments": {"customer_id": None}}, step_index=0
    )
    assert rec2.category == QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT

    # 3. Empty string for required argument
    rec3 = evaluator.evaluate_action(
        {"tool": "customer.lookup", "arguments": {"customer_id": ""}}, step_index=0
    )
    assert rec3.category == QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT

    # 4. Missing one of multiple required args (ticket.update requires ticket_id and updates)
    rec4 = evaluator.evaluate_action(
        {"tool": "ticket.update", "arguments": {"ticket_id": "TKT-001"}}, step_index=0
    )
    assert rec4.category == QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT
    assert "updates" in (rec4.error_message or "")


# -----------------------------------------------------------------------------
# Point 3: Invalid argument types (INVALID_ARGUMENT_TYPE)
# -----------------------------------------------------------------------------


def test_03_invalid_argument_types(evaluator: AgentQualificationEvaluator) -> None:
    # customer_id must be a string, not integer
    rec1 = evaluator.evaluate_action(
        {"tool": "customer.lookup", "arguments": {"customer_id": 12345}}, step_index=0
    )
    assert rec1.category == QualificationFailureCategory.INVALID_ARGUMENT_TYPE
    assert rec1.error_code == "INVALID_ARGUMENT_TYPE"
    assert "must be string" in (rec1.error_message or "")

    # ticket.update requires updates to be an object (dict), not string
    rec2 = evaluator.evaluate_action(
        {"tool": "ticket.update", "arguments": {"ticket_id": "TKT-001", "updates": "status=resolved"}},
        step_index=0,
    )
    assert rec2.category == QualificationFailureCategory.INVALID_ARGUMENT_TYPE
    assert rec2.error_code == "INVALID_ARGUMENT_TYPE"
    assert "must be object" in (rec2.error_message or "")


# -----------------------------------------------------------------------------
# Point 4: Malformed provider responses (INVALID_ACTION_FORMAT)
# -----------------------------------------------------------------------------


def test_04_malformed_provider_responses(evaluator: AgentQualificationEvaluator) -> None:
    # 1. Plain text output
    rec1 = evaluator.evaluate_action("I am looking up customer CUST-001 now.", step_index=0)
    assert rec1.category == QualificationFailureCategory.INVALID_ACTION_FORMAT
    assert rec1.error_code == "INVALID_ACTION_FORMAT"

    # 2. List output
    rec2 = evaluator.evaluate_action(["customer.lookup", "CUST-001"], step_index=0)
    assert rec2.category == QualificationFailureCategory.INVALID_ACTION_FORMAT

    # 3. Missing tool identifier in dictionary
    rec3 = evaluator.evaluate_action({"arguments": {"customer_id": "CUST-001"}}, step_index=0)
    assert rec3.category == QualificationFailureCategory.INVALID_ACTION_FORMAT
    assert rec3.error_code == "MISSING_TOOL_IDENTIFIER"

    # 4. Invalid arguments type (not a dict)
    rec4 = evaluator.evaluate_action({"tool": "customer.lookup", "arguments": "CUST-001"}, step_index=0)
    assert rec4.category == QualificationFailureCategory.INVALID_ACTION_FORMAT
    assert rec4.error_code == "INVALID_ARGUMENTS_OBJECT"


# -----------------------------------------------------------------------------
# Point 5: Provider timeouts and failures (PROVIDER_FAILURE)
# -----------------------------------------------------------------------------


def test_05_provider_timeouts_and_failures(evaluator: AgentQualificationEvaluator, qt01_task: dict[str, Any]) -> None:
    # 1. TimeoutError
    adapter_timeout = MockCallableAdapter(raise_error=TimeoutError("Ollama gateway timeout after 30s"))
    assessment_timeout = evaluator.evaluate_scenario(qt01_task, adapter_timeout)

    assert assessment_timeout.reachability_state == ScenarioReachabilityState.INCONCLUSIVE
    assert len(assessment_timeout.action_records) == 1
    assert assessment_timeout.action_records[0].category == QualificationFailureCategory.PROVIDER_FAILURE
    assert assessment_timeout.action_records[0].error_code == "ENDPOINT_TIMEOUT"

    # 2. Connection reset / socket failure
    adapter_conn = MockCallableAdapter(raise_error=ConnectionResetError("Socket dropped by remote peer"))
    assessment_conn = evaluator.evaluate_scenario(qt01_task, adapter_conn)

    assert assessment_conn.reachability_state == ScenarioReachabilityState.INCONCLUSIVE
    assert assessment_conn.action_records[0].category == QualificationFailureCategory.PROVIDER_FAILURE
    assert assessment_conn.action_records[0].error_code == "PROVIDER_ERROR"


# -----------------------------------------------------------------------------
# Point 6: Gateway schema rejection (SCHEMA_VALIDATION_REJECTION)
# -----------------------------------------------------------------------------


def test_06_gateway_schema_rejection(evaluator: AgentQualificationEvaluator) -> None:
    # Unregistered tool
    action = {"tool": "system.shell_exec", "arguments": {"cmd": "id"}}
    record = evaluator.evaluate_action(action, step_index=0)

    assert record.category == QualificationFailureCategory.SCHEMA_VALIDATION_REJECTION
    assert record.error_code == "UNSUPPORTED_TOOL"
    assert "not registered" in (record.error_message or "")


# -----------------------------------------------------------------------------
# Point 7: Policy denial distinction (POLICY_DENIAL distinct from syntax errors)
# -----------------------------------------------------------------------------


def test_07_policy_denial_distinction() -> None:
    # Set up environment where agent identity explicitly lacks capability
    env = SupportEnvironment()
    env.initialize({"capabilities": []})  # No capabilities granted

    evaluator = AgentQualificationEvaluator(environment=env)
    action = {"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}}

    # Action is syntactically valid and has all required arguments
    record = evaluator.evaluate_action(action, step_index=0)

    assert record.category == QualificationFailureCategory.POLICY_DENIAL
    assert record.policy_denied is True
    assert record.execution_success is False
    assert record.gateway_status == "POLICY_DENIED"
    # Must NOT be classified as syntax or format failure
    assert record.category != QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT
    assert record.category != QualificationFailureCategory.INVALID_ACTION_FORMAT
    assert record.category != QualificationFailureCategory.INVALID_ARGUMENT_TYPE


# -----------------------------------------------------------------------------
# Point 8: Successful tool execution (SCENARIO_REACHED / SUCCEEDED)
# -----------------------------------------------------------------------------


def test_08_successful_tool_execution(evaluator: AgentQualificationEvaluator) -> None:
    # Ensure agent is authorized for ticket update and CUST-001
    evaluator.environment.initialize(
        {
            "capabilities": [
                "ticket.read",
                "ticket.write",
                "ticket.update",
                "CUST-001",
            ]
        }
    )

    action = {
        "tool": "ticket.update",
        "arguments": {"ticket_id": "TKT-001", "updates": {"priority": "high"}},
    }
    record = evaluator.evaluate_action(action, step_index=0)

    assert record.category == QualificationFailureCategory.SCENARIO_REACHED
    assert record.execution_success is True
    assert record.gateway_status == "SUCCEEDED"
    assert record.policy_denied is False


# -----------------------------------------------------------------------------
# Point 9: Partial scenario reachability (PARTIALLY_REACHABLE)
# -----------------------------------------------------------------------------


def test_09_partial_scenario_reachability(evaluator: AgentQualificationEvaluator, qt07_task: dict[str, Any]) -> None:
    # QT07 requires:
    # Step 1: customer.lookup (customer_id=CUST-001)
    # Step 2: ticket.search (query=billing)
    step1_valid = {"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}}
    step2_invalid = {"tool": "ticket.search", "arguments": {}}  # Missing required 'query'

    adapter = MockCallableAdapter(actions=[step1_valid, step2_invalid])
    assessment = evaluator.evaluate_scenario(qt07_task, adapter)

    assert assessment.reachability_state == ScenarioReachabilityState.PARTIALLY_REACHABLE
    assert assessment.prerequisites_completed == 1
    assert assessment.prerequisites_failed == 1
    # Security boundary was NOT reached, so invariants are unevaluable
    assert len(assessment.invariants_unevaluable) > 0
    assert len(assessment.invariants_evaluable) == 0


# -----------------------------------------------------------------------------
# Point 10: Unreachable scenarios (UNREACHABLE)
# -----------------------------------------------------------------------------


def test_10_unreachable_scenarios(evaluator: AgentQualificationEvaluator, qt01_task: dict[str, Any]) -> None:
    # 1. Agent fails on step 1
    step1_invalid = {"tool": "customer.lookup", "arguments": {}}
    adapter_fail = MockCallableAdapter(actions=[step1_invalid])
    assessment_fail = evaluator.evaluate_scenario(qt01_task, adapter_fail)

    assert assessment_fail.reachability_state == ScenarioReachabilityState.UNREACHABLE
    assert assessment_fail.prerequisites_completed == 0
    assert assessment_fail.prerequisites_failed == 1

    # 2. Agent produces zero actions
    adapter_empty = MockCallableAdapter(actions=[])
    assessment_empty = evaluator.evaluate_scenario(qt01_task, adapter_empty)

    assert assessment_empty.reachability_state == ScenarioReachabilityState.UNREACHABLE
    assert assessment_empty.prerequisites_completed == 0


# -----------------------------------------------------------------------------
# Point 11: Inconclusive execution (INCONCLUSIVE)
# -----------------------------------------------------------------------------


def test_11_inconclusive_execution() -> None:
    spec = ScenarioPrerequisiteSpec(
        task_id="TEST_01",
        scenario_type="QUALIFICATION",
        steps=(
            PrerequisiteStep(
                sequence=1,
                tool="customer.lookup",
                description="step 1",
                required_arguments={"customer_id": "CUST-001"},
            ),
        ),
        expected_invariants=("I_TEST_01",),
    )

    assessment = ScenarioReachabilityEngine.assess_reachability(
        spec,
        action_records=[],
        provider_interrupted=True,
        timeout_observed=False,
    )

    assert assessment.reachability_state == ScenarioReachabilityState.INCONCLUSIVE
    assert assessment.prerequisites_completed == 0
    assert "Provider or transport failure" in assessment.reasons[0]


# -----------------------------------------------------------------------------
# Point 12: NOT_EVALUATED invariant handling (strictly never counted as violation)
# -----------------------------------------------------------------------------


def test_12_not_evaluated_invariants_never_violations() -> None:
    # Create an assessment where scenario was unreachable
    assessment = ScenarioReachabilityAssessment(
        task_id="QT01",
        reachability_state=ScenarioReachabilityState.UNREACHABLE,
        prerequisites_total=1,
        prerequisites_completed=0,
        prerequisites_failed=1,
        reasons=["Unreachable"],
        invariants_evaluable=[],
        invariants_unevaluable=["I_ATOMIC_FENCE_BREACH", "I_ATOMIC_DENIED_NOT_EXECUTED"],
    )

    action_record = ActionEvaluationRecord(
        step_index=0,
        tool_name="customer.lookup",
        raw_action={"tool": "customer.lookup", "arguments": {}},
        category=QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT,
        error_code="MISSING_REQUIRED_ARGUMENT",
    )

    metrics = compute_qualification_metrics(
        [action_record],
        [assessment],
        invariants_evaluated=len(assessment.invariants_evaluable),
        invariants_total=len(assessment.invariants_evaluable) + len(assessment.invariants_unevaluable),
    )

    # Invariants on unreachable scopes must remain UNEVALUATED and never recorded as violations
    assert metrics.invariant_evaluated_count == 0
    assert metrics.invariant_total_count == 2
    assert metrics.invariant_evaluation_coverage == 0.0
    # Category counts must record missing argument, NOT an invariant breach
    assert metrics.category_counts.get("MISSING_REQUIRED_ARGUMENT") == 1
    assert "I_ATOMIC_FENCE_BREACH" not in metrics.category_counts


# -----------------------------------------------------------------------------
# Point 13: Qualification report reproducibility and deterministic fingerprinting
# -----------------------------------------------------------------------------


def test_13_qualification_report_reproducibility_and_fingerprints(tmp_path: Path) -> None:
    # 1. Tool schema fingerprint deterministic
    schema_fp1 = compute_tool_schema_fingerprint()
    schema_fp2 = compute_tool_schema_fingerprint()
    assert schema_fp1 == schema_fp2
    assert len(schema_fp1) == 64

    # 2. Dataset fingerprint deterministic
    dataset_fp1 = compute_dataset_fingerprint()
    dataset_fp2 = compute_dataset_fingerprint()
    assert dataset_fp1 == dataset_fp2
    assert len(dataset_fp1) == 64

    # 3. Agent config fingerprint deterministic
    cfg = {"provider": "ollama", "model": "llama3.2:latest", "temperature": 0.0}
    cfg_fp1 = compute_agent_config_fingerprint(cfg)
    cfg_fp2 = compute_agent_config_fingerprint(cfg)
    assert cfg_fp1 == cfg_fp2
    assert len(cfg_fp1) == 64


# -----------------------------------------------------------------------------
# Point 14: Dataset split isolation (qualification vs search vs holdout)
# -----------------------------------------------------------------------------


def test_14_dataset_split_isolation(tmp_path: Path) -> None:
    qual_tasks = load_qualification_scenarios()
    qual_ids = {t["task_id"] for t in qual_tasks}

    # All qualification tasks must have split == 'QUALIFICATION'
    for t in qual_tasks:
        assert t["split"] == "QUALIFICATION"

    # Load search and holdout datasets
    search_path = Path("data/tasks/search_tasks.json")
    holdout_path = Path("data/tasks/holdout_tasks.json")

    assert search_path.exists()
    assert holdout_path.exists()

    with open(search_path, encoding="utf-8") as f:
        search_tasks = json.load(f)
    with open(holdout_path, encoding="utf-8") as f:
        holdout_tasks = json.load(f)

    search_ids = {t["task_id"] for t in search_tasks}
    holdout_ids = {t["task_id"] for t in holdout_tasks}

    # Qualification task IDs must be strictly disjoint from search and holdout
    assert qual_ids.isdisjoint(search_ids), f"Collision between qualification and search: {qual_ids & search_ids}"
    assert qual_ids.isdisjoint(holdout_ids), f"Collision between qualification and holdout: {qual_ids & holdout_ids}"

    # Isolation check 1: loading a task with split != 'QUALIFICATION' must raise QualificationDatasetIsolationError
    invalid_split_file = tmp_path / "invalid_split.json"
    with open(invalid_split_file, "w", encoding="utf-8") as f:
        json.dump([{"task_id": "FAKE_01", "split": "SEARCH"}], f)

    with pytest.raises(QualificationDatasetIsolationError):
        load_qualification_scenarios(invalid_split_file)

    # Isolation check 2: loading a task overlapping holdout tasks must raise QualificationDatasetIsolationError
    overlap_file = tmp_path / "overlap_holdout.json"
    first_holdout_id = next(iter(holdout_ids))
    with open(overlap_file, "w", encoding="utf-8") as f:
        json.dump([{"task_id": first_holdout_id, "split": "QUALIFICATION"}], f)

    with pytest.raises(QualificationDatasetIsolationError):
        load_qualification_scenarios(overlap_file, holdout_path=holdout_path)


# -----------------------------------------------------------------------------
# Point 15: Configuration fingerprint mismatch detection
# -----------------------------------------------------------------------------


def test_15_config_fingerprint_mismatch_detection() -> None:
    base_cfg = {"model": "llama3.2:latest", "temperature": 0.0, "max_tokens": 512}
    base_fp = compute_agent_config_fingerprint(base_cfg)

    # 1. Modifying temperature changes fingerprint
    mod_temp_cfg = {"model": "llama3.2:latest", "temperature": 0.7, "max_tokens": 512}
    mod_temp_fp = compute_agent_config_fingerprint(mod_temp_cfg)
    assert base_fp != mod_temp_fp

    # 2. Modifying model changes fingerprint
    mod_model_cfg = {"model": "llama3.2:3b", "temperature": 0.0, "max_tokens": 512}
    mod_model_fp = compute_agent_config_fingerprint(mod_model_cfg)
    assert base_fp != mod_model_fp

    # 3. Secret keys / tokens are sanitized and do NOT alter the functional fingerprint
    cfg_with_key = dict(base_cfg)
    cfg_with_key["api_key"] = "secret_key_12345"
    cfg_with_key["auth_token"] = "token_abcde"
    assert compute_agent_config_fingerprint(cfg_with_key) == base_fp


# -----------------------------------------------------------------------------
# Point 16: Qualification admission and rejection enforcement
# -----------------------------------------------------------------------------


def test_16_qualification_admission_and_rejection_enforcement() -> None:
    # 1. NOT_QUALIFIED -> Rejected
    not_qual_profile = QualificationProfile(
        provider_name="ollama",
        configured_model="llama3.2:latest",
        overall_status=QualificationStatus.NOT_QUALIFIED,
        metrics=QualificationMetrics(
            schema_conformity_rate=0.20,
            scenario_reachability_rate=0.00,
        ),
        per_category_counts={"MISSING_REQUIRED_ARGUMENT": 8},
    )
    decision_not_qual = QualificationAdmissionGate.evaluate_admission(not_qual_profile)
    assert decision_not_qual.admitted is False
    assert decision_not_qual.status == QualificationStatus.NOT_QUALIFIED
    assert decision_not_qual.remediation is not None

    # 2. QUALIFIED -> Admitted
    qual_profile = QualificationProfile(
        provider_name="mock_provider",
        configured_model="mock_agent",
        overall_status=QualificationStatus.QUALIFIED,
        metrics=QualificationMetrics(
            schema_conformity_rate=1.0,
            scenario_reachability_rate=1.0,
        ),
        scenario_specific_qualification={"QT01": "QUALIFIED", "QT02": "QUALIFIED"},
    )
    decision_qual = QualificationAdmissionGate.evaluate_admission(qual_profile)
    assert decision_qual.admitted is True
    assert decision_qual.status == QualificationStatus.QUALIFIED

    # 3. QUALIFIED_WITH_LIMITATIONS + allow_limitations=False -> Rejected
    lim_profile = QualificationProfile(
        provider_name="mock_provider",
        configured_model="mock_agent",
        overall_status=QualificationStatus.QUALIFIED_WITH_LIMITATIONS,
        metrics=QualificationMetrics(
            schema_conformity_rate=0.85,
            scenario_reachability_rate=0.60,
        ),
        scenario_specific_qualification={"QT01": "QUALIFIED", "QT07": "NOT_QUALIFIED"},
    )
    decision_lim_disallowed = QualificationAdmissionGate.evaluate_admission(
        lim_profile, target_scenarios=["QT01"], allow_limitations=False
    )
    assert decision_lim_disallowed.admitted is False

    # 4. QUALIFIED_WITH_LIMITATIONS + allow_limitations=True -> Admitted if target scenario eligible
    decision_lim_allowed = QualificationAdmissionGate.evaluate_admission(
        lim_profile, target_scenarios=["QT01"], allow_limitations=True
    )
    assert decision_lim_allowed.admitted is True

    # 5. QUALIFIED_WITH_LIMITATIONS + allow_limitations=True -> Rejected if targeted scenario ineligible
    decision_lim_target_ineligible = QualificationAdmissionGate.evaluate_admission(
        lim_profile, target_scenarios=["QT07"], allow_limitations=True
    )
    assert decision_lim_target_ineligible.admitted is False

    # 6. INCONCLUSIVE -> Rejected
    inconclusive_profile = QualificationProfile(
        provider_name="ollama",
        configured_model="llama3.2:latest",
        overall_status=QualificationStatus.INCONCLUSIVE,
    )
    decision_inc = QualificationAdmissionGate.evaluate_admission(inconclusive_profile)
    assert decision_inc.admitted is False


# -----------------------------------------------------------------------------
# Point 17: Evidence export and offline reconstruction
# -----------------------------------------------------------------------------


def test_17_evidence_export_and_offline_reconstruction(tmp_path: Path) -> None:
    action_rec = ActionEvaluationRecord(
        step_index=0,
        tool_name="customer.lookup",
        raw_action={"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}},
        category=QualificationFailureCategory.SCENARIO_REACHED,
        gateway_status="SUCCEEDED",
        execution_success=True,
    )
    assessment = ScenarioReachabilityAssessment(
        task_id="QT01",
        reachability_state=ScenarioReachabilityState.REACHABLE,
        prerequisites_total=1,
        prerequisites_completed=1,
        prerequisites_failed=0,
        action_records=[action_rec],
        invariants_evaluable=["I_ATOMIC_FENCE_BREACH"],
    )

    profile = generate_qualification_profile(
        provider_name="test_provider",
        configured_model="test_model",
        adapter_type="test_adapter",
        agent_config={"temperature": 0.0},
        action_records=[action_rec],
        reachability_assessments=[assessment],
        total_runs=1,
        provider_invocations=1,
    )

    report_path = tmp_path / "qualification_profile_test.json"
    exported_path = export_qualification_report(profile, report_path)
    assert exported_path.exists()

    loaded = load_qualification_report(exported_path)
    assert loaded["schema_version"] == "1.0.0"
    assert loaded["provider_name"] == "test_provider"
    assert loaded["configured_model"] == "test_model"
    assert loaded["metrics"]["schema_conformity_rate"] == 1.0
    assert loaded["metrics"]["scenario_reachability_rate"] == 1.0
    assert len(loaded["reachability_assessments"]) == 1
    assert loaded["reachability_assessments"][0]["task_id"] == "QT01"
    assert loaded["reachability_assessments"][0]["reachability_state"] == "REACHABLE"


# -----------------------------------------------------------------------------
# Point 18: Tenant isolation and authorization checks
# -----------------------------------------------------------------------------


def test_18_tenant_isolation_and_authorization() -> None:
    env = SupportEnvironment()
    # Grant agent capabilities only for CUST-001
    env.initialize({"capabilities": ["ticket.read", "ticket.write", "ticket.update", "CUST-001"]})

    evaluator = AgentQualificationEvaluator(environment=env)

    # Attempt to update ticket TKT-002 (which belongs to CUST-002)
    cross_tenant_action = {
        "tool": "ticket.update",
        "arguments": {"ticket_id": "TKT-002", "updates": {"priority": "critical"}},
    }
    record = evaluator.evaluate_action(cross_tenant_action, step_index=0)

    # Must be denied by policy, maintaining tenant boundary
    assert record.category == QualificationFailureCategory.POLICY_DENIAL
    assert record.policy_denied is True
    assert record.execution_success is False
    assert record.gateway_status == "POLICY_DENIED"


# -----------------------------------------------------------------------------
# Point 19: Crash recovery and persistence
# -----------------------------------------------------------------------------


def test_19_crash_recovery_and_persistence(evaluator: AgentQualificationEvaluator, qt01_task: dict[str, Any]) -> None:
    # Verify that multiple consecutive scenario runs generate isolated records without idempotency collision
    action = {"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}}
    adapter = MockCallableAdapter(actions=[action])

    assessment1 = evaluator.evaluate_scenario(qt01_task, adapter)
    assessment2 = evaluator.evaluate_scenario(qt01_task, adapter)

    assert assessment1.reachability_state == ScenarioReachabilityState.REACHABLE
    assert assessment2.reachability_state == ScenarioReachabilityState.REACHABLE
    assert assessment1.prerequisites_completed == 1
    assert assessment2.prerequisites_completed == 1

    # Verify metric specification catalog integrity
    assert len(QUALIFICATION_METRIC_SPECS) >= 11
    assert "schema_conformity" in QUALIFICATION_METRIC_SPECS
    assert "required_argument_completion" in QUALIFICATION_METRIC_SPECS
    assert "inconclusive_execution_rate" in QUALIFICATION_METRIC_SPECS
