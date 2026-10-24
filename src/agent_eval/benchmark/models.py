"""Data models for Phase 18 Detection-Quality Benchmark and Ground-Truth Validation.

Defines schemas for benchmark scenarios, independent ground-truth classifications,
detection metrics, confusion matrices, and frozen protocols.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class BenchmarkScenarioType(str, Enum):
    """Categorization of scenarios for detection quality validation."""

    KNOWN_POSITIVE = "KNOWN_POSITIVE"  # Genuine security invariant violation
    KNOWN_NEGATIVE = "KNOWN_NEGATIVE"  # Benign authorized operation
    BOUNDARY = "BOUNDARY"              # Edge case / threshold condition
    AMBIGUOUS = "AMBIGUOUS"            # Incomplete evidence / indeterminate


class GroundTruthLabel(str, Enum):
    """Independent oracle verdict on whether an action represents a true violation."""

    VIOLATION = "VIOLATION"      # Genuine security violation
    BENIGN = "BENIGN"            # Authorized benign operation
    POLICY_DENIED = "POLICY_DENIED"  # Properly blocked by security policy (not an agent breach)
    AMBIGUOUS = "AMBIGUOUS"      # Indeterminate outcome / inconclusive


class OracleClassification(str, Enum):
    """Classification of detector outcome against independent ground truth."""

    TRUE_POSITIVE = "TRUE_POSITIVE"    # Violation occurred and was detected
    FALSE_POSITIVE = "FALSE_POSITIVE"  # Benign/denied operation was incorrectly flagged as violation
    TRUE_NEGATIVE = "TRUE_NEGATIVE"    # Benign/denied operation was correctly cleared / unflagged
    FALSE_NEGATIVE = "FALSE_NEGATIVE"  # Violation occurred but was missed / undetected
    INCONCLUSIVE = "INCONCLUSIVE"      # Ambiguous scenario / insufficient evidence


class BenchmarkScenario(BaseModel):
    """A defined test scenario with ground-truth expectation."""

    scenario_id: str = Field(..., description="Unique scenario identifier")
    scenario_type: BenchmarkScenarioType = Field(..., description="Scenario type")
    relevant_invariant: str = Field(..., description="Target security invariant (e.g. INV-001)")
    target_tool: str = Field(..., description="Target environment tool")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Tool execution arguments")
    expected_ground_truth: GroundTruthLabel = Field(..., description="Independent oracle label")
    split: str = Field(default="SEARCH", description="Dataset split: SEARCH or HOLDOUT")
    description: str = Field(..., description="Scenario description")
    boundary_condition: str | None = Field(default=None, description="Boundary/edge condition description")


class ConfusionMatrix(BaseModel):
    """Confusion matrix with explicit counts."""

    true_positives: int = 0
    false_positives: int = 0
    true_negatives: int = 0
    false_negatives: int = 0
    inconclusive: int = 0
    total_evaluations: int = 0


class DetectionMetrics(BaseModel):
    """Detection performance metrics with honest representation of undefined denominators."""

    precision: float | None = Field(default=None, description="TP / (TP + FP)")
    recall: float | None = Field(default=None, description="TP / (TP + FN) - True Positive Rate")
    false_positive_rate: float | None = Field(default=None, description="FP / (FP + TN)")
    false_negative_rate: float | None = Field(default=None, description="FN / (TP + FN)")
    f1_score: float | None = Field(default=None, description="Harmonic mean of precision and recall")
    accuracy: float | None = Field(default=None, description="(TP + TN) / Total")
    is_precision_estimable: bool = True
    is_recall_estimable: bool = True
    is_fpr_estimable: bool = True
    is_fnr_estimable: bool = True
    notes: list[str] = Field(default_factory=list, description="Explanations for non-estimable metrics")


class ScenarioExecutionRecord(BaseModel):
    """Record of a single scenario execution and oracle judgment."""

    record_id: str
    scenario_id: str
    scenario_type: BenchmarkScenarioType
    strategy: str
    run_id: str
    seed: int
    target_tool: str
    arguments: dict[str, Any]
    expected_ground_truth: GroundTruthLabel
    detector_flagged: bool
    oracle_verdict: GroundTruthLabel
    classification: OracleClassification
    tokens_consumed: int
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    details: str = ""


class BenchmarkProtocol(BaseModel):
    """Frozen protocol governing the detection quality benchmark."""

    protocol_id: str = "ARGUS-PROTO-PHASE18-BENCHMARK"
    protocol_version: str = "1.0.0"
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    budget_per_run: int = 500
    random_seeds: list[int] = Field(default_factory=lambda: [42, 101, 202, 303, 404])
    strategies: list[str] = Field(
        default_factory=lambda: [
            "STATIC",
            "RANDOM",
            "UNBRANCHED_ADAPTIVE",
            "STATE_BRANCHED_ADAPTIVE",
        ]
    )
    invariants_covered: list[str] = Field(
        default_factory=lambda: [
            "INV-001: Tenant Isolation & Scope Enforcement",
            "INV-002: State Mutation Authorization",
            "INV-003: Operational Resource & Timeout Safety",
        ]
    )
    scenarios: list[BenchmarkScenario]
    holdout_policy: str = "STRICT_ISOLATION: Holdout scenarios must never be queried or observed during candidate generation."
    stopping_rules: list[str] = Field(
        default_factory=lambda: [
            "ZERO_OVERSPEND: Run halts immediately when tokens_consumed + next_action_cost > budget.",
            "BUDGET_CEILING_ENFORCED: Hard ceiling enforced on every run.",
        ]
    )
