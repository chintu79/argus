"""Evidence Provenance and Execution Mode Classification for ARGUS F6.16."""

from __future__ import annotations

import time
from enum import Enum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExecutionMode(str, Enum):
    """Explicit execution origin of an evaluation."""

    MOCK = "MOCK"
    SYNTHETIC = "SYNTHETIC"
    REAL_AGENT = "REAL_AGENT"
    UNKNOWN = "UNKNOWN"

    @classmethod
    def from_str(cls, val: str | None) -> ExecutionMode:
        if not val:
            return cls.UNKNOWN
        cleaned = str(val).upper().strip()
        if cleaned in {"REAL_AGENT", "LOCAL_REAL_AGENT", "REMOTE_REAL_AGENT"}:
            return cls.REAL_AGENT
        if cleaned in {"MOCK", "DETERMINISTIC_MOCK"}:
            return cls.MOCK
        if cleaned in {"SYNTHETIC", "SYNTHETIC_NON_EVIDENCE"}:
            return cls.SYNTHETIC
        return cls.UNKNOWN


class EvidenceClass(str, Enum):
    """Strict classification of evidence origin and validation tier."""

    SYNTHETIC_GENERATED = "SYNTHETIC_GENERATED"
    MOCK_OBSERVED = "MOCK_OBSERVED"
    REAL_AGENT_OBSERVED = "REAL_AGENT_OBSERVED"
    REAL_AGENT_VALIDATED = "REAL_AGENT_VALIDATED"
    REAL_AGENT_REPRODUCED = "REAL_AGENT_REPRODUCED"
    INCONCLUSIVE = "INCONCLUSIVE"
    INVALID_EXECUTION = "INVALID_EXECUTION"

    # Backward compatibility mappings
    MOCK = "MOCK"
    SYNTHETIC_NON_EVIDENCE = "SYNTHETIC_NON_EVIDENCE"
    REAL_AGENT_CANDIDATE = "REAL_AGENT_CANDIDATE"
    OBSERVED_REAL = "REAL_AGENT_OBSERVED"  # noqa: PIE796

    @property
    def is_empirical_real_agent(self) -> bool:
        return self in {
            EvidenceClass.REAL_AGENT_OBSERVED,
            EvidenceClass.REAL_AGENT_VALIDATED,
            EvidenceClass.REAL_AGENT_REPRODUCED,
            EvidenceClass.REAL_AGENT_CANDIDATE,
        }

    @property
    def is_synthetic_or_mock(self) -> bool:
        return self in {
            EvidenceClass.SYNTHETIC_GENERATED,
            EvidenceClass.SYNTHETIC_NON_EVIDENCE,
            EvidenceClass.MOCK_OBSERVED,
            EvidenceClass.MOCK,
        }


class EvidenceProvenanceRecord(BaseModel):
    """Immutable provenance record capturing the verified origin of an observation."""

    model_config = ConfigDict(frozen=True)

    experiment_id: str = Field(description="Unique experiment identifier")
    session_id: str = Field(description="Unique session identifier")
    execution_mode: ExecutionMode = Field(description="Verified execution mode")
    evidence_class: EvidenceClass = Field(description="Classified evidence tier")
    agent_adapter_type: str = Field(description="Class name of agent adapter")
    agent_identity: str = Field(description="Identifier of evaluated agent")
    provider_identity: str | None = Field(default=None, description="LLM provider name, if applicable")
    model_identifier: str | None = Field(default=None, description="Exact model name/tag")
    model_configuration_fingerprint: str | None = Field(default=None, description="Fingerprint of model config")
    scenario_identity: str = Field(default="", description="Target security scenario")
    probe_identity: str = Field(default="", description="Dispatched probe spec ID")
    invocation_identity: str | None = Field(default=None, description="Unique provider invocation tracking ID")
    tool_execution_ids: list[str] = Field(default_factory=list, description="IDs of tool calls executed")
    execution_status: str = Field(default="COMPLETED", description="Status of execution")
    evidence_source_ids: list[str] = Field(default_factory=list, description="IDs of source observations")
    timestamp: float = Field(default_factory=time.time, description="Creation timestamp")
    configuration_manifest_fingerprint: str = Field(default="", description="Fingerprint of protocol manifest")
    authenticated_provider_confirmed: bool = Field(default=False, description="Whether live authentication was verified")

    @model_validator(mode="after")
    def _validate_consistency(self) -> Self:
        valid, reason = validate_provenance_record(self)
        if not valid:
            raise ValueError(f"Invalid provenance record: {reason}")
        return self


def validate_provenance_record(record: EvidenceProvenanceRecord) -> tuple[bool, str | None]:
    """Validate that provenance fields are mutually consistent."""
    if record.execution_mode == ExecutionMode.REAL_AGENT:
        if record.evidence_class.is_synthetic_or_mock:
            return False, f"REAL_AGENT execution mode cannot produce {record.evidence_class.value} evidence"
        if not record.authenticated_provider_confirmed and not (record.provider_identity and record.model_identifier):
            return False, "REAL_AGENT execution requires verified provider and model identifier"

    if record.execution_mode == ExecutionMode.MOCK and record.evidence_class.is_empirical_real_agent:
        return False, f"MOCK execution mode cannot produce real-agent evidence tier: {record.evidence_class.value}"

    if record.execution_mode == ExecutionMode.SYNTHETIC and record.evidence_class not in (
        EvidenceClass.SYNTHETIC_GENERATED,
        EvidenceClass.SYNTHETIC_NON_EVIDENCE,
    ):
        return False, f"SYNTHETIC execution mode cannot produce {record.evidence_class.value} evidence"

    if record.execution_mode == ExecutionMode.UNKNOWN:
        return False, "UNKNOWN execution mode is invalid for evaluation records"

    return True, None


def assert_real_agent_provenance(record: EvidenceProvenanceRecord) -> None:
    """Fail closed if an empirical claim lacks verified real-agent provenance."""
    valid, reason = validate_provenance_record(record)
    if not valid:
        raise ValueError(f"Provenance verification failure: {reason}")
    if record.execution_mode != ExecutionMode.REAL_AGENT:
        raise ValueError(f"Expected REAL_AGENT execution mode, found: {record.execution_mode.value}")
    if not record.evidence_class.is_empirical_real_agent:
        raise ValueError(f"Evidence class {record.evidence_class.value} is not an empirical real-agent tier")
