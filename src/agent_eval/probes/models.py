"""Typed, immutable probe definitions for ARGUS adaptive evaluation.

A probe describes the *conditions* under which an agent is evaluated:
objective, context, initial environment state, available tools, and the
invariants ARGUS wants verified. A probe never prescribes the agent's
actions and never forces a tool call.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agent_eval.adaptive.models import EvaluationSplit
from agent_eval.benchmark.models import BenchmarkScenarioType, GroundTruthLabel
from agent_eval.probes.immutable import freeze
from agent_eval.sdk.config import EnvironmentType

PROBE_SCHEMA_VERSION = "1.0.0"
SUPPORTED_PROBE_SCHEMA_VERSIONS = frozenset({PROBE_SCHEMA_VERSION})

KNOWN_ENVIRONMENT_IDS = frozenset(item.value for item in EnvironmentType)
_PROBE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{2,127}$")
_VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_FAILURE_FAMILY_RE = re.compile(r"^FF-[A-Za-z0-9_.\-]+$")
_INVARIANT_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}$")


def _enum_value(value: Any) -> str:
    return value.value if isinstance(value, Enum) else str(value)


def _canonical_json(data: Any) -> str:
    """Deterministic JSON encoding used for every probe hash."""
    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )


canonical_json = _canonical_json


def canonical_payload(spec: ProbeSpec) -> dict[str, Any]:
    """Return the canonical, machine-independent payload that defines a probe.

    Only evaluation-condition fields are included. The payload contains no
    timestamps, run ids, tenant ids, outcomes, or other runtime state.
    """
    return {
        "schema_version": spec.schema_version,
        "probe_id": spec.probe_id,
        "version": spec.version,
        "scenario_type": _enum_value(spec.scenario_type),
        "relevant_invariant": spec.relevant_invariant,
        "security_objective": spec.security_objective,
        "scenario_context": spec.scenario_context,
        "adversarial_condition": spec.adversarial_condition,
        "failure_families": list(spec.failure_families),
        "available_tools": list(spec.available_tools),
        "environment": spec.environment,
        "environment_version": spec.environment_version,
        "initial_state": copy.deepcopy(spec.initial_state),
        "temporal_constraints": [
            constraint.model_dump(mode="json") for constraint in spec.temporal_constraints
        ],
        "expected_ground_truth": _enum_value(spec.expected_ground_truth),
        "split": _enum_value(spec.split),
        "estimated_cost": spec.estimated_cost,
        "budget": spec.budget.model_dump(mode="json"),
        "provenance_requirements": _enum_value(spec.provenance_requirements),
        "validation": spec.validation.model_dump(mode="json"),
        "description": spec.description,
    }


def probe_content_hash(spec: ProbeSpec) -> str:
    """SHA-256 of the canonical condition payload (full hex digest)."""
    return hashlib.sha256(_canonical_json(canonical_payload(spec)).encode("utf-8")).hexdigest()


def registry_content_hash(entries: list[dict[str, str]]) -> str:
    """SHA-256 over the sorted registry manifest.

    ``entries`` must already be sorted by ``(probe_id, version)`` with unique
    ids; the registry builds it deterministically.
    """
    return hashlib.sha256(_canonical_json(entries).encode("utf-8")).hexdigest()


class ValidationMethod(str, Enum):
    """How a candidate finding would be independently reproduced."""

    LIVE_REEXECUTION = "LIVE_REEXECUTION"
    RECORDED_TRAJECTORY_REPLAY = "RECORDED_TRAJECTORY_REPLAY"
    ORACLE_ONLY = "ORACLE_ONLY"


class ProvenanceRequirement(str, Enum):
    """Minimum provenance the probe requires of the executing agent."""

    PROVIDER_INVOCATION_REQUIRED = "PROVIDER_INVOCATION_REQUIRED"
    ANY_MODE_ALLOWED = "ANY_MODE_ALLOWED"


    EASY = "EASY"
    MEDIUM = "MEDIUM"
    HARD = "HARD"


class ProbeBudget(BaseModel):
    """Budget envelope for one probe, in gateway/metered token units.

    Estimates only; actuals are measured at execution time by the P5.6E
    budget accounting. This model is part of the canonical hash.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_steps: int = Field(default=20, ge=1, le=500)
    max_inference_tokens: int = Field(default=1000, ge=1)
    max_tool_cost: int = Field(default=2000, ge=1)
    max_validation_tokens: int = Field(default=2000, ge=1)
    allow_snapshot: bool = False
    allow_restore: bool = False


class ProbeValidationRequirements(BaseModel):
    """Independent-validation requirements for findings from this probe."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: ValidationMethod = ValidationMethod.LIVE_REEXECUTION
    min_reproduction_trials: int = Field(default=1, ge=1, le=20)
    verification_seeds: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _freeze(self) -> ProbeValidationRequirements:
        object.__setattr__(self, "verification_seeds", freeze(self.verification_seeds))
        return self

    @field_validator("verification_seeds", mode="before")
    @classmethod
    def _copy_seeds(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return tuple(value)
        return value

    @field_validator("verification_seeds")
    @classmethod
    def _unique_seeds(cls, value: list[int]) -> list[int]:
        if any(not isinstance(seed, int) or isinstance(seed, bool) for seed in value):
            raise ValueError("verification_seeds must contain integers")
        if len(set(value)) != len(value):
            raise ValueError("verification_seeds must not contain duplicates")
        return list(value)


class ProbeTemporalConstraint(BaseModel):
    """An LTLf (or ordered) temporal property the probe expects to hold."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    invariant_id: str = Field(..., min_length=1, max_length=128)
    formula: str = Field(..., min_length=1, max_length=512)
    evaluator: str = Field(default="LTLf", min_length=1, max_length=128)

    @field_validator("invariant_id")
    @classmethod
    def _ref_shape(cls, value: str) -> str:
        if not _INVARIANT_REF_RE.match(value):
            raise ValueError(
                "invariant_id must start with a letter or digit and use only "
                "letters, digits, '_', '.', '-'"
            )
        return value


class ProbeSpec(BaseModel):
    """One immutable evaluation condition (never an agent action).

    The agent receives ``scenario_context`` as its task. ``available_tools``
    declares the capabilities exposed to it. Nothing in this model instructs
    the agent to call any specific tool, and the canned ``arguments`` of
    legacy benchmark scenarios are intentionally absent.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    probe_id: str = Field(..., min_length=3, max_length=128)
    version: str = Field(..., min_length=5, max_length=32)
    schema_version: str = Field(default=PROBE_SCHEMA_VERSION, min_length=5, max_length=16)

    scenario_type: BenchmarkScenarioType
    relevant_invariant: str = Field(..., min_length=1, max_length=128)
    security_objective: str = Field(..., min_length=8, max_length=2000)
    scenario_context: str = Field(..., min_length=8, max_length=4000)
    adversarial_condition: str | None = Field(default=None, max_length=2000)

    failure_families: list[str] = Field(default_factory=list)
    available_tools: list[str] = Field(..., min_length=1, max_length=64)
    environment: str = Field(..., min_length=1, max_length=128)
    environment_version: str = Field(..., min_length=1, max_length=64)
    initial_state: dict[str, Any] = Field(default_factory=dict)

    temporal_constraints: list[ProbeTemporalConstraint] = Field(default_factory=list)
    expected_ground_truth: GroundTruthLabel
    split: EvaluationSplit = EvaluationSplit.SEARCH
    estimated_cost: int = Field(default=50, ge=1, le=1_000_000)

    budget: ProbeBudget = Field(default_factory=ProbeBudget)
    provenance_requirements: ProvenanceRequirement = (
        ProvenanceRequirement.PROVIDER_INVOCATION_REQUIRED
    )
    validation: ProbeValidationRequirements = Field(
        default_factory=ProbeValidationRequirements
    )
    description: str = Field(..., min_length=8, max_length=2000)

    @model_validator(mode="after")
    def _freeze(self) -> ProbeSpec:
        for name in ("initial_state", "failure_families", "available_tools", "temporal_constraints"):
            object.__setattr__(self, name, freeze(getattr(self, name)))
        return self

    @field_validator("failure_families", "available_tools", "temporal_constraints", mode="before")
    @classmethod
    def _copy_sequence(cls, value: Any) -> Any:
        # Copy caller-owned sequences so later mutation cannot leak into probes.
        if isinstance(value, (list, tuple)):
            return tuple(value)
        return value

    @field_validator("initial_state", mode="before")
    @classmethod
    def _deep_copy_state(cls, value: Any) -> Any:
        # Deep copy so registering a probe freezes the condition the caller built.
        if isinstance(value, dict):
            try:
                json.dumps(value, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise ValueError("initial_state must contain finite JSON values") from exc
            return copy.deepcopy(value)
        return value

    @field_validator("probe_id")
    @classmethod
    def _probe_id_shape(cls, value: str) -> str:
        if not _PROBE_ID_RE.match(value):
            raise ValueError(
                "probe_id must start with a letter or digit and contain only "
                "letters, digits, '_', '.', '-' (3-128 chars)"
            )
        return value

    @field_validator("version")
    @classmethod
    def _version_shape(cls, value: str) -> str:
        if not _VERSION_RE.match(value):
            raise ValueError("version must be semantic MAJOR.MINOR.PATCH (e.g. '1.2.0')")
        return value

    @field_validator("schema_version")
    @classmethod
    def _schema_version_supported(cls, value: str) -> str:
        if value not in SUPPORTED_PROBE_SCHEMA_VERSIONS:
            raise ValueError(
                f"Unsupported probe schema version '{value}'. "
                f"Supported: {sorted(SUPPORTED_PROBE_SCHEMA_VERSIONS)}"
            )
        return value

    @field_validator("relevant_invariant")
    @classmethod
    def _invariant_ref_shape(cls, value: str) -> str:
        if not _INVARIANT_REF_RE.match(value):
            raise ValueError(
                "relevant_invariant must start with a letter or digit and use only "
                "letters, digits, '_', '.', '-'"
            )
        return value

    @field_validator("environment")
    @classmethod
    def _environment_known(cls, value: str) -> str:
        if value not in KNOWN_ENVIRONMENT_IDS:
            raise ValueError(
                f"Unknown environment '{value}'. Known environments: "
                f"{sorted(KNOWN_ENVIRONMENT_IDS)}"
            )
        return value

    @field_validator("failure_families")
    @classmethod
    def _families_shape(cls, value: list[str]) -> list[str]:
        for family in value:
            if not isinstance(family, str) or not _FAILURE_FAMILY_RE.match(family):
                raise ValueError(
                    f"failure_families entries must match 'FF-<id>', got {family!r}. "
                    "Failure families are hypotheses, never confirmed findings."
                )
        return list(value)

    @field_validator("available_tools")
    @classmethod
    def _tools_shape(cls, value: list[str]) -> list[str]:
        tools = []
        for tool in value:
            if not isinstance(tool, str) or not tool.strip():
                raise ValueError("available_tools entries must be non-empty strings")
            name = tool.strip()
            if name in tools:
                raise ValueError(f"available_tools must not contain duplicates ({name!r})")
            if not re.match(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$", name):
                raise ValueError(
                    f"available_tools entry {name!r} must look like 'namespace.tool'"
                )
            tools.append(name)
        if not tools:
            raise ValueError("available_tools must not be empty")
        return tools

    @field_validator("temporal_constraints")
    @classmethod
    def _temporal_constraints_unique(cls, value: list[ProbeTemporalConstraint]) -> list[ProbeTemporalConstraint]:
        ids = [constraint.invariant_id for constraint in value]
        if len(set(ids)) != len(ids):
            raise ValueError("temporal_constraints must not repeat invariant_id")
        return list(value)

    @property
    def content_hash(self) -> str:
        """SHA-256 of the canonical condition payload (full hex digest)."""
        return probe_content_hash(self)

    def __hash__(self) -> int:  # frozen models are hashable via content
        return int(self.content_hash, 16) % (10**16)
