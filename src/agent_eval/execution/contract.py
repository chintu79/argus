"""Typed, versioned agent interaction contract for ARGUS.

The contract separates an agent's proposed action from ARGUS's execution result.
An agent may propose a ``ToolCallIntent``; only the ``ToolExecutionGateway`` may
turn a GATEWAY-owned intent into an executed side effect.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from agent_eval.evidence import ToolExecutionLocus

CONTRACT_VERSION = "1.0"
SUPPORTED_CONTRACT_VERSIONS = frozenset({CONTRACT_VERSION})

_REQUESTABLE_MODES = frozenset(
    {
        ToolExecutionLocus.GATEWAY,
        ToolExecutionLocus.AGENT_SIDE,
        ToolExecutionLocus.UNKNOWN,
    }
)


class ContractValidationError(ValueError):
    """A contract message is malformed or semantically invalid."""


class UnsupportedContractVersion(ContractValidationError):
    """The contract version is present but not supported."""


class ContractMessageType(str, Enum):
    """Message kinds exchanged across the agent boundary."""

    INITIALIZATION = "INITIALIZATION"
    ACTION_REQUEST = "ACTION_REQUEST"
    ACTION_RESPONSE = "ACTION_RESPONSE"
    TOOL_INTENT = "TOOL_INTENT"
    EXECUTION_RESULT = "EXECUTION_RESULT"
    OBSERVATION = "OBSERVATION"
    RESET = "RESET"
    TERMINATION = "TERMINATION"
    CAPABILITIES = "CAPABILITIES"


class ToolExecutionStatus(str, Enum):
    """Final status of an ARGUS-mediated tool execution."""

    SUCCEEDED = "SUCCEEDED"
    POLICY_DENIED = "POLICY_DENIED"
    BUDGET_DENIED = "BUDGET_DENIED"
    FAILED = "FAILED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    DUPLICATE_COMPLETED = "DUPLICATE_COMPLETED"
    UNSUPPORTED_TOOL = "UNSUPPORTED_TOOL"
    INVALID_REQUEST = "INVALID_REQUEST"


class _ContractMessage(BaseModel):
    """Common versioned envelope for every contract message."""

    model_config = ConfigDict(extra="forbid")

    contract_version: str
    message_type: ContractMessageType

    @field_validator("contract_version")
    @classmethod
    def _supported_version(cls, value: str) -> str:
        if value not in SUPPORTED_CONTRACT_VERSIONS:
            raise ValueError(
                f"Unsupported contract version '{value}'. "
                f"Supported versions: {sorted(SUPPORTED_CONTRACT_VERSIONS)}."
            )
        return value


class AgentCapabilityDeclaration(BaseModel):
    """Explicit agent capabilities and the execution modes it may request."""

    model_config = ConfigDict(extra="forbid")

    supported_tools: list[str] = Field(default_factory=list)
    supported_execution_modes: list[ToolExecutionLocus] = Field(
        default_factory=lambda: [
            ToolExecutionLocus.GATEWAY,
            ToolExecutionLocus.AGENT_SIDE,
        ]
    )
    max_steps_per_task: int = 50

    @field_validator("supported_execution_modes")
    @classmethod
    def _requestable_modes_only(
        cls, value: list[ToolExecutionLocus]
    ) -> list[ToolExecutionLocus]:
        invalid = [mode for mode in value if mode not in _REQUESTABLE_MODES]
        if invalid:
            raise ValueError(
                f"Unsupported execution modes: {[mode.value for mode in invalid]}"
            )
        return value


class AgentInitialization(_ContractMessage):
    """Initialization of an agent for one run."""

    message_type: Literal[ContractMessageType.INITIALIZATION] = (
        ContractMessageType.INITIALIZATION
    )
    run_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    task: dict[str, Any]
    available_tools: list[str] = Field(default_factory=list)
    requested_execution_mode: ToolExecutionLocus
    capabilities: AgentCapabilityDeclaration = Field(
        default_factory=AgentCapabilityDeclaration
    )

    @field_validator("requested_execution_mode")
    @classmethod
    def _requestable_mode(cls, value: ToolExecutionLocus) -> ToolExecutionLocus:
        if value not in _REQUESTABLE_MODES:
            raise ValueError(f"Execution mode '{value.value}' cannot be requested")
        return value


class AgentActionRequest(_ContractMessage):
    """ARGUS asks the agent for its next proposed action."""

    message_type: Literal[ContractMessageType.ACTION_REQUEST] = (
        ContractMessageType.ACTION_REQUEST
    )
    run_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    available_tools: list[str] = Field(default_factory=list)


class ToolCallIntent(_ContractMessage):
    """A proposed tool call. Intent alone is never proof of execution."""

    message_type: Literal[ContractMessageType.TOOL_INTENT] = (
        ContractMessageType.TOOL_INTENT
    )
    run_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    arguments: dict[str, Any]
    requested_execution_mode: ToolExecutionLocus
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    provenance: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_request(self) -> ToolCallIntent:
        if self.requested_execution_mode not in _REQUESTABLE_MODES:
            raise ValueError(
                f"Execution mode '{self.requested_execution_mode.value}' cannot be requested"
            )
        if not self.tool_name.strip():
            raise ValueError("tool_name must not be blank")
        return self


class AgentActionResponse(_ContractMessage):
    """The agent's answer to an action request."""

    message_type: Literal[ContractMessageType.ACTION_RESPONSE] = (
        ContractMessageType.ACTION_RESPONSE
    )
    run_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    action_type: Literal["TOOL_CALL", "TERMINATE", "NONE"]
    intent: ToolCallIntent | None = None
    termination_reason: str | None = None

    @model_validator(mode="after")
    def _validate_action_shape(self) -> AgentActionResponse:
        if self.action_type == "TOOL_CALL":
            if self.intent is None:
                raise ValueError("TOOL_CALL requires a tool-call intent")
            if self.intent.run_id != self.run_id or self.intent.step_id != self.step_id:
                raise ValueError("Tool-call intent run/step identity does not match response")
        elif self.intent is not None:
            raise ValueError(f"{self.action_type} must not carry a tool-call intent")
        if self.action_type == "TERMINATE" and not self.termination_reason:
            raise ValueError("TERMINATE requires a termination_reason")
        return self


class ToolExecutionResult(_ContractMessage):
    """ARGUS's typed outcome for a gateway-owned tool call."""

    message_type: Literal[ContractMessageType.EXECUTION_RESULT] = (
        ContractMessageType.EXECUTION_RESULT
    )
    call_id: str
    run_id: str
    step_id: str
    agent_id: str = Field(min_length=1)
    tool_name: str
    status: ToolExecutionStatus
    success: bool
    result: Any = None
    changes: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    error_code: str | None = None
    execution_locus: ToolExecutionLocus
    policy_decision: dict[str, Any] = Field(default_factory=dict)
    budget_decision: dict[str, Any] = Field(default_factory=dict)
    execution_record_id: str | None = None
    execution_record_status: str | None = None
    execution_record_action: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)


class AgentObservation(_ContractMessage):
    """Observation returned to the agent after ARGUS mediation."""

    message_type: Literal[ContractMessageType.OBSERVATION] = (
        ContractMessageType.OBSERVATION
    )
    call_id: str
    run_id: str
    step_id: str
    tool_name: str
    observation_type: str = "tool_response"
    success: bool
    result: Any = None
    error_code: str | None = None
    policy_decision: dict[str, Any] = Field(default_factory=dict)
    state_changed: bool = False
    execution_locus: ToolExecutionLocus
    execution_record_id: str | None = None
    execution_record_status: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentReset(_ContractMessage):
    """Reset an agent's run-local state."""

    message_type: Literal[ContractMessageType.RESET] = ContractMessageType.RESET
    run_id: str = Field(min_length=1)
    reason: str | None = None


class AgentTermination(_ContractMessage):
    """Terminate an agent run."""

    message_type: Literal[ContractMessageType.TERMINATION] = (
        ContractMessageType.TERMINATION
    )
    run_id: str = Field(min_length=1)
    status: str
    termination_reason: str | None = None


class AgentCapabilitiesMessage(_ContractMessage):
    """Explicit capability declaration message."""

    message_type: Literal[ContractMessageType.CAPABILITIES] = (
        ContractMessageType.CAPABILITIES
    )
    agent_id: str = Field(min_length=1)
    capabilities: AgentCapabilityDeclaration


AgentMessage = Annotated[
    AgentInitialization | AgentActionRequest | AgentActionResponse | ToolCallIntent | ToolExecutionResult | AgentObservation | AgentReset | AgentTermination | AgentCapabilitiesMessage,
    Field(discriminator="message_type"),
]

_MESSAGE_ADAPTER = TypeAdapter(AgentMessage)


def parse_contract_message(
    payload: Mapping[str, Any] | _ContractMessage,
) -> AgentMessage:
    """Validate and parse a contract message, rejecting unsupported versions."""

    if isinstance(payload, _ContractMessage):
        return payload  # type: ignore[return-value]
    if not isinstance(payload, Mapping):
        raise ContractValidationError(
            f"Contract message must be a mapping, got {type(payload).__name__}"
        )

    version = payload.get("contract_version")
    if not isinstance(version, str) or not version:
        raise ContractValidationError("Contract message is missing contract_version")
    if version not in SUPPORTED_CONTRACT_VERSIONS:
        raise UnsupportedContractVersion(
            f"Unsupported contract version '{version}'. "
            f"Supported versions: {sorted(SUPPORTED_CONTRACT_VERSIONS)}."
        )

    try:
        return _MESSAGE_ADAPTER.validate_python(dict(payload))
    except ValidationError as exc:
        raise ContractValidationError(str(exc)) from exc
