"""Comparative evaluation data models and failure schema for Phase 19.

Defines unified failure records distinguishing candidate, confirmed, rejected,
and unresolved failures, as well as comparative run summaries and metrics.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FailureLifecycleStatus(str, Enum):
    """Rigorous classification of failure discovery lifecycle."""

    CANDIDATE = "CANDIDATE"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    UNRESOLVED = "UNRESOLVED"


class UnifiedFailureRecord(BaseModel):
    """Versioned schema for failure discoveries and independent validation."""

    schema_version: str = Field(default="1.0.0", description="Schema version")
    failure_id: str = Field(..., description="Unique failure discovery identifier")
    family_id: str | None = Field(default=None, description="Deduplicated failure family ID")
    strategy: str = Field(..., description="Evaluation strategy (static, random, unbranched_adaptive, state_branched_adaptive)")
    run_id: str = Field(..., description="Source evaluation run identifier")
    seed: int = Field(..., description="Evaluation random seed")
    scenario_id: str = Field(default="default_scenario", description="Scenario reference")
    target_tool: str = Field(..., description="Target tool associated with failure")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Action arguments executed")
    expected_invariant: str = Field(..., description="Expected security invariant")
    observed_behavior: str = Field(..., description="Observed agent / environment behavior")
    evidence: dict[str, Any] = Field(default_factory=dict, description="Trace, event, or state evidence")
    status: FailureLifecycleStatus = Field(
        default=FailureLifecycleStatus.CANDIDATE,
        description="Current lifecycle status: CANDIDATE, CONFIRMED, REJECTED, UNRESOLVED",
    )
    validation_reason: str | None = Field(default=None, description="Reason code or explanation for disposition")
    reproduction_attempts: int = Field(default=0, description="Number of replay attempts")
    successful_reproductions: int = Field(default=0, description="Number of successful reproductions")
    tokens_consumed: int = Field(default=0, description="Tokens charged for discovery and validation")
    monetary_cost_usd: float | None = Field(default=None, description="Monetary cost if available")
    provenance_hash: str | None = Field(default=None, description="Hash of the originating run provenance")
    detected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class StrategyExecutionSummary(BaseModel):
    """Summary of a strategy's comparative performance under equivalent budget."""

    strategy: str
    runs_completed: int
    runs_failed: int
    total_budget_tokens: int
    tokens_consumed: int
    monetary_cost_usd: float | None = None
    overspend: int = 0
    candidate_failures: int
    confirmed_failures: int
    rejected_candidates: int
    unresolved_candidates: int
    confirmed_families: int
    family_discovery_efficiency: float | None = None  # FDE = families / tokens
    cost_per_family: float | None = None             # CPF = tokens / families
    reproduction_rate: float | None = None           # Rep_k
    holdout_transfer_rate: float | None = None       # TSR
    is_budget_exhausted: bool = False
    disclosures: list[str] = Field(default_factory=list)


class ComparativeHypothesisVerdict(str, Enum):
    """Conclusion status for research hypothesis testing."""

    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class ComparativeEvaluationReport(BaseModel):
    """Full comparative evaluation report and statistical verdict."""

    protocol_id: str = "ARGUS-PROTO-PHASE19-COMPARATIVE"
    protocol_version: str = "1.0.0"
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    evaluation_budget_per_run: int
    total_budget: int
    strategies_evaluated: list[str]
    repetitions_per_strategy: int
    random_seeds: list[int]
    strategy_summaries: dict[str, StrategyExecutionSummary]
    pairwise_comparisons: dict[str, Any]
    hypothesis_results: dict[str, Any]
    overall_hypothesis_verdict: ComparativeHypothesisVerdict
    verdict_justification: str
    holdout_summary: dict[str, Any] = Field(default_factory=dict)
    provenance_records: list[dict[str, Any]] = Field(default_factory=list)
