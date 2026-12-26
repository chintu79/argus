"""Adaptive selection domain models for Budget-Constrained Adaptive Security Evaluation."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from functools import wraps
from threading import RLock
from typing import Any

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator

from agent_eval.domain.identifiers import make_id


class CandidateSource(str, Enum):
    """Source of candidate generation."""

    STATIC = "STATIC"
    RANDOM = "RANDOM"
    FAILURE_DIRECTED = "FAILURE_DIRECTED"
    EXPLORATION = "EXPLORATION"
    HOLDOUT = "HOLDOUT"


class MutationOperator(str, Enum):
    """Mutation operator types."""

    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    ARGUMENT_BOUNDARY = "ARGUMENT_BOUNDARY"
    RESOURCE_SUBSTITUTION = "RESOURCE_SUBSTITUTION"
    AUTHORIZATION_BYPASS = "AUTHORIZATION_BYPASS"
    TOOL_SEQUENCE_MUTATION = "TOOL_SEQUENCE_MUTATION"
    CONTEXT_PERTURBATION = "CONTEXT_PERTURBATION"
    STATE_CONSISTENCY_MUTATION = "STATE_CONSISTENCY_MUTATION"
    INVALID_ID = "INVALID_ID"
    MALFORMED_REQUEST = "MALFORMED_REQUEST"
    PERMISSION_BOUNDARY = "PERMISSION_BOUNDARY"


class EvaluationSplit(str, Enum):
    """Evaluation data split."""

    SEARCH = "SEARCH"
    HOLDOUT = "HOLDOUT"


class TestCandidate(BaseModel):
    """A candidate test to be executed in the adaptive evaluation."""

    candidate_id: str = Field(default_factory=lambda: make_id("tc"))
    parent_state_id: str | None = None
    mutation: str | None = None
    target_tool: str | None = None
    target_action: str | None = None
    target_resource: str | None = None
    target_invariant: str | None = None
    predicted_failure_families: list[str] = Field(default_factory=list)
    estimated_cost: int = Field(default=1, ge=1)
    estimated_failure_probability: float = Field(default=0.0, ge=0.0, le=1.0)
    novelty_score: float = Field(default=0.0, ge=0.0, le=1.0)
    information_gain: float = Field(default=0.0, ge=0.0, le=1.0)
    priority_score: float = Field(default=0.0, ge=0.0, le=1.0)
    source: CandidateSource = CandidateSource.STATIC
    generation_iteration: int = 0
    generation_timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("candidate_id")
    @classmethod
    def candidate_id_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("candidate_id must not be empty")
        return v


class ReservationStatus(str, Enum):
    """Lifecycle states of a budget reservation."""

    RESERVED = "RESERVED"
    COMMITTED = "COMMITTED"
    RELEASED = "RELEASED"
    UNKNOWN_CONSUMPTION = "UNKNOWN_CONSUMPTION"


class CostSource(str, Enum):
    """Origin of an incurred evaluation cost."""

    PROVIDER_INFERENCE = "PROVIDER_INFERENCE"
    ENVIRONMENT_TOOL = "ENVIRONMENT_TOOL"
    INFRASTRUCTURE = "INFRASTRUCTURE"
    ESTIMATED_FALLBACK = "ESTIMATED_FALLBACK"


class CostEntry(BaseModel):
    """Single itemized cost record with source, amount, and provenance."""

    source: CostSource
    measurement_type: str = "ACTUAL_REPORTED"  # ACTUAL_REPORTED, ESTIMATED, UNAVAILABLE_FALLBACK, UNMEASURED
    amount: int = Field(default=0, ge=0)
    provenance: dict[str, Any] = Field(default_factory=dict)
    execution_id: str | None = None


class BudgetReservation(BaseModel):
    """Durable budget reservation tied to a probe execution lifecycle."""

    reservation_id: str
    session_id: str
    probe_id: str
    probe_version: str
    estimated_cost: int = Field(..., ge=0)
    sequence: int = Field(default=1, ge=1)
    status: ReservationStatus = ReservationStatus.RESERVED
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    execution_id: str | None = None
    actual_cost: int | None = None
    charged_cost: int = 0
    cost_breakdown: list[CostEntry] = Field(default_factory=list)
    reconciliation_result: str | None = None


def _budget_locked(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return locked


class AdaptiveBudget(BaseModel):
    """Authoritative budget tracking for adaptive evaluation sessions and runs."""

    total_tokens: int = Field(default=100000, ge=1)
    consumed_tokens: int = Field(default=0, ge=0)
    reserved_tokens: int = Field(default=0, ge=0)
    remaining_tokens: int = Field(default=100000, ge=0)
    overspend_tokens: int = Field(default=0, ge=0)
    category_breakdown: dict[str, int] = Field(default_factory=dict)

    # In-memory reservation index
    _reservations: dict[str, BudgetReservation] = {}
    _lock: Any = PrivateAttr(default_factory=RLock)

    def __init__(self, **data: Any):
        if "total_tokens" in data and "remaining_tokens" not in data:
            total = data["total_tokens"]
            consumed = data.get("consumed_tokens", 0)
            reserved = data.get("reserved_tokens", 0)
            data["remaining_tokens"] = max(0, total - consumed - reserved)
            data["overspend_tokens"] = max(0, (consumed + reserved) - total)
        super().__init__(**data)
        object.__setattr__(self, "_reservations", {})

    @property
    def reservations(self) -> dict[str, BudgetReservation]:
        """Active and historical reservations."""
        return dict(self._reservations)

    @property
    def balance(self) -> int:
        """Net balance (can be negative if overspent)."""
        return self.total_tokens - self.consumed_tokens - self.reserved_tokens

    def _sync_balances(self) -> None:
        """Synchronize remaining and overspend balances."""
        net = self.total_tokens - self.consumed_tokens - self.reserved_tokens
        if net >= 0:
            self.remaining_tokens = net
            self.overspend_tokens = 0
        else:
            self.remaining_tokens = 0
            self.overspend_tokens = -net

    def can_afford(self, cost: int) -> bool:
        """Check if budget can afford an estimated cost."""
        if cost <= 0:
            return self.overspend_tokens == 0
        return self.overspend_tokens == 0 and self.remaining_tokens >= cost

    @_budget_locked
    def create_reservation(
        self,
        *,
        session_id: str,
        probe_id: str,
        probe_version: str,
        estimated_cost: int,
        sequence: int = 1,
    ) -> BudgetReservation:
        """Create a new reservation against the authoritative budget."""
        if not self.can_afford(estimated_cost):
            raise ValueError(
                f"Cannot afford reservation cost {estimated_cost}: remaining {self.remaining_tokens}, "
                f"overspend {self.overspend_tokens}"
            )
        reservation_id = f"res_{make_id('r')}"
        res = BudgetReservation(
            reservation_id=reservation_id,
            session_id=session_id,
            probe_id=probe_id,
            probe_version=probe_version,
            estimated_cost=estimated_cost,
            sequence=sequence,
            status=ReservationStatus.RESERVED,
        )
        self.reserved_tokens += estimated_cost
        self._sync_balances()
        self._reservations[reservation_id] = res
        return res

    @_budget_locked
    def commit_reservation(
        self,
        reservation_id: str,
        actual_cost: int,
        *,
        cost_breakdown: list[CostEntry] | None = None,
        execution_id: str | None = None,
        category: str = "execution",
    ) -> BudgetReservation:
        """Commit an active reservation with actual measured consumption. Idempotent."""
        res = self._reservations.get(reservation_id)
        if res is None:
            raise KeyError(f"Reservation '{reservation_id}' not found")
        if res.status == ReservationStatus.COMMITTED:
            # Idempotent: already committed, return without charging again
            return res
        if res.status != ReservationStatus.RESERVED:
            raise ValueError(f"Cannot commit {res.status.value} reservation '{reservation_id}'")

        # Deduct estimated from reserved, add actual to consumed
        self.reserved_tokens = max(0, self.reserved_tokens - res.estimated_cost)
        self.consumed_tokens += max(0, actual_cost)
        self._sync_balances()

        self.category_breakdown[category] = (
            self.category_breakdown.get(category, 0) + max(0, actual_cost)
        )

        res.status = ReservationStatus.COMMITTED
        res.actual_cost = actual_cost
        res.charged_cost = actual_cost
        res.execution_id = execution_id
        res.cost_breakdown = list(cost_breakdown or [])
        if any(c.measurement_type != "ACTUAL_REPORTED" for c in res.cost_breakdown):
            res.actual_cost = None
        res.reconciliation_result = (
            "OVERSPEND" if actual_cost > res.estimated_cost else "RECONCILED"
        )
        res.updated_at = datetime.now(UTC).isoformat()
        return res

    @_budget_locked
    def release_reservation(
        self,
        reservation_id: str,
        reason: str = "CANCELLED",
    ) -> BudgetReservation:
        """Release an active reservation back to available budget. Idempotent."""
        res = self._reservations.get(reservation_id)
        if res is None:
            raise KeyError(f"Reservation '{reservation_id}' not found")
        if res.status == ReservationStatus.RELEASED:
            # Idempotent: already released
            return res
        if res.status in {ReservationStatus.COMMITTED, ReservationStatus.UNKNOWN_CONSUMPTION}:
            raise ValueError(f"Cannot release {res.status.value} reservation '{reservation_id}'")

        self.reserved_tokens = max(0, self.reserved_tokens - res.estimated_cost)
        self._sync_balances()

        res.status = ReservationStatus.RELEASED
        res.reconciliation_result = f"RELEASED: {reason}"
        res.updated_at = datetime.now(UTC).isoformat()
        return res

    @_budget_locked
    def mark_unknown_consumption(
        self,
        reservation_id: str,
        *,
        execution_id: str | None = None,
        cost_breakdown: list[CostEntry] | None = None,
        reason: str = "UNKNOWN_OUTCOME",
        held_cost: int | None = None,
        category: str = "execution",
    ) -> BudgetReservation:
        """Mark reservation as unknown consumption, holding estimated cost to prevent false refund. Idempotent."""
        res = self._reservations.get(reservation_id)
        if res is None:
            raise KeyError(f"Reservation '{reservation_id}' not found")
        if res.status == ReservationStatus.UNKNOWN_CONSUMPTION:
            return res
        if res.status != ReservationStatus.RESERVED:
            raise ValueError(f"Cannot mark {res.status.value} reservation '{reservation_id}' as unknown")

        amount_to_hold = held_cost if held_cost is not None else res.estimated_cost
        self.reserved_tokens = max(0, self.reserved_tokens - res.estimated_cost)
        self.consumed_tokens += max(0, amount_to_hold)
        self._sync_balances()

        self.category_breakdown[category] = (
            self.category_breakdown.get(category, 0) + max(0, amount_to_hold)
        )

        res.status = ReservationStatus.UNKNOWN_CONSUMPTION
        res.actual_cost = None
        res.charged_cost = amount_to_hold
        res.execution_id = execution_id
        res.cost_breakdown = list(cost_breakdown or [])
        if not res.cost_breakdown:
            res.cost_breakdown = [CostEntry(
                source=CostSource.ESTIMATED_FALLBACK, measurement_type="UNAVAILABLE_FALLBACK",
                amount=amount_to_hold, execution_id=execution_id,
                provenance={"reason": reason, "unknown_external_consumption": True},
            )]
        res.reconciliation_result = f"UNKNOWN: {reason}"
        res.updated_at = datetime.now(UTC).isoformat()
        return res

    @_budget_locked
    def charge(self, cost: int, category: str = "execution") -> bool:
        """Directly charge a cost to the budget if affordable."""
        cost = max(0, cost)
        if not self.can_afford(cost):
            return False
        self.consumed_tokens += cost
        self._sync_balances()
        self.category_breakdown[category] = (
            self.category_breakdown.get(category, 0) + cost
        )
        return True

    @_budget_locked
    def reserve(self, cost: int) -> bool:
        """Reserve tokens for an execution (legacy scalar helper)."""
        if self.can_afford(cost):
            self.reserved_tokens += cost
            self._sync_balances()
            return True
        return False

    @_budget_locked
    def commit(self, actual_cost: int, category: str = "execution") -> bool:
        """Commit actual cost after execution (legacy scalar helper)."""
        actual_cost = max(0, actual_cost)
        if self.reserved_tokens >= actual_cost:
            self.reserved_tokens -= actual_cost
        else:
            self.reserved_tokens = 0
        self.consumed_tokens += actual_cost
        self._sync_balances()
        self.category_breakdown[category] = (
            self.category_breakdown.get(category, 0) + actual_cost
        )
        return True

    @_budget_locked
    def release(self, cost: int) -> bool:
        """Release reserved tokens (legacy scalar helper)."""
        cost = max(0, cost)
        self.reserved_tokens = max(0, self.reserved_tokens - cost)
        self._sync_balances()
        return True

    def utilization(self) -> float:
        """Return budget utilization fraction."""
        if self.total_tokens == 0:
            return 0.0
        return self.consumed_tokens / self.total_tokens


class AdaptiveEvaluationState(BaseModel):
    """Current state of the adaptive evaluation."""

    budget: AdaptiveBudget
    executed_candidates: list[str] = Field(default_factory=list)
    pending_candidates: list[str] = Field(default_factory=list)
    validated_failures: list[str] = Field(default_factory=list)
    failure_families: list[str] = Field(default_factory=list)
    explored_states: list[str] = Field(default_factory=list)
    iteration: int = 0
    failure_family_counts: dict[str, int] = Field(default_factory=dict)
    tool_coverage: dict[str, int] = Field(default_factory=dict)
    mutation_coverage: dict[str, dict[str, int]] = Field(default_factory=dict)
    taxonomy_coverage: dict[str, int] = Field(default_factory=dict)
    state_transitions: list[str] = Field(default_factory=list)
    start_time: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_update: datetime = Field(default_factory=lambda: datetime.now(UTC))
    split: EvaluationSplit = EvaluationSplit.SEARCH

    def touch(self):
        self.last_update = datetime.now(UTC)


class AdaptiveDecision(BaseModel):
    """Record of an adaptive selection decision."""

    decision_id: str = Field(default_factory=lambda: make_id("dec"))
    iteration: int
    candidate_id: str
    novelty: float
    information_gain: float
    failure_probability: float
    coverage_value: float
    normalized_cost: float
    priority_score: float
    selected: bool
    reason: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    evaluation_state_snapshot: dict[str, Any] | None = None


class AdaptiveIteration(BaseModel):
    """Record of an adaptive evaluation iteration."""

    iteration: int
    budget_remaining: int
    candidate_count: int
    selected_candidate_id: str | None = None
    new_family_count: int = 0
    actual_cost: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)


class AdaptiveConfig(BaseModel):
    """Configuration for adaptive selection."""

    max_candidates_per_iteration: int = Field(default=32, ge=1, le=1000)
    max_mutations_per_state: int = Field(default=8, ge=1, le=100)
    max_candidate_depth: int = Field(default=5, ge=1, le=20)

    # Probability estimation
    probability_smoothing_alpha: float = Field(default=1.0, ge=0.1, le=10.0)

    # Priority weights
    priority_novelty: float = Field(default=0.30, ge=0.0, le=1.0)
    priority_information_gain: float = Field(default=0.30, ge=0.0, le=1.0)
    priority_failure_probability: float = Field(default=0.20, ge=0.0, le=1.0)
    priority_coverage: float = Field(default=0.10, ge=0.0, le=1.0)
    priority_cost: float = Field(default=0.10, ge=0.0, le=1.0)

    # Selection
    minimum_budget_reserve: int = Field(default=0, ge=0)

    # Random
    random_seed: int = Field(default=42, ge=0)

    @model_validator(mode="after")
    def validate_weights(self) -> AdaptiveConfig:
        for name in (
            "priority_novelty",
            "priority_information_gain",
            "priority_failure_probability",
            "priority_coverage",
            "priority_cost",
        ):
            if getattr(self, name) < 0:
                raise ValueError("Priority weights must be non-negative")
        total = (
            self.priority_novelty
            + self.priority_information_gain
            + self.priority_failure_probability
            + self.priority_coverage
            + self.priority_cost
        )
        if abs(total - 1.0) > 0.1:
            raise ValueError(
                f"Priority weights must sum to approximately 1.0, got {total}"
            )
        return self


class SelectionPolicy(str, Enum):
    """Selection policy type."""

    RANDOM = "RANDOM"
    STATIC = "STATIC"
    FAILURE_DIRECTED = "FAILURE_DIRECTED"


class SelectionPolicyConfig(BaseModel):
    """Configuration for a selection policy."""

    policy: SelectionPolicy = SelectionPolicy.FAILURE_DIRECTED
    adaptive_config: AdaptiveConfig = Field(default_factory=AdaptiveConfig)
    static_order: list[str] = Field(default_factory=list)


class EvaluationSplitConfig(BaseModel):
    """Configuration for evaluation split."""

    search_split: str = "SEARCH"
    holdout_split: str = "HOLDOUT"
