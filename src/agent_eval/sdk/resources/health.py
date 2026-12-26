"""Health resource clients for checking system and database readiness."""

from __future__ import annotations

from agent_eval.api.schemas.system import HealthResponse, ReadyResponse
from agent_eval.sdk.resources.base import AsyncResource, SyncResource


class HealthResource(SyncResource):
    """Synchronous health check resource."""

    def check(self) -> HealthResponse:
        """Query lightweight liveness probe (/healthz)."""
        response = self._transport.request(
            method="GET",
            path="/healthz",
        )
        return HealthResponse.model_validate(response.json())

    def ready(self) -> ReadyResponse:
        """Query dependency and database readiness probe (/readyz)."""
        response = self._transport.request(
            method="GET",
            path="/readyz",
        )
        return ReadyResponse.model_validate(response.json())


class AsyncHealthResource(AsyncResource):
    """Asynchronous health check resource."""

    async def check(self) -> HealthResponse:
        """Asynchronously query lightweight liveness probe (/healthz)."""
        response = await self._transport.request(
            method="GET",
            path="/healthz",
        )
        return HealthResponse.model_validate(response.json())

    async def ready(self) -> ReadyResponse:
        """Asynchronously query dependency and database readiness probe (/readyz)."""
        response = await self._transport.request(
            method="GET",
            path="/readyz",
        )
        return ReadyResponse.model_validate(response.json())
