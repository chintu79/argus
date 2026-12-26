"""Dependency injection providers for FastAPI routes, authentication, and RBAC."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, Request, status
from sqlalchemy import select

from agent_eval.api.config import APISettings
from agent_eval.api.errors import APIError
from agent_eval.api.rate_limiting import RateLimiter, default_rate_limiter
from agent_eval.api.services.evaluation_service import EvaluationService
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.audit import SecurityAuditEventType, SecurityAuditLogger
from agent_eval.security.auth import (
    AuthenticatedPrincipal,
    Role,
    has_sufficient_role,
    hash_api_key,
)
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import APICredentialModel, TenantModel


def get_api_settings() -> APISettings:
    """Provide application configuration settings."""
    return APISettings.from_env()


def get_queue_repo(
    request: Request,
    settings: Annotated[APISettings, Depends(get_api_settings)],
) -> JobQueueRepository:
    """Provide the singleton JobQueueRepository initialized during application lifespan."""
    repo = getattr(request.app.state, "queue_repo", None)
    if repo is None:
        repo = JobQueueRepository(settings.database_url)
        request.app.state.queue_repo = repo
    return repo


def get_audit_logger(
    request: Request,
    queue_repo: Annotated[JobQueueRepository, Depends(get_queue_repo)],
) -> SecurityAuditLogger:
    """Provide the application security audit logger."""
    audit_logger = getattr(request.app.state, "audit_logger", None)
    if audit_logger is None:
        audit_logger = SecurityAuditLogger(session_factory=queue_repo.session_factory, engine=queue_repo.engine)
        request.app.state.audit_logger = audit_logger
    return audit_logger


def get_rate_limiter(request: Request) -> RateLimiter:
    """Provide the application rate limiter instance."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        limiter = default_rate_limiter
        request.app.state.rate_limiter = limiter
    return limiter


def get_current_principal(
    request: Request,
    queue_repo: Annotated[JobQueueRepository, Depends(get_queue_repo)],
    audit_logger: Annotated[SecurityAuditLogger, Depends(get_audit_logger)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
) -> AuthenticatedPrincipal:
    """Authenticate incoming request using Authorization: Bearer or X-API-Key."""
    client_ip = request.client.host if request.client else "unknown"

    # Enforce auth rate limit per client IP
    rate_limiter.check(identity=client_ip, bucket="auth")

    # Extract raw API key
    raw_key: str | None = None
    if authorization:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            raw_key = parts[1]
        elif len(parts) == 1:
            raw_key = parts[0]
    elif x_api_key:
        raw_key = x_api_key.strip()

    if not raw_key:
        audit_logger.log_event(
            event_type=SecurityAuditEventType.AUTH_FAILURE,
            action="authenticate",
            status="DENIED",
            ip_address=client_ip,
            details={"reason": "Missing Authorization or X-API-Key header"},
        )
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            title="Authentication Required",
            detail="Missing Authorization: Bearer <key> or X-API-Key header.",
            problem_type="https://argus.dev/errors/unauthenticated",
        )

    # Compute key hash (never log raw key!)
    hashed_key = hash_api_key(raw_key)

    with session_scope(queue_repo.session_factory) as session:
        stmt = (
            select(APICredentialModel, TenantModel)
            .join(TenantModel, APICredentialModel.tenant_id == TenantModel.tenant_id)
            .where(
                APICredentialModel.key_hash == hashed_key,
                APICredentialModel.is_active == True,
                APICredentialModel.revoked_at.is_(None),
            )
        )
        row = session.execute(stmt).first()

        if not row:
            audit_logger.log_event(
                event_type=SecurityAuditEventType.AUTH_FAILURE,
                action="authenticate",
                status="DENIED",
                ip_address=client_ip,
                details={"reason": "Invalid or revoked API key"},
            )
            raise APIError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                title="Invalid Credentials",
                detail="Provided API key is invalid, revoked, or deactivated.",
                problem_type="https://argus.dev/errors/invalid-credentials",
            )

        cred, tenant = row

        now = datetime.now(UTC)
        # Check expiration if configured
        if cred.expires_at is not None:
            # Handle tz-aware vs naive
            expires = cred.expires_at.replace(tzinfo=UTC) if cred.expires_at.tzinfo is None else cred.expires_at
            if expires < now:
                audit_logger.log_event(
                    event_type=SecurityAuditEventType.AUTH_FAILURE,
                    action="authenticate",
                    status="DENIED",
                    tenant_id=cred.tenant_id,
                    principal_id=cred.credential_id,
                    ip_address=client_ip,
                    details={"reason": "Credential expired"},
                )
                raise APIError(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    title="Credential Expired",
                    detail="Provided API key has expired.",
                    problem_type="https://argus.dev/errors/credential-expired",
                )

        if not tenant.is_active:
            audit_logger.log_event(
                event_type=SecurityAuditEventType.AUTH_FAILURE,
                action="authenticate",
                status="DENIED",
                tenant_id=cred.tenant_id,
                principal_id=cred.credential_id,
                ip_address=client_ip,
                details={"reason": "Tenant account inactive"},
            )
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                title="Tenant Inactive",
                detail="The tenant account associated with this credential is deactivated.",
                problem_type="https://argus.dev/errors/tenant-inactive",
            )

        # Update last_used_at timestamp
        cred.last_used_at = now

        role = Role(cred.role)
        principal = AuthenticatedPrincipal(
            principal_id=cred.credential_id,
            tenant_id=cred.tenant_id,
            role=role,
            key_prefix=cred.key_prefix,
            name=cred.name,
            is_dev=cred.is_dev,
        )

        audit_logger.log_event(
            event_type=SecurityAuditEventType.AUTH_SUCCESS,
            action="authenticate",
            status="SUCCESS",
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            ip_address=client_ip,
        )

        return principal


def require_role(min_role: Role) -> Callable[..., AuthenticatedPrincipal]:
    """Dependency factory enforcing that the authenticated principal possesses at least min_role privilege."""

    def role_dependency(
        principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
        audit_logger: Annotated[SecurityAuditLogger, Depends(get_audit_logger)],
        request: Request,
    ) -> AuthenticatedPrincipal:
        client_ip = request.client.host if request.client else "unknown"
        if not has_sufficient_role(principal.role, min_role):
            audit_logger.log_event(
                event_type=SecurityAuditEventType.AUTHORIZATION_FAILURE,
                action="check_role",
                status="DENIED",
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                ip_address=client_ip,
                details={
                    "required_role": min_role.value,
                    "principal_role": principal.role.value,
                    "path": str(request.url.path),
                },
            )
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                title="Insufficient Permissions",
                detail=f"Operation requires at least {min_role.value} privilege. Your role is {principal.role.value}.",
                problem_type="https://argus.dev/errors/forbidden",
            )
        return principal

    return role_dependency


def get_evaluation_service(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    queue_repo: Annotated[JobQueueRepository, Depends(get_queue_repo)],
    audit_logger: Annotated[SecurityAuditLogger, Depends(get_audit_logger)],
) -> EvaluationService:
    """Provide an EvaluationService instance strictly scoped to the authenticated tenant."""
    return EvaluationService(
        queue_repo=queue_repo,
        tenant_id=principal.tenant_id,
        principal_id=principal.principal_id,
        audit_logger=audit_logger,
    )
