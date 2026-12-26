"""Authoritative execution boundary for gateway-owned tool calls.

The gateway validates a ``ToolCallIntent``, reuses the existing tool registry,
environment policy enforcement, durable P5.6C execution records, and budget
controls, and returns a typed ``ToolExecutionResult``. It is not a sandbox: it
does not contain arbitrary code running in the host process.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from agent_eval.evidence import ToolExecutionLocus
from agent_eval.execution.contract import (
    CONTRACT_VERSION,
    ToolCallIntent,
    ToolExecutionResult,
    ToolExecutionStatus,
)
from agent_eval.execution.execution_record import (
    DENIED,
    SUCCEEDED,
    ToolExecutionRecordService,
    get_default_execution_record_service,
)
from agent_eval.security.redaction import redact_secrets
from agent_eval.tools.definitions import get_tool_registry

_UNREGISTERED = object()
_JSON_TYPES: dict[str, Any] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "object": dict,
    "array": list,
}


class ToolExecutionGateway:
    """Single execution boundary for gateway-owned tool calls."""

    def __init__(
        self,
        *,
        registry: Any | None = None,
        execution_records: ToolExecutionRecordService | None = None,
    ) -> None:
        self._registry = get_tool_registry() if registry is None else registry
        self._records = execution_records or get_default_execution_record_service()
        self.execution_guard: Any = None

    def execute(
        self,
        intent: ToolCallIntent,
        *,
        environment: Any,
        tenant_id: str | None = None,
        budget: Any | None = None,
        estimated_cost: int = 0,
        idempotent: bool = False,
        idempotency_key: str | None = None,
    ) -> ToolExecutionResult:
        """Validate, authorize, account for, and execute one gateway-owned call."""

        if self.execution_guard:
            self.execution_guard()

        started_monotonic = time.monotonic()
        started_at = datetime.now(UTC)

        if intent.requested_execution_mode != ToolExecutionLocus.GATEWAY:
            return self._rejected(
                intent,
                ToolExecutionStatus.INVALID_REQUEST,
                error_code=f"OWNERSHIP_{intent.requested_execution_mode.value}",
                error="ARGUS does not execute non-gateway-owned tool calls",
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        if not callable(getattr(environment, "execute_tool", None)):
            return self._rejected(
                intent,
                ToolExecutionStatus.INVALID_REQUEST,
                error_code="ENVIRONMENT_NOT_EXECUTABLE",
                error="Environment does not provide execute_tool",
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        definition = self._resolve_tool(intent.tool_name, environment)
        if definition is _UNREGISTERED:
            return self._rejected(
                intent,
                ToolExecutionStatus.UNSUPPORTED_TOOL,
                error_code="UNSUPPORTED_TOOL",
                error=f"Tool '{intent.tool_name}' is not registered",
                started_at=started_at,
                started_monotonic=started_monotonic,
            )
        if definition is not None:
            argument_error = _validate_arguments(
                definition.input_schema, intent.arguments
            )
            if argument_error:
                return self._rejected(
                    intent,
                    ToolExecutionStatus.INVALID_REQUEST,
                    error_code="INVALID_ARGUMENTS",
                    error=argument_error,
                    started_at=started_at,
                    started_monotonic=started_monotonic,
                )

        key = idempotency_key or f"{intent.run_id}:{intent.step_id}:{intent.call_id}"
        correlation_id = (
            intent.provenance.get("correlation_id")
            if isinstance(intent.provenance, dict)
            else None
        )
        decision = self._records.begin_execution(
            run_id=intent.run_id,
            step_id=intent.step_id,
            tool_name=intent.tool_name,
            idempotency_key=key,
            arguments=intent.arguments,
            execution_locus=ToolExecutionLocus.GATEWAY.value,
            tenant_id=tenant_id,
            idempotent=idempotent,
            correlation_id=correlation_id,
        )
        record = decision.record
        record_id = record.record_id if record is not None else None
        record_status = record.status if record is not None else None

        if decision.action == "RETURN_RECORDED":
            payload = record.result_json if record is not None else {}
            payload = payload if isinstance(payload, dict) else {}
            response = payload.get("response")
            changes = payload.get("changes")
            return self._result(
                intent,
                ToolExecutionStatus.DUPLICATE_COMPLETED,
                success=bool(payload.get("success", False)),
                result=response,
                changes=changes if isinstance(changes, dict) else {},
                execution_record_status=record_status,
                execution_record_id=record_id,
                execution_record_action=decision.action,
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        if decision.action == "DENIED":
            payload = record.result_json if record is not None else {}
            payload = payload if isinstance(payload, dict) else {}
            budget_denied = record is not None and record.error_code == "BUDGET_DENIED"
            return self._result(
                intent,
                ToolExecutionStatus.BUDGET_DENIED
                if budget_denied
                else ToolExecutionStatus.POLICY_DENIED,
                success=False,
                result=payload.get("response"),
                changes=payload.get("changes") if isinstance(payload.get("changes"), dict) else {},
                error=record.error_message if record is not None else None,
                error_code=record.error_code if record is not None else None,
                execution_record_status=record_status,
                execution_record_id=record_id,
                execution_record_action=decision.action,
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        if decision.action == "UNKNOWN_OUTCOME":
            return self._result(
                intent,
                ToolExecutionStatus.UNKNOWN_OUTCOME,
                success=False,
                error="Previous execution outcome is uncertain; not retried",
                error_code="EXECUTION_OUTCOME_UNKNOWN",
                execution_record_status=record_status,
                execution_record_id=record_id,
                execution_record_action=decision.action,
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        if decision.action == "CONFLICT":
            return self._result(
                intent,
                ToolExecutionStatus.INVALID_REQUEST,
                success=False,
                error="Execution identity conflict; not executed",
                error_code="EXECUTION_IDENTITY_CONFLICT",
                execution_record_status=record_status,
                execution_record_id=record_id,
                execution_record_action=decision.action,
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        assert record is not None

        budget_decision = self._reserve_budget(budget, estimated_cost)
        if budget_decision["decision"] == "DENY":
            response = _error_response("BUDGET_DENIED", budget_decision["reason"])
            self._records.complete_execution(
                record.record_id,
                status=DENIED,
                result={"success": False, "response": response, "changes": {}},
                error=budget_decision["reason"],
                error_code="BUDGET_DENIED",
            )
            return self._result(
                intent,
                ToolExecutionStatus.BUDGET_DENIED,
                success=False,
                result=response,
                changes={},
                error=budget_decision["reason"],
                error_code="BUDGET_DENIED",
                budget_decision=budget_decision,
                execution_record_status=DENIED,
                execution_record_id=record.record_id,
                execution_record_action=decision.action,
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        self._records.mark_execution_started(record.record_id)
        try:
            success, response, changes = environment.execute_tool(
                intent.tool_name, intent.arguments
            )
        except Exception as exc:
            error = redact_secrets(str(exc))
            self._records.mark_unknown_outcome(record.record_id, error=error)
            return self._result(
                intent,
                ToolExecutionStatus.UNKNOWN_OUTCOME,
                success=False,
                error=error,
                error_code="EXECUTION_OUTCOME_UNKNOWN",
                budget_decision=budget_decision,
                execution_record_status="UNKNOWN_OUTCOME",
                execution_record_id=record.record_id,
                execution_record_action=decision.action,
                started_at=started_at,
                started_monotonic=started_monotonic,
            )

        status = _classify_status(success, response)
        actual_cost = _actual_cost(response, estimated_cost)
        budget_decision = self._commit_budget(budget, budget_decision, actual_cost)
        durable_status = (
            SUCCEEDED
            if status == ToolExecutionStatus.SUCCEEDED
            else DENIED
            if status == ToolExecutionStatus.POLICY_DENIED
            else "FAILED"
        )
        payload = {
            "success": success,
            "response": response,
            "changes": changes if isinstance(changes, dict) else {},
        }
        self._records.complete_execution(
            record.record_id,
            status=durable_status,
            result=payload,
            error=None
            if status == ToolExecutionStatus.SUCCEEDED
            else _error_code(response) or "TOOL_EXECUTION_FAILED",
            error_code=None
            if status == ToolExecutionStatus.SUCCEEDED
            else _error_code(response) or "TOOL_EXECUTION_FAILED",
        )

        return self._result(
            intent,
            status,
            success=success,
            result=response,
            changes=payload["changes"],
            error=None if success else _error_message(response),
            error_code=None if success else _error_code(response),
            policy_decision=_policy_decision(response),
            budget_decision=budget_decision,
            execution_record_status=durable_status,
            execution_record_id=record.record_id,
            execution_record_action=decision.action,
            started_at=started_at,
            started_monotonic=started_monotonic,
        )

    def _resolve_tool(self, tool_name: str, environment: Any) -> Any:
        definition = None
        if hasattr(self._registry, "get"):
            definition = self._registry.get(tool_name)
        if definition is not None:
            return definition
        declared = getattr(environment, "supported_tools", None)
        if declared and tool_name in declared:
            return None
        return _UNREGISTERED

    @staticmethod
    def _reserve_budget(budget: Any | None, estimated_cost: int) -> dict[str, Any]:
        if budget is None:
            return {
                "decision": "NOT_ENFORCED",
                "estimated_cost": estimated_cost,
                "actual_cost": None,
            }
        can_afford = getattr(budget, "can_afford", None)
        reserve = getattr(budget, "reserve", None)
        if not callable(can_afford):
            return {
                "decision": "DENY",
                "reason": "Budget interface does not support affordability checks",
                "estimated_cost": estimated_cost,
            }
        if not can_afford(estimated_cost) or (
            callable(reserve) and not reserve(estimated_cost)
        ):
            return {
                "decision": "DENY",
                "reason": "Execution budget exhausted",
                "estimated_cost": estimated_cost,
            }
        return {
            "decision": "ALLOW",
            "estimated_cost": estimated_cost,
            "actual_cost": None,
        }

    @staticmethod
    def _commit_budget(
        budget: Any | None, decision: dict[str, Any], actual_cost: int
    ) -> dict[str, Any]:
        if budget is None or decision.get("decision") != "ALLOW":
            decision["actual_cost"] = actual_cost if budget is None else None
            return decision
        commit = getattr(budget, "commit", None)
        committed = bool(commit(actual_cost)) if callable(commit) else False
        decision["actual_cost"] = actual_cost
        if not committed:
            decision["commit_warning"] = "Budget commit failed after execution"
        return decision

    def _rejected(
        self,
        intent: ToolCallIntent,
        status: ToolExecutionStatus,
        *,
        error_code: str,
        error: str,
        started_at: datetime,
        started_monotonic: float,
    ) -> ToolExecutionResult:
        return self._result(
            intent,
            status,
            success=False,
            result=_error_response(error_code, error),
            error=error,
            error_code=error_code,
            started_at=started_at,
            started_monotonic=started_monotonic,
        )

    @staticmethod
    def _result(
        intent: ToolCallIntent,
        status: ToolExecutionStatus,
        *,
        success: bool,
        result: Any = None,
        changes: dict[str, Any] | None = None,
        error: str | None = None,
        error_code: str | None = None,
        policy_decision: dict[str, Any] | None = None,
        budget_decision: dict[str, Any] | None = None,
        execution_record_id: str | None = None,
        execution_record_status: str | None = None,
        execution_record_action: str | None = None,
        started_at: datetime,
        started_monotonic: float,
    ) -> ToolExecutionResult:
        return ToolExecutionResult(
            contract_version=CONTRACT_VERSION,
            call_id=intent.call_id,
            run_id=intent.run_id,
            step_id=intent.step_id,
            agent_id=intent.agent_id,
            tool_name=intent.tool_name,
            status=status,
            success=success,
            result=result,
            changes=changes or {},
            error=error,
            error_code=error_code,
            execution_locus=ToolExecutionLocus.GATEWAY,
            policy_decision=policy_decision or {},
            budget_decision=budget_decision or {},
            execution_record_id=execution_record_id,
            execution_record_status=execution_record_status,
            execution_record_action=execution_record_action,
            started_at=started_at,
            completed_at=datetime.now(UTC),
            duration_ms=round((time.monotonic() - started_monotonic) * 1000, 4),
            provenance={"contract_version": CONTRACT_VERSION},
        )


def _classify_status(
    success: bool, response: Any
) -> ToolExecutionStatus:
    if success:
        return ToolExecutionStatus.SUCCEEDED
    code = _error_code(response)
    policy = _policy_decision(response)
    if policy.get("decision") in {"DENY", "POLICY_DENY", "POLICY_DENIED"}:
        return ToolExecutionStatus.POLICY_DENIED
    if code in {"POLICY_DENY", "POLICY_DENIED", "PERMISSION_DENIED", "UNAUTHORIZED"}:
        return ToolExecutionStatus.POLICY_DENIED
    return ToolExecutionStatus.FAILED


def _policy_decision(response: Any) -> dict[str, Any]:
    if isinstance(response, dict) and isinstance(response.get("policy_decision"), dict):
        return dict(response["policy_decision"])
    return {}


def _error_code(response: Any) -> str | None:
    if not isinstance(response, dict):
        return None
    code = response.get("error_code") or response.get("error")
    return str(code) if code else None


def _error_message(response: Any) -> str | None:
    if not isinstance(response, dict):
        return str(response) if response else None
    return str(response.get("message") or response.get("error") or "Tool execution failed")


def _actual_cost(response: Any, estimated: int) -> int:
    for container in (response, response.get("result") if isinstance(response, dict) else None):
        if not isinstance(container, dict):
            continue
        for key in ("tokens_used", "token_cost", "cost"):
            value = container.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
    return estimated


def _error_response(error_code: str, message: str) -> dict[str, Any]:
    return {
        "success": False,
        "error_code": error_code,
        "error": message,
        "policy_decision": {},
        "state_changed": False,
    }


def _validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> str | None:
    """Validate the JSON-schema subset used by the tool registry."""

    if schema.get("type", "object") != "object":
        return None
    required = schema.get("required", [])
    for name in required:
        if name not in arguments:
            return f"Missing required argument '{name}'"
    properties = schema.get("properties", {})
    for name, value in arguments.items():
        property_schema = properties.get(name)
        if property_schema is None:
            if schema.get("additionalProperties") is False:
                return f"Unexpected argument '{name}'"
            continue
        error = _validate_value(property_schema, value, name)
        if error:
            return error
    return None


def _validate_value(schema: dict[str, Any], value: Any, path: str) -> str | None:
    expected = schema.get("type")
    if expected is None:
        return None
    if expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"Argument '{path}' must be integer"
        return None
    if expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"Argument '{path}' must be number"
        return None
    expected_type = _JSON_TYPES.get(expected)
    if expected_type is not None and not isinstance(value, expected_type):
        return f"Argument '{path}' must be {expected}"
    if expected == "object" and isinstance(value, dict):
        return _validate_arguments(schema, value)
    return None
