"""Recovery from durable probe results or conservatively incomplete executions."""

from dataclasses import replace

from pydantic import TypeAdapter
from sqlalchemy import select

from agent_eval.adaptive.models import CostEntry, CostSource, ReservationStatus
from agent_eval.failures.models import FailureCandidate
from agent_eval.probes.runner import ProbeRunResult
from agent_eval.probes.selection import ProbeSelectionDecision
from agent_eval.storage.database import immediate_session_scope
from agent_eval.storage.models import ToolExecutionRecordModel


def recover_operations(session):
    from agent_eval.probes.session import (
        RestoredProbeRun,
        SessionBudgetLedgerEntry,
        SessionStatus,
    )
    from agent_eval.probes.session_validation import recover_validation

    pending = session._pending_result
    if pending:
        result = TypeAdapter(ProbeRunResult).validate_python(pending["result"])
        result = replace(result, candidates=tuple(
            FailureCandidate.model_validate(c) for c in result.candidates
        ))
        session._finish_probe(
            result, ProbeSelectionDecision(**pending["decision"]),
            session.budget._reservations[pending["reservation_id"]],
            pending["budget_before"], pending["consumed_before"],
        )

    for rid, reservation in session.budget.reservations.items():
        if reservation.status != ReservationStatus.RESERVED:
            continue
        session.persistence.assert_owner(session.session_id, renew=True)
        run_id = reservation.execution_id or f"run_{session.session_id}_{reservation.sequence}"
        before = session.budget.consumed_tokens
        remaining = session.budget.remaining_tokens + reservation.estimated_cost
        operations = [v for v in session._provider_operations.values() if v["run_id"] == run_id]
        with immediate_session_scope(session._execution_records._session_factory) as db:
            # The ownership check and execution-record changes use the same write lock.
            from agent_eval.storage.models import EvaluationSessionModel
            session.persistence._check_writer(db, db.get(EvaluationSessionModel, session.session_id))
            records = list(db.scalars(select(ToolExecutionRecordModel).where(
                ToolExecutionRecordModel.run_id == run_id
            )))
            statuses = [r.status for r in records]
            for record in records:
                if record.status == "EXECUTING":
                    record.status = "UNKNOWN_OUTCOME"
                    record.error_message = "Process terminated before durable completion"

        validation_operation = next((v for v in session._validation_operations.values() if v.get("reservation_id") == rid), None)
        validation_pending = validation_operation is not None
        attempted = bool(operations or records or validation_pending)
        if not attempted:
            session.budget.release_reservation(rid, reason="Durably unstarted operation")
            session.state.release_pending(reservation.probe_id, reservation.probe_version)
            session._checkpoint("RECOVERY_UNEXECUTED", payload={"reservation_id": rid})
            continue

        # Cumulative provider usage at each returned step: use the latest maximum,
        # never sum cumulative counters. Incomplete traces are never re-executed.
        reported = max((v.get("provider_total_tokens", 0) for v in operations
                        if v.get("has_provider_token_usage")), default=0)
        usage_known = bool(operations) and all(
            v["phase"] == "RETURNED" and (v.get("has_provider_token_usage") or v.get("is_mock"))
            for v in operations
        )
        uncertain = (not usage_known or any(s in {"EXECUTING", "UNKNOWN_OUTCOME"} for s in statuses)
                     or validation_pending)
        # Without a complete probe result the tool-cost subtotal may be absent.
        entries = []
        if reported:
            entries.append(CostEntry(source=CostSource.PROVIDER_INFERENCE,
                                     measurement_type="ACTUAL_REPORTED", amount=reported,
                                     execution_id=run_id))
        if session.resources is not None:
            reported = 0
            entries = []
        hold = max(reservation.estimated_cost, reported)
        if hold > reported or uncertain:
            entries.append(CostEntry(source=CostSource.ESTIMATED_FALLBACK,
                                     measurement_type="UNAVAILABLE_FALLBACK", amount=hold - reported,
                                     provenance={"reason": "incomplete execution trace"}, execution_id=run_id))
        validation_budget = (validation_operation or {}).get("budget_outcome", {})
        measured_validation = (validation_operation or {}).get("live_status") == "COMPLETED" and validation_budget.get("has_provider_token_usage", False)
        if measured_validation:
            provider = int(validation_budget["provider_total_tokens"])
            tool = int(validation_budget.get("environment_tool_cost", 0))
            hold = tool if session.resources is not None else provider + tool
            entries = [CostEntry(source=CostSource.ENVIRONMENT_TOOL, amount=tool)]
            if session.resources is None:
                entries.append(CostEntry(source=CostSource.PROVIDER_INFERENCE, amount=provider))
            session.budget.commit_reservation(rid, actual_cost=hold, execution_id=run_id, cost_breakdown=entries)
        else:
            session.budget.mark_unknown_consumption(rid, execution_id=run_id,
                                                   cost_breakdown=entries, held_cost=hold,
                                                   reason="External execution cannot safely be repeated")
        session.state.release_pending(reservation.probe_id, reservation.probe_version)
        session.budget_ledger.append(SessionBudgetLedgerEntry(
            sequence=len(session.budget_ledger) + 1, probe_id=reservation.probe_id,
            probe_version=reservation.probe_version, estimated_cost=reservation.estimated_cost,
            actual_cost=hold if measured_validation else None, charged_cost=hold,
            discrepancy=hold - reservation.estimated_cost if measured_validation else None,
            cost_discrepancy=hold - reservation.estimated_cost if measured_validation else None,
            budget_total=session.budget.total_tokens, budget_consumed_before=before,
            budget_consumed_after=session.budget.consumed_tokens,
            budget_remaining_before=remaining, budget_remaining_after=session.budget.remaining_tokens,
            session_id=session.session_id, reservation_id=rid, execution_id=run_id,
            reconciliation_status="COMMITTED" if measured_validation else "UNKNOWN_CONSUMPTION",
            unknown_consumption=not measured_validation, unknown_outcome=not measured_validation,
            cost_sources=[c.model_dump() for c in entries],
            measurement_source="PROVIDER_AND_ENVIRONMENT" if measured_validation else "UNAVAILABLE_FALLBACK",
            previous_budget_balance=remaining, new_budget_balance=session.budget.remaining_tokens,
            committed_balance=session.budget.consumed_tokens, reserved_balance=session.budget.reserved_tokens,
        ))
        if not validation_pending:
            session.run_history.append(RestoredProbeRun({
                "run_id": run_id, "probe_id": reservation.probe_id, "status": "INCONCLUSIVE",
                "lifecycle_state": "INTERRUPTED", "evidence_class": "INCONCLUSIVE",
                "budget_outcome": {"provider_total_tokens": reported, "trace_complete": False},
            }))
        if not measured_validation:
            session.status = SessionStatus.RECOVERY_BLOCKED
            session._termination_reason = "Incomplete external execution; retained consumption; automatic re-execution prohibited"
        session._checkpoint("RECOVERY_SETTLED", payload={"reservation_id": rid, "run_id": run_id})

    recover_validation(session)
