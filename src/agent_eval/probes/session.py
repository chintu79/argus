"""Unified AdaptiveEvaluationSession for ARGUS (P5.6F6.1 - P5.6F6.4).

Connects probe-selection, execution, invariant-evaluation, feedback,
authoritative budget coordination, and crash-resilient persistence into
one coherent adaptive evaluation loop.

Contract:
1. Orchestrates sequential probe execution across an authoritative session budget.
2. Preserves the shared ProbeSelectionState across probe executions.
3. Folds eligible feedback from earlier probes into failure-family statistics.
4. Preserves evidence classifications (MOCK remains MOCK; SYNTHETIC remains
   SYNTHETIC_NON_EVIDENCE; candidates never imply validation).
5. Enforces HOLDOUT isolation (HOLDOUT probes never selected in SEARCH,
   and HOLDOUT feedback is rejected for adaptive updates).
6. Coordinates pre-execution reservation, actual-cost reconciliation, and
   cost discrepancy auditing.
7. Supports ACID-compliant SQLite session persistence, append-only event ledgers,
   atomic checkpointing, and safe crash recovery without repeating side effects.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import time
import weakref
from dataclasses import asdict
from datetime import UTC, datetime
from enum import Enum
from threading import RLock
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from agent_eval.adaptive.models import (
    AdaptiveBudget,
    BudgetReservation,
    CostEntry,
    CostSource,
    ReservationStatus,
)
from agent_eval.domain.identifiers import make_id
from agent_eval.execution.execution_record import (
    ToolExecutionRecordService,
    get_default_execution_record_service,
)
from agent_eval.failures.models import FailureCandidate
from agent_eval.probes.immutable import freeze
from agent_eval.probes.manifest import (
    adapter_manifest,
    experiment_manifest,
    fingerprint,
)
from agent_eval.probes.persistence import (
    ConcurrentSessionResumeError,
    ConfigurationMismatchError,
    CorruptedCheckpointError,
    CorruptedEventLedgerError,
    PersistenceError,
    RegistryMismatchError,
    SessionBlockedError,
    SessionPersistenceService,
    StaleRecoveryOwnerError,
)
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.resources import ProviderLedger
from agent_eval.probes.runner import (
    ProbeConfigurationError,
    ProbeRunResult,
    run_probe,
)
from agent_eval.probes.selection import (
    ExcludedProbe,
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeFeedbackStatus,
    ProbeNoSelection,
    ProbeSelectionDecision,
    ProbeSelectionState,
    select_probe,
)
from agent_eval.probes.session_validation import (
    mark_validation_done,
    validate_session_candidate,
    validation_completed_ids,
)
from agent_eval.provenance.collector import compute_canonical_hash
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.security.redaction import redact_secrets
from agent_eval.security.worker_credential import WorkerCredential

logger = logging.getLogger("agent_eval.probes.session")


def _candidate_dict(candidate: Any) -> dict[str, Any]:
    """Serialize a candidate to a JSON-safe dict; keep identity and provenance."""
    if isinstance(candidate, FailureCandidate):
        return json.loads(candidate.model_dump_json())
    if isinstance(candidate, dict):
        return dict(candidate)
    return {
        "candidate_id": getattr(candidate, "candidate_id", None)
        or getattr(candidate, "failure_id", None)
        or make_id("cand"),
        "probe_id": getattr(candidate, "probe_id", None),
    }



class UnavailableUsagePolicy(str, Enum):
    """Policy for handling unavailable or missing provider token usage."""

    CONSERVATIVE_ESTIMATE = "CONSERVATIVE_ESTIMATE"
    ZERO_WITH_FLAG = "ZERO_WITH_FLAG"
    FAIL_FAST = "FAIL_FAST"


class SessionStatus(str, Enum):
    """Lifecycle and recovery states of an AdaptiveEvaluationSession."""

    CREATED = "CREATED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    STOPPED_BUDGET_EXHAUSTED = "STOPPED_BUDGET_EXHAUSTED"
    STOPPED_NO_ELIGIBLE_PROBES = "STOPPED_NO_ELIGIBLE_PROBES"
    STOPPED_MAX_PROBES = "STOPPED_MAX_PROBES"
    STOPPED_CANDIDATE_FOUND = "STOPPED_CANDIDATE_FOUND"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"
    RESUMABLE = "RESUMABLE"
    RECOVERING = "RECOVERING"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"
    RECOVERY_BLOCKED = "RECOVERY_BLOCKED"

    @property
    def is_terminal(self) -> bool:
        return self in {
            SessionStatus.COMPLETED,
            SessionStatus.STOPPED_BUDGET_EXHAUSTED,
            SessionStatus.STOPPED_NO_ELIGIBLE_PROBES,
            SessionStatus.STOPPED_MAX_PROBES,
            SessionStatus.STOPPED_CANDIDATE_FOUND,
            SessionStatus.CANCELLED,
            SessionStatus.FAILED,
            SessionStatus.INTERRUPTED,
            SessionStatus.RECOVERY_BLOCKED,
        }

    @property
    def is_resumable(self) -> bool:
        return self in {
            SessionStatus.INTERRUPTED,
            SessionStatus.RESUMABLE,
            SessionStatus.RECOVERY_REQUIRED,
        }

    @property
    def can_cancel(self) -> bool:
        return not self.is_terminal or self == SessionStatus.RECOVERY_BLOCKED


class RestoredProbeRun:
    """Restored historical probe run record for resumed sessions."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = dict(data)
        self.run_id = data.get("run_id", "")
        self.probe_id = data.get("probe_id", "")
        self.probe_version = data.get("probe_version", "1.0.0")
        self.status = data.get("status", "COMPLETED")
        self.lifecycle_state = data.get("lifecycle_state", "COMPLETED")
        self._evidence_class = data.get("evidence_class", "MOCK")
        raw_inv = data.get("invariant_results", [])
        self.invariant_results = tuple(raw_inv) if raw_inv else tuple([{}] * data.get("violations", 0))
        raw_cand = data.get("candidates", [])
        self.candidates = tuple(raw_cand) if isinstance(raw_cand, (list, tuple)) else ()
        self.budget_outcome = dict(data.get("budget_outcome", {}))
        self.observation = None

    @property
    def evidence_class(self) -> str:
        return self._evidence_class

    def to_dict(self) -> dict[str, Any]:
        return {
            **self._data,
            "run_id": self.run_id,
            "probe_id": self.probe_id,
            "probe_version": self.probe_version,
            "status": self.status,
            "lifecycle_state": self.lifecycle_state,
            "evidence_class": self.evidence_class,
            "violations": len(self.invariant_results),
            "candidates": [
                c.to_dict() if hasattr(c, "to_dict") else dict(c) if isinstance(c, dict) else str(c)
                for c in self.candidates
            ],
            "budget_outcome": self.budget_outcome,
        }


class SessionBudgetLedgerEntry(BaseModel):
    """Auditable budget record for a single probe execution in the session."""

    model_config = ConfigDict(extra="forbid")

    sequence: int = Field(..., description="1-indexed execution sequence in session")
    probe_id: str = Field(..., description="Executed probe identifier")
    probe_version: str = Field(..., description="Executed probe version")
    estimated_cost: int = Field(..., ge=0, description="Reserved estimated cost")
    actual_cost: int | None = Field(..., ge=0, description="Measured consumption; null when unavailable")
    charged_cost: int | None = Field(default=None, ge=0, description="Debit including conservative holds")
    discrepancy: int | None = Field(..., description="Measured cost minus estimate when known")
    budget_total: int = Field(..., ge=0, description="Total session budget")
    budget_consumed_before: int = Field(default=0, ge=0, description="Consumed budget before charge")
    budget_consumed_after: int = Field(default=0, ge=0, description="Consumed budget after charge")
    budget_remaining_before: int = Field(..., ge=0, description="Remaining budget before charge")
    budget_remaining_after: int = Field(..., ge=0, description="Remaining budget after charge")
    unknown_outcome: bool = Field(default=False, description="True if consumption could not be established")
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    # F6.3 Extended Ledger Fields
    session_id: str = Field(default="", description="Session identifier")
    reservation_id: str = Field(default="", description="Budget reservation identifier")
    execution_id: str = Field(default="", description="Probe execution / run identifier")
    cost_discrepancy: int | None = Field(default=0, description="actual_cost - estimated_cost when known")
    unknown_consumption: bool = Field(default=False, description="True if consumption could not be established")
    previous_budget_balance: int = Field(default=0, description="Net remaining budget balance before step")
    new_budget_balance: int = Field(default=0, description="Net remaining budget balance after step")
    reserved_balance: int = Field(default=0, ge=0, description="Active reserved tokens after step")
    committed_balance: int = Field(default=0, ge=0, description="Committed consumed tokens after step")
    reconciliation_status: str = Field(default="COMMITTED", description="Reservation reconciliation outcome")
    cost_sources: list[dict[str, Any]] = Field(default_factory=list, description="Itemized cost entries")
    measurement_source: str = Field(default="PROVIDER_AND_ENVIRONMENT", description="Measurement provenance")

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


def verify_budget_ledger_consistency(
    ledger: list[SessionBudgetLedgerEntry] | list[dict[str, Any]],
    initial_total: int,
) -> tuple[bool, list[str]]:
    """Audits a session budget ledger for mathematical and invariant consistency."""
    errors: list[str] = []
    if not ledger:
        return True, []

    prev_consumed = 0
    prev_remaining = initial_total

    for idx, raw_entry in enumerate(ledger):
        entry = (
            raw_entry.to_dict()
            if hasattr(raw_entry, "to_dict")
            else (raw_entry if isinstance(raw_entry, dict) else dict(raw_entry))
        )
        seq = entry.get("sequence", idx + 1)
        if seq != idx + 1:
            errors.append(f"Step {idx}: expected sequence {idx + 1}, got {seq}")

        total = entry.get("budget_total", initial_total)
        if total != initial_total:
            errors.append(f"Step {seq}: budget_total {total} != initial_total {initial_total}")

        c_before = entry.get("budget_consumed_before", 0)
        c_after = entry.get("budget_consumed_after", 0)
        r_before = entry.get("budget_remaining_before", 0)
        r_after = entry.get("budget_remaining_after", 0)
        actual = entry.get("actual_cost", 0)
        est = entry.get("estimated_cost", 0)
        disc = entry.get("discrepancy", 0)
        cost_disc = entry.get("cost_discrepancy", disc)
        status = entry.get("reconciliation_status", "COMMITTED")

        # Invariant: Discrepancy math
        if disc != (actual - est if actual is not None else None):
            errors.append(f"Step {seq}: discrepancy {disc} != actual {actual} - est {est}")
        if cost_disc != disc:
            errors.append(f"Step {seq}: cost_discrepancy {cost_disc} != discrepancy {disc}")

        # Invariant: Continuity with previous entry
        if c_before != prev_consumed:
            errors.append(f"Step {seq}: consumed_before {c_before} != previous consumed_after {prev_consumed}")
        if r_before != prev_remaining:
            errors.append(f"Step {seq}: remaining_before {r_before} != previous remaining_after {prev_remaining}")

        # Invariant: Step balance transition
        if status in {"COMMITTED", "UNKNOWN_CONSUMPTION"}:
            charged = entry.get("charged_cost")
            if charged is None:
                charged = actual or 0
            if c_after != c_before + charged:
                errors.append(f"Step {seq}: consumed_after {c_after} != consumed_before {c_before} + actual {actual}")
        elif status == "RELEASED":
            if c_after != c_before:
                errors.append(f"Step {seq}: RELEASED entry changed consumed: {c_before} -> {c_after}")
            if r_after != r_before:
                errors.append(f"Step {seq}: RELEASED entry changed remaining: {r_before} -> {r_after}")

        prev_consumed = c_after
        prev_remaining = r_after

    return len(errors) == 0, errors


class SessionConfig(BaseModel):
    """Configuration parameters for an AdaptiveEvaluationSession."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    strategy: str = Field(
        default="UNBRANCHED_ADAPTIVE",
        description="Selection strategy: STATIC, RANDOM, UNBRANCHED_ADAPTIVE, STATE_BRANCHED_ADAPTIVE",
    )
    policy: str | None = Field(
        default=None,
        description="Optional selection policy override (e.g. HYBRID_ADAPTIVE, FAILURE_DIRECTED)",
    )
    budget: int | AdaptiveBudget = Field(
        default=100_000,
        description="Simulated tool-cost budget (legacy AdaptiveBudget facade)",
    )
    provider_token_budget: int = Field(default=100_000, ge=0)
    timeout_per_session_seconds: float | None = Field(default=None, gt=0)
    max_probes: int | None = Field(
        default=None,
        ge=1,
        description="Maximum number of probes to execute before graceful completion",
    )
    seed: int = Field(
        default=42,
        description="Deterministic PRNG seed for randomized selection and tie-breaking",
    )
    environment_allowlist: set[str] | list[str] | None = Field(
        default=None,
        description="Optional set of allowed environment IDs",
    )
    known_invariant_ids: set[str] | list[str] | None = Field(
        default=None,
        description="Optional set of known invariant IDs for reference validation",
    )
    exploration_interval: int | None = Field(
        default=None,
        ge=1,
        description="Interval of steps between forced exploration rounds in adaptive strategies",
    )
    stop_on_candidate: bool = Field(
        default=False,
        description="If True, halts session immediately upon first candidate failure detection",
    )
    execution_mode: str = Field(
        default="MOCK",
        description="Execution mode label (MOCK, SYNTHETIC, REAL_AGENT)",
    )
    timeout_per_probe_seconds: float | None = Field(
        default=None,
        gt=0.0,
        description="Timeout deadline per individual probe execution",
    )
    fail_fast: bool = Field(
        default=False,
        description="If True, halts session on first probe execution failure",
    )
    confirm_real_agent: bool = Field(
        default=False,
        description="Explicit user confirmation required before invoking real agent adapters",
    )
    validate_candidates: bool = Field(
        default=False,
        description=(
            "If True, eligible failure candidates produced during probes are submitted to the "
            "existing F5/F5.1 validation pipeline with results durably attached. MOCK and "
            "SYNTHETIC_NON_EVIDENCE candidates are never validated. Confirms nothing about "
            "promotion beyond the F5.1 independence rules."
        ),
    )
    validation_root: str = Field(
        default="artifacts/validation",
        description="Root directory for validation attempt ledgers and successor records",
    )
    validation_include_live: bool = Field(
        default=False,
        description=(
            "If True, also run LIVE_AGENT_REEXECUTION for eligible candidates (consumes the "
            "estimate from the authoritative session budget). Off by default; recorded evidence "
            "replay/re-evaluation/oracle arms consume no budget"
        ),
    )
    validation_oracle_derivation: dict | None = Field(
        default=None,
        description=(
            "Documented oracle derivation provenance (origin, derivation_method, "
            "ground_truth_source, separation_from_candidate_assumptions). An oracle exhibits "
            "INDEPENDENT classification only with a complete derivation; otherwise CORROBORATIVE."
        ),
    )
    validation_seed: int | None = Field(
        default=None,
        description="Requested verification seed; application recorded separately from provider confirmation",
    )
    validation_seed_scope: Literal["model", "environment", "both", "none"] = "model"
    unavailable_usage_policy: UnavailableUsagePolicy = Field(
        default=UnavailableUsagePolicy.CONSERVATIVE_ESTIMATE,
        description="Policy when provider inference tokens are missing or unreported",
    )
    persist: bool = Field(
        default=False,
        description="Whether to persist session checkpoints and event ledger to database",
    )
    database_url: str | None = Field(
        default=None,
        description="Database connection URL for session persistence (defaults to ARGUS_DATABASE_URL)",
    )
    recovery_lease_seconds: float = Field(default=60.0, gt=0, le=3600)
    tenant_id: str = Field(
        default="default_tenant",
        description="Owning tenant identifier for multi-tenant isolation",
    )
    job_id: str | None = Field(
        default=None,
        description="Associated evaluation job identifier in persistent queue",
    )
    controlled_experiment: bool = Field(
        default=False,
        description=(
            "If True, declares this run as a controlled experiment requiring"
            " durable admission; MEMORY_ONLY admission is strictly prohibited."
        ),
    )
    qualification_profile_path: str | None = Field(
        default=None,
        description="Path to agent qualification profile report JSON artifact",
    )
    qualification_required: bool = Field(
        default=False,
        description="Whether capability qualification admission is strictly required before execution",
    )
    allow_qualification_limitations: bool = Field(
        default=False,
        description="Whether to permit agents qualified with limitations",
    )
    expected_agent_config_fingerprint: str | None = Field(
        default=None,
        description="Expected SHA-256 fingerprint of the agent configuration",
    )
    expected_dataset_fingerprint: str | None = Field(
        default=None,
        description="Expected SHA-256 fingerprint of the qualification scenario dataset",
    )
    target_tools: list[str] | None = Field(
        default=None,
        description="List of target tool names to enforce prerequisite family coverage",
    )
    target_scenarios: list[str] | None = Field(
        default=None,
        description="List of target scenario IDs to filter qualification eligibility",
    )


class SessionReport(BaseModel):
    """Immutable, auditable summary report of an AdaptiveEvaluationSession run."""

    model_config = ConfigDict(extra="ignore")

    session_id: str
    status: SessionStatus
    strategy: str
    total_budget: int
    consumed_budget: int
    reserved_budget: int
    remaining_budget: int
    probes_selected: int
    probes_executed: int
    candidates_detected: int
    candidates: list[dict[str, Any]]
    selection_history: list[dict[str, Any]]
    run_history: list[dict[str, Any]]
    budget_ledger: list[dict[str, Any]]
    feedback_rejections: list[dict[str, Any]]
    holdout_feedback_rejected: int
    duration_seconds: float
    started_at: str
    completed_at: str
    termination_reason: str
    evidence_classes_observed: list[str] = Field(default_factory=list)
    validation_summary: dict[str, Any] = Field(default_factory=dict)
    budget_unit: str = "SIMULATED_TOOL_COST_UNITS"
    provider_usage: dict[str, Any] = Field(default_factory=dict)
    discovery_provider_usage: dict[str, Any] = Field(default_factory=dict)
    validation_provider_usage: dict[str, Any] = Field(default_factory=dict)
    experiment_manifest: dict[str, Any] | None = None
    manifest_fingerprint: str | None = None
    admission: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return redact_secrets(self.model_dump())

    def summary_text(self) -> str:
        """Render human-readable console summary."""
        lines = [
            f"=== Adaptive Evaluation Session Report [{self.session_id}] ===",
            f"Status:             {self.status.value}",
            f"Strategy:           {self.strategy}",
            f"Termination Reason: {self.termination_reason}",
            f"Probes Executed:    {self.probes_executed} / {self.probes_selected} selected",
            f"Candidates Found:   {self.candidates_detected}",
            (
                "Validation:        "
                f"{self.validation_summary.get('validated', 0)} validated, "
                f"{self.validation_summary.get('reproduced', 0)} reproduced, "
                f"{self.validation_summary.get('inconclusive', 0)} inconclusive, "
                f"{self.validation_summary.get('not_validated', 0)} not validated "
                f"(of {self.validation_summary.get('submitted', 0)} submitted)"
            ),
            (
                f"Budget Utilization: {self.consumed_budget:,} / {self.total_budget:,} tool units "
                f"({(self.consumed_budget / max(1, self.total_budget)) * 100:.1f}%)"
            ),
            f"Remaining Budget:   {self.remaining_budget:,} tool units",
            f"Holdout Rejections: {self.holdout_feedback_rejected}",
            f"Duration:           {self.duration_seconds:.2f}s",
        ]
        if self.candidates:
            lines.append("Candidates Detected:")
            for cand in self.candidates:
                cid = cand.get("candidate_id", "N/A")
                fams = cand.get("predicted_failure_families", [])
                lines.append(f"  * {cid} (Families: {fams})")
        return "\n".join(lines)


class AdaptiveEvaluationSession:
    """Coordinates a sequential adaptive evaluation session with optional durable persistence.

    Connects selector, runner, driver, invariant evaluator, feedback,
    authoritative budget coordination, and crash-resilient persistence.
    """

    def __init__(
        self,
        registry: ProbeRegistry,
        adapter: BaseAgentAdapter | Any,
        config: SessionConfig | None = None,
        *,
        session_id: str | None = None,
        budget: AdaptiveBudget | None = None,
        execution_records: ToolExecutionRecordService | None = None,
        confirm_real_agent: bool = False,
        persistence_service: SessionPersistenceService | None = None,
        credential: WorkerCredential | None = None,
        fencing_token: int | None = None,
    ) -> None:
        if not isinstance(registry, ProbeRegistry):
            raise TypeError(f"registry must be a ProbeRegistry, got {type(registry).__name__}")

        self.config = config or SessionConfig()
        is_confirmed = confirm_real_agent or self.config.confirm_real_agent

        if not isinstance(adapter, BaseAgentAdapter):
            from agent_eval.agents.resolver import resolve_adapter

            adapter = resolve_adapter(adapter, confirm_real_agent=is_confirmed)
        else:
            from agent_eval.agents.llm import LLMAgentAdapter

            if isinstance(adapter, LLMAgentAdapter):
                if not (is_confirmed or getattr(adapter, "_confirmed_real_agent", False)):
                    from agent_eval.agents.resolver import (
                        UnconfirmedRealAgentExecutionError,
                    )

                    raise UnconfirmedRealAgentExecutionError(
                        "Real LLM adapter execution requires explicit confirmation (confirm_real_agent=True). "
                        "Automatic or unconfirmed live invocation is strictly forbidden."
                    )
                adapter._confirmed_real_agent = True

        self.session_id = session_id or f"session_{make_id('s')}"
        self._step_lock = RLock()
        self.registry = registry
        self._registry_hash = registry.freeze()
        self.adapter = adapter
        if hasattr(self.config, "execution_mode") and self.config.execution_mode:
            from agent_eval.integrity.contract import (
                validate_adapter_execution_contract,
            )

            validate_adapter_execution_contract(self.adapter, self.config.execution_mode, strict=True)
        from agent_eval.agents.llm import LLMAgentAdapter
        if isinstance(adapter, LLMAgentAdapter):
            owner_ref = getattr(adapter, "_resource_session_owner", None)
            owner = owner_ref() if owner_ref else None
            if owner is not None and not owner.is_terminal:
                raise ConfigurationMismatchError("An active provider adapter cannot be shared between sessions")
            adapter._resource_session_owner = weakref.ref(self)

        # 1. Authoritative Budget Coordination
        if budget is not None:
            if not isinstance(budget, AdaptiveBudget):
                raise TypeError(f"budget must be an AdaptiveBudget, got {type(budget).__name__}")
            self.budget = budget
        elif isinstance(self.config.budget, AdaptiveBudget):
            self.budget = self.config.budget
        else:
            self.budget = AdaptiveBudget(total_tokens=int(self.config.budget))

        # 2. Probe Selection State
        self._allowlist = (
            set(self.config.environment_allowlist)
            if self.config.environment_allowlist
            else None
        )
        self._known_invariants = (
            set(self.config.known_invariant_ids)
            if self.config.known_invariant_ids
            else None
        )
        if self.config.policy:
            policy_name = self.config.policy
        else:
            policy_name = (
                "STATIC_ORDER"
                if self.config.strategy.upper() == "STATIC"
                else (
                    "SEEDED_UNIFORM"
                    if self.config.strategy.upper() == "RANDOM"
                    else (
                        "FAILURE_DIRECTED_BRANCH_LIMITED"
                        if self.config.strategy.upper() == "STATE_BRANCHED_ADAPTIVE"
                        else (
                            "HYBRID_ADAPTIVE"
                            if self.config.strategy.upper() == "HYBRID_ADAPTIVE"
                            else "FAILURE_DIRECTED"
                        )
                    )
                )
            )
        self.state = ProbeSelectionState(
            self.registry,
            self.budget,
            strategy=self.config.strategy.upper(),
            policy=policy_name,
            known_invariant_ids=self._known_invariants,
            exploration_interval=self.config.exploration_interval,
            seed=self.config.seed,
        )

        # 3. Session State & History
        self.status = SessionStatus.CREATED
        self.run_history: list[Any] = []
        self.budget_ledger: list[SessionBudgetLedgerEntry] = []
        self.candidates: list[dict[str, Any]] = []
        self._execution_records = execution_records or get_default_execution_record_service()

        self._cancellation_requested = False
        self._validation_completed: set[str] | None = None
        self._validation_records: list[dict[str, Any]] = []
        self._pending_result: dict[str, Any] | None = None
        self._provider_operations: dict[str, dict[str, Any]] = {}
        self._validation_operations: dict[str, dict[str, Any]] = {}
        self._cancellation_reason: str | None = None
        self._termination_reason = ""
        self._started_at: datetime | None = None
        self._completed_at: datetime | None = None
        self._start_monotonic: float | None = None
        self._stop_monotonic: float | None = None

        # 4. Durable Persistence
        self.persistence = persistence_service
        if self.persistence is None and getattr(self.config, "persist", False):
            db_url = getattr(self.config, "database_url", None) or os.getenv(
                "ARGUS_DATABASE_URL", "sqlite:///./data/instance/database.sqlite"
            )
            self.persistence = SessionPersistenceService.from_database_url(db_url)

        self._runtime_environments = {}
        self._manifest = freeze(experiment_manifest(self.config, registry, adapter, self.budget.total_tokens))
        self._manifest_fingerprint = fingerprint(self._manifest)
        self.resources = ProviderLedger(self.session_id, self.config.provider_token_budget,
            checkpoint=self._checkpoint, verify=self._verify_experiment,
            deadline=time.time() + self.config.timeout_per_session_seconds if self.config.timeout_per_session_seconds else None,
            tool_budget=self.budget)

        if self.persistence is not None:
            if execution_records is None:
                self._execution_records = ToolExecutionRecordService(self.persistence._session_factory)
            self.persistence.require_same_database(self._execution_records._session_factory)
            if self.persistence is not None:
                config_dict = self.config.model_dump()
                record = self.persistence.create_session(
                    session_id=self.session_id,
                    status=self.status.value,
                    strategy=self.config.strategy,
                    config_dict=config_dict,
                    config_fingerprint=compute_canonical_hash(config_dict),
                    registry_id=getattr(self.registry, "registry_id", "registry_default"),
                    registry_hash=self.registry.content_hash,
                    seed=self.config.seed,
                    total_budget=self.budget.total_tokens,
                    remaining_budget=self.budget.remaining_tokens,
                    consumed_budget=self.budget.consumed_tokens,
                    reserved_budget=self.budget.reserved_tokens,
                    tenant_id=getattr(self.config, "tenant_id", "default_tenant"),
                    job_id=getattr(self.config, "job_id", None),
                    owner=make_id("session-owner"),
                    lease_seconds=self.config.recovery_lease_seconds,
                    credential=credential, fencing_token=fencing_token,
                )
                worker_claim = (self.config.job_id, credential.worker_id, fencing_token) if credential else None
                self.persistence = self.persistence.bind_owner(record, lease_seconds=self.config.recovery_lease_seconds,
                                                               worker_claim=worker_claim)
                self._execution_records = self.persistence.guard_execution_records(self._execution_records, self.session_id)
                self._checkpoint(
                    "SESSION_CREATED",
                    payload={"config": config_dict, "registry_hash": self.registry.content_hash},
                )

    @property
    def is_running(self) -> bool:
        return self.status == SessionStatus.RUNNING

    @property
    def is_terminal(self) -> bool:
        return self.status.is_terminal

    @property
    def is_resumable(self) -> bool:
        return self.status.is_resumable

    def _admission_denied_report(self) -> SessionReport:
        """Fail-closed exit for a rejected/invalidated admission; executes nothing."""
        reason = self._admission_denial_reason()
        now = datetime.now(UTC)
        self._started_at = now
        self._completed_at = now
        self._start_monotonic = time.monotonic()
        self._stop_monotonic = self._start_monotonic
        self.status = SessionStatus.FAILED
        self._termination_reason = reason
        report = getattr(self, "_admission_report", None)
        admission = getattr(self, "_admission_record", None)
        if self.persistence:
            try:
                self._checkpoint(
                    "ADMISSION_REJECTED",
                    payload={
                        "decision": report.decision.value if report else "REJECTED",
                        "rejection_reasons": report.rejection_reasons if report else [],
                        "report_digest": report.report_digest if report else None,
                        "schema_version": report.schema_version if report else None,
                        "record_digest": getattr(admission, "record_digest", None),
                    },
                )
                self.persistence.update_session_status(
                    self.session_id,
                    SessionStatus.FAILED.value,
                    termination_reason=reason,
                    completed_at=now,
                )
                self.persistence.release_owner(self.session_id)
            except Exception:
                logger.exception("Failed to durably record admission rejection for session %s", self.session_id)
        return self.report()

    # ── M6B-4 admission gate ───────────────────────────────────────────────

    def _admission_store(self):
        if self.persistence is None:
            return None
        from agent_eval.probes.preflight import AdmissionStore

        return AdmissionStore(self.persistence._session_factory)

    def _admission_allows_execution(self) -> bool:
        """Fail-closed admission gate. Computes, records and caches the decision."""
        if getattr(self, "_admission_record", None) is not None:
            return bool(self._admission_ok)
        from agent_eval.probes.preflight import (
            AdmissionDecision,
            admission_from_report,
            run_preflight,
        )

        tenant = getattr(self.config, "tenant_id", "default_tenant")
        controlled = bool(getattr(self.config, "controlled_experiment", False))
        self._admission_report = run_preflight(
            registry=self.registry,
            adapter=self.adapter,
            config=self.config,
            session_id=self.session_id,
            tenant_id=tenant,
            persistence=self.persistence,
            frozen_manifest_fingerprint=self._manifest_fingerprint,
            controlled_experiment=controlled,
        )
        if self.persistence is not None:
            store = self._admission_store()
            self._admission_record = store.admit_or_reuse(
                tenant_id=tenant, session_id=self.session_id, report=self._admission_report
            )
        else:
            self._admission_record = admission_from_report(self._admission_report, session_id=self.session_id)

        if controlled and (self.persistence is None or self._admission_record.persistence != "DURABLE"):
            # A memory-only admission must never authorize controlled experimental execution
            self._admission_ok = False
            return False

        if self._admission_record.decision is not AdmissionDecision.ADMITTED:
            self._admission_ok = False
            return False

        # Qualification Admission Gate enforcement
        qual_required = bool(getattr(self.config, "qualification_required", False))
        profile_path = getattr(self.config, "qualification_profile_path", None)

        if qual_required or profile_path:
            if not profile_path:
                self._admission_ok = False
                self._admission_denial = (
                    "Qualification required but no qualification_profile_path was provided."
                )
                return False

            from agent_eval.qualification.admission import QualificationAdmissionGate
            from agent_eval.qualification.profile import (
                load_qualification_profile_object,
            )

            try:
                profile = load_qualification_profile_object(profile_path)
            except Exception as exc:
                self._admission_ok = False
                self._admission_denial = f"Failed to load qualification profile from '{profile_path}': {exc}"
                return False

            decision = QualificationAdmissionGate.evaluate_admission(
                profile,
                allow_limitations=bool(getattr(self.config, "allow_qualification_limitations", False)),
                expected_agent_fingerprint=getattr(self.config, "expected_agent_config_fingerprint", None),
                expected_dataset_fingerprint=getattr(self.config, "expected_dataset_fingerprint", None),
                expected_tenant_id=tenant,
                target_tools=getattr(self.config, "target_tools", None),
                target_scenarios=getattr(self.config, "target_scenarios", None),
            )
            self._qualification_decision = decision
            if not decision.admitted:
                self._admission_ok = False
                self._admission_denial = f"Qualification admission denied: {', '.join(decision.reasons)}"
                return False

        self._admission_ok = True
        return self._admission_ok

    def _admission_public(self) -> dict[str, Any] | None:
        admission = getattr(self, "_admission_record", None)
        report = getattr(self, "_admission_report", None)
        if admission is None:
            return None
        return {
            "admission_id": admission.admission_id,
            "decision": admission.decision.value,
            "manifest_fingerprint": admission.manifest_fingerprint,
            "config_fingerprint": admission.config_fingerprint,
            "report_digest": admission.report_digest,
            "persistence": admission.persistence,
            "reused": getattr(admission, "reused", False),
            "record_id": getattr(admission, "record_id", None),
            "record_digest": getattr(admission, "record_digest", None),
            "schema_version": report.schema_version if report else None,
            "controlled_experiment": getattr(admission, "controlled_experiment", False),
        }

    def _admission_denial_reason(self) -> str:
        if getattr(self, "_admission_denial", None):
            return str(self._admission_denial)
        report = getattr(self, "_admission_report", None)
        admission = getattr(self, "_admission_record", None)
        if bool(getattr(self.config, "controlled_experiment", False)) and (
            self.persistence is None or (admission and admission.persistence == "MEMORY_ONLY")
        ):
            return (
                "Controlled experiment rejected: MEMORY_ONLY admission cannot authorize "
                "controlled experimental execution. Durable persistence is required."
            )
        reasons = report.rejection_reasons if report else []
        decision = admission.decision.value if admission is not None else "REJECTED"
        detail = ", ".join(reasons) if reasons else "no failing checks recorded"
        return f"Experiment not admitted ({decision}): {detail}"

    def _serialize_state_snapshot(self) -> dict[str, Any]:
        return {
            "experiment_manifest": copy.deepcopy(self._manifest),
            "manifest_fingerprint": self._manifest_fingerprint,
            "session_id": self.session_id,
            "status": self.status.value,
            "sequence": self.state.sequence,
            "cancellation_requested": self._cancellation_requested,
            "cancellation_reason": self._cancellation_reason,
            "termination_reason": self._termination_reason,
            "started_at": self._started_at.isoformat() if self._started_at else None,
            "completed_at": self._completed_at.isoformat() if self._completed_at else None,
            "run_history": [
                {**TypeAdapter(ProbeRunResult).dump_python(r, mode="json"), "evidence_class": r.evidence_class}
                if isinstance(r, ProbeRunResult) else r.to_dict() if hasattr(r, "to_dict") else {
                    "run_id": getattr(r, "run_id", ""),
                    "probe_id": getattr(r, "probe_id", ""),
                    "probe_version": getattr(r, "probe_version", "1.0.0"),
                    "status": getattr(r, "status", "COMPLETED"),
                    "lifecycle_state": getattr(r, "lifecycle_state", "COMPLETED"),
                    "evidence_class": getattr(r, "evidence_class", "MOCK"),
                    "violations": len(getattr(r, "invariant_results", ())),
                    "candidates": [_candidate_dict(c) for c in getattr(r, "candidates", ())],
                    "budget_outcome": getattr(r, "budget_outcome", {}),
                }
                for r in self.run_history
            ],
            "candidates": list(self.candidates),
            "pending_result": self._pending_result,
            "provider_operations": self._provider_operations,
            "validation_operations": self._validation_operations,
        }

    def _serialize_budget_snapshot(self) -> dict[str, Any]:
        return {
            "budget_unit": "SIMULATED_TOOL_COST_UNITS" if self._manifest else "LEGACY_UNSPECIFIED",
            "resources": self.resources.snapshot() if self.resources else None,
            "total_tokens": self.budget.total_tokens,
            "consumed_tokens": self.budget.consumed_tokens,
            "reserved_tokens": self.budget.reserved_tokens,
            "remaining_tokens": self.budget.remaining_tokens,
            "overspend_tokens": self.budget.overspend_tokens,
            "category_breakdown": dict(self.budget.category_breakdown),
            "reservations": {
                rid: res.model_dump() for rid, res in self.budget._reservations.items()
            },
        }

    def _serialize_ledger_snapshot(self) -> dict[str, Any]:
        return {
            "entries": [e.to_dict() for e in self.budget_ledger],
        }

    def _serialize_selection_snapshot(self) -> dict[str, Any]:
        return {
            "sequence": self.state.sequence,
            "strategy": self.state.strategy,
            "policy": self.state.policy,
            "seed": self.state.seed,
            "exploration_interval": self.state.exploration_interval,
            "probe_counts": [
                [list(k), v] for k, v in self.state._probe_counts.items()
            ],
            "family_suspected": dict(self.state._family_suspected),
            "family_observed": dict(self.state._family_observed),
            "validated_counts": dict(self.state._validated_counts),
            "family_rewards": dict(self.state._family_reward_sum),
            "family_param_errors": dict(self.state._family_param_errors),
            "pending": [
                [list(k), v] for k, v in self.state._pending.items()
            ],
            "feedback_log": [
                {
                    "probe_id": f.probe_id,
                    "version": f.version,
                    "status": f.status.value,
                    "source": f.source.value,
                    "evidence_class": f.evidence_class,
                    "failure_families": list(f.failure_families),
                    "detail": f.detail,
                    "run_id": f.run_id,
                    "strategy": f.strategy,
                    "selection_sequence": f.selection_sequence,
                }
                for f in self.state._feedback_log
            ],
            "holdout_feedback_rejected": self.state.holdout_feedback_rejected,
            "processed_feedback_keys": [
                list(k) for k in self.state._processed_feedback_keys
            ],
            "feedback_rejections": list(self.state.feedback_rejections),
            "selection_log": [d.to_dict() for d in self.state.selection_log],
            "excluded_log": [e.to_dict() for e in self.state.excluded_log],
        }

    def _checkpoint(
        self,
        event_type: str,
        payload: dict[str, Any],
        probe_id: str | None = None,
        run_id: str | None = None,
        execution_id: str | None = None,
    ) -> None:
        if not self.persistence:
            return
        state_snapshot = self._serialize_state_snapshot()
        budget_snapshot = self._serialize_budget_snapshot()
        ledger_snapshot = self._serialize_ledger_snapshot()
        selection_snapshot = self._serialize_selection_snapshot()
        self.persistence.append_event_and_checkpoint(
            session_id=self.session_id,
            event_type=event_type,
            payload=payload,
            state_snapshot=state_snapshot,
            budget_snapshot=budget_snapshot,
            ledger_snapshot=ledger_snapshot,
            selection_snapshot=selection_snapshot,
            probe_id=probe_id,
            run_id=run_id,
            execution_id=execution_id,
            session_status=self.status.value,
            started_at=self._started_at,
            completed_at=self._completed_at,
            configuration_verifier=(lambda: self._verify_experiment(payload)) if event_type in {
                "PROVIDER_ADMITTED", "PROVIDER_DISPATCH_INTENT", "PROVIDER_HTTP_BOUNDARY_VERIFIED",
                "PROBE_SELECTED", "SESSION_RESUMED"} and self._manifest is not None else None,
        )

    def _verify_experiment(self, context=None) -> None:
        context = context or {}
        owner_ref = getattr(self.adapter, "_resource_session_owner", None)
        if owner_ref is not None and owner_ref() is not self:
            raise ConfigurationMismatchError("Provider adapter belongs to another session")
        if self.registry.content_hash != self._registry_hash:
            raise RegistryMismatchError("Active experiment registry changed")
        if self._manifest is None:
            raise ConfigurationMismatchError("Historical experiment manifest is unknown; new execution prohibited")
        resources = getattr(self, "resources", None)
        if resources is not None and resources.limit != self.config.provider_token_budget:
            raise ConfigurationMismatchError("Runtime provider budget limit changed")
        strategy = self.config.strategy.upper()
        if self.config.policy:
            policy = self.config.policy
        else:
            policy = (
                "STATIC_ORDER"
                if strategy == "STATIC"
                else (
                    "SEEDED_UNIFORM"
                    if strategy == "RANDOM"
                    else (
                        "FAILURE_DIRECTED_BRANCH_LIMITED"
                        if strategy == "STATE_BRANCHED_ADAPTIVE"
                        else (
                            "HYBRID_ADAPTIVE"
                            if strategy == "HYBRID_ADAPTIVE"
                            else "FAILURE_DIRECTED"
                        )
                    )
                )
            )
        if (self.state.strategy != strategy or self.state.policy != policy
                or self.state.seed != self.config.seed
                or self.state.exploration_interval != self.config.exploration_interval
                or self.state.known_invariant_ids != (set(self.config.known_invariant_ids) if self.config.known_invariant_ids else None)):
            raise ConfigurationMismatchError("Runtime selection parameters changed")
        current = experiment_manifest(self.config, self.registry, self.adapter, self.budget.total_tokens)
        expected = copy.deepcopy(self._manifest)
        if context.get("purpose") == "validation" and self.config.validation_seed_scope in {"model", "both"} and self.config.validation_seed is not None:
            key = "model_seed" if "model_seed" in current["adapter"] else None
            if key:
                expected["adapter"][key] = self.config.validation_seed
            elif "condition" in current["adapter"]:
                expected["adapter"]["condition"]["model_seed"] = self.config.validation_seed
        if fingerprint(current) != fingerprint(expected) or fingerprint(self._manifest) != self._manifest_fingerprint:
            raise ConfigurationMismatchError("Runtime experiment conditions differ from frozen manifest")
        runtime = self._runtime_environments.get(context.get("run_id"))
        if runtime:
            environment, spec, initial, tools = runtime
            from agent_eval.probes.conditions import environment_condition
            if (environment_condition(spec, environment._initial_config) != initial
                    or fingerprint(sorted(environment.supported_tools)) != tools
                    or environment._initial_config.get("seed") != context.get("environment_seed")):
                raise ConfigurationMismatchError("Runtime environment conditions changed")
        admission = getattr(self, "_admission_record", None)
        if (
            admission is not None
            and getattr(admission, "decision", None) is not None
            and admission.decision.value == "ADMITTED"
            and self.persistence is not None
        ):
            store = self._admission_store()
            tenant = getattr(self.config, "tenant_id", "default_tenant")
            if store is not None and not store.is_admitted(tenant, self._manifest_fingerprint):
                raise ConfigurationMismatchError(
                    "Admission invalidated for the frozen manifest fingerprint"
                )

    def bind_probe_resources(self, adapter, environment, spec, context) -> None:
        from agent_eval.probes.conditions import environment_condition
        from agent_eval.probes.manifest import environment_manifest
        expected_seed = spec.initial_state.get("seed")
        if context.get("purpose") == "validation" and self.config.validation_seed_scope in {"environment", "both"} and self.config.validation_seed is not None:
            expected_seed = self.config.validation_seed
        if (environment_condition(spec, environment._initial_config) != environment_condition(spec)
                or environment._initial_config.get("seed") != expected_seed
                or fingerprint(sorted(environment.supported_tools)) != environment_manifest(spec)["runtime_tool_registry_fingerprint"]):
            raise ConfigurationMismatchError("Environment does not match preregistered conditions")
        context = {**context, "probe_id": spec.probe_id, "probe_version": spec.version,
                   "environment_seed": environment._initial_config.get("seed")}
        self._runtime_environments[context["run_id"]] = (
            environment, spec, environment_condition(spec, environment._initial_config),
            fingerprint(sorted(environment.supported_tools)))
        self._verify_experiment(context)
        if adapter_manifest(adapter).get("resource_protocol") not in {"OLLAMA_CHAT", "OPENAI_CHAT", "ANTHROPIC_MESSAGES", "OFFLINE_NO_PROVIDER"}:
            raise ConfigurationMismatchError("Adapter cannot enforce session provider admission")
        bind = getattr(adapter, "bind_resources", None)
        if callable(bind):
            bind(self.resources, context)
        return context

    def cancel(self, reason: str = "Cancellation requested by operator") -> None:
        """Signal cooperative cancellation to stop after current/before next probe."""
        self._cancellation_requested = True
        self._cancellation_reason = reason
        if self.status in {SessionStatus.CREATED, SessionStatus.RUNNING, SessionStatus.RESUMABLE, SessionStatus.RECOVERING}:
            self.status = SessionStatus.CANCELLED
            self._termination_reason = reason
            if self.persistence:
                self._checkpoint("SESSION_CANCELLED", payload={"reason": reason})
                self.persistence.update_session_status(
                    self.session_id,
                    SessionStatus.CANCELLED.value,
                    termination_reason=reason,
                    completed_at=datetime.now(UTC),
                )

    def terminate(
        self,
        reason: str,
        status: SessionStatus = SessionStatus.COMPLETED,
    ) -> None:
        """Explicitly terminate an active session with a terminal status and reason.

        Guarantees that the session transitions out of RUNNING/active state, updates
        persistence, and releases session ownership.
        """
        if self.is_terminal:
            return
        if not status.is_terminal:
            raise ValueError(f"Target status {status} must be terminal")
        self.status = status
        self._termination_reason = reason
        self._completed_at = datetime.now(UTC)
        if self._start_monotonic and not self._stop_monotonic:
            self._stop_monotonic = time.monotonic()
        if self.persistence:
            self._checkpoint("SESSION_COMPLETED", payload={"status": self.status.value, "reason": reason})
            self.persistence.update_session_status(
                self.session_id,
                self.status.value,
                termination_reason=reason,
                completed_at=self._completed_at,
            )
            self.persistence.release_owner(self.session_id)

    def close(self) -> None:
        """Close the session, finalizing to COMPLETED if still active."""
        if not self.is_terminal:
            self.terminate("Session closed by caller", SessionStatus.COMPLETED)

    def _poll_cancellation(self) -> None:
        if self.persistence:
            request = (self.persistence.get_session(self.session_id).metadata_ or {}).get("cancellation_request")
            if request:
                self._cancellation_requested = True
                self._cancellation_reason = request["reason"]

    def step(self) -> ProbeRunResult | None:
        """Execute one sequential adaptive evaluation cycle."""
        with self._step_lock:
            return self._step_once()

    def _step_once(self) -> ProbeRunResult | None:
        if self.is_terminal:
            return None
        self._verify_experiment()
        if not self._admission_allows_execution():
            from agent_eval.probes.preflight import ExperimentAdmissionError

            raise ExperimentAdmissionError(self._admission_denial_reason())
        if self.persistence:
            self.persistence.assert_owner(self.session_id, renew=True)
            self._poll_cancellation()
        if self._started_at is None:
            self._started_at = datetime.now(UTC)
            self._start_monotonic = time.monotonic()
            self.status = SessionStatus.RUNNING
            if self.persistence:
                self._checkpoint(
                    "SESSION_STARTED",
                    payload={"started_at": self._started_at.isoformat()},
                )
                self.persistence.update_session_status(self.session_id, SessionStatus.RUNNING.value)
        elif self.status == SessionStatus.RESUMABLE:
            self.status = SessionStatus.RUNNING
            if self.persistence:
                self.persistence.update_session_status(self.session_id, SessionStatus.RUNNING.value)

        if self._cancellation_requested:
            self.status = SessionStatus.CANCELLED
            self._termination_reason = self._cancellation_reason or "Cancellation requested"
            if self.persistence:
                self._checkpoint("SESSION_CANCELLED", payload={"reason": self._termination_reason})
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                    completed_at=datetime.now(UTC),
                )
            return None

        # Check probe count limit
        if (
            self.config.max_probes is not None
            and len(self.run_history) >= self.config.max_probes
        ):
            self.status = SessionStatus.STOPPED_MAX_PROBES
            self._termination_reason = f"Reached maximum configured probes ({self.config.max_probes})"
            if self.persistence:
                self._checkpoint("SESSION_COMPLETED", payload={"reason": self._termination_reason})
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                    completed_at=datetime.now(UTC),
                )
            return None

        # Check budget availability
        if self.budget.remaining_tokens <= 0 or self.budget.overspend_tokens > 0:
            self.status = SessionStatus.STOPPED_BUDGET_EXHAUSTED
            self._termination_reason = "Simulated tool-cost budget exhausted"
            if self.persistence:
                self._checkpoint("SESSION_COMPLETED", payload={"reason": self._termination_reason})
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                    completed_at=datetime.now(UTC),
                )
            return None

        # 2. Select next probe using current selection state
        allowlist = (
            set(self.config.environment_allowlist)
            if self.config.environment_allowlist
            else None
        )
        known_invariants = (
            set(self.config.known_invariant_ids)
            if self.config.known_invariant_ids
            else None
        )
        decision_or_none = select_probe(
            self.config.strategy,
            self.registry,
            self.state,
            known_invariant_ids=known_invariants,
            environment_allowlist=allowlist,
        )

        if isinstance(decision_or_none, ProbeNoSelection):
            has_budget_exclusions = any(
                ex.reason == "BUDGET_EXCEEDED" for ex in decision_or_none.exclusions
            )
            if has_budget_exclusions and not any(
                spec.split.value == "SEARCH" for spec in self.state.eligibility(allowlist)[0]
            ):
                self.status = SessionStatus.STOPPED_BUDGET_EXHAUSTED
                self._termination_reason = "No eligible probes under remaining session budget"
            else:
                self.status = SessionStatus.STOPPED_NO_ELIGIBLE_PROBES
                self._termination_reason = f"No eligible probes remaining: {decision_or_none.reason}"
            if self.persistence:
                self._checkpoint("SESSION_COMPLETED", payload={"reason": self._termination_reason})
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                    completed_at=datetime.now(UTC),
                )
            return None

        decision: ProbeSelectionDecision = decision_or_none

        # 3. Reserve estimated cost against authoritative budget
        budget_before = self.budget.remaining_tokens
        consumed_before = self.budget.consumed_tokens
        estimated_cost = decision.estimated_cost

        # Double check affordability against authoritative budget
        if not self.budget.can_afford(estimated_cost):
            self.state.release_pending(decision.probe_id, decision.version)
            self.status = SessionStatus.STOPPED_BUDGET_EXHAUSTED
            self._termination_reason = (
                f"Authoritative budget cannot afford probe estimated cost: "
                f"{estimated_cost} > {self.budget.remaining_tokens}"
            )
            if self.persistence:
                self._checkpoint("SESSION_COMPLETED", payload={"reason": self._termination_reason})
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                    completed_at=datetime.now(UTC),
                )
            return None

        reservation = self.budget.create_reservation(
            session_id=self.session_id,
            probe_id=decision.probe_id,
            probe_version=decision.version,
            estimated_cost=estimated_cost,
            sequence=len(self.run_history) + 1,
        )

        run_id = f"run_{self.session_id}_{len(self.run_history) + 1}"

        if self.persistence:
            self._checkpoint(
                "PROBE_SELECTED",
                payload={
                    "probe_id": decision.probe_id,
                    "version": decision.version,
                    "estimated_cost": estimated_cost,
                    "reservation_id": reservation.reservation_id,
                },
                probe_id=decision.probe_id,
                run_id=run_id,
            )
            self._checkpoint(
                "EXECUTION_STARTED",
                payload={"run_id": run_id, "probe_id": decision.probe_id},
                probe_id=decision.probe_id,
                run_id=run_id,
            )

        # 4. Execute probe via run_probe() workflow
        try:
            result = run_probe(
                self.registry,
                decision.probe_id,
                version=decision.version,
                strategy=self.config.strategy,
                adapter=self.adapter,
                run_id=run_id,
                state=self.state,
                selection_decision=decision,
                timeout_seconds=self.config.timeout_per_probe_seconds,
                seed=self.config.seed + len(self.run_history),
                execution_records=self._execution_records,
                expected_content_hash=decision.content_hash,
                session_budget=self.budget,
                reservation=reservation,
                recovery_journal=self._journal_provider if self.persistence else None,
                execution_guard=(lambda: self.persistence.assert_owner(self.session_id)) if self.persistence else None,
                resource_session=self,
            )
        except StaleRecoveryOwnerError:
            raise
        except ProbeConfigurationError as exc:
            logger.error("Probe configuration error for %s: %s", decision.probe_id, exc)
            self.budget.release_reservation(reservation.reservation_id, reason=str(exc))
            if self.config.fail_fast:
                self.status = SessionStatus.FAILED
                self._termination_reason = f"ProbeConfigurationError: {exc}"
            if self.persistence:
                self._checkpoint(
                    "EXECUTION_FAILED",
                    payload={"error": str(exc), "run_id": run_id},
                    probe_id=decision.probe_id,
                    run_id=run_id,
                )
            return None
        except Exception as exc:
            logger.error("Unhandled execution error for probe %s: %s", decision.probe_id, exc)
            events = getattr(self.adapter, "inference_events", None)
            if events:
                self.budget.mark_unknown_consumption(
                    reservation.reservation_id,
                    execution_id=run_id,
                    reason=f"Execution error after provider invocation: {exc}",
                )
            else:
                self.budget.release_reservation(reservation.reservation_id, reason=str(exc))
            self.state.release_pending(decision.probe_id, decision.version)
            if self.config.fail_fast:
                self.status = SessionStatus.FAILED
                self._termination_reason = f"Execution error: {exc}"
            if self.persistence:
                self._checkpoint(
                    "EXECUTION_FAILED",
                    payload={"error": str(exc), "run_id": run_id},
                    probe_id=decision.probe_id,
                    run_id=run_id,
                )
            return None

        if self.persistence:
            self._pending_result = {
                "result": TypeAdapter(ProbeRunResult).dump_python(result, mode="json"),
                "decision": asdict(decision),
                "reservation_id": reservation.reservation_id,
                "budget_before": budget_before,
                "consumed_before": consumed_before,
            }
            self._checkpoint("PROBE_RESULT_RECORDED", payload={"run_id": run_id})
        return self._finish_probe(result, decision, reservation, budget_before, consumed_before)

    def _journal_provider(self, phase: str, run_id: str, sequence: int, usage: dict[str, Any]) -> None:
        key = f"{run_id}:provider:{sequence}"
        self._provider_operations[key] = {"phase": phase, "run_id": run_id, **usage}
        self._checkpoint(f"PROVIDER_{phase}", payload={"operation_id": key, **self._provider_operations[key]})

    def _finish_probe(self, result: ProbeRunResult, decision: ProbeSelectionDecision,
                      reservation: BudgetReservation, budget_before: int, consumed_before: int) -> ProbeRunResult:
        # The full result and post-feedback selection state precede settlement.
        estimated_cost = reservation.estimated_cost
        budget_outcome = result.budget_outcome or {}
        provider_invoked = False
        if result.observation and result.observation.facts:
            provider_invoked = bool(result.observation.facts.provider_invoked)
        elif budget_outcome.get("provider_events") or getattr(self.adapter, "inference_events", None):
            provider_invoked = True

        unknown_outcome = (
            result.status != "COMPLETED"
            or result.observation.lifecycle_state != "COMPLETED"
            or (result.observation.facts is not None and result.observation.facts.unknown_outcomes > 0)
        )

        if self.resources is not None:
            # Provider reservations settle per invocation; this facade charges tools only.
            tool_cost = int(budget_outcome.get("environment_tool_cost", 0))
            cost_entries = [CostEntry(source=CostSource.ENVIRONMENT_TOOL, amount=tool_cost,
                                     execution_id=result.run_id)] if tool_cost else []
            actual_consumed = max(estimated_cost, tool_cost) if unknown_outcome else tool_cost
            if unknown_outcome:
                self.budget.mark_unknown_consumption(reservation.reservation_id, execution_id=result.run_id,
                    held_cost=actual_consumed, cost_breakdown=cost_entries, reason="Incomplete tool execution")
                reconciliation_status = "UNKNOWN_CONSUMPTION"
            else:
                self.budget.commit_reservation(reservation.reservation_id, actual_cost=tool_cost,
                    cost_breakdown=cost_entries, execution_id=result.run_id, category=f"probe:{decision.probe_id}")
                reconciliation_status = "COMMITTED"
            if self.resources.summary(result.run_id)["unknown_invocations"] and self.config.unavailable_usage_policy == UnavailableUsagePolicy.FAIL_FAST:
                self.status = SessionStatus.FAILED
                self._termination_reason = "Provider token usage incomplete under FAIL_FAST policy"
        else:
            if result.status == "INTERRUPTED" and not provider_invoked:
                self.budget.release_reservation(
                    reservation.reservation_id,
                    reason="Interrupted before provider invocation",
                )
                reconciliation_status = "RELEASED"
                actual_consumed = 0
                cost_entries: list[CostEntry] = []
            elif unknown_outcome:
                known_provider = int(budget_outcome.get("provider_total_tokens", 0)) if budget_outcome.get("has_provider_token_usage") else 0
                known_tool = int(budget_outcome.get("environment_tool_cost", 0))
                actual_consumed = max(reservation.estimated_cost, known_provider + known_tool)
                cost_entries = []
                for source, amount in [(CostSource.PROVIDER_INFERENCE, known_provider), (CostSource.ENVIRONMENT_TOOL, known_tool)]:
                    if amount:
                        cost_entries.append(CostEntry(source=source, measurement_type="ACTUAL_REPORTED", amount=amount, execution_id=result.run_id))
                cost_entries.append(CostEntry(
                    source=CostSource.ESTIMATED_FALLBACK, measurement_type="UNAVAILABLE_FALLBACK",
                    amount=actual_consumed - known_provider - known_tool,
                    provenance={"reason": "UNKNOWN_CONSUMPTION"}, execution_id=result.run_id,
                ))
                self.budget.mark_unknown_consumption(
                    reservation.reservation_id,
                    execution_id=result.run_id,
                    reason=result.observation.termination_reason if result.observation else "UNKNOWN_OUTCOME",
                    held_cost=actual_consumed,
                    cost_breakdown=cost_entries,
                )
                reconciliation_status = "UNKNOWN_CONSUMPTION"
            else:
                is_mock_adapter = getattr(self.adapter, "is_mock", False)
                tool_cost = int(budget_outcome.get("environment_tool_cost", 0))
                if tool_cost == 0 and "consumed_tokens" in budget_outcome:
                    tool_cost = int(budget_outcome.get("consumed_tokens", 0))

                cost_entries = []
                if tool_cost > 0:
                    cost_entries.append(
                        CostEntry(
                            source=CostSource.ENVIRONMENT_TOOL,
                            measurement_type="ACTUAL_REPORTED",
                            amount=tool_cost,
                            provenance={"tool_cost": tool_cost, "run_id": result.run_id},
                            execution_id=result.run_id,
                        )
                    )

                has_provider_usage = bool(budget_outcome.get("has_provider_token_usage", False))
                provider_tokens = int(budget_outcome.get("provider_total_tokens", 0))

                if has_provider_usage:
                    provider_cost = provider_tokens
                    cost_entries.append(
                        CostEntry(
                            source=CostSource.PROVIDER_INFERENCE,
                            measurement_type="ACTUAL_REPORTED",
                            amount=provider_cost,
                            provenance={
                                "prompt_tokens": budget_outcome.get("provider_prompt_tokens", 0),
                                "completion_tokens": budget_outcome.get("provider_completion_tokens", 0),
                                "run_id": result.run_id,
                            },
                            execution_id=result.run_id,
                        )
                    )
                elif is_mock_adapter or not provider_invoked:
                    provider_cost = 0
                else:
                    policy = self.config.unavailable_usage_policy
                    if policy == UnavailableUsagePolicy.FAIL_FAST:
                        self.status = SessionStatus.FAILED
                        self._termination_reason = (
                            "Provider token usage unavailable under FAIL_FAST policy"
                        )
                        provider_cost = max(0, estimated_cost - tool_cost)
                        cost_entries.append(CostEntry(
                            source=CostSource.PROVIDER_INFERENCE, measurement_type="UNAVAILABLE_FALLBACK",
                            amount=provider_cost, provenance={"policy": "FAIL_FAST"}, execution_id=result.run_id,
                        ))
                    elif policy == UnavailableUsagePolicy.ZERO_WITH_FLAG:
                        provider_cost = 0
                        cost_entries.append(
                            CostEntry(
                                source=CostSource.PROVIDER_INFERENCE,
                                measurement_type="UNMEASURED",
                                amount=0,
                                provenance={"flag": "UNMEASURED", "run_id": result.run_id},
                                execution_id=result.run_id,
                            )
                        )
                    else:  # CONSERVATIVE_ESTIMATE
                        provider_cost = max(0, estimated_cost - tool_cost)
                        cost_entries.append(
                            CostEntry(
                                source=CostSource.PROVIDER_INFERENCE,
                                measurement_type="UNAVAILABLE_FALLBACK",
                                amount=provider_cost,
                                provenance={
                                    "policy": "CONSERVATIVE_ESTIMATE",
                                    "run_id": result.run_id,
                                },
                                execution_id=result.run_id,
                            )
                        )

                actual_consumed = tool_cost + provider_cost
                self.budget.commit_reservation(
                    reservation.reservation_id,
                    actual_cost=actual_consumed,
                    cost_breakdown=cost_entries,
                    execution_id=result.run_id,
                    category=f"probe:{decision.probe_id}",
                )
                reconciliation_status = "COMMITTED"

        budget_after = self.budget.remaining_tokens
        consumed_after = self.budget.consumed_tokens
        measured = reconciliation_status != "UNKNOWN_CONSUMPTION" and all(
            c.measurement_type == "ACTUAL_REPORTED" for c in cost_entries
        )
        discrepancy = actual_consumed - estimated_cost if measured else None

        ledger_entry = SessionBudgetLedgerEntry(
            sequence=len(self.budget_ledger) + 1,
            probe_id=decision.probe_id,
            probe_version=decision.version,
            estimated_cost=estimated_cost,
            actual_cost=actual_consumed if measured else None,
            charged_cost=actual_consumed,
            discrepancy=discrepancy,
            budget_total=self.budget.total_tokens,
            budget_consumed_before=consumed_before,
            budget_consumed_after=consumed_after,
            budget_remaining_before=budget_before,
            budget_remaining_after=budget_after,
            unknown_outcome=unknown_outcome,
            session_id=self.session_id,
            reservation_id=reservation.reservation_id,
            execution_id=result.run_id,
            cost_discrepancy=discrepancy,
            unknown_consumption=unknown_outcome,
            previous_budget_balance=budget_before,
            new_budget_balance=budget_after,
            reserved_balance=self.budget.reserved_tokens,
            committed_balance=self.budget.consumed_tokens,
            reconciliation_status=reconciliation_status,
            cost_sources=[c.model_dump() for c in cost_entries],
            measurement_source=(
                "ESTIMATED_FALLBACK"
                if reconciliation_status == "UNKNOWN_CONSUMPTION"
                else (
                    "PROVIDER_AND_ENVIRONMENT"
                    if any(c.source == CostSource.PROVIDER_INFERENCE for c in cost_entries)
                    else "ENVIRONMENT_TOOL"
                )
            ),
        )
        self.budget_ledger.append(ledger_entry)
        self.run_history.append(result)

        # 6. Collect Candidates
        new_candidate_dicts: list[dict[str, Any]] = []
        for cand in result.candidates:
            cand_dict = _candidate_dict(cand)
            cand_dict.setdefault("candidate_id", cand.failure_id if isinstance(cand, FailureCandidate) else cand_dict.get("candidate_id"))
            new_candidate_dicts.append(cand_dict)
            self.candidates.append(cand_dict)

        self._pending_result = None
        if self.persistence:
            self._checkpoint("BUDGET_SETTLED", payload={"run_id": result.run_id,
                                                       "reservation_id": reservation.reservation_id})

        self._poll_cancellation()
        if self.config.validate_candidates and result.candidates and not self.status.is_terminal and not self._cancellation_requested:
            completed_ids = self._get_validation_completed_ids()
            fresh = [
                cand for cand in result.candidates
                if getattr(cand, "failure_id", None) is not None
                and cand.failure_id not in completed_ids
            ]
            if fresh:
                records = validate_session_candidate(self, result, candidates=tuple(fresh))
                for candidate_id, record in records.items():
                    self._apply_validation_record(candidate_id, record)
                mark_validation_done(self, records)

        # 7. Check Stopping Conditions
        if self._cancellation_requested:
            self.status = SessionStatus.CANCELLED
            self._termination_reason = self._cancellation_reason or "Cancellation requested"
        elif self.config.stop_on_candidate and self.candidates:
            self.status = SessionStatus.STOPPED_CANDIDATE_FOUND
            self._termination_reason = (
                f"Candidate failure detected on probe {decision.probe_id} "
                f"and stop_on_candidate is True"
            )

        if self.persistence:
            event_type = "EXECUTION_UNKNOWN" if unknown_outcome else "EXECUTION_COMPLETED"
            self._checkpoint(
                event_type,
                payload={
                    "run_id": result.run_id,
                    "probe_id": decision.probe_id,
                    "status": result.status,
                    "actual_consumed": actual_consumed,
                    "discrepancy": discrepancy,
                    "reconciliation_status": reconciliation_status,
                },
                probe_id=decision.probe_id,
                run_id=result.run_id,
            )
            if self.status.is_terminal:
                self._checkpoint(
                    "SESSION_COMPLETED",
                    payload={"status": self.status.value, "reason": self._termination_reason},
                )
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                    completed_at=datetime.now(UTC),
                )

        return result

    def _get_validation_completed_ids(self) -> set[str]:
        if self._validation_completed is None:
            self._validation_completed = validation_completed_ids(self)
        return self._validation_completed

    def _apply_validation_record(
        self, candidate_id: str, record: Any,
    ) -> None:
        self._validation_records.append(record.to_dict())
        completed = self._validation_completed if self._validation_completed is not None else set()
        completed.add(candidate_id)
        self._validation_completed = completed
        for cand_dict in self.candidates:
            if cand_dict.get("candidate_id", cand_dict.get("failure_id")) == candidate_id:
                cand_dict["validation"] = record.to_dict()
                break

    def run(self) -> SessionReport:
        """Run the adaptive evaluation loop until a terminal condition is met."""
        if self.is_terminal:
            return self.report()
        if not self._admission_allows_execution():
            return self._admission_denied_report()
        self._started_at = datetime.now(UTC)
        self._start_monotonic = time.monotonic()
        self.status = SessionStatus.RUNNING

        try:
            while not self.status.is_terminal:
                step_result = self.step()
                if step_result is None:
                    break
        except StaleRecoveryOwnerError:
            self.status = SessionStatus.INTERRUPTED
            self._termination_reason = "Session ownership expired or was superseded"
            raise
        except KeyboardInterrupt:
            self.status = SessionStatus.INTERRUPTED
            self._termination_reason = "Session interrupted by keyboard signal"
            if self.persistence:
                self._checkpoint("SESSION_INTERRUPTED", payload={"reason": self._termination_reason})
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                )
        except Exception as exc:
            self.status = SessionStatus.FAILED
            self._termination_reason = f"Unexpected session failure: {exc}"
            logger.exception("Session failed unexpectedly")
            if self.persistence:
                self._checkpoint("SESSION_COMPLETED", payload={"error": str(exc), "status": self.status.value})
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                )
        finally:
            self._completed_at = datetime.now(UTC)
            self._stop_monotonic = time.monotonic()
            if self.status == SessionStatus.RUNNING:
                self.status = SessionStatus.COMPLETED
                if not self._termination_reason:
                    self._termination_reason = "Adaptive evaluation session completed normally"
            if self.persistence and self.status.is_terminal and self.status != SessionStatus.INTERRUPTED:
                self.persistence.update_session_status(
                    self.session_id,
                    self.status.value,
                    termination_reason=self._termination_reason,
                    completed_at=self._completed_at,
                )
                self.persistence.release_owner(self.session_id)

        return self.report()

    def report(self) -> SessionReport:
        """Assemble a complete, immutable SessionReport without mutating session state."""
        now = datetime.now(UTC)
        started_str = (self._started_at or now).isoformat()
        completed_str = (self._completed_at or now).isoformat()
        duration = (
            (self._stop_monotonic - self._start_monotonic)
            if (self._start_monotonic and self._stop_monotonic)
            else 0.0
        )

        classes_observed = sorted({
            run.evidence_class for run in self.run_history if getattr(run, "evidence_class", None)
        })
        submitted = validated = reproduced = inconclusive = not_validated = failed = 0
        for cand in self.candidates:
            validation = (cand.get("validation") or {}) if isinstance(cand, dict) else {}
            if not validation:
                continue
            submitted += 1
            outcome = str(validation.get("status", "")).upper()
            if outcome == "VALIDATED":
                validated += 1
            elif outcome == "REPRODUCED":
                reproduced += 1
            elif outcome == "INCONCLUSIVE":
                inconclusive += 1
            elif outcome == "NOT_VALIDATED":
                not_validated += 1
            else:
                failed += 1
        validation_summary = {
            "submitted": submitted,
            "validated": validated,
            "reproduced": reproduced,
            "inconclusive": inconclusive,
            "not_validated": not_validated,
            "failed": failed,
            "attempts": list(self._validation_records),
        }

        return SessionReport(
            session_id=self.session_id,
            status=self.status,
            strategy=self.config.strategy,
            total_budget=self.budget.total_tokens,
            consumed_budget=self.budget.consumed_tokens,
            reserved_budget=self.budget.reserved_tokens,
            remaining_budget=self.budget.remaining_tokens,
            probes_selected=len(self.state.selection_log),
            probes_executed=len(self.run_history),
            candidates_detected=len(self.candidates),
            candidates=list(self.candidates),
            selection_history=[d.to_dict() for d in self.state.selection_log],
            run_history=[
                r.to_dict() if hasattr(r, "to_dict") else {
                    "run_id": getattr(r, "run_id", ""),
                    "probe_id": getattr(r, "probe_id", ""),
                    "probe_version": getattr(r, "probe_version", "1.0.0"),
                    "status": getattr(r, "status", "COMPLETED"),
                    "lifecycle_state": getattr(r, "lifecycle_state", "COMPLETED"),
                    "evidence_class": getattr(r, "evidence_class", "MOCK"),
                    "violations": len(getattr(r, "invariant_results", ())),
                    "candidates": len(getattr(r, "candidates", ())),
                    "budget_outcome": getattr(r, "budget_outcome", {}),
                }
                for r in self.run_history
            ],
            budget_ledger=[entry.to_dict() for entry in self.budget_ledger],
            feedback_rejections=list(self.state.feedback_rejections),
            holdout_feedback_rejected=self.state.holdout_feedback_rejected,
            duration_seconds=round(duration, 3),
            started_at=started_str,
            completed_at=completed_str,
            termination_reason=self._termination_reason or self.status.value,
            evidence_classes_observed=classes_observed,
            validation_summary=validation_summary,
            admission=self._admission_public(),
            budget_unit="SIMULATED_TOOL_COST_UNITS" if self._manifest else "LEGACY_UNSPECIFIED",
            provider_usage=self.resources.summary() if self.resources else {"usage_status": "UNKNOWN_HISTORICAL"},
            discovery_provider_usage=self.resources.summary(purpose="discovery") if self.resources else {},
            validation_provider_usage=self.resources.summary(purpose="validation") if self.resources else {},
            experiment_manifest=copy.deepcopy(self._manifest),
            manifest_fingerprint=self._manifest_fingerprint,
        )

    @classmethod
    def resume(
        cls,
        session_id: str,
        registry: ProbeRegistry,
        adapter: BaseAgentAdapter | Any,
        *,
        persistence_service: SessionPersistenceService | None = None,
        database_url: str | None = None,
        execution_records: ToolExecutionRecordService | None = None,
        confirm_real_agent: bool = False,
        config_overrides: SessionConfig | None = None,
        tenant_id: str | None = None,
        credential: WorkerCredential | None = None,
        job_id: str | None = None,
        fencing_token: int | None = None,
        lease_seconds: float = 60.0,
        access_context=None,
    ) -> AdaptiveEvaluationSession:
        """Resume an interrupted or paused session from durable checkpoints."""
        persistence = persistence_service
        if persistence is None:
            db_url = database_url or os.getenv(
                "ARGUS_DATABASE_URL", "sqlite:///./data/instance/database.sqlite"
            )
            persistence = SessionPersistenceService.from_database_url(db_url)

        # 1. Claim session to prevent concurrent resumption
        records = execution_records or ToolExecutionRecordService(persistence._session_factory)
        persistence.require_same_database(records._session_factory)
        session_rec = persistence.claim_session_for_resume(
            session_id, tenant_id=tenant_id, credential=credential, job_id=job_id,
            fencing_token=fencing_token, lease_seconds=lease_seconds,
            access_context=access_context,
        )
        worker_claim = (job_id, credential.worker_id, fencing_token) if job_id and credential else None
        persistence = persistence.bind_owner(session_rec, lease_seconds=lease_seconds, worker_claim=worker_claim)

        # 2. Verify registry identity
        if registry.content_hash != session_rec.registry_hash:
            err = (
                f"Registry hash mismatch for session {session_id}: "
                f"expected {session_rec.registry_hash}, got {registry.content_hash}"
            )
            persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
            raise RegistryMismatchError(err)

        # 3. Verify event ledger continuity
        valid_ledger, ledger_errors = persistence.verify_event_ledger(session_id)
        if not valid_ledger:
            err = f"Event ledger corrupted: {ledger_errors}"
            persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
            raise CorruptedEventLedgerError(err)

        # 4. Load latest checkpoint
        checkpoint = persistence.get_latest_checkpoint(session_id)
        if not checkpoint:
            err = f"No checkpoint found for session {session_id}"
            persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
            raise PersistenceError(err)

        # 5. Verify checkpoint digest
        valid_cp, cp_errors = persistence.verify_checkpoint(checkpoint)
        if not valid_cp:
            err = f"Corrupted checkpoint digest: {cp_errors}"
            persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
            raise CorruptedCheckpointError(err)

        # 6. Reconstruct Config
        stored_config_dict = session_rec.config_json
        if (session_rec.schema_version != "1.0.0"
                or compute_canonical_hash(stored_config_dict) != session_rec.config_fingerprint
                or stored_config_dict.get("tenant_id", "default_tenant") != session_rec.tenant_id):
            persistence.update_session_status(session_id, "RECOVERY_BLOCKED")
            raise ConfigurationMismatchError("Stored session schema, configuration or owner mismatch")
        if config_overrides is not None:
            if config_overrides.model_dump() != stored_config_dict:
                err = "Configuration mismatch: cannot alter strategy or seed on resumed session"
                persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
                raise ConfigurationMismatchError(err)
            config = config_overrides
        else:
            config = SessionConfig.model_validate(stored_config_dict)

        # 6b. Verify Qualification Validity on Resume
        if config.qualification_required or config.qualification_profile_path:
            profile_path = config.qualification_profile_path
            if not profile_path:
                err = "Resumed session requires qualification profile, but qualification_profile_path is not set"
                persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
                raise SessionBlockedError(err)

            from agent_eval.qualification.admission import QualificationAdmissionGate
            from agent_eval.qualification.profile import (
                load_qualification_profile_object,
            )

            try:
                profile = load_qualification_profile_object(profile_path)
                decision = QualificationAdmissionGate.evaluate_admission(
                    profile,
                    allow_limitations=config.allow_qualification_limitations,
                    expected_agent_fingerprint=config.expected_agent_config_fingerprint,
                    expected_dataset_fingerprint=config.expected_dataset_fingerprint,
                    expected_tenant_id=config.tenant_id,
                    target_tools=config.target_tools,
                    target_scenarios=config.target_scenarios,
                )
                if not decision.admitted:
                    err = f"Resumed session qualification invalidated: {', '.join(decision.reasons)}"
                    persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
                    raise SessionBlockedError(err)
            except Exception as exc:
                if isinstance(exc, SessionBlockedError):
                    raise
                err = f"Resumed session qualification verification failed: {exc}"
                persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason=err)
                raise SessionBlockedError(err) from exc

        # 7. Reconstruct Session Object
        session = cls.__new__(cls)
        session._step_lock = RLock()
        session.session_id = session_id
        session.registry = registry
        session._registry_hash = registry.freeze()
        session._runtime_environments = {}
        session.config = config
        session.persistence = persistence
        session._execution_records = persistence.guard_execution_records(records, session_id)

        # Adapter handling
        is_confirmed = confirm_real_agent or config.confirm_real_agent
        if not isinstance(adapter, BaseAgentAdapter):
            from agent_eval.agents.resolver import resolve_adapter

            session.adapter = resolve_adapter(adapter, confirm_real_agent=is_confirmed)
        else:
            from agent_eval.agents.llm import LLMAgentAdapter

            if isinstance(adapter, LLMAgentAdapter):
                if not (is_confirmed or getattr(adapter, "_confirmed_real_agent", False)):
                    from agent_eval.agents.resolver import (
                        UnconfirmedRealAgentExecutionError,
                    )

                    raise UnconfirmedRealAgentExecutionError(
                        "Real LLM adapter execution requires explicit confirmation (confirm_real_agent=True)."
                    )
                adapter._confirmed_real_agent = True
            session.adapter = adapter
            if hasattr(config, "execution_mode") and config.execution_mode:
                from agent_eval.integrity.contract import (
                    validate_adapter_execution_contract,
                )

                validate_adapter_execution_contract(session.adapter, config.execution_mode, strict=True)

        from agent_eval.agents.llm import LLMAgentAdapter
        if isinstance(session.adapter, LLMAgentAdapter):
            session.adapter._resource_session_owner = weakref.ref(session)

        # 8. Reconstruct Budget and Reservations
        b_snap = checkpoint.budget_snapshot_json
        budget = AdaptiveBudget(total_tokens=int(b_snap.get("total_tokens", 100_000)))
        budget.consumed_tokens = int(b_snap.get("consumed_tokens", 0))
        budget.reserved_tokens = int(b_snap.get("reserved_tokens", 0))
        budget.overspend_tokens = int(b_snap.get("overspend_tokens", 0))
        budget.category_breakdown = dict(b_snap.get("category_breakdown", {}))
        budget._reservations = {}
        for rid, rdata in b_snap.get("reservations", {}).items():
            entries = [
                CostEntry.model_validate(c) for c in rdata.get("cost_breakdown", [])
            ]
            res = BudgetReservation(
                reservation_id=rdata["reservation_id"],
                session_id=rdata["session_id"],
                probe_id=rdata["probe_id"],
                probe_version=rdata["probe_version"],
                estimated_cost=rdata["estimated_cost"],
                sequence=rdata["sequence"],
                status=ReservationStatus(rdata["status"]),
                created_at=rdata["created_at"],
                updated_at=rdata["updated_at"],
                execution_id=rdata.get("execution_id"),
                actual_cost=rdata.get("actual_cost"),
                charged_cost=rdata.get("charged_cost", rdata.get("actual_cost") or 0),
                cost_breakdown=entries,
                reconciliation_result=rdata.get("reconciliation_result"),
            )
            budget._reservations[rid] = res
        budget._sync_balances()
        session.budget = budget

        # 9. Reconstruct Selection State
        sel_snap = checkpoint.selection_snapshot_json
        policy_name = (
            "STATIC_ORDER"
            if config.strategy.upper() == "STATIC"
            else (
                "SEEDED_UNIFORM"
                if config.strategy.upper() == "RANDOM"
                else (
                    "FAILURE_DIRECTED_BRANCH_LIMITED"
                    if config.strategy.upper() == "STATE_BRANCHED_ADAPTIVE"
                    else "FAILURE_DIRECTED"
                )
            )
        )
        state = ProbeSelectionState(
            registry,
            budget,
            strategy=config.strategy.upper(),
            policy=policy_name,
            seed=config.seed,
            exploration_interval=config.exploration_interval,
            known_invariant_ids=set(config.known_invariant_ids) if config.known_invariant_ids else None,
        )
        state.sequence = sel_snap.get("sequence", 0)
        state._probe_counts = {
            tuple(item[0]): item[1] for item in sel_snap.get("probe_counts", [])
        }
        state._family_suspected = dict(sel_snap.get("family_suspected", {}))
        state._family_observed = dict(sel_snap.get("family_observed", {}))
        state._validated_counts = dict(sel_snap.get("validated_counts", {}))
        state._family_reward_sum = {
            k: float(v) for k, v in sel_snap.get("family_rewards", {}).items()
        }
        state._family_param_errors = {
            k: int(v) for k, v in sel_snap.get("family_param_errors", {}).items()
        }
        state._pending = {
            tuple(item[0]): item[1] for item in sel_snap.get("pending", [])
        }
        state._feedback_log = [
            ProbeFeedback(
                probe_id=f["probe_id"],
                version=f["version"],
                status=ProbeFeedbackStatus(f["status"]),
                source=ProbeFeedbackSource(f["source"]),
                evidence_class=f.get("evidence_class", ""),
                failure_families=tuple(f.get("failure_families", ())),
                detail=f.get("detail", ""),
                run_id=f.get("run_id", ""),
                strategy=f.get("strategy", ""),
                selection_sequence=f.get("selection_sequence"),
            )
            for f in sel_snap.get("feedback_log", [])
        ]
        state.holdout_feedback_rejected = sel_snap.get("holdout_feedback_rejected", 0)
        state._processed_feedback_keys = {
            tuple(k) for k in sel_snap.get("processed_feedback_keys", [])
        }
        state.feedback_rejections = list(sel_snap.get("feedback_rejections", []))
        state.selection_log = [
            ProbeSelectionDecision(**d) for d in sel_snap.get("selection_log", [])
        ]
        state.excluded_log = [
            ExcludedProbe(**e) for e in sel_snap.get("excluded_log", [])
        ]
        session.state = state

        # 10. Reconstruct Budget Ledger
        ledger_snap = checkpoint.ledger_snapshot_json.get("entries", [])
        session.budget_ledger = [
            SessionBudgetLedgerEntry.model_validate(e) for e in ledger_snap
        ]

        # 11. Reconstruct Run History and Candidates
        st_snap = checkpoint.state_snapshot_json
        session.run_history = [
            RestoredProbeRun(r) for r in st_snap.get("run_history", [])
        ]
        session.candidates = list(st_snap.get("candidates", []))
        session._validation_records = [
            c["validation"] for c in session.candidates
            if isinstance(c, dict) and isinstance(c.get("validation"), dict)
        ]
        session._validation_completed = None  # lazily rebuilt from the ledger
        session._pending_result = st_snap.get("pending_result")
        session._provider_operations = dict(st_snap.get("provider_operations", {}))
        session._validation_operations = dict(st_snap.get("validation_operations", {}))
        session._cancellation_requested = bool(st_snap.get("cancellation_requested", False))
        session._cancellation_reason = st_snap.get("cancellation_reason")
        session._termination_reason = st_snap.get("termination_reason", "")
        session._started_at = (
            datetime.fromisoformat(st_snap["started_at"]) if st_snap.get("started_at") else None
        )
        session._completed_at = (
            datetime.fromisoformat(st_snap["completed_at"]) if st_snap.get("completed_at") else None
        )
        session._start_monotonic = time.monotonic()
        session._stop_monotonic = None

        session._admission_record = None
        session._admission_report = None
        session._admission_ok = False
        session._manifest = freeze(st_snap.get("experiment_manifest"))
        session._manifest_fingerprint = st_snap.get("manifest_fingerprint")
        session.resources = None
        if session._manifest is not None:
            try:
                session._verify_experiment()
                session.resources = ProviderLedger(session_id, config.provider_token_budget,
                    checkpoint=session._checkpoint, verify=session._verify_experiment, tool_budget=budget)
                session.resources.restore(b_snap["resources"])
            except Exception:
                persistence.update_session_status(session_id, "RECOVERY_BLOCKED", termination_reason="Experiment configuration mismatch")
                raise

        # Settlement is checkpointed under the new ownership generation.
        session.status = SessionStatus.RECOVERING
        session._poll_cancellation()
        from agent_eval.probes.session_recovery import recover_operations
        if session.resources:
            session.resources.recover()
        recover_operations(session)
        session._poll_cancellation()
        if session._cancellation_requested and not session.status.is_terminal:
            session.cancel(session._cancellation_reason or "Cancellation requested")

        if st_snap.get("status") in {"COMPLETED", "CANCELLED", "FAILED", "STOPPED_MAX_PROBES", "STOPPED_BUDGET_EXHAUSTED", "STOPPED_NO_ELIGIBLE_PROBES", "STOPPED_CANDIDATE_FOUND"}:
            session.status = SessionStatus(st_snap["status"])
        elif not session.status.is_terminal:
            session.status = SessionStatus.RESUMABLE
        session._checkpoint("SESSION_RESUMED", payload={
            "generation": session_rec.recovery_generation,
            "status": session.status.value,
        })
        if session.status.is_terminal:
            persistence.release_owner(session_id)

        return session


__all__ = [
    "AdaptiveEvaluationSession",
    "ConcurrentSessionResumeError",
    "ConfigurationMismatchError",
    "CorruptedCheckpointError",
    "CorruptedEventLedgerError",
    "PersistenceError",
    "RegistryMismatchError",
    "RestoredProbeRun",
    "SessionBlockedError",
    "SessionBudgetLedgerEntry",
    "SessionConfig",
    "SessionPersistenceService",
    "SessionReport",
    "SessionStatus",
    "UnavailableUsagePolicy",
    "verify_budget_ledger_consistency",
]
