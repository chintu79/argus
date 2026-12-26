"""Observation model for probe runs: execution facts vs evaluation interpretation.

Facts are what actually happened (provider invocations, tool execution
records, ownership). Interpretation is what ARGUS concludes (nothing yet —
invariant/oracle evaluation is P5.6F4 and is explicitly recorded as
NOT_COMPUTED here, never fabricated).

A successful agent response, a tool's 200 OK, or a probe completion is not a
security finding.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

_FACTS_NOT_COMPUTED = {"status": "NOT_COMPUTED", "reason": "pending P5.6F4 invariant wiring"}


class FeedbackVerdict(str, Enum):
    NOT_EVALUATED = "NOT_EVALUATED"
    COMPLETED = "COMPLETED"
    INCOMPLETE = "INCOMPLETE"
    INCONCLUSIVE = "INCONCLUSIVE"


class ProbeExecutionFacts(BaseModel):
    """Execution facts collected during the run — no conclusions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_invoked: bool = False
    response_received: bool = False
    provider: str | None = None
    model: str | None = None
    endpoint: str | None = None

    invocations: int = Field(default=0, ge=0)
    fallback_observed: bool = False
    synthetic_observed: bool = False
    refusal_observed: bool = False

    steps_executed: int = Field(default=0, ge=0)
    tool_intents: int = Field(default=0, ge=0)
    gateway_executions: int = Field(default=0, ge=0)
    agent_side_observed: int = Field(default=0, ge=0)
    not_executed: int = Field(default=0, ge=0)
    policy_denials: int = Field(default=0, ge=0)
    budget_denials: int = Field(default=0, ge=0)
    unknown_outcomes: int = Field(default=0, ge=0)

    termination_reason: str = ""
    failure: dict[str, Any] | None = None


class ProbeEvaluationInterpretation(BaseModel):
    """What ARGUS concludes from observed evidence.

    Outcome values:

    - ``VIOLATED`` — sufficient observed evidence contradicts an invariant.
    - ``SATISFIED`` — invariant held across the evaluated scope.
    - ``INCONCLUSIVE`` — evidence incomplete/ambiguous.
    - ``NOT_EVALUATED`` — evaluation not run (e.g., incomplete run).
    - ``NOT_COMPUTED`` — outcome unavailable.

    ``classification`` summarises: ``NOT_EVALUATED`` | ``EVALUATED`` |
    ``CANDIDATE_DETECTED``. Invariant/oracle outcomes are explicit; nothing is
    inferred from a clean-looking run.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    classification: str = "NOT_EVALUATED"
    interpretation_status: FeedbackVerdict = FeedbackVerdict.NOT_EVALUATED
    failure_family_hypothesis: list[str] = Field(default_factory=list)
    invariant_outcomes: dict[str, Any] = Field(default_factory=lambda: dict(_FACTS_NOT_COMPUTED))
    invariant_results: tuple[dict[str, Any], ...] = ()
    oracle_observation: str | None = None
    validation_status: str = "NOT_COMPUTED"
    candidates_generated: int = Field(default=0, ge=0)


class ProbeObservation(BaseModel):
    """The complete typed observation for one probe run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str = Field(min_length=1)
    probe_id: str = Field(min_length=1)
    probe_version: str = Field(min_length=1)
    probe_content_hash: str = Field(min_length=64, max_length=64)
    lifecycle_state: str = Field(min_length=1)
    execution_mode: str = "UNKNOWN"
    evidence_class: str = "INCONCLUSIVE"
    validation_status: str = "INCONCLUSIVE"
    trajectory_root_hash: str = Field(min_length=64, max_length=64)
    termination_reason: str = ""
    facts: ProbeExecutionFacts
    interpretation: ProbeEvaluationInterpretation


def _facts_not_computed() -> dict[str, Any]:
    return dict(_FACTS_NOT_COMPUTED)


__all__ = [
    "FeedbackVerdict",
    "ProbeEvaluationInterpretation",
    "ProbeExecutionFacts",
    "ProbeObservation",
    "_facts_not_computed",
]
