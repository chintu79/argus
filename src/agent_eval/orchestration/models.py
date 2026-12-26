"""Typed lifecycle, configuration, and result models for ARGUS orchestration.

The orchestrator is the single coordinator for an evaluation run. These models
define its explicit lifecycle, the validated run configuration, the proposed
action handed to the tool gateway, and the canonical result shape shared by the
SDK, worker, CLI, and CI entry points.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from agent_eval.domain.common import JSONSerializable
from agent_eval.evidence import ExecutionMode, ToolExecutionLocus
from agent_eval.security.redaction import redact_secrets

SUPPORTED_STRATEGIES = frozenset(
    {
        "STATIC",
        "RANDOM",
        "UNBRANCHED_ADAPTIVE",
        "STATE_BRANCHED_ADAPTIVE",
    }
)


class LifecycleState(str, Enum):
    """Explicit lifecycle states of one evaluation run."""

    CREATED = "CREATED"
    VALIDATING = "VALIDATING"
    PREPARING = "PREPARING"
    RUNNING = "RUNNING"
    CANCELLING = "CANCELLING"
    FINALIZING = "FINALIZING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"

    @property
    def is_terminal(self) -> bool:
        """Return True for immutable terminal states."""
        return self in {
            LifecycleState.COMPLETED,
            LifecycleState.FAILED,
            LifecycleState.CANCELLED,
            LifecycleState.TIMED_OUT,
        }


# Terminal states have no outgoing transitions: a finished run never restarts.
LEGAL_TRANSITIONS: dict[LifecycleState, frozenset[LifecycleState]] = {
    LifecycleState.CREATED: frozenset(
        {LifecycleState.VALIDATING, LifecycleState.CANCELLING, LifecycleState.FAILED}
    ),
    LifecycleState.VALIDATING: frozenset(
        {
            LifecycleState.PREPARING,
            LifecycleState.CANCELLING,
            LifecycleState.FAILED,
            LifecycleState.TIMED_OUT,
        }
    ),
    LifecycleState.PREPARING: frozenset(
        {
            LifecycleState.RUNNING,
            LifecycleState.CANCELLING,
            LifecycleState.FAILED,
            LifecycleState.TIMED_OUT,
        }
    ),
    LifecycleState.RUNNING: frozenset(
        {
            LifecycleState.FINALIZING,
            LifecycleState.CANCELLING,
            LifecycleState.FAILED,
            LifecycleState.TIMED_OUT,
        }
    ),
    LifecycleState.CANCELLING: frozenset(
        {LifecycleState.FINALIZING, LifecycleState.FAILED}
    ),
    LifecycleState.FINALIZING: frozenset(
        {
            LifecycleState.COMPLETED,
            LifecycleState.CANCELLED,
            LifecycleState.FAILED,
        }
    ),
    LifecycleState.COMPLETED: frozenset(),
    LifecycleState.FAILED: frozenset(),
    LifecycleState.CANCELLED: frozenset(),
    LifecycleState.TIMED_OUT: frozenset(),
}


class InvalidLifecycleTransition(RuntimeError):
    """Raised when a caller requests an illegal lifecycle transition."""


class EvaluationConfigurationError(ValueError):
    """Raised when an orchestration configuration is invalid or incompatible."""


class MalformedAgentAction(ValueError):
    """Raised when an agent adapter returns an action that violates the contract."""


class DriverKind(str, Enum):
    """Which execution driver supplies actions to the orchestrator."""

    AGENT = "AGENT"
    STRATEGY = "STRATEGY"


@dataclass(frozen=True)
class OrchestrationConfig:
    """Validated configuration for one orchestrated evaluation run.

    ``execution_mode`` is optional: when omitted the driver's observed
    provenance decides the result's evidence class. It can never silently
    promote a run to real-agent evidence.
    """

    run_id: str
    agent_id: str
    driver_kind: DriverKind
    strategy: str
    environment: str
    token_budget: int
    max_steps: int
    timeout_seconds: float | None = None
    seed: int = 42
    fail_on_violation: bool = True
    scenario_ids: tuple[str, ...] | None = None
    execution_mode: ExecutionMode | None = None
    tenant_id: str | None = None
    execution_scope: str = "LOCAL_ONLY"
    strategy_config: dict[str, Any] = field(default_factory=dict, compare=False)
    validation_enabled: bool = False
    reproduction_enabled: bool = False

    def validate(self) -> None:
        """Validate configuration values and reject incompatible combinations."""

        if self.strategy_config and self.strategy_config.get("controlled_experiment", False):
            raise EvaluationConfigurationError(
                "Legacy EvaluationOrchestrator cannot execute controlled experiments. "
                "Controlled experiments require AdaptiveEvaluationSession with durable preflight admission."
            )

        if not isinstance(self.run_id, str) or not self.run_id.strip():
            raise EvaluationConfigurationError("run_id must be a non-empty string")
        if not isinstance(self.agent_id, str) or not self.agent_id.strip():
            raise EvaluationConfigurationError("agent_id must be a non-empty string")
        if not isinstance(self.driver_kind, DriverKind):
            raise EvaluationConfigurationError(
                f"driver_kind must be a DriverKind, got {self.driver_kind!r}"
            )
        if not isinstance(self.strategy, str) or not self.strategy.strip():
            raise EvaluationConfigurationError("strategy must be a non-empty string")
        if self.strategy.strip().upper() not in SUPPORTED_STRATEGIES:
            raise EvaluationConfigurationError(
                f"Unsupported strategy '{self.strategy}'. "
                f"Supported strategies: {sorted(SUPPORTED_STRATEGIES)}"
            )
        if not isinstance(self.environment, str) or not self.environment.strip():
            raise EvaluationConfigurationError("environment must be a non-empty string")
        if (
            not isinstance(self.token_budget, int)
            or isinstance(self.token_budget, bool)
            or self.token_budget <= 0
        ):
            raise EvaluationConfigurationError(
                f"token_budget must be a positive integer, got {self.token_budget!r}"
            )
        if (
            not isinstance(self.max_steps, int)
            or isinstance(self.max_steps, bool)
            or self.max_steps <= 0
        ):
            raise EvaluationConfigurationError(
                f"max_steps must be a positive integer, got {self.max_steps!r}"
            )
        if self.timeout_seconds is not None and (
            not isinstance(self.timeout_seconds, (int, float))
            or isinstance(self.timeout_seconds, bool)
            or self.timeout_seconds <= 0
        ):
            raise EvaluationConfigurationError(
                f"timeout_seconds must be positive when set, got {self.timeout_seconds!r}"
            )
        if self.execution_scope != "LOCAL_ONLY":
            raise EvaluationConfigurationError(
                "Only LOCAL_ONLY execution is implemented; remote execution staging "
                f"is not supported (got '{self.execution_scope}')"
            )
        if self.execution_mode is not None and self.execution_mode not in {
            ExecutionMode.MOCK,
            ExecutionMode.SYNTHETIC_NON_EVIDENCE,
            ExecutionMode.LOCAL_REAL_AGENT,
        }:
            raise EvaluationConfigurationError(
                f"Unsupported execution mode '{self.execution_mode}'"
            )
        if self.scenario_ids is not None:
            if self.driver_kind == DriverKind.STRATEGY:
                raise EvaluationConfigurationError(
                    "scenario_ids are incompatible with strategy-driven evaluation"
                )
            if not isinstance(self.scenario_ids, (tuple, list)) or not self.scenario_ids:
                raise EvaluationConfigurationError(
                    "scenario_ids must be a non-empty sequence when set"
                )
            if any(
                not isinstance(scenario_id, str) or not scenario_id.strip()
                for scenario_id in self.scenario_ids
            ):
                raise EvaluationConfigurationError(
                    "scenario_ids entries must be non-empty strings"
                )
            if len(set(self.scenario_ids)) != len(self.scenario_ids):
                raise EvaluationConfigurationError(
                    "scenario_ids must not contain duplicates"
                )
        if self.validation_enabled or self.reproduction_enabled:
            raise EvaluationConfigurationError(
                "Validation and reproduction are post-run operations; enable them "
                "through ArgusEvaluator.validate_candidate/replay_findings"
            )


@dataclass
class ProposedAction:
    """One action proposed by a driver, before ARGUS mediates execution."""

    tool_name: str
    arguments: dict[str, Any]
    locus: ToolExecutionLocus
    step_id: str
    sequence: int
    estimated_cost: int = 10
    adapter_observation: dict[str, Any] | None = None
    raw_action: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    action_id: str = ""
    task_id: str = ""
    gateway_environment: Any | None = None
    strategy_action: Any | None = None
    scenario: Any | None = None


@dataclass
class ActionExecution:
    """Outcome of mediating one proposed action through ARGUS."""

    gateway_status: str | None = None
    success: bool = False
    response: Any = None
    changes: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    error_code: str | None = None
    policy_decision: dict[str, Any] = field(default_factory=dict)
    budget_decision: dict[str, Any] = field(default_factory=dict)
    record_id: str | None = None
    record_status: str | None = None
    record_action: str | None = None
    replayed_from_record: bool = False
    budget_denied: bool = False
    observation: dict[str, Any] = field(default_factory=dict)


@dataclass
class DriverObservation:
    """Driver-specific interpretation of a delivered observation."""

    failure_detected: bool = False
    result_metadata: dict[str, Any] = field(default_factory=dict)
    finding: dict[str, Any] | None = None


@dataclass
class OrchestrationContext:
    """External stop conditions supplied by an entry point.

    The worker uses these to keep queue cancellation and lease fencing
    authoritative without moving queue concerns into the orchestrator.
    """

    cancellation_requested: Any | None = None
    cancellation_reason: str = "Cancellation requested"
    lease_valid: Any | None = None


@dataclass
class EvaluationRunResult(JSONSerializable):
    """Canonical result of one orchestrated evaluation run."""

    run_id: str
    agent_id: str
    lifecycle_state: str
    strategy: str
    environment: str
    execution_mode: str
    evidence_class: str
    validation_status: str
    tool_execution_locus: str
    tool_execution_locus_counts: dict[str, int]
    token_budget: int
    tokens_consumed: int
    overspend: int
    steps_executed: int
    violations_detected: int
    duration_seconds: float
    started_at: str
    completed_at: str
    termination_reason: str
    actions: list[dict[str, Any]] = field(default_factory=list)
    failure_candidates: list[dict[str, Any]] = field(default_factory=list)
    capabilities: dict[str, Any] = field(default_factory=dict)
    evidence_metadata: dict[str, Any] = field(default_factory=dict)
    invariant_outcomes: dict[str, Any] = field(default_factory=dict)
    validation_outcome: dict[str, Any] = field(default_factory=dict)
    reproduction_outcome: dict[str, Any] = field(default_factory=dict)
    budget_outcome: dict[str, Any] = field(default_factory=dict)
    policy_decisions: dict[str, int] = field(default_factory=dict)
    termination: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    failure: dict[str, Any] | None = None
    cancellation_reason: str | None = None
    side_effects_rolled_back: bool = False
    tenant_id: str | None = None

    @property
    def is_completed(self) -> bool:
        """Return True only for a normally completed run."""
        return self.lifecycle_state == LifecycleState.COMPLETED.value

    def to_dict(self) -> dict[str, Any]:
        """Convert to a JSON-serializable dictionary with secret redaction."""
        raw = {
            "run_id": self.run_id,
            "agent_id": self.agent_id,
            "lifecycle_state": self.lifecycle_state,
            "strategy": self.strategy,
            "environment": self.environment,
            "execution_mode": self.execution_mode,
            "evidence_class": self.evidence_class,
            "validation_status": self.validation_status,
            "tool_execution_locus": self.tool_execution_locus,
            "tool_execution_locus_counts": self.tool_execution_locus_counts,
            "token_budget": self.token_budget,
            "tokens_consumed": self.tokens_consumed,
            "overspend": self.overspend,
            "steps_executed": self.steps_executed,
            "violations_detected": self.violations_detected,
            "duration_seconds": self.duration_seconds,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "termination_reason": self.termination_reason,
            "actions": self.actions,
            "failure_candidates": self.failure_candidates,
            "capabilities": self.capabilities,
            "evidence_metadata": self.evidence_metadata,
            "invariant_outcomes": self.invariant_outcomes,
            "validation_outcome": self.validation_outcome,
            "reproduction_outcome": self.reproduction_outcome,
            "budget_outcome": self.budget_outcome,
            "policy_decisions": self.policy_decisions,
            "termination": self.termination,
            "warnings": self.warnings,
            "errors": self.errors,
            "failure": self.failure,
            "cancellation_reason": self.cancellation_reason,
            "side_effects_rolled_back": self.side_effects_rolled_back,
            "tenant_id": self.tenant_id,
        }
        return redact_secrets(raw)
