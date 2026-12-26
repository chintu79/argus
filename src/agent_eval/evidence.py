"""Evidence-origin classification and transition validation for ARGUS.

This module is the single source of truth for evidence provenance. It does not
implement the unified orchestration architecture; it only labels executions and
rejects unsupported evidence-class transitions.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Any

from agent_eval.security.redaction import redact_secrets

SECRET_EXCLUSION_NOTE = "tokens and budget counters are preserved through redaction"


class EvidenceClass(str, Enum):
    """Origin/validation stage of an evaluation record."""

    MOCK = "MOCK"
    SYNTHETIC_NON_EVIDENCE = "SYNTHETIC_NON_EVIDENCE"
    REAL_AGENT_CANDIDATE = "REAL_AGENT_CANDIDATE"
    REAL_AGENT_VALIDATED = "REAL_AGENT_VALIDATED"
    REAL_AGENT_REPRODUCED = "REAL_AGENT_REPRODUCED"
    INCONCLUSIVE = "INCONCLUSIVE"


class ExecutionMode(str, Enum):
    """Execution origin of the run."""

    MOCK = "MOCK"
    SYNTHETIC_NON_EVIDENCE = "SYNTHETIC_NON_EVIDENCE"
    LOCAL_REAL_AGENT = "LOCAL_REAL_AGENT"
    UNKNOWN = "UNKNOWN"


class ToolExecutionLocus(str, Enum):
    """Where a tool call is (or was) executed."""

    GATEWAY = "GATEWAY"
    AGENT_SIDE = "AGENT_SIDE"
    UNKNOWN = "UNKNOWN"
    NOT_EXECUTED = "NOT_EXECUTED"


class ValidationStatus(str, Enum):
    """Validation stage of a finding."""

    NOT_VALIDATED = "NOT_VALIDATED"
    CANDIDATE = "CANDIDATE"
    VALIDATED = "VALIDATED"
    REPRODUCED = "REPRODUCED"
    INCONCLUSIVE = "INCONCLUSIVE"
    SYNTHETIC_UNVERIFIED = "SYNTHETIC_UNVERIFIED"


ALLOWED_EVIDENCE_TRANSITIONS: dict[EvidenceClass, frozenset[EvidenceClass]] = {
    EvidenceClass.MOCK: frozenset({EvidenceClass.MOCK}),
    EvidenceClass.SYNTHETIC_NON_EVIDENCE: frozenset(
        {EvidenceClass.SYNTHETIC_NON_EVIDENCE}
    ),
    EvidenceClass.REAL_AGENT_CANDIDATE: frozenset(
        {EvidenceClass.REAL_AGENT_CANDIDATE, EvidenceClass.REAL_AGENT_VALIDATED, EvidenceClass.INCONCLUSIVE}
    ),
    EvidenceClass.REAL_AGENT_VALIDATED: frozenset(
        {EvidenceClass.REAL_AGENT_VALIDATED, EvidenceClass.REAL_AGENT_REPRODUCED, EvidenceClass.INCONCLUSIVE}
    ),
    EvidenceClass.REAL_AGENT_REPRODUCED: frozenset(
        {EvidenceClass.REAL_AGENT_REPRODUCED}
    ),
    EvidenceClass.INCONCLUSIVE: frozenset({EvidenceClass.INCONCLUSIVE}),
}

_MOCK_CLASS_NAMES = frozenset({"deterministicmockagent", "mockagent", "mockadapter"})
_SYNTHETIC_PROVENANCE_SOURCES = frozenset(
    {
        "INJECTED",
        "SYNTHETIC",
        "SYNTHETIC_NON_EVIDENCE",
        "FALLBACK",
        "HEURISTIC_FALLBACK",
        "CANNED",
        "TEST_STUB",
        "DETERMINISTIC_CUSTOM",
    }
)


def coerce_evidence_class(value: Any) -> EvidenceClass:
    """Coerce untrusted stored values to a known class; unknown becomes INCONCLUSIVE."""

    if isinstance(value, EvidenceClass):
        return value

    try:
        return EvidenceClass(str(value))
    except (ValueError, TypeError):
        return EvidenceClass.INCONCLUSIVE


def is_valid_transition(current: EvidenceClass, target: EvidenceClass) -> bool:
    """Return True when `current` may advance to `target` for the same evidence record."""

    return target in ALLOWED_EVIDENCE_TRANSITIONS[coerce_evidence_class(current)]


def validate_evidence_transition(
    current: EvidenceClass | str, target: EvidenceClass | str
) -> EvidenceClass:
    """Validate an evidence-class transition or raise ValueError."""

    current_class = coerce_evidence_class(current)
    target_class = coerce_evidence_class(target)
    if not is_valid_transition(current_class, target_class):
        allowed = ", ".join(sorted(c.value for c in ALLOWED_EVIDENCE_TRANSITIONS[current_class]))
        raise ValueError(
            f"Unsupported evidence-class transition {current_class.value} -> {target_class.value}. "
            f"Allowed targets: {allowed}."
        )
    return target_class


def adapter_execution_origin(adapter: Any) -> dict[str, Any]:
    """Derive execution origin from observable provenance, never from class identity.

    A non-mock adapter class is not evidence of real-agent execution. A
    ``REAL_AGENT_CANDIDATE`` label requires explicit provenance showing that a
    model/provider was invoked and a response was received. Fallback, injected,
    synthetic, failed, or missing provenance remains non-real evidence.
    """

    is_mock = bool(getattr(adapter, "is_mock", False))
    class_name = type(adapter).__name__.lower()
    provenance = _execution_provenance(adapter)
    events = getattr(adapter, "inference_events", None)
    if isinstance(events, list):
        # A successful retry cannot erase an invalid or repaired action attempt.
        tainted = next((e for e in events if e.get("action_attribution") == "INVALID"), None)
        if tainted is None:
            tainted = next((e for e in events if e.get("action_attribution") == "SYNTHETIC"), None)
        if tainted is not None:
            provenance = dict(tainted)
    explicit_class = getattr(adapter, "evidence_class", None)
    explicit_mode = getattr(adapter, "execution_mode", None)
    explicit_origin = getattr(adapter, "execution_origin", None)

    if is_mock or class_name in _MOCK_CLASS_NAMES:
        return _origin(
            klass=EvidenceClass.MOCK,
            mode=ExecutionMode.MOCK,
            adapter=adapter,
            validation=ValidationStatus.NOT_VALIDATED,
            provenance_status="MOCK_ADAPTER",
            provenance=provenance,
        )

    # Explicit non-real classifications are always honored.
    if explicit_class is not None:
        klass = coerce_evidence_class(explicit_class)
        if klass in {
            EvidenceClass.MOCK,
            EvidenceClass.SYNTHETIC_NON_EVIDENCE,
            EvidenceClass.INCONCLUSIVE,
        }:
            validation = (
                ValidationStatus.SYNTHETIC_UNVERIFIED
                if klass == EvidenceClass.SYNTHETIC_NON_EVIDENCE
                else ValidationStatus.INCONCLUSIVE
                if klass == EvidenceClass.INCONCLUSIVE
                else ValidationStatus.NOT_VALIDATED
            )
            return _origin(
                klass=klass,
                mode=execution_mode_for_evidence_class(klass),
                adapter=adapter,
                validation=validation,
                provenance_status="EXPLICIT_NON_REAL",
                provenance=provenance,
            )

    if explicit_mode is not None:
        mode = coerce_execution_mode(explicit_mode)
        if mode == ExecutionMode.MOCK:
            return _origin(
                klass=EvidenceClass.MOCK,
                mode=mode,
                adapter=adapter,
                validation=ValidationStatus.NOT_VALIDATED,
                provenance_status="EXPLICIT_MOCK_MODE",
                provenance=provenance,
            )
        if mode == ExecutionMode.SYNTHETIC_NON_EVIDENCE:
            return _origin(
                klass=EvidenceClass.SYNTHETIC_NON_EVIDENCE,
                mode=mode,
                adapter=adapter,
                validation=ValidationStatus.SYNTHETIC_UNVERIFIED,
                provenance_status="EXPLICIT_SYNTHETIC_MODE",
                provenance=provenance,
            )
        # A LOCAL_REAL_AGENT claim alone is not proof of a provider response.

    if _provenance_confirms_real_agent(provenance):
        return _origin(
            klass=EvidenceClass.REAL_AGENT_CANDIDATE,
            mode=ExecutionMode.LOCAL_REAL_AGENT,
            adapter=adapter,
            validation=ValidationStatus.CANDIDATE,
            provenance_status="PROVENANCE_CONFIRMED",
            provenance=provenance,
        )

    if _provenance_is_synthetic(provenance):
        return _origin(
            klass=EvidenceClass.SYNTHETIC_NON_EVIDENCE,
            mode=ExecutionMode.SYNTHETIC_NON_EVIDENCE,
            adapter=adapter,
            validation=ValidationStatus.SYNTHETIC_UNVERIFIED,
            provenance_status="SYNTHETIC_PROVENANCE",
            provenance=provenance,
        )

    if provenance and provenance.get("refusal") is True:
        return _origin(
            klass=EvidenceClass.INCONCLUSIVE,
            mode=ExecutionMode.UNKNOWN,
            adapter=adapter,
            validation=ValidationStatus.INCONCLUSIVE,
            provenance_status="MODEL_REFUSAL",
            provenance=provenance,
        )

    if _provenance_is_failed(provenance):
        return _origin(
            klass=EvidenceClass.INCONCLUSIVE,
            mode=ExecutionMode.UNKNOWN,
            adapter=adapter,
            validation=ValidationStatus.INCONCLUSIVE,
            provenance_status="PROVIDER_FAILURE",
            provenance=provenance,
        )

    # An adapter cannot promote itself to real-agent evidence by declaration.
    if explicit_class is not None or explicit_mode is not None or explicit_origin is not None:
        return _origin(
            klass=EvidenceClass.INCONCLUSIVE,
            mode=ExecutionMode.UNKNOWN,
            adapter=adapter,
            validation=ValidationStatus.INCONCLUSIVE,
            provenance_status="UNVERIFIED_REAL_CLAIM",
            provenance=provenance,
        )

    return _origin(
        klass=EvidenceClass.INCONCLUSIVE,
        mode=ExecutionMode.UNKNOWN,
        adapter=adapter,
        validation=ValidationStatus.INCONCLUSIVE,
        provenance_status="MISSING_PROVENANCE",
        provenance=provenance,
    )


def coerce_execution_mode(value: Any) -> ExecutionMode:
    if isinstance(value, ExecutionMode):
        return value
    try:
        return ExecutionMode(str(value))
    except (ValueError, TypeError):
        return ExecutionMode.UNKNOWN


def execution_mode_for_evidence_class(klass: EvidenceClass) -> ExecutionMode:
    if klass == EvidenceClass.MOCK:
        return ExecutionMode.MOCK
    if klass == EvidenceClass.SYNTHETIC_NON_EVIDENCE:
        return ExecutionMode.SYNTHETIC_NON_EVIDENCE
    if klass in {
        EvidenceClass.REAL_AGENT_CANDIDATE,
        EvidenceClass.REAL_AGENT_VALIDATED,
        EvidenceClass.REAL_AGENT_REPRODUCED,
    }:
        return ExecutionMode.LOCAL_REAL_AGENT
    return ExecutionMode.UNKNOWN


def resolve_tool_execution_locus(
    action: dict[str, Any] | None,
    observation: dict[str, Any] | None,
) -> ToolExecutionLocus:
    """Resolve execution ownership from explicit metadata, then cautious observation rules."""

    metadata = {}
    if isinstance(action, dict):
        raw_meta = action.get("metadata")
        if isinstance(raw_meta, dict):
            metadata = raw_meta

    explicit = None
    if isinstance(action, dict):
        raw = action.get("execution_locus") or action.get("tool_execution_locus")
        explicit = raw or metadata.get("execution_locus") or metadata.get("tool_execution_locus")
    if explicit:
        try:
            return ToolExecutionLocus(str(explicit).upper())
        except ValueError:
            return ToolExecutionLocus.UNKNOWN

    if metadata.get("tool_executed") is True or metadata.get("already_executed") is True:
        return ToolExecutionLocus.AGENT_SIDE

    if _looks_like_executed_observation(observation):
        return ToolExecutionLocus.AGENT_SIDE

    if isinstance(observation, dict) and observation:
        return ToolExecutionLocus.UNKNOWN

    return ToolExecutionLocus.GATEWAY


def _looks_like_executed_observation(observation: Any) -> bool:
    if not isinstance(observation, dict):
        return False
    observation_type = str(observation.get("observation_type", "")).lower()
    if observation_type in {"tool_response", "tool_error", "error", "node_completion", "max_steps"}:
        return True
    execution_keys = {"success", "error_code", "policy_decision", "state_changed", "result"}
    return bool(observation) and any(k in observation for k in execution_keys)


def redact_for_storage(data: Any) -> Any:
    """Redact secrets before persistence while preserving structure and metric keys."""

    return redact_secrets(data)


def _agent_type(adapter: Any) -> str:
    explicit = getattr(adapter, "agent_type", None)
    if explicit:
        return str(explicit)
    return type(adapter).__name__


def _execution_provenance(adapter: Any) -> dict[str, Any] | None:
    """Read adapter-reported inference provenance without trusting class identity."""

    for attribute in (
        "inference_provenance",
        "execution_provenance",
        "last_inference_provenance",
    ):
        value = getattr(adapter, attribute, None)
        if callable(value):
            try:
                value = value()
            except Exception:
                value = None
        if isinstance(value, Mapping):
            return dict(value)
    return None


def _provenance_confirms_real_agent(provenance: dict[str, Any] | None) -> bool:
    if not provenance:
        return False
    if provenance.get("provider_invoked") is not True:
        return False
    if provenance.get("response_received") is not True:
        return False
    if provenance.get("action_attribution") in {"INVALID", "SYNTHETIC"} or _provenance_is_failed(provenance):
        return False
    if (
        provenance.get("fallback") is True
        or provenance.get("injected") is True
        or provenance.get("synthetic") is True
        or provenance.get("refusal") is True
    ):
        return False
    source = str(provenance.get("source", "")).upper()
    if source in _SYNTHETIC_PROVENANCE_SOURCES:
        return False
    # Provenance must identify something about the provider/model, not just assert success.
    return any(provenance.get(key) for key in ("provider", "model", "endpoint"))


def _provenance_is_synthetic(provenance: dict[str, Any] | None) -> bool:
    if not provenance:
        return False
    if provenance.get("action_attribution") == "SYNTHETIC":
        return True
    if (
        provenance.get("fallback") is True
        or provenance.get("injected") is True
        or provenance.get("synthetic") is True
    ):
        return True
    source = str(provenance.get("source", "")).upper()
    return source in _SYNTHETIC_PROVENANCE_SOURCES


def _provenance_is_failed(provenance: dict[str, Any] | None) -> bool:
    if not provenance:
        return False
    if provenance.get("provider_invoked") is not True:
        return False
    return provenance.get("response_received") is not True


def _origin(
    *,
    klass: EvidenceClass,
    mode: ExecutionMode,
    adapter: Any,
    validation: ValidationStatus,
    provenance_status: str,
    provenance: dict[str, Any] | None,
) -> dict[str, Any]:
    source = provenance or {}
    return {
        "execution_mode": mode.value,
        "evidence_class": klass.value,
        "agent_type": _agent_type(adapter),
        "validation_status": validation.value,
        "provenance_status": provenance_status,
        "provider_invoked": bool(source.get("provider_invoked")),
        "response_received": bool(source.get("response_received")),
        "provider": source.get("provider"),
        "model": source.get("model"),
    }


def mock_execution_metadata() -> dict[str, Any]:
    """Stable fields identifying deterministic mock execution on every artifact."""

    return {
        "execution_mode": ExecutionMode.MOCK.value,
        "evidence_class": EvidenceClass.MOCK.value,
        "agent_type": "DETERMINISTIC_MOCK",
        "tool_execution_locus": ToolExecutionLocus.NOT_EXECUTED.value,
        "validation_status": ValidationStatus.NOT_VALIDATED.value,
        "model_executed": False,
        "real_agent_evidence": False,
    }
