"""Credentials resource clients for tenant API key management (requires ADMIN privilege)."""

from __future__ import annotations

from agent_eval.api.schemas.auth import (
    CredentialCreateResponse,
    CredentialRevokeResponse,
    CredentialSummaryResponse,
)
from agent_eval.sdk.resources.base import AsyncResource, SyncResource


class CredentialsResource(SyncResource):
    """Synchronous credentials management resource (requires ADMIN role)."""

    def create(
        self,
        name: str,
        role: str = "DEVELOPER",
        expires_in_days: int | None = None,
    ) -> CredentialCreateResponse:
        """Provision a new API key credential for the tenant.

        Note: The raw API key is returned exactly once in the response.
        """
        payload = {
            "name": name,
            "role": role,
            "expires_in_days": expires_in_days,
        }
        response = self._transport.request(
            method="POST",
            path="/api/v1/credentials",
            json=payload,
        )
        return CredentialCreateResponse.model_validate(response.json())

    def list(self) -> list[CredentialSummaryResponse]:
        """List active and historical credentials for the authenticated tenant."""
        response = self._transport.request(
            method="GET",
            path="/api/v1/credentials",
        )
        data = response.json()
        return [CredentialSummaryResponse.model_validate(item) for item in data]

    def revoke(self, credential_id: str) -> CredentialRevokeResponse:
        """Revoke an existing API credential immediately."""
        response = self._transport.request(
            method="DELETE",
            path=f"/api/v1/credentials/{credential_id}",
        )
        return CredentialRevokeResponse.model_validate(response.json())


class AsyncCredentialsResource(AsyncResource):
    """Asynchronous credentials management resource (requires ADMIN role)."""

    async def create(
        self,
        name: str,
        role: str = "DEVELOPER",
        expires_in_days: int | None = None,
    ) -> CredentialCreateResponse:
        """Asynchronously provision a new API key credential."""
        payload = {
            "name": name,
            "role": role,
            "expires_in_days": expires_in_days,
        }
        response = await self._transport.request(
            method="POST",
            path="/api/v1/credentials",
            json=payload,
        )
        return CredentialCreateResponse.model_validate(response.json())

    async def list(self) -> list[CredentialSummaryResponse]:
        """Asynchronously list active credentials for the authenticated tenant."""
        response = await self._transport.request(
            method="GET",
            path="/api/v1/credentials",
        )
        data = response.json()
        return [CredentialSummaryResponse.model_validate(item) for item in data]

    async def revoke(self, credential_id: str) -> CredentialRevokeResponse:
        """Asynchronously revoke an existing API credential."""
        response = await self._transport.request(
            method="DELETE",
            path=f"/api/v1/credentials/{credential_id}",
        )
        return CredentialRevokeResponse.model_validate(response.json())
