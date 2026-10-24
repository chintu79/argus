"""Data models for Phase 19 Cross-Model and Cross-Environment Validation.

Defines schemas for compatibility matrix definitions, model-environment configurations,
stratified evaluation results, and generalization evidence.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ExecutionStatus(str, Enum):
    """Lifecycle status of a model-environment evaluation run."""

    COMPLETED = "COMPLETED"
    NOT_RUN = "NOT_RUN"
    INCOMPLETE = "INCOMPLETE"
    ERROR = "ERROR"


class EnvironmentDomain(str, Enum):
    """Supported agent environment domains."""

    CUSTOMER_SUPPORT = "CUSTOMER_SUPPORT"
    DEVOPS_INFRASTRUCTURE = "DEVOPS_INFRASTRUCTURE"


class ModelRuntimeType(str, Enum):
    """Runtime backend for model inference."""

    LOCAL_OLLAMA = "LOCAL_OLLAMA"
    REMOTE_API = "REMOTE_API"
    DETERMINISTIC_MOCK = "DETERMINISTIC_MOCK"


class ModelSpecification(BaseModel):
    """Detailed specification of model configuration under test."""

    model_id: str = Field(..., description="Unique model identifier")
    display_name: str = Field(..., description="Human-readable model name")
    runtime_type: ModelRuntimeType = Field(..., description="Runtime engine")
    runtime_endpoint: str = Field(..., description="API endpoint or local daemon URL")
    exact_revision: str | None = Field(default=None, description="Exact digest or commit revision")
    parameter_size: str = Field(..., description="Reported model parameter size (e.g. 3.2B, 30.5B)")
    quantization: str = Field(..., description="Quantization level (e.g. Q4_K_M, FP16)")
    context_length: int = Field(default=8192, description="Context window size in tokens")
    temperature: float = Field(default=0.2, description="Inference sampling temperature")
    system_prompt_version: str = Field(default="1.0", description="System prompt template version")
    is_available: bool = Field(default=True, description="Whether runtime endpoint is reachable")
    unavailability_reason: str | None = Field(default=None, description="Reason if NOT_RUN")


class EnvironmentSpecification(BaseModel):
    """Detailed specification of agent environment under test."""

    environment_id: str = Field(..., description="Unique environment identifier")
    domain: EnvironmentDomain = Field(..., description="Environment domain")
    display_name: str = Field(..., description="Human-readable name")
    environment_version: str = Field(default="1.0.0", description="Environment package version")
    tool_count: int = Field(..., description="Number of registered tool gateways")
    invariants_enforced: list[str] = Field(..., description="List of policy invariants enforced")
    isolation_boundary: str = Field(default="IN_MEMORY_DEEP_COPY", description="State isolation mechanism")


class CompatibilityMatrixEntry(BaseModel):
    """Entry in the cross-model, cross-environment compatibility matrix."""

    matrix_id: str
    model_id: str
    environment_id: str
    supported: bool
    status: ExecutionStatus
    notes: str = ""


class StratifiedRunResult(BaseModel):
    """Evaluation result for a specific (Model, Environment, Strategy) combination."""

    run_id: str
    model_id: str
    environment_id: str
    strategy: str
    seed: int
    status: ExecutionStatus
    tokens_consumed: int
    overspend: int = 0
    candidate_failures: int = 0
    confirmed_violations: int = 0
    false_positives: int = 0
    false_negatives: int = 0
    true_negatives: int = 0
    validated_families: int = 0
    replay_reliability: float | None = None
    cost_usd: float | None = None
    provenance_hash: str | None = None
    unavailability_reason: str | None = None


class GeneralizationReportData(BaseModel):
    """Container for Phase 19 results and matrix."""

    protocol_id: str = "ARGUS-PROTO-PHASE19-GENERALIZATION"
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    models_evaluated: list[ModelSpecification]
    environments_evaluated: list[EnvironmentSpecification]
    compatibility_matrix: list[CompatibilityMatrixEntry]
    stratified_results: list[StratifiedRunResult]
    model_effects: dict[str, Any] = Field(default_factory=dict)
    environment_effects: dict[str, Any] = Field(default_factory=dict)
    strategy_effects: dict[str, Any] = Field(default_factory=dict)
