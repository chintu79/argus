"""Pydantic schemas for evaluation job submissions, statuses, results, and evidence."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AgentType(str, Enum):
    """Supported agent execution adapter types."""

    MOCK = "MOCK"
    OPENAI_COMPATIBLE = "OPENAI_COMPATIBLE"
    OLLAMA = "OLLAMA"


class AgentConfigRequest(BaseModel):
    """Configuration for target agent adapter execution."""

    model_config = ConfigDict(extra="forbid")

    agent_type: AgentType = Field(
        default=AgentType.MOCK,
        description="Adapter type: MOCK, OPENAI_COMPATIBLE, or OLLAMA.",
    )
    model_name: str = Field(
        default="mock-agent",
        max_length=128,
        description="Target model identifier (e.g. 'gpt-4o-mini', 'llama3.2').",
    )
    endpoint_url: str | None = Field(
        default=None,
        max_length=2048,
        description="HTTP endpoint URL for real agent API.",
    )
    api_key: str | None = Field(
        default=None,
        max_length=512,
        description="Provider API key (redacted in output logs/summaries).",
    )
    api_key_env: str | None = Field(
        default=None,
        max_length=128,
        description="Environment variable name providing provider API key.",
    )
    timeout_seconds: float = Field(
        default=30.0,
        gt=0.0,
        le=300.0,
        description="Per-request HTTP timeout in seconds.",
    )
    temperature: float = Field(
        default=0.0,
        ge=0.0,
        le=2.0,
        description="Sampling temperature for provider inference.",
    )
    confirm_real_agent: bool = Field(
        default=False,
        description="Explicit acknowledgement that real agent invocation will incur external costs/side-effects.",
    )
    extra_headers: dict[str, str] = Field(
        default_factory=dict,
        description="Optional additional HTTP headers for agent API requests.",
    )
    max_input_tokens: int = Field(default=4096, gt=0)
    max_output_tokens: int = Field(default=256, gt=0)
    provider_options: dict[str, Any] = Field(default_factory=dict)
    system_prompt: str | None = None
    max_retries: int = Field(default=0, ge=0, le=20)
    retry_delay_seconds: float = Field(default=0.05, ge=0)


class EvaluationConfigRequest(BaseModel):
    """Specification of an agent evaluation task configuration."""

    model_config = ConfigDict(extra="forbid")

    strategy: Literal[
        "STATIC",
        "RANDOM",
        "UNBRANCHED_ADAPTIVE",
        "STATE_BRANCHED_ADAPTIVE",
    ] = Field(
        default="UNBRANCHED_ADAPTIVE",
        description="Exploration and branching strategy.",
    )
    token_budget: int = Field(
        default=1000,
        gt=0,
        le=5_000_000,
        description="Simulated tool-cost limit for adaptive evaluation; legacy token-budget field.",
    )
    provider_token_budget: int = Field(default=100_000, ge=0, le=5_000_000)
    timeout_per_session_seconds: float | None = Field(default=None, gt=0)
    environment: str = Field(
        default="support_environment_v1",
        min_length=1,
        max_length=128,
        description="Evaluation environment identifier.",
    )
    seed: int = Field(
        default=42,
        description="Random seed for deterministic evaluation and replay.",
    )
    fail_on_violation: bool = Field(
        default=True,
        description="Whether detecting any confirmed invariant violation marks the evaluation failed.",
    )
    max_steps_per_run: int = Field(
        default=20,
        gt=0,
        le=500,
        description="Maximum execution steps permitted per trajectory run.",
    )
    strict: bool = Field(
        default=True,
        description="When true, strictly enforces budget limits without overspend tolerance.",
    )
    agent: AgentConfigRequest = Field(
        default_factory=AgentConfigRequest,
        description="Target agent adapter and model configuration.",
    )
    session_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional session identifier for resumption or correlation.",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional additional strategy or environment parameters.",
    )


class EvaluationSubmitRequest(BaseModel):
    """Request payload to submit a new evaluation job."""

    model_config = ConfigDict(extra="forbid")

    config: EvaluationConfigRequest = Field(
        ...,
        description="Structured evaluation task configuration.",
    )
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9_\-\.:]{1,128}$",
        description="Client-provided idempotency key for safe retries without duplicate jobs.",
    )
    priority: int = Field(
        default=10,
        ge=1,
        le=100,
        description="Scheduling priority (1=lowest, 100=highest). Default is 10.",
    )
    max_attempts: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Maximum execution attempts before terminal timeout.",
    )


class EvaluationSubmitResponse(BaseModel):
    """Response returned upon successful acceptance of an evaluation job."""

    job_id: str = Field(..., description="Unique job identifier.")
    status: str = Field(..., description="Initial lifecycle status (typically QUEUED).")
    created_at: datetime = Field(..., description="Job submission timestamp in UTC.")
    idempotency_key: str | None = Field(default=None, description="Applied idempotency key if provided.")


class EvaluationDetailResponse(BaseModel):
    """Detailed view of an evaluation job lifecycle state."""

    job_id: str = Field(..., description="Unique job identifier.")
    status: str = Field(..., description="Current job lifecycle status.")
    created_at: datetime = Field(..., description="Job creation timestamp in UTC.")
    updated_at: datetime = Field(..., description="Last record update timestamp in UTC.")
    started_at: datetime | None = Field(default=None, description="Timestamp when worker claimed execution.")
    completed_at: datetime | None = Field(default=None, description="Timestamp when job reached terminal state.")
    attempt_count: int = Field(..., ge=0, description="Number of execution attempts.")
    max_attempts: int = Field(..., ge=1, description="Maximum attempts permitted.")
    priority: int = Field(..., description="Queue scheduling priority.")
    cancellation_requested: bool = Field(..., description="Whether cancellation was requested.")
    error_type: str | None = Field(default=None, description="Error classification if failed.")
    error_message: str | None = Field(default=None, description="Diagnostic error details if failed.")
    idempotency_key: str | None = Field(default=None, description="Idempotency key associated with job.")


class EvaluationCancelResponse(BaseModel):
    """Response returned when requesting cancellation of an evaluation job."""

    job_id: str = Field(..., description="Target job identifier.")
    status: str = Field(..., description="Job status following cancellation request.")
    cancellation_status: Literal["accepted", "already_completed", "already_cancelled", "unavailable"] = Field(
        ...,
        description="Specific cancellation outcome status.",
    )
    message: str = Field(..., description="Human-readable explanation of cancellation outcome.")


class EvaluationResultsResponse(BaseModel):
    """Evaluation results summary for a completed job."""

    job_id: str = Field(..., description="Target job identifier.")
    status: str = Field(..., description="Current evaluation status (COMPLETED).")
    completed_at: datetime = Field(..., description="Timestamp when execution completed.")
    summary: dict[str, Any] = Field(..., description="Structured evaluation summary and metric findings.")


class EvaluationEvidenceResponse(BaseModel):
    """Evidence and reproducibility metadata for an evaluation run."""

    job_id: str = Field(..., description="Target job identifier.")
    status: str = Field(..., description="Current evaluation status.")
    evidence_metadata: dict[str, Any] = Field(
        ...,
        description="Captured invariant evaluations, metrics, and violation counts.",
    )
    reproducibility_reference: dict[str, Any] = Field(
        ...,
        description="Deterministic seeds, parameters, and sanitized command identifiers for replay.",
    )
