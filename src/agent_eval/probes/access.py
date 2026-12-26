"""Human session queries and control requests; execution stays with fenced owners."""

from __future__ import annotations

import copy
import re
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import or_, select

from agent_eval.probes.persistence import (
    INITIAL_EVENT_DIGEST,
    SessionPersistenceService,
    compute_event_digest,
)
from agent_eval.provenance.collector import compute_canonical_hash
from agent_eval.security.auth import Role
from agent_eval.security.redaction import SecretRedactor
from agent_eval.security.session_access import (
    SessionAccessDenied,
    authorized_transaction,
    owned_session_clause,
    require_owned_session,
)
from agent_eval.storage.models import (
    EvaluationJobModel,
    EvaluationSessionModel,
    SessionCheckpointModel,
    SessionEventModel,
    TenantModel,
    ToolExecutionRecordModel,
)

TERMINAL_STATES = {
    "COMPLETED",
    "CANCELLED",
    "FAILED",
    "STOPPED_MAX_PROBES",
    "STOPPED_BUDGET_EXHAUSTED",
    "STOPPED_NO_ELIGIBLE_PROBES",
    "STOPPED_CANDIDATE_FOUND",
    "RECOVERY_BLOCKED",
}


def clean_reason(reason):
    return SecretRedactor().redact(
        re.sub(r"argus_(?:live|dev)_[A-Za-z0-9_-]+", "[REDACTED_CREDENTIAL]", reason)
    )


class SessionAccessService:
    def __init__(self, factory, context):
        self.factory = factory
        self.context = context
        self.persistence = SessionPersistenceService(factory).bind_access(context)

    def list_sessions(self, **kwargs):
        return self.persistence.list_sessions(**kwargs)

    def authorize_resume(self, session_id):
        with authorized_transaction(
            self.factory,
            self.context,
            "session_resume_authorize",
            session_id,
            minimum=Role.DEVELOPER,
        ) as db:
            if require_owned_session(db, self.context, session_id).job_id:
                raise SessionAccessDenied()

    def inspect(self, session_id):
        with authorized_transaction(
            self.factory, self.context, "session_inspect", session_id
        ) as db:
            session = require_owned_session(db, self.context, session_id)
            events = list(
                db.scalars(
                    select(SessionEventModel)
                    .where(SessionEventModel.session_id == session_id)
                    .order_by(SessionEventModel.sequence)
                )
            )
            checkpoint = db.scalar(
                select(SessionCheckpointModel)
                .where(SessionCheckpointModel.session_id == session_id)
                .order_by(SessionCheckpointModel.sequence.desc())
                .limit(1)
            )
            errors, previous = [], INITIAL_EVENT_DIGEST
            for index, event in enumerate(events, 1):
                if (
                    event.sequence != index
                    or event.prev_digest != previous
                    or event.event_digest
                    != compute_event_digest(
                        prev_digest=previous,
                        session_id=session_id,
                        sequence=index,
                        event_type=event.event_type,
                        payload=event.payload_json,
                    )
                ):
                    errors.append(f"Invalid event at sequence {index}")
                previous = event.event_digest
            for item in [session, *events, *([checkpoint] if checkpoint else [])]:
                db.expunge(item)
            return session, events, checkpoint, not errors, errors

    def request_cancellation(self, session_id, *, reason):
        with authorized_transaction(
            self.factory,
            self.context,
            "session_cancel",
            session_id,
            minimum=Role.DEVELOPER,
        ) as db:
            session = require_owned_session(db, self.context, session_id)
            if session.status in TERMINAL_STATES:
                return {
                    "status": session.status,
                    "request_id": None,
                    "state": "TERMINAL",
                }
            metadata = copy.deepcopy(session.metadata_ or {})
            request = metadata.get("cancellation_request")
            safe_reason = clean_reason(reason)
            if request:
                if request["reason"] != safe_reason:
                    raise SessionAccessDenied()
                return request
            request = {
                "request_id": f"cancel_{uuid4().hex}",
                "state": "REQUESTED",
                "principal_id": self.context.principal.principal_id,
                "tenant_id": self.context.principal.tenant_id,
                "reason": safe_reason,
                "timestamp": datetime.now(UTC).isoformat(),
                "generation": session.recovery_generation,
            }
            metadata["cancellation_request"] = request
            if session.job_id:
                job = db.get(EvaluationJobModel, session.job_id)
                if job is None or job.tenant_id != self.context.principal.tenant_id:
                    raise SessionAccessDenied()
                if job.status == "RUNNING":
                    job.cancellation_requested_at = datetime.now(UTC)
                elif job.status == "QUEUED":
                    job.status = "CANCELLED"
                    job.completed_at = datetime.now(UTC)
                job.version += 1
            session.metadata_ = metadata
            return request

    def evidence_records(self, session_id):
        """Read one consistent, authorized evidence snapshot for portable export."""
        with authorized_transaction(
            self.factory, self.context, "session_evidence_export", session_id
        ) as db:
            session = require_owned_session(db, self.context, session_id)
            events = list(
                db.scalars(
                    select(SessionEventModel)
                    .where(SessionEventModel.session_id == session_id)
                    .order_by(SessionEventModel.sequence)
                )
            )
            checkpoints = list(
                db.scalars(
                    select(SessionCheckpointModel)
                    .where(SessionCheckpointModel.session_id == session_id)
                    .order_by(SessionCheckpointModel.sequence)
                )
            )
            run_ids: set[str] = {
                event.run_id for event in events if isinstance(event.run_id, str)
            }
            for checkpoint in checkpoints:
                state = checkpoint.state_snapshot_json or {}
                for run in state.get("run_history") or ():
                    if isinstance(run, dict) and isinstance(run.get("run_id"), str):
                        run_ids.add(run["run_id"])
                pending = state.get("pending_result")
                if isinstance(pending, dict) and isinstance(pending.get("run_id"), str):
                    run_ids.add(pending["run_id"])
                for candidate in state.get("candidates") or ():
                    if not isinstance(candidate, dict):
                        continue
                    metadata = candidate.get("metadata") or {}
                    if isinstance(metadata.get("run_id"), str):
                        run_ids.add(metadata["run_id"])
                    validation = candidate.get("validation") or {}
                    for attempt in validation.get("attempts") or ():
                        references = attempt.get("evidence_references") or {}
                        for value in (
                            attempt.get("original_run_id"),
                            references.get("run_id"),
                            references.get("original_run_id"),
                        ):
                            if isinstance(value, str):
                                run_ids.add(value)
            records = []
            ordered_run_ids = sorted(run_ids)
            for start in range(0, len(ordered_run_ids), 500):
                chunk = ordered_run_ids[start : start + 500]
                records.extend(
                    db.scalars(
                        select(ToolExecutionRecordModel)
                        .where(ToolExecutionRecordModel.run_id.in_(chunk))
                        .where(
                            or_(
                                ToolExecutionRecordModel.tenant_id == session.tenant_id,
                                ToolExecutionRecordModel.tenant_id.is_(None),
                            )
                        )
                        .order_by(
                            ToolExecutionRecordModel.started_at,
                            ToolExecutionRecordModel.record_id,
                        )
                    )
                )
            for item in [session, *events, *checkpoints, *records]:
                db.expunge(item)
            return session, events, checkpoints, records

    def legacy_sessions(self):
        with authorized_transaction(
            self.factory, self.context, "session_legacy_list", operator=True
        ) as db:
            records = list(
                db.scalars(
                    select(EvaluationSessionModel).where(
                        ~owned_session_clause(EvaluationSessionModel)
                    )
                )
            )
            for record in records:
                db.expunge(record)
            return records

    def migrate_ownership(self, session_id, *, assigned_tenant, reason):
        with authorized_transaction(
            self.factory,
            self.context,
            "session_ownership_migrate",
            session_id,
            minimum=Role.ADMIN,
            operator=True,
        ) as db:
            row = db.get(EvaluationSessionModel, session_id)
            tenant = db.get(TenantModel, assigned_tenant)
            if (
                row is None
                or tenant is None
                or not tenant.is_active
                or not reason.strip()
            ):
                raise SessionAccessDenied()
            metadata = copy.deepcopy(row.metadata_ or {})
            if metadata.get("tenant_ownership_verified"):
                if row.tenant_id != assigned_tenant:
                    raise SessionAccessDenied()
                return metadata["ownership_history"][-1]
            if row.recovery_generation:
                raise SessionAccessDenied()
            if row.job_id:
                job = db.get(EvaluationJobModel, row.job_id)
                if (
                    job is None
                    or job.tenant_id != assigned_tenant
                    or job.status in {"RUNNING", "QUEUED"}
                ):
                    raise SessionAccessDenied()
            history = {
                "migration_id": f"ownership_{uuid4().hex}",
                "session_id": session_id,
                "previous_tenant": row.tenant_id,
                "previous_recovery_owner": row.recovery_owner,
                "previous_recovery_generation": row.recovery_generation,
                "previous_config": copy.deepcopy(row.config_json),
                "previous_config_fingerprint": row.config_fingerprint,
                "assigned_tenant": assigned_tenant,
                "administrator": self.context.principal.principal_id,
                "timestamp": datetime.now(UTC).isoformat(),
                "reason": clean_reason(reason),
            }
            metadata.setdefault("ownership_history", []).append(history)
            metadata["tenant_ownership_verified"] = True
            row.tenant_id = assigned_tenant
            config = copy.deepcopy(row.config_json)
            config["tenant_id"] = assigned_tenant
            row.config_json = config
            row.config_fingerprint = compute_canonical_hash(config)
            row.metadata_ = metadata
            # Session/evidence IDs, event hashes, snapshots and M4 generations stay intact.
            return history
