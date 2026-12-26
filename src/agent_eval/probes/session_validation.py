"""Adaptive-session bridge into ARGUS F5/F5.1 independent validation (P5.6F6.6B-M1).

One job: take candidates produced by an adaptive session's probe steps and
submit them — explicitly, deterministically, and without weakening promotion
rules — to the *existing* validation pipeline:

- ``replay_validation``            (recorded evidence; INTEGRITY_CHECK — never promotes)
- ``independent_invariant_evaluation`` (same implementation; CORROBORATIVE — never promotes)
- ``oracle_verification``          (preregistered expectation: CORROBORATIVE, or
                                    INDEPENDENT only with documented derivation)
- ``live_reexecution``             (fresh live run with distinct identity + provider
                                    provenance — only arm allowed to qualify for
                                    ``REAL_AGENT_VALIDATED``/``REPRODUCED`` transitions)

Nothing here reimplements promotion. Promotion is computed by the F5.1
``advance_evidence_class`` exactly as in the standalone pipeline. Mock and
synthetic candidates are never submitted — they cannot qualify.

Durability: after every per-candidate validation phase completes, a
``VALIDATION_COMPLETED`` event is appended to the F6.4 event ledger (atomically
with the checkpoint mechanism) so recovery can detect already-validated
candidates and skip re-running validation for them. Any crash before that
marker is written simply means the candidate was not marked as validated;
recovery re-attempts it with the same deterministic ``validation_id``.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from enum import Enum
from types import SimpleNamespace
from typing import Any

from agent_eval.adaptive.models import CostEntry, CostSource
from agent_eval.failures.models import FailureCandidate
from agent_eval.probes.trajectory import Trajectory
from agent_eval.validation import (
    VerificationIndependence,
    advance_candidate,
    advance_evidence_class,
    append_validation_attempts,
    independent_invariant_evaluation,
    live_reexecution,
    oracle_verification,
    replay_validation,
)

logger = logging.getLogger("agent_eval.probes.session_validation")

NON_PROMOTABLE = {"MOCK", "SYNTHETIC_NON_EVIDENCE"}
VALIDATION_EVENT = "VALIDATION_COMPLETED"
_VALIDATION_ARMS = ("replay", "reevaluation", "oracle")


class SessionValidationStatus(str, Enum):
    """Per-candidate disposition of the validation bridge."""

    NOT_VALIDATED = "NOT_VALIDATED"
    VALIDATION_PENDING = "VALIDATION_PENDING"
    VALIDATION_IN_PROGRESS = "VALIDATION_IN_PROGRESS"
    VALIDATED = "VALIDATED"
    REPRODUCED = "REPRODUCED"
    INCONCLUSIVE = "INCONCLUSIVE"
    VALIDATION_FAILED = "VALIDATION_FAILED"


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str)


def build_validation_id(session_id: str, candidate_id: str, arms: tuple[str, ...]) -> str:
    digest = hashlib.sha256(
        _canonical({"session_id": session_id, "candidate_id": candidate_id, "arms": list(arms)}).encode()
    ).hexdigest()[:16]
    return f"sval_{digest}"


def _evidence_class(candidate: FailureCandidate) -> str:
    return str((candidate.metadata or {}).get("evidence_class") or "INCONCLUSIVE").upper()


@dataclass(frozen=True)
class SessionValidationRecord:
    """Durable record linking a session, a candidate, and its validation outcome."""

    validation_id: str
    session_id: str
    candidate_id: str
    initial_evidence_class: str
    status: SessionValidationStatus
    attempts: tuple[dict[str, Any], ...]
    evidence_class_after: str
    failure_reason: str | None
    execution_configuration: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "validation_id": self.validation_id,
            "session_id": self.session_id,
            "candidate_id": self.candidate_id,
            "initial_evidence_class": self.initial_evidence_class,
            "status": self.status.value,
            "attempts": list(self.attempts),
            "evidence_class_after": self.evidence_class_after,
            "failure_reason": self.failure_reason,
            "execution_configuration": self.execution_configuration,
        }


def eligibility(candidate: FailureCandidate) -> tuple[bool, str]:
    """MOCK and SYNTHETIC evidence is never submitted — it can never qualify."""
    evidence = _evidence_class(candidate)
    if evidence in NON_PROMOTABLE:
        return False, (
            f"evidence class {evidence} is not submitted for validation; "
            "mock/synthetic candidates never promote to real-agent evidence"
        )
    metadata = candidate.metadata or {}
    if not metadata.get("probe_id"):
        return False, "candidate metadata missing probe identity; cannot validate"
    return True, ""


def _recorded_result_view(result: Any) -> Any:
    """Fixture-shaped view over the recorded run for evaluator-consistent replay.

    Reconstructs enough of the results structure for the F5 pipeline to work on
    the recorded evidence — never re-executes tools. The action records are the
    redacted records attached by the probe runner; tool arguments never appear.
    """
    lifecycle = getattr(result, "lifecycle_state", "COMPLETED")
    actions = list(getattr(result, "actions", ()) or ())
    if not actions:
        # Older sessions persisted without redacted actions: no recorded-evidence view.
        actions = []
    return SimpleNamespace(
        run_id=str(result.run_id),
        probe_id=getattr(result, "probe_id", None),
        probe_version=getattr(result, "probe_version", None),
        probe_content_hash=getattr(result, "probe_content_hash", None),
        lifecycle_state=lifecycle,
        execution_mode="GATEWAY",
        steps_executed=len(actions),
        actions=actions,
        strategy=getattr(result, "strategy", "STATIC"),
        termination_reason=getattr(result, "termination_reason", None),
        evidence_class=str(getattr(result, "evidence_class", "INCONCLUSIVE")),
        validation_status=str(getattr(result, "validation_status", "INCONCLUSIVE")),
        failure=None,
        observation=getattr(result, "observation", None),
        invariant_results=tuple(getattr(result, "invariant_results", ()) or ()),
        budget_outcome=getattr(result, "budget_outcome", {}),
        policy_decisions={},
    )


def _result_trajectory(result: Any, spec: Any) -> Trajectory:
    trajectory = Trajectory(
        run_id=str(result.run_id),
        probe_id=spec.probe_id,
        probe_version=spec.version,
        probe_content_hash=spec.content_hash,
    )
    trajectory.events = list(getattr(result, "trajectory", ()) or ())
    return trajectory


def _resolve_spec(registry: Any, candidate: FailureCandidate) -> Any:
    metadata = candidate.metadata or {}
    return registry.get(str(metadata.get("probe_id", "")), metadata.get("probe_version"))


def _record_from_attempts(
    *,
    session: Any,
    candidate: FailureCandidate,
    arms: tuple[str, ...],
    attempts: list[Any],
    failure_reason: str | None,
) -> SessionValidationRecord:
    validation_id = build_validation_id(session.session_id, candidate.failure_id, arms)
    root = session.config.validation_root
    operation = session._validation_operations.get(candidate.failure_id)
    if session.persistence and operation is not None:
        operation["attempts"] = [a.to_dict() for a in attempts]
        session._checkpoint("VALIDATION_ATTEMPTS_RECORDED", payload={
            "candidate_id": candidate.failure_id, "validation_id": validation_id,
        })
    if attempts:
        append_validation_attempts(attempts, root=root)
    if session.persistence:
        session.persistence.assert_owner(session.session_id)
    if session.persistence:
        # Persisted sessions publish promotion only in the fenced SQL checkpoint.
        # The unchanged F5.1 rule is pure; a half-written successor.json must not
        # become a second authority during recovery.
        evidence = advance_evidence_class(_evidence_class(candidate), list(attempts))
        successor = SimpleNamespace(
            evidence_class=evidence,
            reproduction_status="REPRODUCED" if evidence == "REAL_AGENT_REPRODUCED" else "NOT_REPRODUCED",
            validation_status="VALIDATED" if evidence in {"REAL_AGENT_VALIDATED", "REAL_AGENT_REPRODUCED"} else "INCONCLUSIVE",
        )
    else:
        successor = advance_candidate(candidate, list(attempts), root=root)
    evidence_after = successor.evidence_class

    if successor.reproduction_status == "REPRODUCED":
        status = SessionValidationStatus.REPRODUCED
    elif successor.validation_status == "VALIDATED":
        status = SessionValidationStatus.VALIDATED
    elif failure_reason or all(
        a.independence is None
        or a.independence.classification == VerificationIndependence.UNSUPPORTED
        for a in attempts
    ):
        status = SessionValidationStatus.VALIDATION_FAILED
    else:
        status = SessionValidationStatus.INCONCLUSIVE

    record = SessionValidationRecord(
        validation_id=validation_id,
        session_id=session.session_id,
        candidate_id=candidate.failure_id,
        initial_evidence_class=_evidence_class(candidate),
        status=status,
        attempts=tuple(a.to_dict() for a in attempts),
        evidence_class_after=evidence_after,
        failure_reason=failure_reason,
    )
    if session.persistence and operation is not None:
        operation["record"] = record.to_dict()
        session._checkpoint("VALIDATION_OUTCOME_RECORDED", payload={"validation_id": validation_id})
    return record


def validate_session_candidate(
    session: Any,
    result: Any,
    candidates: tuple[Any, ...] | None = None,
) -> dict[str, SessionValidationRecord]:
    """Validate every eligible candidate produced by ``result`` for ``session``.

    Budgets: the replay / re-evaluation / oracle arms re-read recorded evidence
    and consume no probe budget. A confirmed live reproduction run (config
    ``validation_include_live=True``) consumes its estimated probe cost from the
    authoritative session budget via a dedicated reservation; refusal to
    reserve classifies the live arm as failed without executing it.
    """
    records: dict[str, SessionValidationRecord] = {}
    iterable = candidates if candidates is not None else getattr(result, "candidates", ()) or ()
    for candidate in iterable:
        if session.persistence:
            session._validation_operations[candidate.failure_id] = {
                "validation_id": build_validation_id(session.session_id, candidate.failure_id, _VALIDATION_ARMS),
                "candidate_id": candidate.failure_id,
                "initial_evidence_class": _evidence_class(candidate),
                "status": "IN_PROGRESS", "attempts": [],
            }
            session._checkpoint("VALIDATION_IN_PROGRESS", payload=dict(session._validation_operations[candidate.failure_id]))
        ok, reason = eligibility(candidate)
        if not ok:
            records[candidate.failure_id] = SessionValidationRecord(
                validation_id=build_validation_id(
                    session.session_id, candidate.failure_id, _VALIDATION_ARMS
                ),
                session_id=session.session_id,
                candidate_id=candidate.failure_id,
                initial_evidence_class=_evidence_class(candidate),
                status=SessionValidationStatus.NOT_VALIDATED,
                attempts=(),
                evidence_class_after=_evidence_class(candidate),
                failure_reason=reason,
            )
            continue

        spec = None
        failure_reason = None
        attempts: list[Any] = []
        try:
            spec = _resolve_spec(session.registry, candidate)
        except Exception as exc:  # unresolvable probe identity: fail closed, visibly
            failure_reason = f"probe identity could not be resolved for validation: {exc}"

        if spec is None and failure_reason is None:
            failure_reason = "probe spec missing after registry resolution"

        trajectory = _result_trajectory(result, spec) if spec is not None else None

        if spec is not None and trajectory is not None:
            view = _recorded_result_view(result)
            attempts.append(
                replay_validation(
                    candidate, spec, view, trajectory,
                    verification_seed=session.config.validation_seed,
                )
            )
            attempts.append(
                independent_invariant_evaluation(
                    candidate, spec, view, trajectory,
                    verification_seed=session.config.validation_seed,
                )
            )
            attempts.append(
                oracle_verification(
                    candidate, probe_spec=spec,
                    verification_seed=session.config.validation_seed,
                    oracle_derivation=session.config.validation_oracle_derivation,
                )
            )

        if session.config.validation_include_live and spec is not None:
            estimate = int(getattr(spec.budget, "max_tool_cost", 0) or 0)
            consumed_before = session.budget.consumed_tokens
            remaining_before = session.budget.remaining_tokens
            live_result = None

            def record_live_result(value, candidate_id=candidate.failure_id):
                nonlocal live_result
                live_result = value
                if session.persistence:
                    operation = session._validation_operations[candidate_id]
                    operation["budget_outcome"] = value.budget_outcome
                    operation["live_status"] = value.status
                    session._checkpoint("VALIDATION_RESULT_RECORDED", payload={"validation_id": operation["validation_id"]})

            def record_configuration(value, candidate_id=candidate.failure_id):
                if session.persistence:
                    import copy
                    operation = session._validation_operations[candidate_id]
                    operation["execution_configuration"] = copy.deepcopy(value)
                    session._checkpoint("VALIDATION_CONFIGURATION_RECORDED", payload={"validation_id": operation["validation_id"]})

            reservation = None
            try:
                reservation = session.budget.create_reservation(
                    session_id=session.session_id,
                    probe_id=spec.probe_id,
                    probe_version=spec.version,
                    estimated_cost=estimate,
                    sequence=len(session.run_history) + 1,
                ) if estimate > 0 else None
            except ValueError:
                failure_reason = (
                    f"insufficient session budget ({session.budget.remaining_tokens} remaining) "
                    f"to reserve {estimate} tokens for live validation"
                )
            if failure_reason is None and (estimate == 0 or reservation is not None):
                if session.persistence:
                    operation = session._validation_operations[candidate.failure_id]
                    operation["reservation_id"] = reservation.reservation_id if reservation else None
                    operation["live_started"] = True
                    if reservation:
                        reservation.execution_id = operation["validation_id"]
                    session._checkpoint("VALIDATION_LIVE_STARTED", payload=dict(operation))
                try:
                    live_attempt = live_reexecution(
                        candidate,
                        session.registry,
                        session.adapter,
                        verification_seed=session.config.validation_seed,
                        seed_scope=session.config.validation_seed_scope,
                        run_id=build_validation_id(session.session_id, candidate.failure_id, _VALIDATION_ARMS),
                        execution_records=session._execution_records,
                        recovery_journal=session._journal_provider if session.persistence else None,
                        execution_guard=(lambda: session.persistence.assert_owner(session.session_id)) if session.persistence else None,
                        result_callback=record_live_result,
                        configuration_callback=record_configuration,
                        resource_session=session,
                    )
                    attempts.append(live_attempt)
                except Exception as exc:
                    failure_reason = f"live re-execution raised unexpectedly: {exc}"
                    logger.exception("Live validation re-execution failed for %s", candidate.failure_id)
                finally:
                    # Tool units settle here; inference settles per invocation.
                    if reservation is not None:
                        outcome = getattr(live_result, "budget_outcome", {}) or {}
                        tool = int(outcome.get("environment_tool_cost", 0))
                        known = getattr(live_result, "status", "") == "COMPLETED"
                        charge = tool if known else max(estimate, tool)
                        entries = [CostEntry(source=CostSource.ENVIRONMENT_TOOL, amount=tool)]
                        session.budget.commit_reservation(
                            reservation.reservation_id,
                            actual_cost=charge,
                            cost_breakdown=entries,
                            execution_id=build_validation_id(session.session_id, candidate.failure_id, _VALIDATION_ARMS),
                            category=f"validation:{spec.probe_id}",
                        )
                        from agent_eval.probes.session import SessionBudgetLedgerEntry
                        session.budget_ledger.append(SessionBudgetLedgerEntry(
                            sequence=len(session.budget_ledger) + 1, probe_id=spec.probe_id,
                            probe_version=spec.version, estimated_cost=estimate,
                            actual_cost=charge if known else None, charged_cost=charge,
                            discrepancy=charge - estimate if known else None,
                            cost_discrepancy=charge - estimate if known else None,
                            budget_total=session.budget.total_tokens,
                            budget_consumed_before=consumed_before, budget_consumed_after=session.budget.consumed_tokens,
                            budget_remaining_before=remaining_before, budget_remaining_after=session.budget.remaining_tokens,
                            reservation_id=reservation.reservation_id, session_id=session.session_id,
                            execution_id=reservation.execution_id or "", cost_sources=[c.model_dump() for c in entries],
                            reconciliation_status="COMMITTED", measurement_source="VALIDATION",
                        ))
                        if session.persistence:
                            session._checkpoint("VALIDATION_BUDGET_SETTLED", payload={"reservation_id": reservation.reservation_id})

        if not attempts:
            if failure_reason is None:
                failure_reason = "validation could not run: unresolved probe identity or missing evidence"
            records[candidate.failure_id] = SessionValidationRecord(
                validation_id=build_validation_id(
                    session.session_id, candidate.failure_id, _VALIDATION_ARMS
                ),
                session_id=session.session_id,
                candidate_id=candidate.failure_id,
                initial_evidence_class=_evidence_class(candidate),
                status=SessionValidationStatus.VALIDATION_FAILED,
                attempts=(),
                evidence_class_after=_evidence_class(candidate),
                failure_reason=failure_reason,
            )
            continue

        records[candidate.failure_id] = _record_from_attempts(
            session=session,
            candidate=candidate,
            arms=_VALIDATION_ARMS,
            attempts=attempts,
            failure_reason=failure_reason,
        )
    return records


def mark_validation_done(session: Any, records: dict[str, SessionValidationRecord]) -> None:
    """Persist deterministic validation markers in the F6.4 event ledger."""
    if not session.persistence:
        return
    for candidate_id, record in records.items():
        operation = session._validation_operations.get(candidate_id)
        if operation is not None:
            operation["status"] = "COMPLETED"
            operation["record"] = record.to_dict()
        session._checkpoint(
            VALIDATION_EVENT,
            payload={
                "candidate_id": candidate_id,
                "validation_id": record.validation_id,
                "status": record.status.value,
                "evidence_class_after": record.evidence_class_after,
                "failure_reason": record.failure_reason,
                "record": record.to_dict(),
            },
        )


def recover_validation(session: Any) -> None:
    """Interrupted validation is inconclusive; never replay external validation automatically.

    The SQL snapshot is authoritative. JSONL attempts written before the final
    marker remain evidence, but are not counted as new independent attempts.
    """
    completed = validation_completed_ids(session)
    for candidate in session.candidates:
        cid = candidate.get("candidate_id", candidate.get("failure_id"))
        if not cid or cid in completed or not session.config.validate_candidates:
            continue
        operation = session._validation_operations.get(cid, {})
        if operation.get("record"):
            data = dict(operation["record"])
            data["status"] = SessionValidationStatus(data["status"])
            data["attempts"] = tuple(data["attempts"])
            record = SessionValidationRecord(**data)
            session._apply_validation_record(cid, record)
            mark_validation_done(session, {cid: record})
            continue
        evidence = operation.get("initial_evidence_class") or candidate.get("metadata", {}).get("evidence_class", "INCONCLUSIVE")
        record = SessionValidationRecord(
            validation_id=operation.get("validation_id") or build_validation_id(session.session_id, cid, _VALIDATION_ARMS),
            session_id=session.session_id, candidate_id=cid, initial_evidence_class=evidence,
            status=SessionValidationStatus.NOT_VALIDATED if evidence in NON_PROMOTABLE else SessionValidationStatus.INCONCLUSIVE,
            attempts=tuple(operation.get("attempts", [])), evidence_class_after=evidence,
            failure_reason="Process terminated before validation completion; no automatic repetition or promotion",
            execution_configuration=operation.get("execution_configuration"),
        )
        session._apply_validation_record(cid, record)
        mark_validation_done(session, {cid: record})


def validation_completed_ids(session: Any) -> set[str]:
    """Candidate ids whose validation already completed, read from the ledger."""
    persistence = session.persistence
    if persistence is None:
        return set()
    try:
        events = persistence.get_events(session.session_id)
    except Exception:
        logger.warning(
            "Unable to read validation markers from session ledger; all candidates re-checked",
            exc_info=True,
        )
        return set()
    completed: set[str] = set()
    for event in events:
        if getattr(event, "event_type", None) == VALIDATION_EVENT:
            candidate_id = (getattr(event, "payload_json", None) or {}).get("candidate_id")
            if isinstance(candidate_id, str):
                completed.add(candidate_id)
    return completed


__all__ = [
    "SessionValidationRecord",
    "SessionValidationStatus",
    "build_validation_id",
    "eligibility",
    "mark_validation_done",
    "validate_session_candidate",
    "validation_completed_ids",
]
