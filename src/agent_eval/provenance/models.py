"""Experiment provenance and artifact metadata models for ARGUS Phase 18."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ArtifactReference(BaseModel):
    """Reference to an experiment artifact with relative path and sha256 checksum."""

    name: str
    relative_path: str
    sha256_hash: str
    size_bytes: int = 0
    mandatory: bool = True
    schema_id: str | None = None


class ExperimentProvenance(BaseModel):
    """Complete, versioned provenance manifest for an ARGUS experiment run."""

    schema_version: str = Field(default="2.0.0", description="Provenance schema version")
    experiment_id: str
    run_id: str | None = None
    git_revision: str = Field(description="Git commit hash")
    is_git_dirty: bool = Field(description="Whether git working tree had uncommitted changes")
    config_hash: str = Field(description="Deterministic SHA-256 hash of canonical configuration")
    environment_version: str = Field(default="1.0.0")
    benchmark_version: str = Field(default="1.0.0")
    agent_id: str = Field(default="unknown_agent")
    adapter_id: str = Field(default="unknown_adapter")
    model_name: str | None = None
    inference_settings: dict[str, Any] = Field(default_factory=dict)
    random_seeds: list[int] = Field(default_factory=list)
    environment_lock_hash: str | None = None
    isolation_backend: str = Field(default="SUBPROCESS")
    isolation_config: dict[str, Any] = Field(default_factory=dict)
    started_at: str
    completed_at: str | None = None
    execution_status: str = Field(default="PENDING")
    tokens_consumed: int | None = None
    monetary_cost_usd: float | None = None
    artifacts: list[ArtifactReference] = Field(default_factory=list)
    provenance_completeness: str = Field(default="COMPLETE")
    unavailable_fields: list[str] = Field(default_factory=list)
    disclosures: list[str] = Field(default_factory=list)
