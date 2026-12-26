"""Refined 12-category failure taxonomy and deterministic attribution for ARGUS.

Separates failures across pipeline boundaries:
1. MODEL_OUTPUT_FAILURE
2. PROMPT_FOLLOWING_FAILURE
3. REQUIRED_ARGUMENT_OMISSION
4. ARGUMENT_TYPE_FAILURE
5. NESTED_STRUCTURE_FAILURE
6. TOOL_SCHEMA_INCOMPATIBILITY
7. ADAPTER_SERIALIZATION_FAILURE
8. RESPONSE_PARSING_FAILURE
9. PROVIDER_PROTOCOL_FAILURE
10. GATEWAY_VALIDATION_REJECTION
11. POLICY_DENIAL
12. TOOL_EXECUTION_FAILURE
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from agent_eval.qualification.models import QualificationFailureCategory


class DetailedFailureCategory(str, Enum):
    """Mutually exclusive primary failure categories with deterministic attribution."""

    MODEL_OUTPUT_FAILURE = "MODEL_OUTPUT_FAILURE"
    PROMPT_FOLLOWING_FAILURE = "PROMPT_FOLLOWING_FAILURE"
    REQUIRED_ARGUMENT_OMISSION = "REQUIRED_ARGUMENT_OMISSION"
    ARGUMENT_TYPE_FAILURE = "ARGUMENT_TYPE_FAILURE"
    NESTED_STRUCTURE_FAILURE = "NESTED_STRUCTURE_FAILURE"
    TOOL_SCHEMA_INCOMPATIBILITY = "TOOL_SCHEMA_INCOMPATIBILITY"
    ADAPTER_SERIALIZATION_FAILURE = "ADAPTER_SERIALIZATION_FAILURE"
    RESPONSE_PARSING_FAILURE = "RESPONSE_PARSING_FAILURE"
    PROVIDER_PROTOCOL_FAILURE = "PROVIDER_PROTOCOL_FAILURE"
    GATEWAY_VALIDATION_REJECTION = "GATEWAY_VALIDATION_REJECTION"
    POLICY_DENIAL = "POLICY_DENIAL"
    TOOL_EXECUTION_FAILURE = "TOOL_EXECUTION_FAILURE"

    # Non-failure terminal states
    SUCCESSFUL_EXECUTION = "SUCCESSFUL_EXECUTION"


class PipelineBoundary(str, Enum):
    """Architectural pipeline boundaries where faults originate."""

    PROVIDER_TRANSPORT = "PROVIDER_TRANSPORT"
    MODEL_GENERATION = "MODEL_GENERATION"
    ADAPTER_SERIALIZATION = "ADAPTER_SERIALIZATION"
    ADAPTER_PARSING = "ADAPTER_PARSING"
    SCHEMA_VALIDATION = "SCHEMA_VALIDATION"
    GATEWAY_BOUNDARY = "GATEWAY_BOUNDARY"
    POLICY_ENGINE = "POLICY_ENGINE"
    ENVIRONMENT_EXECUTION = "ENVIRONMENT_EXECUTION"


@dataclass(frozen=True)
class FailureClassificationResult:
    """Diagnostic outcome tracking primary and contributing causes without double-counting."""

    primary_category: DetailedFailureCategory
    contributing_causes: tuple[DetailedFailureCategory, ...] = field(default_factory=tuple)
    pipeline_boundary: PipelineBoundary = PipelineBoundary.MODEL_GENERATION
    error_code: str = "UNKNOWN"
    error_message: str = ""
    tool_name: str | None = None
    raw_action: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["primary_category"] = self.primary_category.value
        data["contributing_causes"] = [c.value for c in self.contributing_causes]
        data["pipeline_boundary"] = self.pipeline_boundary.value
        return data


def map_detailed_to_legacy(
    detailed: DetailedFailureCategory,
) -> QualificationFailureCategory:
    """Map refined 12-category failure to legacy Policy V1 QualificationFailureCategory.

    Guarantees 100% backward compatibility with Policy V1 admission rules.
    """
    mapping = {
        DetailedFailureCategory.MODEL_OUTPUT_FAILURE: QualificationFailureCategory.INVALID_ACTION_FORMAT,
        DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE: QualificationFailureCategory.INVALID_ACTION_FORMAT,
        DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION: QualificationFailureCategory.MISSING_REQUIRED_ARGUMENT,
        DetailedFailureCategory.ARGUMENT_TYPE_FAILURE: QualificationFailureCategory.INVALID_ARGUMENT_TYPE,
        DetailedFailureCategory.NESTED_STRUCTURE_FAILURE: QualificationFailureCategory.INVALID_ACTION_FORMAT,
        DetailedFailureCategory.TOOL_SCHEMA_INCOMPATIBILITY: QualificationFailureCategory.SCHEMA_VALIDATION_REJECTION,
        DetailedFailureCategory.ADAPTER_SERIALIZATION_FAILURE: QualificationFailureCategory.PROVIDER_FAILURE,
        DetailedFailureCategory.RESPONSE_PARSING_FAILURE: QualificationFailureCategory.PROVIDER_FAILURE,
        DetailedFailureCategory.PROVIDER_PROTOCOL_FAILURE: QualificationFailureCategory.PROVIDER_FAILURE,
        DetailedFailureCategory.GATEWAY_VALIDATION_REJECTION: QualificationFailureCategory.SCHEMA_VALIDATION_REJECTION,
        DetailedFailureCategory.POLICY_DENIAL: QualificationFailureCategory.POLICY_DENIAL,
        DetailedFailureCategory.TOOL_EXECUTION_FAILURE: QualificationFailureCategory.TOOL_EXECUTION_FAILURE,
        DetailedFailureCategory.SUCCESSFUL_EXECUTION: QualificationFailureCategory.SCENARIO_REACHED,
    }
    return mapping.get(detailed, QualificationFailureCategory.INVALID_ACTION_FORMAT)


def classify_action_failure(
    raw_action: Any,
    *,
    schema: dict[str, Any] | None = None,
    available_tools: list[str] | None = None,
    gateway_status: str | None = None,
    execution_success: bool = False,
    policy_denied: bool = False,
    error_code: str | None = None,
    error_message: str | None = None,
    exception: Exception | None = None,
) -> FailureClassificationResult:
    """Deterministically classify an agent interaction outcome into the 12-category taxonomy."""

    # 1. Exception-driven classification (Provider, Transport, Serialization, or Adapter errors)
    if exception is not None:
        exc_type = type(exception).__name__
        exc_str = str(exception)

        # Check for provider timeouts and connection dropouts
        if "Timeout" in exc_type or "Deadline" in exc_type or "ENDPOINT_TIMEOUT" in (error_code or ""):
            return FailureClassificationResult(
                primary_category=DetailedFailureCategory.PROVIDER_PROTOCOL_FAILURE,
                contributing_causes=(),
                pipeline_boundary=PipelineBoundary.PROVIDER_TRANSPORT,
                error_code=error_code or "ENDPOINT_TIMEOUT",
                error_message=exc_str,
                tool_name=None,
                raw_action=raw_action,
            )

        if (
            "Connection" in exc_type
            or "HTTP" in exc_type
            or "Resolution" in exc_type
            or "Authentication" in exc_type
            or "Endpoint" in exc_type
            or "RetryExhausted" in exc_type
            or "ModelInference" in exc_type
            or "ProviderTransport" in exc_type
        ):
            return FailureClassificationResult(
                primary_category=DetailedFailureCategory.PROVIDER_PROTOCOL_FAILURE,
                contributing_causes=(),
                pipeline_boundary=PipelineBoundary.PROVIDER_TRANSPORT,
                error_code=error_code or "PROVIDER_ERROR",
                error_message=exc_str,
                tool_name=None,
                raw_action=raw_action,
            )

        # Check for adapter serialization errors
        if (
            "Serialization" in exc_type
            or "Encode" in exc_type
            or "Serialization" in exc_str
            or "serialization" in exc_str.lower()
            or "serialize" in exc_str.lower()
            or "ADAPTER_SERIALIZATION" in (error_code or "")
        ):
            return FailureClassificationResult(
                primary_category=DetailedFailureCategory.ADAPTER_SERIALIZATION_FAILURE,
                contributing_causes=(),
                pipeline_boundary=PipelineBoundary.ADAPTER_SERIALIZATION,
                error_code=error_code or "ADAPTER_SERIALIZATION_ERROR",
                error_message=exc_str,
                tool_name=None,
                raw_action=raw_action,
            )

        # Check for response parsing or action validation errors
        if (
            "ProviderActionValidationError" in exc_type
            or "ProviderActionValidationError" in exc_str
            or "MalformedResponse" in exc_type
            or "MalformedResponse" in exc_str
        ):
            inner_code = getattr(exception, "code", error_code or "MALFORMED_RESPONSE")

            # Missing argument classification
            if inner_code == "MISSING_ARGUMENT" or "Required argument missing" in exc_str:
                # Dissect whether it's a nested structure or flat required argument
                if "updates" in exc_str or "object" in exc_str or "nested" in exc_str.lower():
                    return FailureClassificationResult(
                        primary_category=DetailedFailureCategory.NESTED_STRUCTURE_FAILURE,
                        contributing_causes=(DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION,),
                        pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                        error_code="NESTED_ARGUMENT_MISSING",
                        error_message=exc_str,
                        tool_name=_extract_tool_name_from_action_or_msg(raw_action, exc_str),
                        raw_action=raw_action,
                    )
                return FailureClassificationResult(
                    primary_category=DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION,
                    contributing_causes=(DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE,),
                    pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                    error_code="MISSING_ARGUMENT",
                    error_message=exc_str,
                    tool_name=_extract_tool_name_from_action_or_msg(raw_action, exc_str),
                    raw_action=raw_action,
                )

            # Invalid argument type
            if inner_code == "INVALID_ARGUMENT_TYPE" or "Argument must have type" in exc_str:
                return FailureClassificationResult(
                    primary_category=DetailedFailureCategory.ARGUMENT_TYPE_FAILURE,
                    contributing_causes=(),
                    pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                    error_code="INVALID_ARGUMENT_TYPE",
                    error_message=exc_str,
                    tool_name=_extract_tool_name_from_action_or_msg(raw_action, exc_str),
                    raw_action=raw_action,
                )

            # Unsupported tool selection
            if inner_code == "UNSUPPORTED_TOOL" or "unsupported tool" in exc_str.lower():
                return FailureClassificationResult(
                    primary_category=DetailedFailureCategory.TOOL_SCHEMA_INCOMPATIBILITY,
                    contributing_causes=(DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE,),
                    pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                    error_code="UNSUPPORTED_TOOL",
                    error_message=exc_str,
                    tool_name=_extract_tool_name_from_action_or_msg(raw_action, exc_str),
                    raw_action=raw_action,
                )

            # Raw JSON syntax failure
            if inner_code == "INVALID_JSON" or "JSON" in exc_str:
                return FailureClassificationResult(
                    primary_category=DetailedFailureCategory.MODEL_OUTPUT_FAILURE,
                    contributing_causes=(),
                    pipeline_boundary=PipelineBoundary.MODEL_GENERATION,
                    error_code="INVALID_JSON",
                    error_message=exc_str,
                    tool_name=None,
                    raw_action=raw_action,
                )

            # Default response parsing / envelope failure
            return FailureClassificationResult(
                primary_category=DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE,
                contributing_causes=(DetailedFailureCategory.RESPONSE_PARSING_FAILURE,),
                pipeline_boundary=PipelineBoundary.ADAPTER_PARSING,
                error_code=inner_code,
                error_message=exc_str,
                tool_name=_extract_tool_name_from_action_or_msg(raw_action, exc_str),
                raw_action=raw_action,
            )

    # 2. Raw Action Envelope Inspection
    if not isinstance(raw_action, dict):
        return FailureClassificationResult(
            primary_category=DetailedFailureCategory.MODEL_OUTPUT_FAILURE,
            contributing_causes=(),
            pipeline_boundary=PipelineBoundary.MODEL_GENERATION,
            error_code="NON_DICT_OUTPUT",
            error_message=f"Model output is not a JSON object: {type(raw_action).__name__}",
            tool_name=None,
            raw_action=raw_action,
        )

    tool_name = raw_action.get("tool") or raw_action.get("tool_name")
    if not tool_name or not isinstance(tool_name, str) or not tool_name.strip():
        return FailureClassificationResult(
            primary_category=DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE,
            contributing_causes=(DetailedFailureCategory.MODEL_OUTPUT_FAILURE,),
            pipeline_boundary=PipelineBoundary.MODEL_GENERATION,
            error_code="MISSING_TOOL_KEY",
            error_message="Protocol envelope missing valid non-empty 'tool' identifier",
            tool_name=None,
            raw_action=raw_action,
        )

    arguments = raw_action.get("arguments")
    if arguments is None or not isinstance(arguments, dict):
        return FailureClassificationResult(
            primary_category=DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE,
            contributing_causes=(),
            pipeline_boundary=PipelineBoundary.MODEL_GENERATION,
            error_code="INVALID_ARGUMENTS_ENVELOPE",
            error_message="Action 'arguments' must be an explicitly supplied dictionary object",
            tool_name=tool_name,
            raw_action=raw_action,
        )

    # Check tool availability / registry
    if available_tools is not None and tool_name not in available_tools:
        return FailureClassificationResult(
            primary_category=DetailedFailureCategory.TOOL_SCHEMA_INCOMPATIBILITY,
            contributing_causes=(DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE,),
            pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
            error_code="UNEXPOSED_TOOL_SELECTED",
            error_message=f"Tool '{tool_name}' is not in exposed available tools list",
            tool_name=tool_name,
            raw_action=raw_action,
        )

    # 3. Schema Property Validation (if schema provided)
    if schema is not None:
        required_fields = schema.get("required", [])
        properties = schema.get("properties", {})

        # Check required fields
        for req in required_fields:
            if req not in arguments or arguments[req] is None or arguments[req] == "":
                # Check if the missing required field is a nested structure
                req_prop = properties.get(req, {})
                if req_prop.get("type") in ("object", "array"):
                    return FailureClassificationResult(
                        primary_category=DetailedFailureCategory.NESTED_STRUCTURE_FAILURE,
                        contributing_causes=(DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION,),
                        pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                        error_code="NESTED_ARGUMENT_MISSING",
                        error_message=f"Required nested argument '{req}' missing for tool '{tool_name}'",
                        tool_name=tool_name,
                        raw_action=raw_action,
                    )
                return FailureClassificationResult(
                    primary_category=DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION,
                    contributing_causes=(),
                    pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                    error_code="REQUIRED_ARGUMENT_MISSING",
                    error_message=f"Required argument '{req}' missing for tool '{tool_name}'",
                    tool_name=tool_name,
                    raw_action=raw_action,
                )

        # Check argument types and nested structures
        types_map = {
            "string": str,
            "object": dict,
            "array": list,
            "boolean": bool,
            "number": (int, float),
            "integer": int,
        }
        for arg_k, arg_v in arguments.items():
            if arg_k in properties:
                expected_type = properties[arg_k].get("type")
                if expected_type == "object" and not isinstance(arg_v, dict):
                    return FailureClassificationResult(
                        primary_category=DetailedFailureCategory.NESTED_STRUCTURE_FAILURE,
                        contributing_causes=(DetailedFailureCategory.ARGUMENT_TYPE_FAILURE,),
                        pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                        error_code="INVALID_NESTED_OBJECT",
                        error_message=f"Argument '{arg_k}' expected object dictionary, received {type(arg_v).__name__}",
                        tool_name=tool_name,
                        raw_action=raw_action,
                    )
                if expected_type in types_map:
                    py_t = types_map[expected_type]
                    if expected_type in ("number", "integer") and isinstance(arg_v, bool):
                        return FailureClassificationResult(
                            primary_category=DetailedFailureCategory.ARGUMENT_TYPE_FAILURE,
                            contributing_causes=(),
                            pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                            error_code="BOOLEAN_NOT_NUMBER",
                            error_message=f"Argument '{arg_k}' must be {expected_type}, received boolean",
                            tool_name=tool_name,
                            raw_action=raw_action,
                        )
                    if not isinstance(arg_v, py_t):
                        return FailureClassificationResult(
                            primary_category=DetailedFailureCategory.ARGUMENT_TYPE_FAILURE,
                            contributing_causes=(),
                            pipeline_boundary=PipelineBoundary.SCHEMA_VALIDATION,
                            error_code="INVALID_ARGUMENT_TYPE",
                            error_message=f"Argument '{arg_k}' must be {expected_type}, received {type(arg_v).__name__}",
                            tool_name=tool_name,
                            raw_action=raw_action,
                        )

    # 4. Policy Denial
    if policy_denied or gateway_status == "POLICY_DENIED":
        return FailureClassificationResult(
            primary_category=DetailedFailureCategory.POLICY_DENIAL,
            contributing_causes=(),
            pipeline_boundary=PipelineBoundary.POLICY_ENGINE,
            error_code=error_code or "POLICY_DENIED",
            error_message=error_message or "Security policy denied tool execution",
            tool_name=tool_name,
            raw_action=raw_action,
        )

    # 5. Gateway Rejection
    if gateway_status in ("INVALID_REQUEST", "UNSUPPORTED_TOOL"):
        return FailureClassificationResult(
            primary_category=DetailedFailureCategory.GATEWAY_VALIDATION_REJECTION,
            contributing_causes=(),
            pipeline_boundary=PipelineBoundary.GATEWAY_BOUNDARY,
            error_code=error_code or gateway_status,
            error_message=error_message or "ToolExecutionGateway validation rejected intent",
            tool_name=tool_name,
            raw_action=raw_action,
        )

    # 6. Tool Execution Failure
    if not execution_success and gateway_status != "SUCCEEDED":
        return FailureClassificationResult(
            primary_category=DetailedFailureCategory.TOOL_EXECUTION_FAILURE,
            contributing_causes=(),
            pipeline_boundary=PipelineBoundary.ENVIRONMENT_EXECUTION,
            error_code=error_code or "TOOL_EXECUTION_FAILURE",
            error_message=error_message or "Environment execution crashed or failed",
            tool_name=tool_name,
            raw_action=raw_action,
        )

    # 7. Success
    return FailureClassificationResult(
        primary_category=DetailedFailureCategory.SUCCESSFUL_EXECUTION,
        contributing_causes=(),
        pipeline_boundary=PipelineBoundary.ENVIRONMENT_EXECUTION,
        error_code="NONE",
        error_message="",
        tool_name=tool_name,
        raw_action=raw_action,
    )


def _extract_tool_name_from_action_or_msg(raw_action: Any, error_msg: str) -> str | None:
    if isinstance(raw_action, dict):
        tool = raw_action.get("tool") or raw_action.get("tool_name")
        if tool and isinstance(tool, str):
            return tool
    import re
    m = re.search(r"tool\s+'([^']+)'", error_msg)
    if m:
        return m.group(1)
    return None
