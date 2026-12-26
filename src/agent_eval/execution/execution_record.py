"""Durable tool-execution records for retry-safe side effects.

ARGUS cannot guarantee universal exactly-once semantics for arbitrary external
tools. This module makes side effects auditable and prevents blind retries when
the outcome is uncertain. Where the underlying tool supports idempotency, the
same key is recorded so a retry can find the durable result instead of
repeating the operation.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from agent_eval.domain.identifiers import make_id
from agent_eval.provenance.collector import compute_canonical_hash
from agent_eval.security.redaction import redact_secrets
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    immediate_session_scope,
    initialize_database,
)
from agent_eval.storage.models import ToolExecutionRecordModel

EXECUTING = "EXECUTING"
SUCCEEDED = "SUCCEEDED"
FAILED = "FAILED"
UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
DENIED = "DENIED"
PENDING = "PENDING"

ExecutionAction = Literal[
    "EXECUTE",
    "RETURN_RECORDED",
    "RETRY",
    "UNKNOWN_OUTCOME",
    "DENIED",
    "CONFLICT",
]

_TERMINAL_STATUSES = frozenset({SUCCEEDED, FAILED, UNKNOWN_OUTCOME, DENIED})


@dataclass(frozen=True)
class ExecutionDecision:
    """Outcome of attempting to begin a tool execution."""

    record: ToolExecutionRecordModel | None
    action: ExecutionAction

    @property
    def should_execute(self) -> bool:
        return self.action in {"EXECUTE", "RETRY"}


def _fingerprint(tool_name: str, arguments: Mapping[str, Any] | None) -> str:
    return compute_canonical_hash({"tool_name": tool_name, "arguments": dict(arguments or {})})


@lru_cache(maxsize=1)
def get_default_execution_record_service() -> ToolExecutionRecordService:
    """Return the process-wide durable service backed by the configured ARGUS database."""

    database_url = os.getenv(
        "ARGUS_DATABASE_URL", "sqlite:///./data/instance/database.sqlite"
    )
    if database_url.startswith("sqlite:///") and ":memory:" not in database_url:
        Path(database_url.removeprefix("sqlite:///")).parent.mkdir(
            parents=True, exist_ok=True
        )
    engine = create_engine_func(database_url)
    initialize_database(engine)
    return ToolExecutionRecordService(create_session_factory(engine))


class ToolExecutionRecordService:
    """Persist and recover tool-call execution state using the existing database."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory
        self.write_guard: Any = None

    def begin_execution(
        self,
        *,
        run_id: str,
        step_id: str,
        tool_name: str,
        idempotency_key: str,
        arguments: Mapping[str, Any] | None,
        execution_locus: str,
        tenant_id: str | None = None,
        idempotent: bool = False,
        recover_pending: bool = False,
        correlation_id: str | None = None,
    ) -> ExecutionDecision:
        """Allocate or inspect the durable record for a tool call.

        Returns a decision. Callers that receive `EXECUTE`/`RETRY` must call
        `mark_execution_started` immediately before the external operation and
        then persist a terminal or uncertain outcome. `RETURN_RECORDED` and
        `DENIED` mean there is nothing to execute. `UNKNOWN_OUTCOME` means a
        previous attempt may have completed the external operation and must not
        be blindly retried unless the underlying tool honors the same key.
        `CONFLICT` means another live caller owns the identity or the identity
        was reused with different arguments; nothing may be executed.
        """

        if not run_id or not step_id or not tool_name or not idempotency_key:
            raise ValueError("run_id, step_id, tool_name, and idempotency_key are required")

        fingerprint = _fingerprint(tool_name, arguments)

        try:
            with immediate_session_scope(self._session_factory) as session:
                if self.write_guard:
                    self.write_guard(session)
                return self._decide_locked(
                    session,
                    run_id=run_id,
                    step_id=step_id,
                    tool_name=tool_name,
                    idempotency_key=idempotency_key,
                    arguments_fingerprint=fingerprint,
                    execution_locus=execution_locus,
                    tenant_id=tenant_id,
                    idempotent=idempotent,
                    recover_pending=recover_pending,
                    correlation_id=correlation_id,
                )
        except IntegrityError:
            # A concurrent writer inserted the same identity first. Do not execute
            # again and do not overwrite the owner's live or completed record.
            with immediate_session_scope(self._session_factory) as session:
                if self.write_guard:
                    self.write_guard(session)
                existing = self._find(session, run_id, step_id, tool_name, idempotency_key)
                if existing is not None:
                    session.expunge(existing)
                return ExecutionDecision(existing, "CONFLICT")

    def mark_execution_started(self, record_id: str) -> ToolExecutionRecordModel:
        """Mark that the caller is about to invoke the external operation."""

        now = datetime.now(UTC)
        with immediate_session_scope(self._session_factory) as session:
            if self.write_guard:
                self.write_guard(session)
            record = session.get(ToolExecutionRecordModel, record_id)
            if record is None:
                raise KeyError(f"Tool execution record '{record_id}' not found")
            if record.status in {SUCCEEDED, DENIED}:
                session.expunge(record)
                return record
            record.status = EXECUTING
            record.started_at = now
            record.updated_at = now
            record.error_code = None
            record.error_message = None
            session.flush()
            session.expunge(record)
            return record

    def complete_execution(
        self,
        record_id: str,
        *,
        status: str,
        result: Any = None,
        error: str | None = None,
        error_code: str | None = None,
    ) -> ToolExecutionRecordModel:
        """Persist a terminal execution outcome."""

        if status not in _TERMINAL_STATUSES:
            raise ValueError(f"Unsupported terminal or uncertain execution status '{status}'")

        with immediate_session_scope(self._session_factory) as session:
            if self.write_guard:
                self.write_guard(session)
            record = session.get(ToolExecutionRecordModel, record_id)
            if record is None:
                raise KeyError(f"Tool execution record '{record_id}' not found")
            now = datetime.now(UTC)
            record.status = status
            record.completed_at = now
            record.updated_at = now
            record.result_json = redact_secrets(result) if result is not None else None
            record.error_code = error_code
            record.error_message = redact_secrets(error) if error else None
            session.flush()
            session.expunge(record)
            return record

    def mark_unknown_outcome(
        self, record_id: str, *, error: str | None = None
    ) -> ToolExecutionRecordModel:
        """Explicitly record that the external operation's outcome is unknown."""

        return self.complete_execution(
            record_id,
            status=UNKNOWN_OUTCOME,
            error=error or "Outcome uncertain; prior side effect cannot be ruled out",
            error_code="UNKNOWN_OUTCOME",
        )

    def record_agent_side_execution(
        self,
        *,
        run_id: str,
        step_id: str,
        tool_name: str,
        idempotency_key: str,
        arguments: Mapping[str, Any] | None,
        status: str,
        observation: Any = None,
        tenant_id: str | None = None,
        error: str | None = None,
        error_code: str | None = None,
        execution_locus: str = "AGENT_SIDE",
        correlation_id: str | None = None,
    ) -> ToolExecutionRecordModel:
        """Record an adapter-owned execution that ARGUS observed but did not mediate.

        This is intentionally post-hoc: the external side effect happened before
        this row was written. The stored payload states that limitation so the
        record cannot be mistaken for a gateway-mediated pre-execution journal.
        """

        if status not in _TERMINAL_STATUSES:
            raise ValueError(f"Unsupported agent-side execution status '{status}'")

        fingerprint = _fingerprint(tool_name, arguments)
        now = datetime.now(UTC)

        with immediate_session_scope(self._session_factory) as session:
            if self.write_guard:
                self.write_guard(session)
            existing = self._find(session, run_id, step_id, tool_name, idempotency_key)
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    existing.error_code = "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"
                    existing.updated_at = now
                    session.flush()
                    session.expunge(existing)
                return existing

            record = ToolExecutionRecordModel(
                record_id=make_id("tex"),
                tenant_id=tenant_id,
                run_id=run_id,
                step_id=step_id,
                tool_name=tool_name,
                idempotency_key=idempotency_key,
                execution_locus=execution_locus,
                correlation_id=correlation_id,
                status=status,
                retry_count=0,
                request_fingerprint=fingerprint,
                started_at=now,
                completed_at=now,
                created_at=now,
                updated_at=now,
                result_json=redact_secrets(
                    {
                        "mediated_by_argus": False,
                        "persistence_scope": "POST_HOC_OBSERVATION",
                        "assurance_limitation": (
                            "ARGUS did not own this execution boundary; pre-execution "
                            "identity was not durably persisted before the side effect."
                        ),
                        "observation": observation,
                    }
                ),
                error_code=error_code,
                error_message=redact_secrets(error) if error else None,
            )
            session.add(record)
            session.flush()
            session.expunge(record)
            return record

    def get_recorded(
        self,
        *,
        run_id: str,
        step_id: str,
        tool_name: str,
        idempotency_key: str,
    ) -> ToolExecutionRecordModel | None:
        with immediate_session_scope(self._session_factory) as session:
            if self.write_guard:
                self.write_guard(session)
            record = self._find(session, run_id, step_id, tool_name, idempotency_key)
            if record is not None:
                session.expunge(record)
            return record

    def _decide_locked(
        self,
        session: Session,
        *,
        run_id: str,
        step_id: str,
        tool_name: str,
        idempotency_key: str,
        arguments_fingerprint: str,
        execution_locus: str,
        tenant_id: str | None,
        idempotent: bool,
        recover_pending: bool,
        correlation_id: str | None = None,
    ) -> ExecutionDecision:
        existing = self._find(session, run_id, step_id, tool_name, idempotency_key)
        now = datetime.now(UTC)

        if existing is None:
            record = ToolExecutionRecordModel(
                record_id=make_id("tex"),
                tenant_id=tenant_id,
                run_id=run_id,
                step_id=step_id,
                tool_name=tool_name,
                idempotency_key=idempotency_key,
                execution_locus=execution_locus,
                correlation_id=correlation_id,
                status=PENDING,
                retry_count=0,
                request_fingerprint=arguments_fingerprint,
                started_at=now,
                created_at=now,
                updated_at=now,
            )
            session.add(record)
            session.flush()
            session.expunge(record)
            return ExecutionDecision(record, "EXECUTE")

        if existing.request_fingerprint != arguments_fingerprint:
            # Reusing an identity for a different request is never safe.
            session.expunge(existing)
            return ExecutionDecision(existing, "CONFLICT")

        action = self._action_for_existing(
            existing, idempotent=idempotent, recover_pending=recover_pending
        )
        if action == "RETRY":
            existing.retry_count = int(existing.retry_count or 0) + 1
            existing.execution_locus = execution_locus
            existing.request_fingerprint = arguments_fingerprint
            existing.updated_at = now
            existing.error_code = None
            existing.error_message = None
        elif action == "UNKNOWN_OUTCOME":
            # Preserve the prior uncertainty and avoid rewriting a definite FAILED outcome.
            if existing.status == EXECUTING:
                existing.status = UNKNOWN_OUTCOME
                existing.error_code = "UNKNOWN_OUTCOME"
                existing.error_message = "Previous execution did not complete durably"
                existing.updated_at = now
        session.flush()
        session.expunge(existing)
        return ExecutionDecision(existing, action)

    @staticmethod
    def _find(
        session: Session,
        run_id: str,
        step_id: str,
        tool_name: str,
        idempotency_key: str,
    ) -> ToolExecutionRecordModel | None:
        return (
            session.query(ToolExecutionRecordModel)
            .filter_by(
                run_id=run_id,
                step_id=step_id,
                tool_name=tool_name,
                idempotency_key=idempotency_key,
            )
            .one_or_none()
        )

    @staticmethod
    def _action_for_existing(
        record: ToolExecutionRecordModel | None,
        *,
        idempotent: bool,
        recover_pending: bool,
    ) -> ExecutionAction:
        if record is None:
            return "EXECUTE"
        if record.status == SUCCEEDED:
            return "RETURN_RECORDED"
        if record.status == DENIED:
            return "DENIED"
        if record.status == PENDING:
            # Fresh PENDING may belong to a concurrent caller. Only explicit
            # recovery or an idempotent retry may re-enter it.
            return "RETRY" if (recover_pending or idempotent) else "CONFLICT"
        if record.status == EXECUTING:
            return "RETRY" if idempotent else "UNKNOWN_OUTCOME"
        if record.status == FAILED:
            return "RETRY" if idempotent else "UNKNOWN_OUTCOME"
        if record.status == UNKNOWN_OUTCOME:
            # Blind retry is forbidden; an explicit idempotent operation may reuse
            # the same identity because repeating it cannot duplicate a side effect.
            return "RETRY" if idempotent else "UNKNOWN_OUTCOME"
        return "UNKNOWN_OUTCOME"
