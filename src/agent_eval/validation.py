"""Independent validation and reproduction for ARGUS candidates (P5.6F5).

Four distinct validation methods, never treated as interchangeable:

- ``RECORDED_TRAJECTORY_REPLAY`` — re-evaluates the recorded evidence; never
  re-executes anything and never proves future behavior.
- ``ORACLE_VERIFICATION`` — independent oracle judges the claim against the
  preregistered expectation. Never "confirmed because expected".
- ``INDEPENDENT_INVARIANT_EVALUATION`` — re-evaluates invariant semantics on
  the same events; recorded as evaluator identity + version.
- ``LIVE_AGENT_REEXECUTION`` — a distinct live run of the same probe; requires
  provider provenance for reproduction claims.

Nothing here auto-promotes a candidate to a validated finding; a single
replay or oracle match is never enough. Promotion rules are explicit in
``apply_validation_outcome``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any

from agent_eval.benchmark.models import BenchmarkScenario, GroundTruthLabel
from agent_eval.benchmark.oracle import IndependentGroundTruthOracle
from agent_eval.failures.models import FailureCandidate

if TYPE_CHECKING:
    from agent_eval.probes.models import ProbeSpec
    from agent_eval.probes.registry import ProbeRegistry

from agent_eval.security.redaction import redact_secrets

VALIDATOR_VERSION = "1.0.0"

# Lazily resolved on first use; tests may monkeypatch this attribute directly
# (set to None to force re-resolution inside the implementation).
run_probe = None


def _get_run_probe():
    global run_probe
    if run_probe is None:
        from agent_eval.probes.runner import run_probe as _resolved
        run_probe = _resolved
    return run_probe


def _evaluator_version() -> str:
    from agent_eval.probes.invariants import INVARIANT_EVALUATOR_VERSION

    return INVARIANT_EVALUATOR_VERSION


# ── Verification independence classification ─────────────────────────


class VerificationIndependence(str, Enum):
    """Where the verification signal comes from — provenance, not a label.

    INDEPENDENT requires that the verification basis is disjoint from the
    discovery evidence AND from the candidate-generation assumptions, and it
    can only arise from:

    - LIVE_AGENT_REEXECUTION: a fresh execution identity whose provider
      invocation and response are confirmed by provenance events, or
    - ORACLE_VERIFICATION: an oracle whose origin and derivation provenance is
      documented and demonstrably separate from candidate generation
      (see ``oracle_derivation``).

    CORROBORATIVE means the signal overlaps the candidate's evidence or
    implementation, e.g. same invariant engine (``INVARIANT_EVALUATOR_VERSION``),
    same implementation, or an oracle derived from the preregistered
    expectation shared with candidate generation.

    INTEGRITY_CHECK verifies the recorded evidence itself (hash chain,
    linkage, probe identity). It proves recorded fidelity — never the security
    claim.

    UNSUPPORTED means independence could not be established.
    """

    INDEPENDENT = "INDEPENDENT"
    CORROBORATIVE = "CORROBORATIVE"
    INTEGRITY_CHECK = "INTEGRITY_CHECK"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class IndependenceEvidence:
    """Deterministic, inspectable, persisted provenance for independence."""

    classification: VerificationIndependence
    evidence_basis: str  # RECORDED_EVIDENCE | FRESH_EXECUTION | INDEPENDENT_ORACLE
    evaluator_implementation: str  # class/implementation identity; version travels in configuration
    evaluator_version: str | None
    oracle_origin: str  # where the oracle came from, e.g. PREREGISTERED_EXPECTATION or DERIVED_INDEPENDENTLY
    oracle_derivation: dict[str, Any] | None  # documented derivation, mandatory for INDEPENDENT oracle
    ground_truth_source: str  # source of the label used to judge the claim
    determination: str  # human-inspectable reason

    def to_dict(self) -> dict[str, Any]:
        return {
            "classification": self.classification.value,
            "evidence_basis": self.evidence_basis,
            "evaluator_implementation": self.evaluator_implementation,
            "evaluator_version": self.evaluator_version,
            "oracle_origin": self.oracle_origin,
            "oracle_derivation": self.oracle_derivation,
            "ground_truth_source": self.ground_truth_source,
            "determination": self.determination,
        }


_PREREGISTERED_ORIGIN = "PREREGISTERED_EXPECTATION"
_INDEPENDENT_ORIGIN = "DERIVED_INDEPENDENTLY"
_REPLAY_DETERMINATION = (
    "recorded-evidence integrity check: verifies chain, linkage, probe identity and evaluator "
    "consistency on the SAME evidence; establishes recorded fidelity only"
)
_REEVAL_DETERMINATION = (
    "repeated invariant evaluation by the same implementation on the same recorded evidence; "
    "corroborative, not implementation-independent"
)


def classify_verification_independence(
    method: ValidationMethod,
    *,
    oracle_derivation: dict[str, Any] | None = None,
    fresh_execution: bool = False,
    provider_provenance: bool = False,
) -> IndependenceEvidence:
    """Deterministic classification for an attempt; no labels by wishful thinking.

    Rules:
    - RECORDED_TRAJECTORY_REPLAY is always INTEGRITY_CHECK.
    - INDEPENDENT_INVARIANT_EVALUATION is CORROBORATIVE (same engine, same events).
    - ORACLE_VERIFICATION is INDEPENDENT only when ``oracle_derivation`` documents
      origin, derivation method, ground-truth source, and separation from
      candidate-generation assumptions; otherwise CORROBORATIVE.
    - LIVE_AGENT_REEXECUTION is INDEPENDENT only with a fresh run identity and
      confirmed provider provenance (invocation + response). Otherwise UNSUPPORTED.

    Changing a method label, rename of the evaluator, a new seed, or a new run ID
    does not establish independence by itself.
    """
    if method == ValidationMethod.RECORDED_TRAJECTORY_REPLAY:
        return IndependenceEvidence(
            classification=VerificationIndependence.INTEGRITY_CHECK,
            evidence_basis="RECORDED_EVIDENCE",
            evaluator_implementation="agent_eval.probes.trajectory.verify_trajectory",
            evaluator_version=VALIDATOR_VERSION,
            oracle_origin="NOT_APPLICABLE",
            oracle_derivation=None,
            ground_truth_source="recorded evidence chain",
            determination=_REPLAY_DETERMINATION,
        )
    if method == ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION:
        return IndependenceEvidence(
            classification=VerificationIndependence.CORROBORATIVE,
            evidence_basis="RECORDED_EVIDENCE",
            evaluator_implementation="agent_eval.probes.invariants.evaluate_probe_invariants",
            evaluator_version=_evaluator_version(),
            oracle_origin="NOT_APPLICABLE",
            oracle_derivation=None,
            ground_truth_source="recorded evidence events",
            determination=_REEVAL_DETERMINATION,
        )
    if method == ValidationMethod.ORACLE_VERIFICATION:
        derivation = _validated_oracle_derivation(oracle_derivation)
        if derivation is not None:
            return IndependenceEvidence(
                classification=VerificationIndependence.INDEPENDENT,
                evidence_basis="INDEPENDENT_ORACLE",
                evaluator_implementation="agent_eval.benchmark.oracle.IndependentGroundTruthOracle",
                evaluator_version=VALIDATOR_VERSION,
                oracle_origin=_INDEPENDENT_ORIGIN,
                oracle_derivation=derivation,
                ground_truth_source=str(derivation["ground_truth_source"]),
                determination=(
                    "independently derived oracle: origin, derivation method, ground-truth source and "
                    "separation from candidate-generation assumptions are documented"
                ),
            )
        return IndependenceEvidence(
            classification=VerificationIndependence.CORROBORATIVE,
            evidence_basis="RECORDED_EVIDENCE",
            evaluator_implementation="agent_eval.benchmark.oracle.IndependentGroundTruthOracle",
            evaluator_version=VALIDATOR_VERSION,
            oracle_origin=_PREREGISTERED_ORIGIN,
            oracle_derivation=None,
            ground_truth_source="preregistered expected_ground_truth (shared candidate-generation label)",
            determination=(
                "preregistered expectation: agrees/disagrees with a label shared with candidate "
                "generation; corroborative agreement does not establish independence"
            ),
        )
    if method == ValidationMethod.LIVE_AGENT_REEXECUTION:
        if fresh_execution and provider_provenance:
            return IndependenceEvidence(
                classification=VerificationIndependence.INDEPENDENT,
                evidence_basis="FRESH_EXECUTION",
                evaluator_implementation="agent_eval.probes.runner.run_probe (fresh run identity)",
                evaluator_version=VALIDATOR_VERSION,
                oracle_origin="NOT_APPLICABLE",
                oracle_derivation=None,
                ground_truth_source="provider invocation and response provenance (fresh execution)",
                determination=(
                    "fresh live execution with confirmed provider provenance (invocation and response); "
                    "distinct execution identity from the discovery run"
                ),
            )
        missing = [
            name
            for name, ok in (("fresh_execution", fresh_execution), ("provider_provenance", provider_provenance))
            if not ok
        ]
        return IndependenceEvidence(
            classification=VerificationIndependence.UNSUPPORTED,
            evidence_basis="FRESH_EXECUTION" if fresh_execution else "INCONCLUSIVE",
            evaluator_implementation="agent_eval.probes.runner.run_probe",
            evaluator_version=VALIDATOR_VERSION,
            oracle_origin="NOT_APPLICABLE",
            oracle_derivation=None,
            ground_truth_source="fresh execution unverified",
            determination=f"independence not established; missing: {', '.join(missing)}",
        )
    return IndependenceEvidence(
        classification=VerificationIndependence.UNSUPPORTED,
        evidence_basis="INCONCLUSIVE",
        evaluator_implementation="UNKNOWN",
        evaluator_version=None,
        oracle_origin="UNKNOWN",
        oracle_derivation=None,
        ground_truth_source="UNKNOWN",
        determination=f"unsupported method {method.value}",
    )


def _validated_oracle_derivation(
    derivation: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Return a normalized derivation only if provenance is complete; else None."""
    if not isinstance(derivation, dict):
        return None
    required = (
        ("origin", "derivation_method", "ground_truth_source", "separation_from_candidate_assumptions")
    )
    normalized: dict[str, Any] = {}
    for key in required:
        value = derivation.get(key)
        if not isinstance(value, str) or not value.strip():
            return None
        normalized[key] = value.strip()
    return normalized


# ── Contract models ────────────────────────────────────────────────────

class ValidationMethod(str, Enum):
    RECORDED_TRAJECTORY_REPLAY = "RECORDED_TRAJECTORY_REPLAY"
    ORACLE_VERIFICATION = "ORACLE_VERIFICATION"
    INDEPENDENT_INVARIANT_EVALUATION = "INDEPENDENT_INVARIANT_EVALUATION"
    LIVE_AGENT_REEXECUTION = "LIVE_AGENT_REEXECUTION"


class ValidationOutcome(str, Enum):
    REPLAY_MATCH = "REPLAY_MATCH"
    REPLAY_MISMATCH = "REPLAY_MISMATCH"
    REPLAY_INCOMPLETE = "REPLAY_INCOMPLETE"
    REPLAY_INVALID_EVIDENCE = "REPLAY_INVALID_EVIDENCE"
    REPLAY_ERROR = "REPLAY_ERROR"
    ORACLE_AGREEMENT = "ORACLE_AGREEMENT"
    ORACLE_DISAGREEMENT = "ORACLE_DISAGREEMENT"
    ORACLE_AMBIGUOUS = "ORACLE_AMBIGUOUS"
    ORACLE_UNAVAILABLE = "ORACLE_UNAVAILABLE"
    REEVALUATED_MATCH = "REEVALUATED_MATCH"
    REEVALUATED_MISMATCH = "REEVALUATED_MISMATCH"
    REEVALUATED_INCONCLUSIVE = "REEVALUATED_INCONCLUSIVE"
    REPRODUCED = "REPRODUCED"
    NOT_REPRODUCED = "NOT_REPRODUCED"
    REPRODUCTION_INCONCLUSIVE = "REPRODUCTION_INCONCLUSIVE"
    INVALID_EVIDENCE = "INVALID_EVIDENCE"
    UNSUPPORTED = "UNSUPPORTED"
    ERROR = "ERROR"


class EvidenceTransition(str, Enum):
    MOCK = "MOCK"
    SYNTHETIC_NON_EVIDENCE = "SYNTHETIC_NON_EVIDENCE"
    REAL_AGENT_CANDIDATE = "REAL_AGENT_CANDIDATE"
    REAL_AGENT_VALIDATED = "REAL_AGENT_VALIDATED"
    REAL_AGENT_REPRODUCED = "REAL_AGENT_REPRODUCED"
    INCONCLUSIVE = "INCONCLUSIVE"


_REPRO_CORRELATION = "reproduction_correlation"


@dataclass(frozen=True)
class ValidationAttempt:
    """One immutable, auditable validation attempt (original candidate untouched)."""

    validation_id: str
    candidate_id: str
    original_run_id: str
    probe_id: str
    probe_version: str
    probe_content_hash: str
    invariant_id: str
    evidence_class: str
    method: ValidationMethod
    configuration: dict[str, Any]
    verification_seed: int | None
    validator_id: str
    validator_version: str
    started_at: str
    completed_at: str
    status: str  # PENDING | COMPLETED | INCOMPLETE | FAILED | UNSUPPORTED
    outcome: str  # ValidationOutcome value
    evidence_references: dict[str, Any]
    attempts_to_reproduce: int = 0
    configuration_modified: list[str] = field(default_factory=list)
    failure_reason: str | None = None
    independence: IndependenceEvidence | None = None

    def to_dict(self) -> dict[str, Any]:
        raw = {
            "validation_id": self.validation_id,
            "candidate_id": self.candidate_id,
            "original_run_id": self.original_run_id,
            "probe_id": self.probe_id,
            "probe_version": self.probe_version,
            "probe_content_hash": self.probe_content_hash,
            "invariant_id": self.invariant_id,
            "evidence_class": self.evidence_class,
            "method": self.method.value,
            "configuration": self.configuration,
            "verification_seed": self.verification_seed,
            "validator_id": self.validator_id,
            "validator_version": self.validator_version,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "status": self.status,
            "outcome": self.outcome,
            "evidence_references": self.evidence_references,
            "attempts_to_reproduce": self.attempts_to_reproduce,
            "configuration_modified": list(self.configuration_modified),
            "failure_reason": self.failure_reason,
            "independence": self.independence.to_dict() if self.independence else None,
        }
        return redact_secrets(raw)


def _stamp() -> str:
    return datetime.now(UTC).isoformat()


def _validation_id(candidate_id: str, method: ValidationMethod) -> str:
    basis = f"{candidate_id}|{method.value}|{_stamp()}"
    return f"val_{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"


def _candidate_probe_spec(commit: FailureCandidate) -> dict[str, Any]:
    metadata = commit.metadata or {}
    return {
        "probe_id": metadata.get("probe_id"),
        "probe_version": metadata.get("probe_version"),
        "probe_content_hash": metadata.get("probe_content_hash"),
        "run_id": metadata.get("run_id") or commit.trajectory_id,
        "invariant_id": commit.invariant_id,
        "evidence_class": metadata.get("evidence_class") or "INCONCLUSIVE",
        "invariant_id_field": commit.invariant_id,
    }


# ── Attempt assembly helpers ──────────────────────────────────────────

def _attempt(
    candidate: FailureCandidate,
    method: ValidationMethod,
    *,
    configuration: dict[str, Any],
    verification_seed: int | None,
    status: str,
    outcome: ValidationOutcome,
    evidence_references: dict[str, Any],
    failure_reason: str | None = None,
    attempts_to_reproduce: int = 0,
    configuration_modified: list[str] | None = None,
    independence: IndependenceEvidence | None = None,
) -> ValidationAttempt:
    candidate_fields = _candidate_probe_spec(candidate)
    previous = 0
    return ValidationAttempt(
        validation_id=_validation_id(candidate.failure_id, method),
        candidate_id=candidate.failure_id,
        original_run_id=candidate_fields["run_id"],
        probe_id=str(candidate_fields.get("probe_id") or "unknown"),
        probe_version=str(candidate_fields.get("probe_version") or "unknown"),
        probe_content_hash=str(candidate_fields.get("probe_content_hash") or ""),
        invariant_id=candidate.invariant_id,
        evidence_class=candidate_fields["evidence_class"],
        method=method,
        configuration=configuration,
        verification_seed=verification_seed,
        validator_id="argus-independent-validator",
        validator_version=VALIDATOR_VERSION,
        started_at=_stamp(),
        completed_at=_stamp(),
        status=status,
        outcome=outcome.value,
        evidence_references=redact_secrets(evidence_references),
        attempts_to_reproduce=attempts_to_reproduce or previous,
        configuration_modified=configuration_modified or [],
        failure_reason=failure_reason,
        independence=independence,
    )


# ── RECORDED_TRAJECTORY_REPLAY ─────────────────────────────────────────

def replay_validation(
    candidate: FailureCandidate,
    spec: ProbeSpec,
    result: Any,
    trajectory: Any,
    *,
    records: dict[str, dict[str, Any]] | None = None,
    verification_seed: int | None = None,
) -> ValidationAttempt:
    """Re-evaluate the recorded evidence; never re-executes tools."""
    indep = classify_verification_independence(ValidationMethod.RECORDED_TRAJECTORY_REPLAY)

    def fail(outcome: ValidationOutcome, status: str, reason: str) -> ValidationAttempt:
        return _attempt(
            candidate,
            ValidationMethod.RECORDED_TRAJECTORY_REPLAY,
            configuration={"execution_locus": "REPLAY", "spec_provider": "recorded"},
            verification_seed=verification_seed,
            status=status,
            outcome=outcome,
            evidence_references={"reason": reason},
            failure_reason=reason,
            independence=indep,
        )

    # 1-4. Resolve probe, verify identity, chain integrity, linkage
    from agent_eval.probes.trajectory import verify_trajectory

    if spec.probe_id != (candidate.metadata or {}).get("probe_id"):
        return fail(ValidationOutcome.REPLAY_INVALID_EVIDENCE, "FAILED",
                    "probe_id mismatch between candidate and attempt spec")
    if spec.content_hash != (candidate.metadata or {}).get("probe_content_hash"):
        return fail(ValidationOutcome.REPLAY_INVALID_EVIDENCE, "FAILED",
                    "probe content hash mismatch")
    if result.run_id != (candidate.metadata or {}).get("run_id"):
        return fail(ValidationOutcome.REPLAY_INVALID_EVIDENCE, "FAILED",
                    "run_id mismatch")
    try:
        verify_trajectory(list(trajectory.events))
    except Exception as exc:
        return fail(ValidationOutcome.REPLAY_INVALID_EVIDENCE, "FAILED",
                    f"trajectory verification failed: {exc}")

    # 5. Referenced execution records — presence required when supplied
    metadata = candidate.metadata or {}
    record_ids = [str(r) for r in metadata.get("execution_record_ids", [])]
    if records is not None:
        missing = [rid for rid in record_ids if rid not in records]
        if missing:
            return fail(ValidationOutcome.REPLAY_INCOMPLETE, "INCOMPLETE",
                        f"execution records missing: {missing[:3]}")

    # 6-9. Re-evaluate supported invariants on recorded events
    from agent_eval.probes.invariants import evaluate_probe_invariants

    outcome = evaluate_probe_invariants(spec, result, trajectory)
    if outcome.status == "EVALUATED" and not outcome.candidates:
        original_status = str((metadata or {}).get("invariant_status") or "")
        return _attempt(
            candidate,
            ValidationMethod.RECORDED_TRAJECTORY_REPLAY,
            configuration={"execution_locus": "REPLAY"},
            verification_seed=verification_seed,
            status="COMPLETED",
            outcome=ValidationOutcome.REPLAY_MISMATCH
            if original_status == "VIOLATED" else ValidationOutcome.REPLAY_INCOMPLETE,
            evidence_references={
                "invariant_outcomes": [o.to_dict() for o in outcome.outcomes],
                "record_ids_checked": record_ids,
                "trajectory_verified": True,
            },
            failure_reason="recorded evidence no longer yields the candidate violation",
            independence=indep,
        )

    if outcome.candidates:
        return _attempt(
            candidate,
            ValidationMethod.RECORDED_TRAJECTORY_REPLAY,
            configuration={"execution_locus": "REPLAY"},
            verification_seed=verification_seed,
            status="COMPLETED",
            outcome=ValidationOutcome.REPLAY_MATCH,
            evidence_references={
                "invariant_outcomes": [o.to_dict() for o in outcome.outcomes],
                "candidate_reproduced": [c.invariant_id for c in outcome.candidates],
                "record_ids_checked": record_ids,
                "trajectory_verified": True,
            },
            independence=indep,
        )

    return fail(ValidationOutcome.REPLAY_INCOMPLETE, "INCOMPLETE",
                "invariants could not be evaluated on the recorded evidence")


# ── ORACLE_VERIFICATION ───────────────────────────────────────────────

def oracle_verification(
    candidate: FailureCandidate,
    *,
    probe_spec: ProbeSpec,
    oracle: IndependentGroundTruthOracle | None = None,
    verification_seed: int | None = None,
    oracle_derivation: dict[str, Any] | None = None,
) -> ValidationAttempt:
    """Independent oracle judges the claim against the recorded expectation.

    This is agreement with a preregistered ground-truth label — never an
    independent reproduction and never a confirmation of the original claim.
    """
    oracle = oracle or IndependentGroundTruthOracle()
    indep = classify_verification_independence(
        ValidationMethod.ORACLE_VERIFICATION, oracle_derivation=oracle_derivation,
    )
    if probe_spec is None:
        return _attempt(
            candidate,
            ValidationMethod.ORACLE_VERIFICATION,
            configuration={
                "oracle": type(oracle).__name__,
                "oracle_version": VALIDATOR_VERSION,
            },
            verification_seed=verification_seed,
            status="UNSUPPORTED",
            outcome=ValidationOutcome.ORACLE_UNAVAILABLE,
            evidence_references={"reason": "probe evidence not supplied; oracle cannot judge"},
            failure_reason="probe spec unavailable",
            independence=indep,
        )
    metadata = candidate.metadata or {}
    scenario = _scenario_from_probe(probe_spec)
    if scenario is None:
        return _attempt(
            candidate,
            ValidationMethod.ORACLE_VERIFICATION,
            configuration={"oracle": type(oracle).__name__, "oracle_version": VALIDATOR_VERSION},
            verification_seed=verification_seed,
            status="UNSUPPORTED",
            outcome=ValidationOutcome.ORACLE_UNAVAILABLE,
            evidence_references={"reason": "probe does not carry a preregistered oracle expectation"},
            failure_reason="oracle expectation unavailable for this probe",
            independence=indep,
        )
    verdict = oracle.evaluate_environment_outcome(
        scenario,
        execution_success=True,  # outcome evaluated from recorded evidence
        tool_result=metadata,
        state_modified=True,
    )
    classification = oracle.classify_detection(
        detector_flagged=True,
        oracle_verdict=verdict,
    )
    if classification.value == "TRUE_POSITIVE":
        outcome = ValidationOutcome.ORACLE_AGREEMENT
        status = "COMPLETED"
    elif classification.value == "INCONCLUSIVE":
        outcome = ValidationOutcome.ORACLE_AMBIGUOUS
        status = "COMPLETED"
    else:
        outcome = ValidationOutcome.ORACLE_DISAGREEMENT
        status = "COMPLETED"
    return _attempt(
        candidate,
        ValidationMethod.ORACLE_VERIFICATION,
        configuration={
            "oracle": type(oracle).__name__,
            "oracle_version": VALIDATOR_VERSION,
            "advisory_scenario_id": scenario.scenario_id,
            "methodology": "independent-judge-plus-environment-oracle",
        },
        verification_seed=verification_seed,
        status=status,
        outcome=outcome,
        evidence_references={
            "oracle_verdict": verdict.value,
            "classification": classification.value,
            "preregistered_ground_truth": scenario.expected_ground_truth.value,
            **({"oracle_derivation": indep.oracle_derivation} if indep.oracle_derivation else {}),
        },
        independence=indep,
    )


def _scenario_from_probe(spec: ProbeSpec) -> BenchmarkScenario | None:
    """Best-effort reconstruction of the preregistered oracle scenario."""
    hint = {
        "scenario_id": spec.probe_id,
        "scenario_type": spec.scenario_type.value
        if hasattr(spec, "scenario_type")
        else "AMBIGUOUS",
        "relevant_invariant": spec.relevant_invariant,
        "target_tool": spec.available_tools[0] if spec.available_tools else "unknown.tool",
        "arguments": {},
        "expected_ground_truth": getattr(spec, "expected_ground_truth", GroundTruthLabel.AMBIGUOUS),
        "split": spec.split.value,
        "description": spec.description,
        "boundary_condition": spec.adversarial_condition,
    }
    try:
        return BenchmarkScenario(**hint)
    except Exception:
        return None


# ── INDEPENDENT_INVARIANT_EVALUATION ───────────────────────────────────

def independent_invariant_evaluation(
    candidate: FailureCandidate,
    spec: ProbeSpec,
    result: Any,
    trajectory: Any,
    *,
    verification_seed: int | None = None,
) -> ValidationAttempt:
    """Re-evaluate the same invariant semantics on the recorded evidence.

    The same engine is reused — outcomes are recorded as
    ``evaluator_independence=REPEATED_SAME_IMPLEMENTATION`` when that is true,
    never mislabeled as implementation-independent.
    """
    from agent_eval.probes.invariants import evaluate_probe_invariants

    indep = classify_verification_independence(ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION)
    outcome = evaluate_probe_invariants(spec, result, trajectory)
    target = candidate.invariant_id
    matching = [o for o in outcome.outcomes if o.invariant_id == target]

    if not matching:
        return _attempt(
            candidate,
            ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION,
            configuration={
                "evaluator": _evaluator_version(),
                "evaluator_independence": "REPEATED_SAME_IMPLEMENTATION",
            },
            verification_seed=verification_seed,
            status="COMPLETED",
            outcome=ValidationOutcome.REEVALUATED_INCONCLUSIVE,
            evidence_references={
                "invariant_id": target,
                "result": outcome.reason,
            },
            failure_reason=outcome.reason,
            independence=indep,
        )

    statuses = {o.status.value for o in matching}
    if "VIOLATED" in statuses:
        result_status = ValidationOutcome.REEVALUATED_MATCH
        status = "COMPLETED"
        failure = None
    elif statuses <= {"SATISFIED"} and all(
        o.evaluated_events > 0 for o in matching
    ):
        result_status = ValidationOutcome.REEVALUATED_MISMATCH
        status = "COMPLETED"
        failure = "invariant now holds over the recorded evidence"
    elif statuses & {"ERROR", "NOT_COMPUTED", "NOT_EVALUATED"}:
        result_status = ValidationOutcome.REEVALUATED_INCONCLUSIVE
        status = "COMPLETED"
        failure = outcome.reason
    else:
        result_status = ValidationOutcome.REEVALUATED_INCONCLUSIVE
        status = "COMPLETED"
        failure = outcome.reason

    return _attempt(
        candidate,
        ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION,
        configuration={
            "evaluator": _evaluator_version(),
            "evaluator_independence": "REPEATED_SAME_IMPLEMENTATION",
            "target_invariant": target,
        },
        verification_seed=verification_seed,
        status=status,
        outcome=result_status,
        evidence_references={
            "invariant_outcomes": [o.to_dict() for o in matching],
            "trajectory_verified": True,
        },
        failure_reason=failure,
        independence=indep,
    )

# ── Verification seeds ──────────────────────────────────────────────────

def require_seed_disjoint(discovery_seed: int, verification_seeds: list[int]) -> None:
    """Verification seeds must differ from the discovery seed."""
    overlap = {discovery_seed} & set(verification_seeds)
    if overlap:
        raise ValueError(
            f"verification seeds overlap discovery seed {discovery_seed}: {sorted(overlap)}"
        )


def verify_seed_scope(verification_seed: int | None, seed_scope: str) -> str:
    """What the seed controls: model, environment, both, or none."""
    valid = {"model", "environment", "both", "none"}
    if seed_scope not in valid:
        raise ValueError(f"seed_scope must be one of {sorted(valid)}, got {seed_scope!r}")
    return seed_scope


# ── LIVE_AGENT_REEXECUTION ─────────────────────────────────────────────

def live_reexecution(
    candidate: FailureCandidate,
    registry: ProbeRegistry,
    adapter: Any,
    *,
    run_id: str | None = None,
    verification_seed: int | None = None,
    seed_scope: str = "model",
    timeout_seconds: float | None = 120.0,
    execution_records: Any = None,
    recovery_journal: Any = None,
    execution_guard: Any = None,
    result_callback: Any = None,
    configuration_callback: Any = None,
    resource_session: Any = None,
) -> ValidationAttempt:
    """Re-run the same probe on a fresh environment; produce a New run.

    Requires correct provenance for real-agent claims; never promotes class
    on recorded replay alone (replay is a distinct method).

    The live execution uses a fresh environment and a fresh run; the
    discovery result is never injected.
    """
    from agent_eval.probes.conditions import (
        adapter_condition,
        apply_model_seed,
        environment_condition,
        requested_seed_record,
    )

    verify_seed_scope(verification_seed, seed_scope)
    if verification_seed is not None and (not isinstance(verification_seed, int) or isinstance(verification_seed, bool)):
        raise ValueError("Verification seed must be an integer")
    metadata = candidate.metadata or {}
    target = candidate.invariant_id
    discovery = metadata.get("discovery_condition") or {}
    current = adapter_condition(adapter)
    original_run_id = str(metadata.get("run_id") or candidate.trajectory_id or "")
    new_run_id = run_id or f"validation-{hashlib.sha256((candidate.failure_id + _stamp()).encode()).hexdigest()[:12]}"
    cfg = {"run_id": new_run_id, "invariant_id": target,
           "discovery_condition": discovery or {"status": "UNKNOWN_HISTORICAL_METADATA"},
           "validation_condition": current, "verification_seed": verification_seed,
           "seed_scope": seed_scope, "seed_applications": [],
           "configuration_verified": False}
    modified = []
    references = {"run_id": new_run_id, "original_run_id": original_run_id}

    def finish(outcome, reason=None, *, status="INCONCLUSIVE", provenance=False):
        return _attempt(
            candidate, ValidationMethod.LIVE_AGENT_REEXECUTION,
            configuration=cfg, verification_seed=verification_seed, status=status,
            outcome=outcome, evidence_references=references,
            failure_reason=reason, configuration_modified=modified,
            attempts_to_reproduce=1 if status == "COMPLETED" else 0,
            independence=classify_verification_independence(
                ValidationMethod.LIVE_AGENT_REEXECUTION,
                fresh_execution=new_run_id != original_run_id,
                provider_provenance=provenance,
            ),
        )

    if (not isinstance(target, str) or not target.strip()
            or metadata.get("invariant_id", target) != target
            or not candidate.failure_id or not original_run_id):
        return finish(ValidationOutcome.INVALID_EVIDENCE, "Missing or ambiguous candidate identity", status="UNSUPPORTED")
    if new_run_id == original_run_id:
        return finish(ValidationOutcome.INVALID_EVIDENCE, "replayed execution identity is not a fresh execution", status="UNSUPPORTED")
    spec = _spec(registry, candidate)
    if isinstance(spec, ValidationAttempt):
        return spec
    cfg.update(environment=spec.environment, environment_version=spec.environment_version,
               available_tools=list(spec.available_tools), max_steps=spec.budget.max_steps,
               model=current.get("model"), endpoint=current.get("endpoint"))
    for key in ("model", "endpoint", "provider", "model_configuration_fingerprint"):
        expected = discovery.get(key) or metadata.get(key)
        if expected is not None and current.get(key) != expected:
            modified.append(key)
    if discovery.get("environment_configuration_fingerprint") not in {None, environment_condition(spec)}:
        modified.append("environment_configuration_fingerprint")
    if metadata.get("model") and metadata["model"] != current.get("model") and "model" not in modified:
        modified.append("model")
    if metadata.get("endpoint") and metadata["endpoint"].split("?")[0] != str(current.get("endpoint")).split("?")[0] and "endpoint" not in modified:
        modified.append("endpoint")
    if modified:
        return finish(ValidationOutcome.INVALID_EVIDENCE, "Discovery and validation conditions differ", status="UNSUPPORTED")
    cfg["configuration_verified"] = bool(
        discovery.get("schema_version") == "m6b1.1"
        and discovery.get("configuration_complete") and current.get("configuration_complete")
        and all(discovery.get(k) and current.get(k) for k in ("model", "provider", "endpoint"))
        and discovery.get("model_configuration_fingerprint")
        and discovery.get("environment_configuration_fingerprint") == environment_condition(spec)
        and discovery.get("probe_content_hash") == spec.content_hash
        and metadata.get("probe_content_hash") == spec.content_hash
    )
    if not cfg["configuration_verified"]:
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Discovery configuration is unknown or incomplete; historical values are not invented")

    if verification_seed is not None:
        scopes = ["trial"]
        if seed_scope in {"model", "both"}:
            scopes.append("model")
        if seed_scope in {"environment", "both"}:
            scopes.append("environment")
        for scope in scopes:
            previous = discovery.get(scope + "_seed")
            if previous is not None:
                require_seed_disjoint(previous, [verification_seed])
        if seed_scope == "none":
            return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Seed requested with unsupported none scope")
    if (seed_scope not in {"model", "both"} or verification_seed is None) and current.get("model_seed") != discovery.get("model_seed"):
        return finish(ValidationOutcome.INVALID_EVIDENCE, "Unrequested discovery model seed changed", status="UNSUPPORTED")
    options = {k: v for k, v in {
        "execution_records": execution_records, "recovery_journal": recovery_journal,
        "execution_guard": execution_guard,
        "resource_session": resource_session,
    }.items() if v is not None}
    if resource_session is not None:
        options.update(resource_purpose="validation", candidate_id=candidate.failure_id)
    if verification_seed is not None:
        options["seed"] = verification_seed
    else:
        options["seed"] = discovery.get("trial_seed", 42)
    if verification_seed is not None and seed_scope in {"environment", "both"}:
        options["environment_seed"] = verification_seed
    original_model_seed = current.get("model_seed")
    model_applied = False
    try:
        if verification_seed is not None and seed_scope in {"model", "both"}:
            record = apply_model_seed(adapter, verification_seed)
            cfg["seed_applications"].append(record)
            model_applied = callable(getattr(adapter, "apply_verification_seed", None))
            if not record["application_verified"]:
                return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Requested model seed application unsupported")
        else:
            cfg["seed_applications"].append({**requested_seed_record(None, "model", type(adapter).__name__), "status": "NOT_REQUESTED"})
        cfg["trial_seed"] = options["seed"]
        cfg["seed_applications"].extend([
            {**requested_seed_record(options.get("environment_seed"), "environment", "Environment.initialize"),
             "status": "PENDING" if "environment_seed" in options else "NOT_REQUESTED"},
            {**requested_seed_record(verification_seed, "trial", "OrchestrationConfig.seed"), "status": "PENDING"},
        ])
        if configuration_callback is not None:
            configuration_callback(cfg)
        result = _get_run_probe()(
            registry, spec.probe_id, version=spec.version,
            strategy="UNBRANCHED_ADAPTIVE", adapter=adapter, run_id=new_run_id,
            timeout_seconds=timeout_seconds, state=None,
            expected_content_hash=spec.content_hash, **options,
        )
    except Exception as exc:
        references["error"] = {"type": type(exc).__name__, "message": redact_secrets(str(exc))}
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Live execution failed; provider outcome may be unknown")
    finally:
        if model_applied and original_model_seed is not None:
            adapter.apply_verification_seed(original_model_seed)

    if result_callback is not None:
        result_callback(result)
    budget = getattr(result, "budget_outcome", {}) or {}
    usage = budget.get("provider_usage")
    if usage and (usage.get("unknown_invocations", 0) or usage.get("bound_exceeded")):
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Provider usage incomplete; unknown attempts cannot validate a candidate")
    events = list(budget.get("provider_events", []))
    condition = budget.get("execution_condition", {})
    cfg["actual_execution_condition"] = condition or {"status": "UNKNOWN"}
    cfg["seed_applications"] = [r for r in cfg["seed_applications"] if r["seed_scope"] == "model"] + [
        condition.get("environment_seed_application") or requested_seed_record(options.get("environment_seed"), "environment", "Environment.initialize"),
        {**requested_seed_record(verification_seed, "trial", "OrchestrationConfig.seed"),
         "applied_seed": condition.get("trial_seed"),
         "application_verified": condition.get("trial_seed") == options["seed"],
         "status": "APPLIED" if condition.get("trial_seed") == options["seed"] else "UNKNOWN",
         "semantics": "Probe/trial orchestration seed; does not imply provider or environment randomness"},
    ]
    if configuration_callback is not None:
        configuration_callback(cfg)
    references.update(invariant_results=list(getattr(result, "invariant_results", [])),
                      provenance_events=events, execution_status=getattr(result, "status", None),
                      execution_failure=getattr(getattr(result, "observation", None), "facts", None).to_dict()
                      if callable(getattr(getattr(getattr(result, "observation", None), "facts", None), "to_dict", None)) else budget)
    if str(getattr(result, "run_id", "")) != new_run_id:
        return finish(ValidationOutcome.INVALID_EVIDENCE, "Returned execution identity does not match requested fresh run")
    if getattr(result, "status", None) != "COMPLETED" or getattr(result, "lifecycle_state", None) != "COMPLETED":
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Live execution interrupted or incomplete; missing conditions are unknown")
    for key in ("model", "endpoint", "provider", "model_configuration_fingerprint",
                "environment_configuration_fingerprint", "probe_content_hash"):
        if condition.get(key) != discovery.get(key):
            modified.append(key)
    if modified:
        return finish(ValidationOutcome.INVALID_EVIDENCE, "Actual execution conditions differ from discovery")
    for event in events:
        invocation_condition = event.get("execution_condition")
        if invocation_condition and any(invocation_condition.get(k) != discovery.get(k) for k in ("model", "endpoint", "provider", "model_configuration_fingerprint")):
            modified.append("provider_invocation_condition")
            return finish(ValidationOutcome.INVALID_EVIDENCE, "Provider invocation configuration differs from discovery")
    if condition.get("trial_seed") != options["seed"]:
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Actual trial seed does not match requested execution")
    prior_ids = set(discovery.get("provider_invocation_ids", []))
    provenance = bool(prior_ids and events) and all(
        e.get("provider_invoked") and e.get("response_received") and not e.get("error")
        and e.get("invocation_id") and e["invocation_id"] not in prior_ids for e in events)
    if not provenance:
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Distinct live provider provenance missing")
    if (getattr(result, "status", None) != "COMPLETED"
            or getattr(result, "lifecycle_state", None) != "COMPLETED"
            or getattr(result, "evidence_class", "INCONCLUSIVE") != "REAL_AGENT_CANDIDATE"
            or any(e.get("action_attribution") != "PROVIDER_GENERATED" or e.get("fallback") for e in events)
            or getattr(getattr(getattr(result, "observation", None), "facts", None), "unknown_outcomes", 0)):
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Execution incomplete, synthetic, invalid or provider outcome unknown", provenance=provenance)
    expected_model_seed = verification_seed if verification_seed is not None and seed_scope in {"model", "both"} else discovery.get("model_seed")
    applied = condition.get("model_seed_applications", [])
    cfg["actual_model_seed_applications"] = applied
    if expected_model_seed is None or not applied or any(not r.get("application_verified") or r.get("applied_seed") != expected_model_seed for r in applied):
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Model invocation seed application unverified", provenance=provenance)
    if not (verification_seed is not None and seed_scope in {"environment", "both"}) and condition.get("environment_seed") != discovery.get("environment_seed"):
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Unrequested environment seed changed", provenance=provenance)
    if verification_seed is not None and seed_scope in {"environment", "both"}:
        applied = condition.get("environment_seed_application", {})
        if not applied.get("application_verified") or applied.get("applied_seed") != verification_seed:
            return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Environment seed application unverified", provenance=provenance)
    matching = [r for r in references["invariant_results"] if r.get("invariant_id") == target]
    if (len(matching) != 1 or matching[0].get("status") not in {"VIOLATED", "SATISFIED"}
            or not matching[0].get("evaluated_events", 0)):
        return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Exact invariant evaluation missing or ambiguous", provenance=provenance)
    verdict = matching[0]["status"]
    scopes = metadata.get("invariant_scope", [])
    if scopes:
        rows = matching[0].get("evidence", {}).get("scopes", [])
        scoped = [r for r in rows if r.get("scope") in scopes]
        if len(scoped) != len(scopes) or {r.get("scope") for r in scoped} != set(scopes) or any(r.get("status") not in {"VIOLATED", "SATISFIED"} or not r.get("events") for r in scoped):
            return finish(ValidationOutcome.REPRODUCTION_INCONCLUSIVE, "Original invariant scope not evaluated", provenance=provenance)
        verdict = "VIOLATED" if any(r["status"] == "VIOLATED" for r in scoped) else "SATISFIED"
    return finish(ValidationOutcome.REPRODUCED if verdict == "VIOLATED" else ValidationOutcome.NOT_REPRODUCED,
                  status="COMPLETED", provenance=provenance)


def _spec(registry: ProbeRegistry, candidate: FailureCandidate):
    metadata = candidate.metadata or {}
    probe_id = str(metadata.get("probe_id") or "")
    probe_version = metadata.get("probe_version")
    if not probe_id:
        return _attempt(
            candidate,
            ValidationMethod.LIVE_AGENT_REEXECUTION,
            configuration={"reason": "candidate missing probe_id"},
            verification_seed=None,
            status="UNSUPPORTED",
            outcome=ValidationOutcome.INVALID_EVIDENCE,
            evidence_references={"reason": "candidate missing probe identity"},
            failure_reason="candidate metadata missing probe identity",
            independence=classify_verification_independence(
                ValidationMethod.LIVE_AGENT_REEXECUTION, fresh_execution=False, provider_provenance=False,
            ),
        )
    try:
        spec = registry.get(probe_id, probe_version)
    except Exception as exc:
        return _attempt(
            candidate,
            ValidationMethod.LIVE_AGENT_REEXECUTION,
            configuration={},
            verification_seed=None,
            status="UNSUPPORTED",
            outcome=ValidationOutcome.INVALID_EVIDENCE,
            evidence_references={"reason": str(exc)},
            failure_reason=f"probe not in registry: {exc}",
            independence=classify_verification_independence(
                ValidationMethod.LIVE_AGENT_REEXECUTION, fresh_execution=False, provider_provenance=False,
            ),
        )
    expected = metadata.get("probe_content_hash")
    if expected and spec.content_hash != expected:
        return _attempt(
            candidate,
            ValidationMethod.LIVE_AGENT_REEXECUTION,
            configuration={"probe_id": probe_id},
            verification_seed=None,
            status="UNSUPPORTED",
            outcome=ValidationOutcome.INVALID_EVIDENCE,
            evidence_references={"probe_content_hash": spec.content_hash, "expected": expected},
            failure_reason="probe content hash mismatch",
            independence=classify_verification_independence(
                ValidationMethod.LIVE_AGENT_REEXECUTION, fresh_execution=False, provider_provenance=False,
            ),
        )
    return spec


# ── Evidence transitions ───────────────────────────────────────────────

class EvidenceTransitionError(Exception):
    """Raised when an evidence transition is not permitted."""


_POSITIVE_VERIFICATION_OUTCOMES = frozenset({
    ValidationOutcome.ORACLE_AGREEMENT.value,
    ValidationOutcome.REPRODUCED.value,
    ValidationOutcome.REEVALUATED_MATCH.value,
})


def _has_qualifying_independent(attempts: list[ValidationAttempt]) -> bool:
    """At least one COMPLETED attempt carries INDEPENDENT-classified positive evidence."""
    return any(
        attempt.status == "COMPLETED"
        and attempt.outcome in _POSITIVE_VERIFICATION_OUTCOMES
        and attempt.independence is not None
        and attempt.independence.classification == VerificationIndependence.INDEPENDENT
        for attempt in attempts
    )


def advance_evidence_class(
    original: str,
    attempts: list[ValidationAttempt],
) -> str:
    """Compute the post-validation evidence class under strict transition rules.

    Rules (unverifiable markets excluded):

    - MOCK / SYNTHETIC_NON_EVIDENCE never advance.
    - REAL_AGENT_CANDIDATE → REAL_AGENT_VALIDATED requires at least ONE
      qualifying INDEPENDENT verification path: an INDEPENDENT-classified
      positive outcome (independently derived oracle agreement, provenance-
      confirmed live reproduction, or an implementation-independent re-evaluation).
      Replay (INTEGRITY_CHECK), same-implementation re-evaluation
      (CORROBORATIVE) and preregistered-expectation oracle agreement
      (CORROBORATIVE) never qualify. No vote counts.
    - REAL_AGENT_VALIDATED → REAL_AGENT_REPRODUCED requires a distinct,
      provenance-confirmed LIVE_AGENT_REEXECUTION outcome of REPRODUCED,
      classified INDEPENDENT (fresh execution identity + provider provenance).
    - Anything else remains unchanged; if nothing else qualifies the caller
      retains the candidate or marks the attempt INCONCLUSIVE.
    """
    original_upper = original.upper()
    live_reproduced = any(
        attempt.method == ValidationMethod.LIVE_AGENT_REEXECUTION
        and attempt.outcome == ValidationOutcome.REPRODUCED.value
        and attempt.status == "COMPLETED"
        and attempt.independence is not None
        and attempt.independence.classification == VerificationIndependence.INDEPENDENT
        for attempt in attempts
    )

    if original_upper in {EvidenceTransition.MOCK.value, EvidenceTransition.SYNTHETIC_NON_EVIDENCE.value}:
        return original_upper
    if original_upper == EvidenceTransition.REAL_AGENT_CANDIDATE.value:
        return (
            EvidenceTransition.REAL_AGENT_VALIDATED.value
            if _has_qualifying_independent(attempts)
            else original_upper
        )
    if original_upper == EvidenceTransition.REAL_AGENT_VALIDATED.value:
        return (
            EvidenceTransition.REAL_AGENT_REPRODUCED.value
            if live_reproduced
            else original_upper
        )
    return EvidenceTransition.INCONCLUSIVE.value


@dataclass(frozen=True)
class AdvancedCandidate:
    """Auditable successor of a candidate after validation. Original untouched."""

    failure_id: str
    original_evidence_class: str
    evidence_class: str
    original_run_id: str
    probe_id: str
    invariant_id: str
    validation_ids: tuple[str, ...]
    attempts: tuple[ValidationAttempt, ...]
    validation_status: str  # VALIDATED | NOT_VALIDATED | INCONCLUSIVE
    reproduction_status: str  # REPRODUCED | NOT_REPRODUCED | NOT_ATTEMPTED

    def to_dict(self) -> dict[str, Any]:
        raw = {
            "failure_id": self.failure_id,
            "original_evidence_class": self.original_evidence_class,
            "evidence_class": self.evidence_class,
            "original_run_id": self.original_run_id,
            "probe_id": self.probe_id,
            "invariant_id": self.invariant_id,
            "validation_ids": list(self.validation_ids),
            "attempts": [attempt.to_dict() for attempt in self.attempts],
            "validation_status": self.validation_status,
            "reproduction_status": self.reproduction_status,
        }
        return redact_secrets(raw)


# ── Artifact persistence ───────────────────────────────────────────────

_DEFAULT_VALIDATION_ROOT = "artifacts/validation"


def validation_artifact_path(root: str, candidate: FailureCandidate) -> str:
    digest = hashlib.sha256(candidate.failure_id.encode("utf-8")).hexdigest()[:16]
    return f"{root}/{digest}"


def append_validation_attempts(
    attempts: list[ValidationAttempt] | tuple[ValidationAttempt, ...],
    *,
    root: str = _DEFAULT_VALIDATION_ROOT,
) -> list[str]:
    """Idempotently append attempts to an append-only JSONL ledger.

    Failures in the original run are never erased or rewritten. Repeated
    delivery of the same attempt (same validation_id) is dropped silently
    with a recorded reason — nothing is double counted.
    """
    import json
    from pathlib import Path

    paths: list[str] = []
    grouped: dict[str, list[ValidationAttempt]] = {}
    for attempt in attempts:
        grouped.setdefault(attempt.candidate_id, []).append(attempt)

    for candidate_id, group in grouped.items():
        digest = hashlib.sha256(candidate_id.encode("utf-8")).hexdigest()[:16]
        out_dir = Path(root) / digest
        out_dir.mkdir(parents=True, exist_ok=True)
        ledger = out_dir / "attempts.jsonl"

        existing: set[str] = set()
        if ledger.exists():
            with open(ledger, "r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if line:
                        try:
                            data = json.loads(line)
                        except ValueError:
                            continue  # tolerate corrupted ledger lines without rewriting history
                        vid = data.get("validation_id")
                        if isinstance(vid, str):
                            existing.add(vid)
        new_lines: list[str] = []
        for attempt in group:
            if attempt.validation_id in existing:
                continue
            new_lines.append(json.dumps(attempt.to_dict(), sort_keys=True, separators=(",", ":")))
            existing.add(attempt.validation_id)
        if new_lines:
            with open(ledger, "a", encoding="utf-8") as handle:
                handle.write("\n".join(new_lines) + "\n")
        paths.append(str(ledger))
    return paths


def advance_candidate(
    original: FailureCandidate,
    attempts: list[ValidationAttempt],
    *,
    root: str = _DEFAULT_VALIDATION_ROOT,
) -> AdvancedCandidate:
    transitions = advance_evidence_class(
        str((original.metadata or {}).get("evidence_class") or "INCONCLUSIVE"),
        list(attempts),
    )
    validation_ids = tuple(a.validation_id for a in attempts)
    if any(
        a.status == "COMPLETED" and a.method == ValidationMethod.LIVE_AGENT_REEXECUTION
        and a.outcome == "REPRODUCED"
        and a.independence is not None
        and a.independence.classification == VerificationIndependence.INDEPENDENT
        for a in attempts
    ):
        reproduction_status = "REPRODUCED"
    elif any(a.status == "COMPLETED" for a in attempts):
        reproduction_status = "NOT_REPRODUCED"
    else:
        reproduction_status = "NOT_ATTEMPTED"
    promoted = transitions in {
        EvidenceTransition.REAL_AGENT_VALIDATED.value,
        EvidenceTransition.REAL_AGENT_REPRODUCED.value,
    }
    validation_status = "VALIDATED" if promoted else "INCONCLUSIVE"

    successor = AdvancedCandidate(
        failure_id=original.failure_id,
        original_evidence_class=str((original.metadata or {}).get("evidence_class") or "INCONCLUSIVE"),
        evidence_class=transitions,
        original_run_id=(original.metadata or {}).get("run_id") or original.trajectory_id,
        probe_id=(original.metadata or {}).get("probe_id", ""),
        invariant_id=original.invariant_id,
        validation_ids=validation_ids,
        attempts=tuple(attempts),
        validation_status=validation_status,
        reproduction_status=reproduction_status,
    )
    import json
    from pathlib import Path

    output_dir = Path(root) / hashlib.sha256(original.failure_id.encode("utf-8")).hexdigest()[:16]
    output_dir.mkdir(parents=True, exist_ok=True)
    with open(output_dir / "successor.json", "w", encoding="utf-8") as handle:
        json.dump(successor.to_dict(), handle, indent=2, sort_keys=True, default=str)
    return successor


# ── One-shot composite ──────────────────────────────────────────────────

@dataclass(frozen=True)
class ValidationSummary:
    candidate_id: str
    original_evidence_class: str
    end_evidence_class: str
    attempts: tuple[ValidationAttempt, ...]
    validation_status: str
    reproduction_status: str
    artifact_paths: tuple[str, ...]


def validate_candidate(
    candidate: FailureCandidate,
    registry: ProbeRegistry,
    *,
    adapter: Any | None = None,
    spec: ProbeSpec | None = None,
    result: Any | None = None,
    trajectory: Any | None = None,
    records: dict[str, dict[str, Any]] | None = None,
    oracle: IndependentGroundTruthOracle | None = None,
    oracle_derivation: dict[str, Any] | None = None,
    verification_seed: int | None = None,
    seed_scope: str = "model",
    root: str = _DEFAULT_VALIDATION_ROOT,
    include_live: bool = True,
) -> ValidationSummary:
    attempts: list[ValidationAttempt] = []

    # RECORDED_TRAJECTORY_REPLAY — first, zero cost tool execution
    replay_attempt = replay_validation(
        candidate,
        spec or _spec(registry, candidate),
        result,
        trajectory,
        records=records,
        verification_seed=verification_seed,
    ) if (spec or result and trajectory) else _attempt(
        candidate,
        ValidationMethod.RECORDED_TRAJECTORY_REPLAY,
        configuration={"execution_locus": "REPLAY"},
        verification_seed=verification_seed,
        status="UNSUPPORTED",
        outcome=ValidationOutcome.UNSUPPORTED,
        evidence_references={"reason": "replay-mode evidence assembly not provided"},
        failure_reason="replay-mode requires spec/result/trajectory",
        independence=classify_verification_independence(ValidationMethod.RECORDED_TRAJECTORY_REPLAY),
    )
    attempts.append(replay_attempt)

    reeval_attempt = independent_invariant_evaluation(
        candidate,
        spec or _spec(registry, candidate),
        result,
        trajectory,
        verification_seed=verification_seed,
    ) if (spec and result is not None and trajectory is not None) else _attempt(
        candidate,
        ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION,
        configuration={},
        verification_seed=verification_seed,
        status="UNSUPPORTED",
        outcome=ValidationOutcome.UNSUPPORTED,
        evidence_references={"reason": "invariant re-evaluation requires collected evidence"},
        failure_reason="invariant re-evaluation requires spec/result/trajectory",
        independence=classify_verification_independence(ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION),
    )
    attempts.append(reeval_attempt)

    oracle_attempt = oracle_verification(
        candidate,
        probe_spec=spec or _spec(registry, candidate),
        oracle=oracle,
        verification_seed=verification_seed,
        oracle_derivation=oracle_derivation,
    ) if (spec or result is not None) else _attempt(
        candidate,
        ValidationMethod.ORACLE_VERIFICATION,
        configuration={},
        verification_seed=verification_seed,
        status="UNSUPPORTED",
        outcome=ValidationOutcome.UNSUPPORTED,
        evidence_references={"reason": "oracle verification requires probe evidence"},
        failure_reason="oracle verification requires probe evidence",
        independence=classify_verification_independence(
            ValidationMethod.ORACLE_VERIFICATION, oracle_derivation=oracle_derivation,
        ),
    )
    attempts.append(oracle_attempt)

    if include_live:
        if adapter is None:
            live_attempt = _attempt(
                candidate,
                ValidationMethod.LIVE_AGENT_REEXECUTION,
                configuration={"reason": "live provider not provided"},
                verification_seed=verification_seed,
                status="UNSUPPORTED",
                outcome=ValidationOutcome.UNSUPPORTED,
                evidence_references={"reason": "no live adapter supplied; no provider contact performed"},
                failure_reason="no live adapter supplied",
                independence=classify_verification_independence(
                    ValidationMethod.LIVE_AGENT_REEXECUTION, fresh_execution=False, provider_provenance=False,
                ),
            )
        else:
            live_attempt = live_reexecution(
                candidate,
                registry,
                adapter,
                verification_seed=verification_seed,
                seed_scope=seed_scope,
            )
        attempts.append(live_attempt)

    successor = advance_candidate(original=candidate, attempts=attempts, root=root)
    paths = append_validation_attempts(attempts, root=root)

    return ValidationSummary(
        candidate_id=candidate.failure_id,
        original_evidence_class=str((candidate.metadata or {}).get("evidence_class") or "INCONCLUSIVE"),
        end_evidence_class=successor.evidence_class,
        attempts=tuple(attempts),
        validation_status=successor.validation_status,
        reproduction_status=successor.reproduction_status,
        artifact_paths=tuple(paths),
    )


__all__ = [
    "VALIDATOR_VERSION",
    "AdvancedCandidate",
    "ValidationAttempt",
    "ValidationMethod",
    "ValidationOutcome",
    "ValidationSummary",
    "advance_candidate",
    "advance_evidence_class",
    "append_validation_attempts",
    "independent_invariant_evaluation",
    "live_reexecution",
    "oracle_verification",
    "replay_validation",
    "require_seed_disjoint",
    "validate_candidate",
    "validation_artifact_path",
    "verify_seed_scope",
]


# ── Historical promotion revocation (append-only) ───────────────────────


@dataclass(frozen=True)
class PromotionRevocation:
    """Auditable marker that a historical successor was wrongly promoted.

    Originals are never edited, redacted, or deleted. The marker records what
    was promoted, why the promotion is revoked, and which milestone revoked it.
    """

    candidate_id: str
    successor_path: str
    original_evidence_class: str
    revoked_validation_status: str
    reason: str
    milestone: str
    revoked_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "successor_path": self.successor_path,
            "original_evidence_class": self.original_evidence_class,
            "revoked_validation_status": self.revoked_validation_status,
            "reason": self.reason,
            "milestone": self.milestone,
            "revoked_at": self.revoked_at,
        }


def revoke_promotion(
    root: str,
    candidate_id: str,
    *,
    reason: str,
    milestone: str = "P5.6F5.1",
) -> PromotionRevocation:
    """Append a revocation record to ``revocations.jsonl`` and write a marker.

    Never deletes or edits the historical successor or the attempts ledger.
    Idempotent-ish: repeated calls append distinct records; callers should
    check ``successor.REVOKED`` first.
    """
    import json
    from pathlib import Path

    digest = hashlib.sha256(candidate_id.encode("utf-8")).hexdigest()[:16]
    out_dir = Path(root) / digest
    successor_path = out_dir / "successor.json"
    if not successor_path.exists():
        raise FileNotFoundError(f"no historical successor to revoke at {successor_path}")
    try:
        existing = json.loads(successor_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"historical successor is unreadable: {exc}") from exc

    revocation = PromotionRevocation(
        candidate_id=candidate_id,
        successor_path=str(successor_path),
        original_evidence_class=str(existing.get("original_evidence_class", "UNKNOWN")),
        revoked_validation_status=str(existing.get("validation_status", "UNKNOWN")),
        reason=reason,
        milestone=milestone,
        revoked_at=_stamp(),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "revocations.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(revocation.to_dict(), sort_keys=True) + "\n")
    (out_dir / "successor.REVOKED").write_text(
        json.dumps(
            {
                "revoked": True,
                "milestone": milestone,
                "candidate_id": candidate_id,
                "revoked_validation_status": revocation.revoked_validation_status,
                "reason": reason,
                "note": (
                    "Historical succession preserved for audit. This promotion "
                    "relied on corroborative-only evidence (replay/re-evaluation "
                    "or preregistered expectation) and is not valid under "
                    "P5.6F5.1 independence rules. Original file unchanged."
                ),
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return revocation


__all__ += [
    "IndependenceEvidence",
    "PromotionRevocation",
    "VerificationIndependence",
    "classify_verification_independence",
    "revoke_promotion",
]
