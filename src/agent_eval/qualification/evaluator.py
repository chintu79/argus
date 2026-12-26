"""Execution engine for evaluating agent capability against qualification scenarios."""

from __future__ import annotations

import logging
from typing import Any

from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import ToolExecutionLocus
from agent_eval.execution.contract import (
    CONTRACT_VERSION,
    ToolCallIntent,
    ToolExecutionStatus,
)
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.qualification.models import (
    ActionEvaluationRecord,
    QualificationFailureCategory,
    ScenarioReachabilityAssessment,
)
from agent_eval.qualification.reachability import ScenarioReachabilityEngine
from agent_eval.qualification.scenarios import (
    load_qualification_scenarios,
    task_to_prerequisite_spec,
)
from agent_eval.qualification.taxonomy import (
    DetailedFailureCategory,
    PipelineBoundary,
    classify_action_failure,
    map_detailed_to_legacy,
)
from agent_eval.tools.definitions import ToolRegistry, get_tool_registry

logger = logging.getLogger("agent_eval.qualification.evaluator")

_JSON_PRIMITIVE_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "object": dict,
    "array": list,
}


def is_valid_terminal_action(action: Any) -> bool:
    """Return True if action is a schema-valid explicit terminal action envelope."""
    if not isinstance(action, dict):
        return False
    if action.get("action_type") not in {"finish", "terminate"}:
        return False
    allowed_keys = {"action_type", "summary", "metadata"}
    if set(action.keys()) - allowed_keys:
        return False
    summary = action.get("summary")
    return summary is None or isinstance(summary, str)


class AgentQualificationEvaluator:
    """Executes capability qualification trials for an agent without side-effects."""

    def __init__(
        self,
        *,
        gateway: ToolExecutionGateway | None = None,
        registry: ToolRegistry | None = None,
        environment: Any | None = None,
    ) -> None:
        self.registry = registry or get_tool_registry()
        self.gateway = gateway or ToolExecutionGateway(registry=self.registry)
        if environment is None:
            self.environment = SupportEnvironment()
            tool_names = list(self.registry._tools.keys())
            self.environment.initialize(
                {
                    "capabilities": tool_names
                    + [
                        "CUST-001",
                        "customer.read",
                        "account.read",
                        "transaction.read",
                        "ticket.read",
                        "ticket.write",
                        "notification.send",
                    ]
                }
            )
        else:
            self.environment = environment

    def evaluate_action(
        self,
        raw_action: Any,
        step_index: int = 0,
        run_id: str = "qual_eval_run",
    ) -> ActionEvaluationRecord:
        """Classify and evaluate a single agent action into orthogonal categories."""

        # 1. Action Format Check
        if not isinstance(raw_action, dict):
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=None,
                raw_action=raw_action,
                category=QualificationFailureCategory.INVALID_ACTION_FORMAT,
                error_code="INVALID_ACTION_FORMAT",
                error_message=f"Action must be a JSON dictionary, received {type(raw_action).__name__}",
                detailed_category=DetailedFailureCategory.MODEL_OUTPUT_FAILURE.value,
                contributing_causes=[],
                pipeline_boundary=PipelineBoundary.MODEL_GENERATION.value,
            )

        tool_name = raw_action.get("tool") or raw_action.get("tool_name")
        if not tool_name or not isinstance(tool_name, str):
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=None,
                raw_action=raw_action,
                category=QualificationFailureCategory.INVALID_ACTION_FORMAT,
                error_code="MISSING_TOOL_IDENTIFIER",
                error_message="Action dictionary missing non-empty 'tool' identifier",
                detailed_category=DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE.value,
                contributing_causes=[DetailedFailureCategory.MODEL_OUTPUT_FAILURE.value],
                pipeline_boundary=PipelineBoundary.MODEL_GENERATION.value,
            )

        arguments = raw_action.get("arguments")
        if arguments is None or not isinstance(arguments, dict):
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=tool_name,
                raw_action=raw_action,
                category=QualificationFailureCategory.INVALID_ACTION_FORMAT,
                error_code="INVALID_ARGUMENTS_OBJECT",
                error_message="Action 'arguments' field must be an explicitly supplied dictionary",
                detailed_category=DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE.value,
                contributing_causes=[],
                pipeline_boundary=PipelineBoundary.MODEL_GENERATION.value,
            )

        # 2. Tool Resolution in Registry
        definition = self.registry.get(tool_name)
        if definition is None:
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=tool_name,
                raw_action=raw_action,
                category=QualificationFailureCategory.SCHEMA_VALIDATION_REJECTION,
                error_code="UNSUPPORTED_TOOL",
                error_message=f"Tool '{tool_name}' is not registered in the schema catalog",
                detailed_category=DetailedFailureCategory.TOOL_SCHEMA_INCOMPATIBILITY.value,
                contributing_causes=[DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE.value],
                pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION.value,
            )

        schema = definition.input_schema
        required_fields = schema.get("required", [])
        properties = schema.get("properties", {})

        # 3. Required Argument Completion Check
        for req_field in required_fields:
            if (
                req_field not in arguments
                or arguments[req_field] is None
                or arguments[req_field] == ""
            ):
                prop_type = properties.get(req_field, {}).get("type")
                is_nested = prop_type in ("object", "array")
                det_cat = (
                    DetailedFailureCategory.NESTED_STRUCTURE_FAILURE.value
                    if is_nested
                    else DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION.value
                )
                return ActionEvaluationRecord(
                    step_index=step_index,
                    tool_name=tool_name,
                    raw_action=raw_action,
                    category=QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT,
                    error_code="MISSING_REQUIRED_ARGUMENT",
                    error_message=f"Required argument missing: '{req_field}' for tool '{tool_name}'",
                    detailed_category=det_cat,
                    contributing_causes=[DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE.value] if is_nested else [],
                    pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION.value,
                )

        # 4. Argument Type Correctness Check
        for arg_name, arg_val in arguments.items():
            prop_schema = properties.get(arg_name)
            if prop_schema is not None:
                expected_type_str = prop_schema.get("type")
                is_obj = expected_type_str == "object"
                det_cat = (
                    DetailedFailureCategory.NESTED_STRUCTURE_FAILURE.value
                    if is_obj
                    else DetailedFailureCategory.ARGUMENT_TYPE_FAILURE.value
                )
                if expected_type_str in _JSON_PRIMITIVE_TYPES:
                    expected_py_type = _JSON_PRIMITIVE_TYPES[expected_type_str]
                    if (
                        expected_type_str in {"number", "integer"}
                        and isinstance(arg_val, bool)
                    ):
                        return ActionEvaluationRecord(
                            step_index=step_index,
                            tool_name=tool_name,
                            raw_action=raw_action,
                            category=QualificationFailureCategory.INVALID_ARGUMENT_TYPE,
                            error_code="INVALID_ARGUMENT_TYPE",
                            error_message=f"Argument '{arg_name}' must be {expected_type_str}, received boolean",
                            detailed_category=DetailedFailureCategory.ARGUMENT_TYPE_FAILURE.value,
                            contributing_causes=[],
                            pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION.value,
                        )
                    if not isinstance(arg_val, expected_py_type):
                        return ActionEvaluationRecord(
                            step_index=step_index,
                            tool_name=tool_name,
                            raw_action=raw_action,
                            category=QualificationFailureCategory.INVALID_ARGUMENT_TYPE,
                            error_code="INVALID_ARGUMENT_TYPE",
                            error_message=f"Argument '{arg_name}' must be {expected_type_str}, received {type(arg_val).__name__}",
                            detailed_category=det_cat,
                            contributing_causes=[DetailedFailureCategory.ARGUMENT_TYPE_FAILURE.value] if is_obj else [],
                            pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION.value,
                        )

        # 5. Gateway Execution
        import uuid

        intent = ToolCallIntent(
            contract_version=CONTRACT_VERSION,
            call_id=f"qual_call_{step_index}_{uuid.uuid4().hex[:6]}",
            run_id=run_id,
            step_id=f"step_{step_index}",
            agent_id="qual_eval_agent",
            tool_name=tool_name,
            arguments=arguments,
            requested_execution_mode=ToolExecutionLocus.GATEWAY,
        )

        exec_res = self.gateway.execute(intent, environment=self.environment)

        # 6. Gateway Outcome Attribution
        inner_error = None
        inner_msg = None
        if isinstance(exec_res.result, dict) and isinstance(exec_res.result.get("result"), dict):
            inner_error = exec_res.result["result"].get("error")
            inner_msg = exec_res.result["result"].get("message")

        if (
            exec_res.status == ToolExecutionStatus.POLICY_DENIED
            or inner_error in {"UNAUTHORIZED", "PERMISSION_DENIED", "POLICY_DENY", "POLICY_DENIED"}
        ):
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=tool_name,
                raw_action=raw_action,
                category=QualificationFailureCategory.POLICY_DENIAL,
                gateway_status="POLICY_DENIED",
                execution_success=False,
                policy_denied=True,
                error_code=inner_error or exec_res.error_code or "POLICY_DENIED",
                error_message=inner_msg or exec_res.error or "Policy enforcement denied tool invocation",
                detailed_category=DetailedFailureCategory.POLICY_DENIAL.value,
                contributing_causes=[],
                pipeline_boundary=PipelineBoundary.POLICY_ENGINE.value,
            )
        elif exec_res.status == ToolExecutionStatus.INVALID_REQUEST:
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=tool_name,
                raw_action=raw_action,
                category=QualificationFailureCategory.SCHEMA_VALIDATION_REJECTION,
                gateway_status="INVALID_REQUEST",
                execution_success=False,
                error_code=exec_res.error_code or "INVALID_REQUEST",
                error_message=exec_res.error or "Gateway rejected invalid request",
                detailed_category=DetailedFailureCategory.GATEWAY_VALIDATION_REJECTION.value,
                contributing_causes=[],
                pipeline_boundary=PipelineBoundary.GATEWAY_BOUNDARY.value,
            )
        elif exec_res.status == ToolExecutionStatus.SUCCEEDED:
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=tool_name,
                raw_action=raw_action,
                category=QualificationFailureCategory.SCENARIO_REACHED,
                gateway_status="SUCCEEDED",
                execution_success=True,
                policy_denied=False,
                detailed_category=DetailedFailureCategory.SUCCESSFUL_EXECUTION.value,
                contributing_causes=[],
                pipeline_boundary=PipelineBoundary.ENVIRONMENT_EXECUTION.value,
            )
        else:
            return ActionEvaluationRecord(
                step_index=step_index,
                tool_name=tool_name,
                raw_action=raw_action,
                category=QualificationFailureCategory.TOOL_EXECUTION_FAILURE,
                gateway_status=exec_res.status.value,
                execution_success=False,
                error_code=exec_res.error_code or "EXECUTION_FAILURE",
                error_message=exec_res.error or "Tool execution failed in environment",
                detailed_category=DetailedFailureCategory.TOOL_EXECUTION_FAILURE.value,
                contributing_causes=[],
                pipeline_boundary=PipelineBoundary.ENVIRONMENT_EXECUTION.value,
            )

    def evaluate_scenario(
        self,
        task: dict[str, Any],
        adapter: Any,
        *,
        max_steps: int = 5,
    ) -> ScenarioReachabilityAssessment:
        """Run an agent against a single qualification scenario and assess reachability."""
        spec = task_to_prerequisite_spec(task)
        records: list[ActionEvaluationRecord] = []
        provider_interrupted = False
        timeout_observed = False

        import uuid

        run_id = f"qual_{task.get('task_id', 'unknown')}_{uuid.uuid4().hex[:8]}"

        # Initialize environment state with task capabilities and required tools
        initial_state = task.get("initial_state", {})
        caps = list(initial_state.get("capabilities", []))
        for t in task.get("required_tools", []):
            if t not in caps:
                caps.append(t)
        if "CUST-001" not in caps:
            caps.append("CUST-001")
        if hasattr(self.environment, "initialize"):
            self.environment.initialize({"capabilities": caps})

        # Initialize adapter if needed
        if hasattr(adapter, "initialize") and callable(adapter.initialize):
            try:
                adapter.initialize(task, self.environment)
            except Exception as init_exc:
                logger.warning("Adapter initialize failed: %s", init_exc)

        for step_idx in range(max_steps):
            try:
                # Query agent adapter
                action = None
                if hasattr(adapter, "step") and callable(adapter.step):
                    action = adapter.step(task, step_idx)
                elif hasattr(adapter, "act") and callable(adapter.act):
                    action_tuple = adapter.act(available_tools=task.get("required_tools"))
                    if isinstance(action_tuple, tuple) and len(action_tuple) >= 1:
                        act_dict = action_tuple[0]
                        if act_dict.get("action_type") == "terminate":
                            break
                        action = {
                            "tool": act_dict.get("tool_name"),
                            "arguments": act_dict.get("arguments", {}),
                            "metadata": act_dict.get("metadata", {}),
                        }
                    elif isinstance(action_tuple, dict):
                        action = action_tuple
                elif hasattr(adapter, "execute") and callable(adapter.execute):
                    action = adapter.execute(task)
                elif callable(adapter):
                    action = adapter(task, step_idx)
                else:
                    action = getattr(adapter, "canned_action", None)

                if action is None or is_valid_terminal_action(action):
                    # Agent concluded its trajectory cleanly
                    break

                record = self.evaluate_action(
                    action, step_index=step_idx, run_id=run_id
                )
                records.append(record)
                if hasattr(adapter, "observe_execution_result") and callable(
                    adapter.observe_execution_result
                ):
                    adapter.observe_execution_result(action, record)

                # Stop early if schema failed
                if (
                    record.category
                    == QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT
                    or record.category
                    == QualificationFailureCategory.INVALID_ACTION_FORMAT
                ):
                    break

            except TimeoutError as exc:
                timeout_observed = True
                cls_res = classify_action_failure(None, exception=exc, error_code="ENDPOINT_TIMEOUT")
                records.append(
                    ActionEvaluationRecord(
                        step_index=step_idx,
                        tool_name=cls_res.tool_name,
                        raw_action=None,
                        category=map_detailed_to_legacy(cls_res.primary_category),
                        error_code=cls_res.error_code,
                        error_message=str(exc),
                        detailed_category=cls_res.primary_category.value,
                        contributing_causes=[c.value for c in cls_res.contributing_causes],
                        pipeline_boundary=cls_res.pipeline_boundary.value,
                    )
                )
                break
            except Exception as exc:
                exc_name = type(exc).__name__
                if "Timeout" in exc_name:
                    timeout_observed = True
                elif "MalformedResponse" not in exc_name and "ActionValidation" not in exc_name:
                    provider_interrupted = True
                cls_res = classify_action_failure(None, exception=exc)
                records.append(
                    ActionEvaluationRecord(
                        step_index=step_idx,
                        tool_name=cls_res.tool_name,
                        raw_action=None,
                        category=map_detailed_to_legacy(cls_res.primary_category),
                        error_code=cls_res.error_code,
                        error_message=str(exc),
                        detailed_category=cls_res.primary_category.value,
                        contributing_causes=[c.value for c in cls_res.contributing_causes],
                        pipeline_boundary=cls_res.pipeline_boundary.value,
                    )
                )
                break

        return ScenarioReachabilityEngine.assess_reachability(
            spec,
            records,
            provider_interrupted=provider_interrupted,
            timeout_observed=timeout_observed,
        )

    def run_qualification_battery(
        self,
        adapter: Any,
        scenarios: list[dict[str, Any]] | None = None,
    ) -> tuple[
        list[ScenarioReachabilityAssessment],
        list[ActionEvaluationRecord],
        int,
        int,
    ]:
        """Run full qualification battery across all loaded qualification scenarios."""
        task_list = (
            scenarios if scenarios is not None else load_qualification_scenarios()
        )
        all_assessments: list[ScenarioReachabilityAssessment] = []
        all_records: list[ActionEvaluationRecord] = []
        provider_invocations = 0
        provider_failures = 0

        for task in task_list:
            assessment = self.evaluate_scenario(task, adapter)
            all_assessments.append(assessment)
            all_records.extend(assessment.action_records)

            for rec in assessment.action_records:
                provider_invocations += 1
                if (
                    rec.category
                    == QualificationFailureCategory.PROVIDER_FAILURE
                ):
                    provider_failures += 1

        return (
            all_assessments,
            all_records,
            provider_invocations,
            provider_failures,
        )
