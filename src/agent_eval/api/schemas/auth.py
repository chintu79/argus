"""Pydantic schemas for API credential provisioning, rotation, and revocation."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from agent_eval.security.auth import Role


class CredentialCreateRequest(BaseModel):
    """Payload to create a new API credential."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Friendly name for identifying credential purpose.",
    )
    role: Role = Field(
        default=Role.DEVELOPER,
        description="RBAC privilege role assigned to this credential (ADMIN, DEVELOPER, READ_ONLY).",
    )
    is_dev: bool = Field(
        default=False,
        description="Explicit flag designating credential as development-only.",
    )
    expires_in_days: int | None = Field(
        default=None,
        ge=1,
        le=365,
        description="Optional duration in days until credential expiration.",
    )


class CredentialCreateResponse(BaseModel):
    """Response returned upon credential generation. Displays raw API key only once."""

    credential_id: str = Field(..., description="Unique credential identifier.")
    tenant_id: str = Field(..., description="Owning tenant identifier.")
    name: str = Field(..., description="Friendly credential label.")
    role: str = Field(..., description="Assigned role.")
    key_prefix: str = Field(..., description="Public prefix for identification.")
    raw_api_key: str = Field(
        ...,
        description="High-entropy raw API secret. DISPLAYED ONLY ONCE. Not recoverable if lost.",
    )
    created_at: datetime = Field(..., description="Creation timestamp in UTC.")
    expires_at: datetime | None = Field(default=None, description="Expiration timestamp in UTC if configured.")


class CredentialSummaryResponse(BaseModel):
    """Public summary of credential metadata without secret material."""

    credential_id: str = Field(..., description="Unique credential identifier.")
    tenant_id: str = Field(..., description="Owning tenant identifier.")
    name: str = Field(..., description="Friendly credential label.")
    role: str = Field(..., description="Assigned role.")
    key_prefix: str = Field(..., description="Public key prefix.")
    is_active: bool = Field(..., description="Whether credential is valid and usable.")
    is_dev: bool = Field(..., description="Development-only marker.")
    created_at: datetime = Field(..., description="Creation timestamp in UTC.")
    expires_at: datetime | None = Field(default=None, description="Expiration timestamp in UTC.")
    last_used_at: datetime | None = Field(default=None, description="Last authenticated use timestamp in UTC.")


class CredentialRevokeResponse(BaseModel):
    """Response returned when an API credential is revoked."""

    credential_id: str = Field(..., description="Target credential identifier.")
    is_active: bool = Field(default=False, description="Status confirming deactivation.")
    revoked_at: datetime = Field(..., description="Timestamp of revocation.")
    message: str = Field(default="Credential successfully revoked and deactivated.")
