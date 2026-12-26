"""Strict Experiment Execution State Machine for ARGUS F6.16."""

from __future__ import annotations

import time
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ExperimentLifecycleState(str, Enum):
    """Explicit lifecycle states for ARGUS experiment execution."""

    CREATED = "CREATED"
    PRECHECK = "PRECHECK"
    ADMITTED = "ADMITTED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"
    CANCELLED = "CANCELLED"
    INVALID = "INVALID"
    ANALYSIS_BLOCKED = "ANALYSIS_BLOCKED"
    ANALYZED = "ANALYZED"

    @property
    def is_terminal(self) -> bool:
        return self in {
            ExperimentLifecycleState.COMPLETED,
            ExperimentLifecycleState.FAILED,
            ExperimentLifecycleState.INTERRUPTED,
            ExperimentLifecycleState.CANCELLED,
            ExperimentLifecycleState.INVALID,
            ExperimentLifecycleState.ANALYSIS_BLOCKED,
            ExperimentLifecycleState.ANALYZED,
        }

    @property
    def allows_analysis(self) -> bool:
        return self == ExperimentLifecycleState.COMPLETED


ALLOWED_TRANSITIONS: dict[ExperimentLifecycleState, frozenset[ExperimentLifecycleState]] = {
    ExperimentLifecycleState.CREATED: frozenset({
        ExperimentLifecycleState.PRECHECK,
        ExperimentLifecycleState.CANCELLED,
        ExperimentLifecycleState.FAILED,
        ExperimentLifecycleState.INVALID,
    }),
    ExperimentLifecycleState.PRECHECK: frozenset({
        ExperimentLifecycleState.ADMITTED,
        ExperimentLifecycleState.FAILED,
        ExperimentLifecycleState.INVALID,
        ExperimentLifecycleState.CANCELLED,
    }),
    ExperimentLifecycleState.ADMITTED: frozenset({
        ExperimentLifecycleState.RUNNING,
        ExperimentLifecycleState.CANCELLED,
        ExperimentLifecycleState.FAILED,
        ExperimentLifecycleState.INVALID,
    }),
    ExperimentLifecycleState.RUNNING: frozenset({
        ExperimentLifecycleState.COMPLETED,
        ExperimentLifecycleState.FAILED,
        ExperimentLifecycleState.INTERRUPTED,
        ExperimentLifecycleState.CANCELLED,
        ExperimentLifecycleState.INVALID,
    }),
    ExperimentLifecycleState.COMPLETED: frozenset({
        ExperimentLifecycleState.ANALYZED,
        ExperimentLifecycleState.ANALYSIS_BLOCKED,
        ExperimentLifecycleState.INVALID,
    }),
    ExperimentLifecycleState.FAILED: frozenset({
        ExperimentLifecycleState.ANALYSIS_BLOCKED,
    }),
    ExperimentLifecycleState.INTERRUPTED: frozenset({
        ExperimentLifecycleState.ANALYSIS_BLOCKED,
        ExperimentLifecycleState.RUNNING,  # Allow resume if explicitly supported
    }),
    ExperimentLifecycleState.CANCELLED: frozenset({
        ExperimentLifecycleState.ANALYSIS_BLOCKED,
    }),
    ExperimentLifecycleState.INVALID: frozenset({
        ExperimentLifecycleState.ANALYSIS_BLOCKED,
    }),
    ExperimentLifecycleState.ANALYSIS_BLOCKED: frozenset(),
    ExperimentLifecycleState.ANALYZED: frozenset(),
}


class InvalidLifecycleTransitionError(ValueError):
    """Raised when an illegal experiment lifecycle transition is attempted."""


def validate_lifecycle_transition(
    current: ExperimentLifecycleState | str,
    target: ExperimentLifecycleState | str,
) -> ExperimentLifecycleState:
    """Validate that transition from current to target state is legally permitted."""
    curr_state = (
        current
        if isinstance(current, ExperimentLifecycleState)
        else ExperimentLifecycleState(str(current).upper())
    )
    targ_state = (
        target
        if isinstance(target, ExperimentLifecycleState)
        else ExperimentLifecycleState(str(target).upper())
    )

    allowed = ALLOWED_TRANSITIONS.get(curr_state, frozenset())
    if targ_state not in allowed:
        allowed_names = ", ".join(sorted(s.value for s in allowed)) or "NONE (terminal state)"
        raise InvalidLifecycleTransitionError(
            f"Illegal experiment lifecycle transition: {curr_state.value} -> {targ_state.value}. "
            f"Allowed next states from {curr_state.value}: [{allowed_names}]."
        )
    return targ_state


class StateTransitionEvent(BaseModel):
    """Audit log record for an experiment state change."""

    from_state: ExperimentLifecycleState
    to_state: ExperimentLifecycleState
    timestamp: float = Field(default_factory=time.time)
    reason: str = Field(default="")
    context: dict[str, Any] = Field(default_factory=dict)


class ExperimentStateMachine:
    """State machine enforcing explicit transitions and immutable lifecycle history."""

    def __init__(self, experiment_id: str, initial_state: ExperimentLifecycleState = ExperimentLifecycleState.CREATED) -> None:
        self.experiment_id = experiment_id
        self._current_state = initial_state
        self._history: list[StateTransitionEvent] = [
            StateTransitionEvent(
                from_state=initial_state,
                to_state=initial_state,
                reason="Initial state creation",
            )
        ]

    @property
    def current_state(self) -> ExperimentLifecycleState:
        return self._current_state

    @property
    def state(self) -> ExperimentLifecycleState:
        return self._current_state

    @property
    def history(self) -> list[StateTransitionEvent]:
        return list(self._history)

    def transition_to(
        self,
        target_state: ExperimentLifecycleState | str,
        reason: str = "",
        context: dict[str, Any] | None = None,
    ) -> ExperimentLifecycleState:
        """Validate and apply a state transition."""
        validated_target = validate_lifecycle_transition(self._current_state, target_state)
        event = StateTransitionEvent(
            from_state=self._current_state,
            to_state=validated_target,
            reason=reason,
            context=context or {},
        )
        self._history.append(event)
        self._current_state = validated_target
        return validated_target

    def transition(
        self,
        target_state: ExperimentLifecycleState | str,
        reason: str = "",
        context: dict[str, Any] | None = None,
    ) -> ExperimentLifecycleState:
        """Alias for transition_to."""
        return self.transition_to(target_state, reason=reason, context=context)
        return self._current_state

    def fail(self, reason: str, context: dict[str, Any] | None = None) -> ExperimentLifecycleState:
        """Convenience method to transition to FAILED."""
        return self.transition_to(ExperimentLifecycleState.FAILED, reason=reason, context=context)

    def invalidate(self, reason: str, context: dict[str, Any] | None = None) -> ExperimentLifecycleState:
        """Convenience method to transition to INVALID."""
        return self.transition_to(ExperimentLifecycleState.INVALID, reason=reason, context=context)
