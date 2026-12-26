"""Verified human access to sessions, separate from machine recovery authority."""

from __future__ import annotations

import os
import re
import weakref
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, or_, select

from agent_eval.security.audit import SecurityAuditLogger
from agent_eval.security.auth import (
    AuthenticatedPrincipal,
    Role,
    has_sufficient_role,
    hash_api_key,
)
from agent_eval.security.redaction import SecretRedactor
from agent_eval.storage.database import immediate_session_scope, session_scope
from agent_eval.storage.models import APICredentialModel, AuditEventModel, TenantModel


class SessionAccessDenied(PermissionError):
    def __init__(self):
        super().__init__("Session access not authorized")


@dataclass(frozen=True, eq=False)
class SessionAccessContext:
    principal: AuthenticatedPrincipal
    database_identity: str
    local: bool = False
    credential_hash: str = field(default="", repr=False)


_issued_contexts: weakref.WeakSet = weakref.WeakSet()


def database_identity(factory):
    engine = factory.kw["bind"]
    if engine.url.get_backend_name() == "sqlite" and engine.url.database != ":memory:":
        return str(Path(engine.url.database).resolve())
    return str(id(engine))


def explicit_local_mode():
    # Production is the default. Both switches are required for a local workflow.
    return os.getenv(
        "ARGUS_DEPLOYMENT_MODE", "production"
    ).lower() == "local" and os.getenv("ARGUS_LOCAL_DEV", "").lower() in {
        "1",
        "true",
        "yes",
    }


def _operator_ids():
    return {
        p.strip()
        for p in os.getenv("ARGUS_CLI_ADMIN_PRINCIPALS", "").split(",")
        if p.strip()
    }


def validate_context(db, context, *, minimum=Role.READ_ONLY, operator=False):
    if (
        context not in _issued_contexts
        or context.database_identity != database_identity_for_session(db)
    ):
        raise SessionAccessDenied()
    p = context.principal
    tenant = db.get(TenantModel, p.tenant_id)
    if tenant is None or not tenant.is_active:
        raise SessionAccessDenied()
    if context.local:
        if not explicit_local_mode() or p.tenant_id != "default_tenant" or operator:
            raise SessionAccessDenied()
        role = Role.DEVELOPER
    else:
        credential = db.get(APICredentialModel, p.principal_id)
        if (
            credential is None
            or not credential.is_active
            or credential.revoked_at is not None
            or credential.tenant_id != p.tenant_id
            or credential.key_hash != context.credential_hash
            or (
                credential.expires_at is not None
                and credential.expires_at.replace(tzinfo=UTC) <= datetime.now(UTC)
            )
        ):
            raise SessionAccessDenied()
        try:
            role = Role(credential.role)
        except ValueError:
            raise SessionAccessDenied() from None
    if not has_sufficient_role(role, minimum):
        raise SessionAccessDenied()
    if operator and (role != Role.ADMIN or p.principal_id not in _operator_ids()):
        raise SessionAccessDenied()
    return p


def database_identity_for_session(db):
    engine = db.get_bind()
    if engine.url.get_backend_name() == "sqlite" and engine.url.database != ":memory:":
        return str(Path(engine.url.database).resolve())
    return str(id(engine))


def authenticate_cli(factory, *, credential_file=None, requested_tenant=None):
    """Reuse persisted API credentials; caller-selected tenant is never identity."""
    try:
        raw = (
            Path(credential_file).read_text().strip()
            if credential_file
            else os.getenv("ARGUS_API_KEY", "").strip()
        )
        with session_scope(factory) as db:
            if raw:
                credential = db.scalar(
                    select(APICredentialModel).where(
                        APICredentialModel.key_hash == hash_api_key(raw)
                    )
                )
                if credential is None:
                    raise SessionAccessDenied()
                p = AuthenticatedPrincipal(
                    credential.credential_id,
                    credential.tenant_id,
                    Role(credential.role),
                    credential.key_prefix,
                    credential.name,
                    credential.is_dev,
                )
                context = SessionAccessContext(
                    p, database_identity(factory), credential_hash=credential.key_hash
                )
            elif explicit_local_mode() and not credential_file:
                p = AuthenticatedPrincipal(
                    "local-development",
                    "default_tenant",
                    Role.DEVELOPER,
                    "",
                    "Local development",
                    True,
                )
                context = SessionAccessContext(
                    p, database_identity(factory), local=True
                )
            else:
                raise SessionAccessDenied()
            _issued_contexts.add(context)
            validate_context(db, context)
            if requested_tenant is not None and requested_tenant != p.tenant_id:
                raise SessionAccessDenied()
            return context
    except Exception:
        SecurityAuditLogger(factory).log_event(
            "AUTH_FAILURE", "cli_authenticate", "DENIED"
        )
        raise SessionAccessDenied() from None


def add_access_audit(
    db, context, action, resource_id, *, status="SUCCESS", details=None
):
    p = context.principal
    db.add(
        AuditEventModel(
            event_id=f"aud_{uuid4().hex}",
            event_type="SESSION_ACCESS",
            action=action,
            status=status,
            tenant_id=p.tenant_id,
            principal_id=p.principal_id,
            resource_type="evaluation_session",
            resource_id=safe_resource(resource_id),
            details_json=SecretRedactor().redact(details or {}),
        )
    )


def safe_resource(resource_id):
    if resource_id is None:
        return None
    return SecretRedactor().redact(
        re.sub(
            r"argus_(?:live|dev)_[A-Za-z0-9_-]+", "[REDACTED_CREDENTIAL]", resource_id
        )
    )


@contextmanager
def authorized_transaction(
    factory,
    context,
    action,
    resource_id=None,
    *,
    minimum=Role.READ_ONLY,
    operator=False,
):
    try:
        with immediate_session_scope(factory) as db:
            validate_context(db, context, minimum=minimum, operator=operator)
            yield db
            add_access_audit(db, context, action, resource_id)
    except SessionAccessDenied:
        p = context.principal if context in _issued_contexts else None
        SecurityAuditLogger(factory).log_event(
            "AUTHORIZATION_FAILURE",
            action,
            "DENIED",
            tenant_id=p.tenant_id if p else None,
            principal_id=p.principal_id if p else None,
            resource_type="evaluation_session",
            resource_id=safe_resource(resource_id),
        )
        raise


def owned_session_clause(model):
    return or_(
        model.recovery_generation > 0,
        func.coalesce(
            model.metadata_["tenant_ownership_verified"].as_boolean(), False
        ).is_(True),
    )


def require_owned_session(db, context, session_id):
    from agent_eval.storage.models import EvaluationSessionModel

    row = db.scalar(
        select(EvaluationSessionModel).where(
            EvaluationSessionModel.session_id == session_id,
            EvaluationSessionModel.tenant_id == context.principal.tenant_id,
            owned_session_clause(EvaluationSessionModel),
        )
    )
    if row is None:
        raise SessionAccessDenied()
    return row
