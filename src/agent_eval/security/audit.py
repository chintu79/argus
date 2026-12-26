"""Structured security audit logging with sensitive data redaction."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from agent_eval.security.redaction import SecretRedactor
from agent_eval.storage.database import session_scope

logger = logging.getLogger("agent_eval.security.audit")


class SecurityAuditEventType(str, Enum):
    """Enumeration of security-relevant audit event types."""

    AUTH_FAILURE = "AUTH_FAILURE"
    AUTH_SUCCESS = "AUTH_SUCCESS"
    CREDENTIAL_CREATED = "CREDENTIAL_CREATED"
    CREDENTIAL_REVOKED = "CREDENTIAL_REVOKED"
    AUTHORIZATION_FAILURE = "AUTHORIZATION_FAILURE"
    CROSS_TENANT_ACCESS_ATTEMPT = "CROSS_TENANT_ACCESS_ATTEMPT"
    EVALUATION_SUBMITTED = "EVALUATION_SUBMITTED"
    EVALUATION_CANCELLED = "EVALUATION_CANCELLED"
    RESULTS_ACCESSED = "RESULTS_ACCESSED"
    EVIDENCE_ACCESSED = "EVIDENCE_ACCESSED"
    ARTIFACT_ACCESSED = "ARTIFACT_ACCESSED"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"


class SecurityAuditLogger:
    """Records immutable security events with automatic secret redaction."""

    def __init__(self, session_factory: sessionmaker | None = None, engine: Engine | None = None) -> None:
        self.session_factory = session_factory
        self.engine = engine
        self.redactor = SecretRedactor()

    def log_event(
        self,
        event_type: SecurityAuditEventType | str,
        action: str,
        status: str,
        tenant_id: str | None = None,
        principal_id: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        ip_address: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> str:
        """Record a structured security audit event."""
        event_id = f"aud_{uuid.uuid4().hex[:16]}"
        now = datetime.now(UTC)
        etype_str = event_type.value if isinstance(event_type, SecurityAuditEventType) else str(event_type)

        # Deep secret redaction on metadata
        clean_details = self.redactor.redact(details or {})

        # 1. Log to structured logging stream
        logger.info(
            "AUDIT_EVENT id=%s type=%s action=%s status=%s tenant=%s principal=%s resource=%s/%s ip=%s",
            event_id,
            etype_str,
            action,
            status,
            tenant_id or "unauthenticated",
            principal_id or "anonymous",
            resource_type or "none",
            resource_id or "none",
            ip_address or "unknown",
        )

        # 2. Persist to audit_events table if session_factory is present
        if self.session_factory is not None:
            try:
                # Lazy import model to avoid circular dependency
                from agent_eval.storage.models import AuditEventModel

                with session_scope(self.session_factory) as session:
                    record = AuditEventModel(
                        event_id=event_id,
                        event_type=etype_str,
                        action=action,
                        status=status,
                        tenant_id=tenant_id,
                        principal_id=principal_id,
                        resource_type=resource_type,
                        resource_id=resource_id,
                        ip_address=ip_address,
                        details_json=clean_details,
                        created_at=now,
                    )
                    session.add(record)
            except Exception as exc:
                logger.warning("Failed to persist security audit event %s to database: %s", event_id, exc)

        return event_id
