"""Durable Session Persistence and Event Ledger for ARGUS (P5.6F6.4).

Provides ACID-compliant SQLite session persistence, append-only event ledgers
with cryptographic digest chaining, atomic state checkpointing, and safe crash recovery.
"""

from __future__ import annotations

import copy
import hashlib
import logging
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import sessionmaker

from agent_eval.domain.identifiers import make_id
from agent_eval.provenance.collector import canonical_json_dumps, compute_canonical_hash
from agent_eval.security.session_access import (
    SessionAccessDenied,
    authorized_transaction,
    owned_session_clause,
    require_owned_session,
    validate_context,
)
from agent_eval.security.worker_credential import (
    WorkerCredential,
    audit_worker_operation,
    authenticate_request,
    authorize_operation,
    signed_request,
)
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    immediate_session_scope,
    initialize_database,
    session_scope,
)
from agent_eval.storage.models import (
    EvaluationJobModel,
    EvaluationSessionModel,
    SessionCheckpointModel,
    SessionEventModel,
)

logger = logging.getLogger("agent_eval.probes.persistence")

INITIAL_EVENT_DIGEST = "0" * 64
SCHEMA_VERSION = "1.0.0"


class PersistenceError(Exception):
    """Base exception for session persistence errors."""


class RegistryMismatchError(PersistenceError):
    """Raised when attempting to resume against an incompatible probe registry."""


class ConfigurationMismatchError(PersistenceError):
    """Raised when attempting to resume against an incompatible configuration."""


class CorruptedCheckpointError(PersistenceError):
    """Raised when a checkpoint digest is invalid or data is corrupted."""


class CorruptedEventLedgerError(PersistenceError):
    """Raised when the session event ledger sequence or hash chain is broken."""


class ConcurrentSessionResumeError(PersistenceError):
    """Raised when concurrent resume attempts are detected."""


class SessionBlockedError(PersistenceError):
    """Raised when attempting to execute or resume a blocked session."""


class ResumeAuthorizationError(PersistenceError):
    """Uniform denial; does not disclose whether a session exists."""


class StaleRecoveryOwnerError(PersistenceError):
    """The writer's lease expired or its generation was superseded."""


def compute_event_digest(
    prev_digest: str,
    session_id: str,
    sequence: int,
    event_type: str,
    payload: Mapping[str, Any],
) -> str:
    """Compute deterministic SHA-256 digest linking this event to the previous event."""
    canonical_payload = canonical_json_dumps(payload)
    raw = f"{prev_digest}:{session_id}:{sequence}:{event_type}:{canonical_payload}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_checkpoint_digest(
    session_id: str,
    sequence: int,
    event_id: str,
    state_snapshot: Mapping[str, Any],
    budget_snapshot: Mapping[str, Any],
    ledger_snapshot: Mapping[str, Any],
    selection_snapshot: Mapping[str, Any],
) -> str:
    """Compute deterministic SHA-256 digest of a session checkpoint."""
    data = {
        "session_id": session_id,
        "sequence": sequence,
        "event_id": event_id,
        "state_snapshot": dict(state_snapshot),
        "budget_snapshot": dict(budget_snapshot),
        "ledger_snapshot": dict(ledger_snapshot),
        "selection_snapshot": dict(selection_snapshot),
    }
    return compute_canonical_hash(data)


class SessionPersistenceService:
    """Authoritative persistence service for AdaptiveEvaluationSession lifecycle."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory
        self._ownership: tuple[str, str, int] | None = None
        self._lease_seconds = 60.0
        self._worker_claim: tuple[str, str, int] | None = None
        self._issued_owners: set[tuple[str, str, int]] = set()
        self._access = None

    def bind_access(self, context):
        """Bind a verified human read capability, never execution write authority."""
        with session_scope(self._session_factory) as db:
            validate_context(db, context)
        bound = copy.copy(self)
        bound._access = context
        bound._ownership = None
        bound._worker_claim = None
        bound._issued_owners = set()
        return bound

    @contextmanager
    def _read_transaction(self, session_id=None, *, action="session_read", tenant_id=None):
        if self._ownership is not None:
            if session_id != self._ownership[0]:
                raise SessionAccessDenied()
            with session_scope(self._session_factory) as db:
                record = db.get(EvaluationSessionModel, session_id)
                if (record is None or (record.session_id, record.recovery_owner, record.recovery_generation) != self._ownership
                        or (tenant_id is not None and tenant_id != record.tenant_id)):
                    raise StaleRecoveryOwnerError("Session recovery ownership is no longer valid")
                yield db
            return
        with authorized_transaction(self._session_factory, self._access, action, session_id) as db:
            if tenant_id is not None and tenant_id != self._access.principal.tenant_id:
                raise SessionAccessDenied()
            if session_id is not None:
                require_owned_session(db, self._access, session_id)
            yield db

    def bind_owner(self, record: EvaluationSessionModel, *, lease_seconds: float = 60.0,
                   worker_claim: tuple[str, str, int] | None = None) -> SessionPersistenceService:
        ownership = (record.session_id, record.recovery_owner, record.recovery_generation)
        if ownership not in self._issued_owners:
            raise ResumeAuthorizationError("Session resume not authorized")
        self._issued_owners.remove(ownership)
        bound = copy.copy(self)
        bound._ownership = ownership
        bound._issued_owners = set()
        bound._lease_seconds = lease_seconds
        bound._worker_claim = worker_claim
        return bound

    def require_same_database(self, other_factory: sessionmaker) -> None:
        left = self._session_factory.kw["bind"]
        right = other_factory.kw["bind"]
        if left is right:
            return
        if (left.url.get_backend_name() != "sqlite" or right.url.get_backend_name() != "sqlite"
                or not left.url.database or not right.url.database
                or left.url.database == ":memory:" or right.url.database == ":memory:"
                or Path(left.url.database).resolve() != Path(right.url.database).resolve()):
            raise PersistenceError("Session and execution records must share one local SQLite database")

    def guard_execution_records(self, records: Any, session_id: str) -> Any:
        bound = copy.copy(records)
        bound.write_guard = lambda db: self._check_writer(db, db.get(EvaluationSessionModel, session_id))
        return bound

    def _check_writer(self, db: Any, record: EvaluationSessionModel) -> None:
        if self._ownership is None or record is None:
            raise StaleRecoveryOwnerError("Session recovery ownership is no longer valid")
        if self._ownership != (record.session_id, record.recovery_owner, record.recovery_generation):
            raise StaleRecoveryOwnerError("Session recovery ownership is no longer valid")
        if record.recovery_generation:
            expected = (record.session_id, record.recovery_owner, record.recovery_generation)
            expiry = record.recovery_lease_expires_at
            if (self._ownership != expected or expiry is None
                    or expiry.replace(tzinfo=UTC) <= datetime.now(UTC)):
                raise StaleRecoveryOwnerError("Session recovery ownership is no longer valid")
        if self._worker_claim:
            job_id, worker_id, generation = self._worker_claim
            job = db.get(EvaluationJobModel, job_id)
            if (job is None or record.job_id != job_id or job.tenant_id != record.tenant_id
                    or job.worker_id != worker_id or job.fencing_token != generation
                    or job.status != "RUNNING" or job.lease_expires_at is None
                    or job.lease_expires_at.replace(tzinfo=UTC) <= datetime.now(UTC)):
                raise StaleRecoveryOwnerError("Worker no longer owns the session job")

    def assert_owner(self, session_id: str, *, renew: bool = False) -> None:
        with immediate_session_scope(self._session_factory) as db:
            record = db.get(EvaluationSessionModel, session_id)
            if record is None:
                raise StaleRecoveryOwnerError("Session recovery ownership is no longer valid")
            self._check_writer(db, record)
            if renew and record.recovery_generation:
                record.recovery_lease_expires_at = datetime.now(UTC) + timedelta(seconds=self._lease_seconds)

    def release_owner(self, session_id: str) -> None:
        with immediate_session_scope(self._session_factory) as db:
            record = db.get(EvaluationSessionModel, session_id)
            self._check_writer(db, record)
            record.recovery_lease_expires_at = datetime.now(UTC)

    def authorize_resume(self, session_id: str, *, tenant_id: str | None = None,
                         credential: WorkerCredential | None = None,
                         job_id: str | None = None, fencing_token: int | None = None) -> str:
        """Authenticate before lookup; local compatibility is confined to the default tenant."""
        try:
            if credential is None:
                from agent_eval.security.session_access import authenticate_cli
                return authenticate_cli(self._session_factory, requested_tenant=tenant_id).principal.tenant_id
            if not tenant_id:
                raise ResumeAuthorizationError("Session resume not authorized")
            body = {"session_id": session_id, "tenant_id": tenant_id}
            envelope = signed_request(credential, "session_resume", job_id=job_id,
                                      fencing_token=fencing_token, body=body)
            registration = authenticate_request(
                operation="session_resume", credential_worker_id=credential.worker_id,
                job_id=job_id, fencing_token=fencing_token, timestamp=envelope["timestamp"],
                nonce=envelope["nonce"], body=body, tag=envelope["tag"],
            )
            authorize_operation(registration, tenant_id=tenant_id, operation="session_resume")
            return tenant_id
        except Exception:
            audit_worker_operation(operation="session_resume", worker_id=getattr(credential, "worker_id", "local"),
                                   job_id=session_id, ok=False, reason="resume denied")
            raise ResumeAuthorizationError("Session resume not authorized") from None

    @classmethod
    def from_database_url(cls, database_url: str) -> SessionPersistenceService:
        """Create a service connected to the specified database URL."""
        engine = create_engine_func(database_url)
        initialize_database(engine)
        return cls(create_session_factory(engine))

    def create_session(
        self,
        *,
        session_id: str,
        status: str,
        strategy: str,
        config_dict: dict[str, Any],
        config_fingerprint: str,
        registry_id: str,
        registry_hash: str,
        seed: int,
        total_budget: int,
        remaining_budget: int,
        consumed_budget: int = 0,
        reserved_budget: int = 0,
        tenant_id: str = "default_tenant",
        job_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        owner: str | None = None,
        lease_seconds: float = 60.0,
        credential: WorkerCredential | None = None,
        fencing_token: int | None = None,
    ) -> EvaluationSessionModel:
        """Persist a new session record atomically."""
        from agent_eval.security.auth import Role
        from agent_eval.security.session_access import authenticate_cli
        context = self._access
        if credential is None:
            context = context or authenticate_cli(self._session_factory, requested_tenant=tenant_id)
        else:
            self.authorize_resume(session_id, tenant_id=tenant_id, credential=credential,
                                  job_id=job_id, fencing_token=fencing_token)
        now = datetime.now(UTC)
        record = EvaluationSessionModel(
            session_id=session_id,
            tenant_id=tenant_id,
            job_id=job_id,
            status=status,
            strategy=strategy,
            config_json=config_dict,
            config_fingerprint=config_fingerprint,
            registry_id=registry_id,
            registry_hash=registry_hash,
            current_sequence=0,
            seed=seed,
            total_budget=total_budget,
            consumed_budget=consumed_budget,
            reserved_budget=reserved_budget,
            remaining_budget=remaining_budget,
            last_checkpoint_sequence=0,
            created_at=now,
            updated_at=now,
            started_at=None,
            completed_at=None,
            schema_version=SCHEMA_VERSION,
            metadata_=metadata or {},
            recovery_owner=owner,
            recovery_generation=1 if owner else 0,
            recovery_lease_expires_at=now + timedelta(seconds=lease_seconds) if owner else None,
        )
        with immediate_session_scope(self._session_factory) as db_session:
            if credential is None:
                validate_context(db_session, context, minimum=Role.DEVELOPER)
                if tenant_id != context.principal.tenant_id or job_id:
                    raise SessionAccessDenied()
            else:
                job = db_session.get(EvaluationJobModel, job_id) if job_id else None
                if (job is None or job.tenant_id != tenant_id or job.worker_id != credential.worker_id
                        or job.fencing_token != fencing_token or job.status != "RUNNING"
                        or job.lease_expires_at is None or job.lease_expires_at.replace(tzinfo=UTC) <= now):
                    raise ResumeAuthorizationError("Session resume not authorized")
            if db_session.get(EvaluationSessionModel, session_id) is not None:
                raise PersistenceError("Session already exists; use authenticated resume")
            db_session.add(record)
            if context is not None:
                from agent_eval.security.session_access import add_access_audit
                add_access_audit(db_session, context, "session_create", session_id)
            db_session.flush()
            db_session.expunge(record)
        if owner:
            self._issued_owners.add((session_id, record.recovery_owner, record.recovery_generation))
        return record

    def get_session(
        self, session_id: str, tenant_id: str | None = None
    ) -> EvaluationSessionModel | None:
        """Read through verified human scope or the acquired session owner."""
        with self._read_transaction(session_id, tenant_id=tenant_id) as db_session:
            record = db_session.get(EvaluationSessionModel, session_id)
            if record is not None:
                if tenant_id is not None and record.tenant_id != tenant_id:
                    return None
                db_session.expunge(record)
            return record

    def list_sessions(
        self,
        *,
        tenant_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[EvaluationSessionModel]:
        """List only verified owned sessions in the authenticated tenant."""
        with self._read_transaction(action="session_list", tenant_id=tenant_id) as db_session:
            stmt = select(EvaluationSessionModel).where(
                EvaluationSessionModel.tenant_id == self._access.principal.tenant_id,
                owned_session_clause(EvaluationSessionModel),
            )
            if status is not None:
                stmt = stmt.where(EvaluationSessionModel.status == status)
            stmt = stmt.order_by(desc(EvaluationSessionModel.created_at)).offset(offset).limit(limit)
            records = list(db_session.scalars(stmt).all())
            for rec in records:
                db_session.expunge(rec)
            return records

    def append_event_and_checkpoint(
        self,
        *,
        session_id: str,
        event_type: str,
        payload: dict[str, Any],
        state_snapshot: dict[str, Any],
        budget_snapshot: dict[str, Any],
        ledger_snapshot: dict[str, Any],
        selection_snapshot: dict[str, Any],
        probe_id: str | None = None,
        run_id: str | None = None,
        execution_id: str | None = None,
        session_status: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
        configuration_verifier: Any = None,
    ) -> tuple[SessionEventModel, SessionCheckpointModel]:
        """Atomically append an event, write a checkpoint, and update session balances."""
        now = datetime.now(UTC)
        event_id = f"evt_{make_id('e')}"
        checkpoint_id = f"cp_{make_id('c')}"

        with immediate_session_scope(self._session_factory) as db_session:
            session_rec = db_session.get(EvaluationSessionModel, session_id)
            if session_rec is None:
                raise PersistenceError(f"Session '{session_id}' not found in storage")

            self._check_writer(db_session, session_rec)
            if configuration_verifier is not None:
                configuration_verifier()

            # Determine monotonic sequence
            sequence = session_rec.current_sequence + 1

            # Get previous event digest
            last_event_stmt = (
                select(SessionEventModel.event_digest)
                .where(SessionEventModel.session_id == session_id)
                .order_by(desc(SessionEventModel.sequence))
                .limit(1)
            )
            prev_digest = db_session.scalar(last_event_stmt) or INITIAL_EVENT_DIGEST

            # Compute event digest
            event_digest = compute_event_digest(
                prev_digest=prev_digest,
                session_id=session_id,
                sequence=sequence,
                event_type=event_type,
                payload=payload,
            )

            # Create event
            event_rec = SessionEventModel(
                event_id=event_id,
                session_id=session_id,
                sequence=sequence,
                event_type=event_type,
                timestamp=now,
                probe_id=probe_id,
                run_id=run_id,
                execution_id=execution_id,
                payload_json=payload,
                prev_digest=prev_digest,
                event_digest=event_digest,
            )
            db_session.add(event_rec)

            # Compute checkpoint digest
            checkpoint_digest = compute_checkpoint_digest(
                session_id=session_id,
                sequence=sequence,
                event_id=event_id,
                state_snapshot=state_snapshot,
                budget_snapshot=budget_snapshot,
                ledger_snapshot=ledger_snapshot,
                selection_snapshot=selection_snapshot,
            )

            # Create checkpoint
            checkpoint_rec = SessionCheckpointModel(
                checkpoint_id=checkpoint_id,
                session_id=session_id,
                sequence=sequence,
                event_id=event_id,
                state_snapshot_json=state_snapshot,
                budget_snapshot_json=budget_snapshot,
                ledger_snapshot_json=ledger_snapshot,
                selection_snapshot_json=selection_snapshot,
                checkpoint_digest=checkpoint_digest,
                created_at=now,
            )
            db_session.add(checkpoint_rec)

            # Update session record
            session_rec.current_sequence = sequence
            session_rec.last_checkpoint_sequence = sequence
            session_rec.updated_at = now
            if session_rec.recovery_generation:
                session_rec.recovery_lease_expires_at = now + timedelta(seconds=self._lease_seconds)
            if session_status:
                session_rec.status = session_status
            if session_status == "CANCELLED":
                metadata = copy.deepcopy(session_rec.metadata_ or {})
                request = metadata.get("cancellation_request")
                if request and request["state"] == "REQUESTED":
                    request.update(state="ACKNOWLEDGED", acknowledged_at=now.isoformat(),
                                   acknowledged_generation=session_rec.recovery_generation)
                    session_rec.metadata_ = metadata
            if started_at:
                session_rec.started_at = started_at
            if completed_at:
                session_rec.completed_at = completed_at

            # Extract budget balances from budget_snapshot if present
            if "total_tokens" in budget_snapshot:
                session_rec.total_budget = int(budget_snapshot["total_tokens"])
            if "consumed_tokens" in budget_snapshot:
                session_rec.consumed_budget = int(budget_snapshot["consumed_tokens"])
            if "reserved_tokens" in budget_snapshot:
                session_rec.reserved_budget = int(budget_snapshot["reserved_tokens"])
            if "remaining_tokens" in budget_snapshot:
                session_rec.remaining_budget = int(budget_snapshot["remaining_tokens"])

            db_session.flush()
            db_session.expunge(event_rec)
            db_session.expunge(checkpoint_rec)

        return event_rec, checkpoint_rec

    def append_event_only(
        self,
        *,
        session_id: str,
        event_type: str,
        payload: dict[str, Any],
        probe_id: str | None = None,
        run_id: str | None = None,
        execution_id: str | None = None,
    ) -> SessionEventModel:
        """Append an event to the ledger without creating a checkpoint."""
        now = datetime.now(UTC)
        event_id = f"evt_{make_id('e')}"

        with immediate_session_scope(self._session_factory) as db_session:
            session_rec = db_session.get(EvaluationSessionModel, session_id)
            if session_rec is None:
                raise PersistenceError(f"Session '{session_id}' not found in storage")

            self._check_writer(db_session, session_rec)

            sequence = session_rec.current_sequence + 1

            last_event_stmt = (
                select(SessionEventModel.event_digest)
                .where(SessionEventModel.session_id == session_id)
                .order_by(desc(SessionEventModel.sequence))
                .limit(1)
            )
            prev_digest = db_session.scalar(last_event_stmt) or INITIAL_EVENT_DIGEST

            event_digest = compute_event_digest(
                prev_digest=prev_digest,
                session_id=session_id,
                sequence=sequence,
                event_type=event_type,
                payload=payload,
            )

            event_rec = SessionEventModel(
                event_id=event_id,
                session_id=session_id,
                sequence=sequence,
                event_type=event_type,
                timestamp=now,
                probe_id=probe_id,
                run_id=run_id,
                execution_id=execution_id,
                payload_json=payload,
                prev_digest=prev_digest,
                event_digest=event_digest,
            )
            db_session.add(event_rec)
            session_rec.current_sequence = sequence
            session_rec.updated_at = now
            db_session.flush()
            db_session.expunge(event_rec)

        return event_rec

    def get_latest_checkpoint(self, session_id: str) -> SessionCheckpointModel | None:
        """Retrieve the most recent checkpoint for a session."""
        with self._read_transaction(session_id, action="session_checkpoint_read") as db_session:
            stmt = (
                select(SessionCheckpointModel)
                .where(SessionCheckpointModel.session_id == session_id)
                .order_by(desc(SessionCheckpointModel.sequence))
                .limit(1)
            )
            checkpoint = db_session.scalar(stmt)
            if checkpoint is not None:
                db_session.expunge(checkpoint)
            return checkpoint

    def get_events(self, session_id: str) -> list[SessionEventModel]:
        """Retrieve all events in sequence for a session."""
        with self._read_transaction(session_id, action="session_history_read") as db_session:
            stmt = (
                select(SessionEventModel)
                .where(SessionEventModel.session_id == session_id)
                .order_by(SessionEventModel.sequence)
            )
            events = list(db_session.scalars(stmt).all())
            for ev in events:
                db_session.expunge(ev)
            return events

    def verify_event_ledger(self, session_id: str) -> tuple[bool, list[str]]:
        """Verify the integrity, monotonic sequence, and cryptographic hash chain of the ledger."""
        events = self.get_events(session_id)
        errors: list[str] = []
        if not events:
            return True, []

        expected_prev_digest = INITIAL_EVENT_DIGEST
        for idx, event in enumerate(events, start=1):
            if event.sequence != idx:
                errors.append(
                    f"Event sequence break at index {idx}: expected {idx}, got {event.sequence}"
                )

            if event.prev_digest != expected_prev_digest:
                errors.append(
                    f"Hash chain broken at sequence {event.sequence}: "
                    f"expected prev_digest {expected_prev_digest}, got {event.prev_digest}"
                )

            recomputed_digest = compute_event_digest(
                prev_digest=event.prev_digest or "",
                session_id=session_id,
                sequence=event.sequence,
                event_type=event.event_type,
                payload=event.payload_json,
            )
            if event.event_digest != recomputed_digest:
                errors.append(
                    f"Event digest mismatch at sequence {event.sequence}: "
                    f"recorded {event.event_digest}, recomputed {recomputed_digest}"
                )

            expected_prev_digest = event.event_digest

        return len(errors) == 0, errors

    def verify_checkpoint(self, checkpoint: SessionCheckpointModel) -> tuple[bool, list[str]]:
        """Verify checkpoint digest and snapshot validity."""
        errors: list[str] = []
        recomputed = compute_checkpoint_digest(
            session_id=checkpoint.session_id,
            sequence=checkpoint.sequence,
            event_id=checkpoint.event_id,
            state_snapshot=checkpoint.state_snapshot_json,
            budget_snapshot=checkpoint.budget_snapshot_json,
            ledger_snapshot=checkpoint.ledger_snapshot_json,
            selection_snapshot=checkpoint.selection_snapshot_json,
        )
        if checkpoint.checkpoint_digest != recomputed:
            errors.append(
                f"Checkpoint digest mismatch for checkpoint '{checkpoint.checkpoint_id}': "
                f"recorded {checkpoint.checkpoint_digest}, recomputed {recomputed}"
            )
        with self._read_transaction(checkpoint.session_id, action="session_checkpoint_verify") as db:
            record = db.get(EvaluationSessionModel, checkpoint.session_id)
            event = db.scalar(select(SessionEventModel).where(
                SessionEventModel.session_id == checkpoint.session_id,
                SessionEventModel.sequence == checkpoint.sequence,
            ))
            if (record is None or event is None or event.event_id != checkpoint.event_id
                    or record.last_checkpoint_sequence != checkpoint.sequence
                    or record.current_sequence != checkpoint.sequence):
                errors.append("Checkpoint is not coherent with session event head")
        b = checkpoint.budget_snapshot_json
        required = {"total_tokens", "consumed_tokens", "reserved_tokens", "overspend_tokens", "reservations"}
        if not required <= b.keys():
            errors.append("Incomplete budget snapshot")
        else:
            total, consumed, reserved = b["total_tokens"], b["consumed_tokens"], b["reserved_tokens"]
            if (any(type(v) is not int or v < 0 for v in (total, consumed, reserved))
                    or b["overspend_tokens"] != max(0, consumed + reserved - total)
                    or b.get("remaining_tokens", max(0, total - consumed - reserved)) != max(0, total - consumed - reserved)):
                errors.append("Inconsistent budget arithmetic")
            expected_reserved = sum(r["estimated_cost"] for r in b["reservations"].values() if r["status"] == "RESERVED")
            if expected_reserved != reserved:
                errors.append("Reserved balance does not match reservation history")
            if sum(b.get("category_breakdown", {}).values()) != consumed:
                errors.append("Consumed balance does not match cost categories")
        if checkpoint.state_snapshot_json.get("sequence") != checkpoint.selection_snapshot_json.get("sequence"):
            errors.append("Selection and execution snapshots disagree")
        if not {"run_history", "candidates", "sequence"} <= checkpoint.state_snapshot_json.keys():
            errors.append("Incomplete execution snapshot")
        if not {"sequence", "probe_counts", "pending", "feedback_log"} <= checkpoint.selection_snapshot_json.keys():
            errors.append("Incomplete selection snapshot")
        return len(errors) == 0, errors

    def update_session_status(
        self,
        session_id: str,
        status: str,
        *,
        termination_reason: str | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        """Update session status and termination metadata."""
        now = datetime.now(UTC)
        with immediate_session_scope(self._session_factory) as db_session:
            session_rec = db_session.get(EvaluationSessionModel, session_id)
            if session_rec is None:
                raise PersistenceError(f"Session '{session_id}' not found in storage")
            self._check_writer(db_session, session_rec)
            session_rec.status = status
            session_rec.updated_at = now
            if completed_at:
                session_rec.completed_at = completed_at
            if termination_reason:
                meta = dict(session_rec.metadata_ or {})
                meta["termination_reason"] = termination_reason
                session_rec.metadata_ = meta
            db_session.flush()

    def claim_session_for_resume(
        self, session_id: str, allow_running: bool = True, tenant_id: str | None = None,
        *, credential: WorkerCredential | None = None, job_id: str | None = None,
        fencing_token: int | None = None, lease_seconds: float = 60.0,
        access_context=None,
    ) -> EvaluationSessionModel:
        """Claim a session for resume under an immediate write lock to prevent concurrent writers."""
        if not 0 < lease_seconds <= 3600:
            raise ValueError("Recovery lease must be between zero and 3600 seconds")
        if access_context is not None:
            from agent_eval.security.auth import Role
            with authorized_transaction(self._session_factory, access_context, "session_resume_authorize", session_id,
                                        minimum=Role.DEVELOPER) as db:
                record = require_owned_session(db, access_context, session_id)
                if record.job_id or (tenant_id is not None and tenant_id != access_context.principal.tenant_id):
                    raise SessionAccessDenied()
            tenant = access_context.principal.tenant_id
            identity = access_context.principal.principal_id
        else:
            if credential is None:
                from agent_eval.security.session_access import authenticate_cli
                access_context = authenticate_cli(self._session_factory, requested_tenant=tenant_id)
                return self.claim_session_for_resume(
                    session_id, allow_running, tenant_id, access_context=access_context,
                    lease_seconds=lease_seconds,
                )
            tenant = self.authorize_resume(session_id, tenant_id=tenant_id, credential=credential,
                                           job_id=job_id, fencing_token=fencing_token)
            identity = getattr(credential, "worker_id", "local")
        with immediate_session_scope(self._session_factory) as db_session:
            if access_context is not None:
                # Revalidate expiration, revocation and row ownership in the claim transaction.
                validate_context(db_session, access_context, minimum=Role.DEVELOPER)
                require_owned_session(db_session, access_context, session_id)
            session_rec = db_session.get(EvaluationSessionModel, session_id)
            if session_rec is None or session_rec.tenant_id != tenant:
                audit_worker_operation(operation="session_resume", worker_id=identity,
                                       job_id=session_id, ok=False, reason="resume denied")
                raise ResumeAuthorizationError("Session resume not authorized")
            if access_context is not None and session_rec.job_id:
                raise SessionAccessDenied()
            if session_rec.job_id and credential is not None:
                job = db_session.get(EvaluationJobModel, job_id) if job_id else None
                if (job is None or session_rec.job_id != job_id or job.tenant_id != tenant
                        or job.worker_id != identity or job.fencing_token != fencing_token
                        or job.status != "RUNNING" or job.lease_expires_at is None
                        or job.lease_expires_at.replace(tzinfo=UTC) <= datetime.now(UTC)):
                    audit_worker_operation(operation="session_resume", worker_id=identity,
                                           job_id=session_id, ok=False, reason="resume denied")
                    raise ResumeAuthorizationError("Session resume not authorized")
            elif session_rec.job_id and credential is None:
                audit_worker_operation(operation="session_resume", worker_id=identity,
                                       job_id=session_id, ok=False, reason="resume denied")
                raise ResumeAuthorizationError("Session resume not authorized")

            if session_rec.status in {"COMPLETED", "CANCELLED", "FAILED", "INVALID"}:
                audit_worker_operation(
                    operation="session_resume",
                    worker_id=identity,
                    job_id=session_id,
                    ok=False,
                    reason=f"cannot resume terminal session ({session_rec.status})",
                )
                raise SessionBlockedError(
                    f"Session '{session_id}' is in terminal status '{session_rec.status}' and cannot be resumed"
                )

            expiry = session_rec.recovery_lease_expires_at
            if (expiry is not None and expiry.replace(tzinfo=UTC) > datetime.now(UTC)) or (
                session_rec.status == "RUNNING" and not allow_running
            ):
                audit_worker_operation(operation="session_resume", worker_id=identity,
                                       job_id=session_id, ok=False, reason="active recovery owner")
                raise ConcurrentSessionResumeError(
                    f"Session '{session_id}' is currently in state '{session_rec.status}' "
                    f"and cannot be resumed concurrently"
                )

            if session_rec.status == "RECOVERY_BLOCKED":
                audit_worker_operation(operation="session_resume", worker_id=identity,
                                       job_id=session_id, ok=False, reason="recovery blocked")
                raise SessionBlockedError(
                    f"Session '{session_id}' is RECOVERY_BLOCKED and cannot be executed"
                )

            if session_rec.status not in {
                "COMPLETED",
                "CANCELLED",
                "STOPPED_MAX_PROBES",
                "STOPPED_BUDGET_EXHAUSTED",
                "STOPPED_NO_ELIGIBLE_PROBES",
                "STOPPED_CANDIDATE_FOUND",
            }:
                session_rec.status = "RECOVERING"
                session_rec.updated_at = datetime.now(UTC)
            session_rec.recovery_owner = f"{identity}:{make_id('recovery')}"
            session_rec.recovery_generation = (session_rec.recovery_generation or 0) + 1
            session_rec.recovery_lease_expires_at = datetime.now(UTC) + timedelta(seconds=lease_seconds)
            db_session.flush()

            db_session.expunge(session_rec)
        audit_worker_operation(operation="session_resume", worker_id=identity,
                               job_id=session_id, ok=True, reason="recovery acquired")
        self._issued_owners.add((session_id, session_rec.recovery_owner, session_rec.recovery_generation))
        return session_rec

    def lookup_worker_session(self, session_id, *, tenant_id, credential, job_id, worker_id, fencing_token):
        """Narrow internal lookup tied to an authenticated, live queue claim."""
        if credential is None or worker_id != credential.worker_id:
            raise ResumeAuthorizationError("Session resume not authorized")
        tenant = self.authorize_resume(session_id, tenant_id=tenant_id, credential=credential,
                                       job_id=job_id, fencing_token=fencing_token)
        with session_scope(self._session_factory) as db:
            job = db.get(EvaluationJobModel, job_id)
            if (job is None or job.tenant_id != tenant or job.worker_id != worker_id
                    or job.fencing_token != fencing_token or job.status != "RUNNING"
                    or job.lease_expires_at is None or job.lease_expires_at.replace(tzinfo=UTC) <= datetime.now(UTC)):
                raise ResumeAuthorizationError("Session resume not authorized")
            record = db.get(EvaluationSessionModel, session_id)
            if record is not None and (record.tenant_id != tenant or record.job_id != job_id):
                raise ResumeAuthorizationError("Session resume not authorized")
            if record is not None:
                db.expunge(record)
            return record


__all__ = [
    "ConcurrentSessionResumeError",
    "ConfigurationMismatchError",
    "CorruptedCheckpointError",
    "CorruptedEventLedgerError",
    "PersistenceError",
    "RegistryMismatchError",
    "SessionBlockedError",
    "SessionPersistenceService",
    "compute_checkpoint_digest",
    "compute_event_digest",
]
