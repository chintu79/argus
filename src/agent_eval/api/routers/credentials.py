"""API router for tenant credential management and revocation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select

from agent_eval.api.dependencies import (
    get_audit_logger,
    get_queue_repo,
    require_role,
)
from agent_eval.api.errors import APIError
from agent_eval.api.schemas.auth import (
    CredentialCreateRequest,
    CredentialCreateResponse,
    CredentialRevokeResponse,
    CredentialSummaryResponse,
)
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.audit import SecurityAuditEventType, SecurityAuditLogger
from agent_eval.security.auth import (
    AuthenticatedPrincipal,
    Role,
    generate_api_key,
)
from agent_eval.storage.database import immediate_session_scope, session_scope
from agent_eval.storage.models import APICredentialModel

router = APIRouter(prefix="/api/v1/credentials", tags=["Credentials"])


@router.post(
    "",
    response_model=CredentialCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Provision a new API credential for the tenant",
    description="Generates a high-entropy API key. Raw key is returned ONLY ONCE in the response and cannot be recovered.",
)
async def create_credential(
    request: CredentialCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.ADMIN))],
    queue_repo: Annotated[JobQueueRepository, Depends(get_queue_repo)],
    audit_logger: Annotated[SecurityAuditLogger, Depends(get_audit_logger)],
) -> CredentialCreateResponse:
    """Create new API credential with assigned RBAC role."""
    raw_key, key_prefix, key_hash = generate_api_key(is_dev=request.is_dev)
    credential_id = f"cred_{uuid.uuid4().hex[:16]}"
    now = datetime.now(UTC)

    expires_at = None
    if request.expires_in_days is not None:
        expires_at = now + timedelta(days=request.expires_in_days)

    with immediate_session_scope(queue_repo.session_factory) as session:
        cred = APICredentialModel(
            credential_id=credential_id,
            tenant_id=principal.tenant_id,
            key_prefix=key_prefix,
            key_hash=key_hash,
            role=request.role.value,
            name=request.name,
            created_at=now,
            expires_at=expires_at,
            revoked_at=None,
            is_active=True,
            is_dev=request.is_dev,
            last_used_at=None,
        )
        session.add(cred)

    audit_logger.log_event(
        event_type=SecurityAuditEventType.CREDENTIAL_CREATED,
        action="create_credential",
        status="SUCCESS",
        tenant_id=principal.tenant_id,
        principal_id=principal.principal_id,
        resource_type="api_credential",
        resource_id=credential_id,
        details={"name": request.name, "role": request.role.value, "is_dev": request.is_dev},
    )

    return CredentialCreateResponse(
        credential_id=credential_id,
        tenant_id=principal.tenant_id,
        name=request.name,
        role=request.role.value,
        key_prefix=key_prefix,
        raw_api_key=raw_key,
        created_at=now,
        expires_at=expires_at,
    )


@router.get(
    "",
    response_model=list[CredentialSummaryResponse],
    status_code=status.HTTP_200_OK,
    summary="List active credentials for the authenticated tenant",
    description="Returns metadata for tenant credentials without exposing hashed or raw secret keys.",
)
async def list_credentials(
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.ADMIN))],
    queue_repo: Annotated[JobQueueRepository, Depends(get_queue_repo)],
) -> list[CredentialSummaryResponse]:
    """List tenant credentials."""
    with session_scope(queue_repo.session_factory) as session:
        stmt = (
            select(APICredentialModel)
            .where(APICredentialModel.tenant_id == principal.tenant_id)
            .order_by(APICredentialModel.created_at.desc())
        )
        creds = session.execute(stmt).scalars().all()

        return [
            CredentialSummaryResponse(
                credential_id=c.credential_id,
                tenant_id=c.tenant_id,
                name=c.name,
                role=c.role,
                key_prefix=c.key_prefix,
                is_active=c.is_active,
                is_dev=c.is_dev,
                created_at=c.created_at if c.created_at.tzinfo else c.created_at.replace(tzinfo=UTC),
                expires_at=(
                    c.expires_at.replace(tzinfo=UTC) if c.expires_at and not c.expires_at.tzinfo else c.expires_at
                ),
                last_used_at=(
                    c.last_used_at.replace(tzinfo=UTC)
                    if c.last_used_at and not c.last_used_at.tzinfo
                    else c.last_used_at
                ),
            )
            for c in creds
        ]


@router.delete(
    "/{credential_id}",
    response_model=CredentialRevokeResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke an API credential",
    description="Immediately revokes and deactivates a credential, blocking future authentication attempts.",
)
async def revoke_credential(
    credential_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.ADMIN))],
    queue_repo: Annotated[JobQueueRepository, Depends(get_queue_repo)],
    audit_logger: Annotated[SecurityAuditLogger, Depends(get_audit_logger)],
) -> CredentialRevokeResponse:
    """Revoke an API credential within tenant boundary."""
    now = datetime.now(UTC)

    with immediate_session_scope(queue_repo.session_factory) as session:
        cred = session.get(APICredentialModel, credential_id)
        if cred is None or cred.tenant_id != principal.tenant_id:
            raise APIError(
                status_code=status.HTTP_404_NOT_FOUND,
                title="Credential Not Found",
                detail=f"Credential '{credential_id}' not found.",
                problem_type="https://argus.dev/errors/credential-not-found",
            )

        cred.is_active = False
        cred.revoked_at = now

    audit_logger.log_event(
        event_type=SecurityAuditEventType.CREDENTIAL_REVOKED,
        action="revoke_credential",
        status="SUCCESS",
        tenant_id=principal.tenant_id,
        principal_id=principal.principal_id,
        resource_type="api_credential",
        resource_id=credential_id,
    )

    return CredentialRevokeResponse(
        credential_id=credential_id,
        is_active=False,
        revoked_at=now,
    )
