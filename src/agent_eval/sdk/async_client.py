"""Top-level asynchronous client for ARGUS Developer Integration."""

from __future__ import annotations

import os
from typing import Any, Self

from agent_eval.sdk.resources.credentials import AsyncCredentialsResource
from agent_eval.sdk.resources.evaluations import AsyncEvaluationsResource
from agent_eval.sdk.resources.health import AsyncHealthResource
from agent_eval.sdk.transport import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT,
    AsyncTransport,
    _mask_key,
)

DEFAULT_BASE_URL = "http://127.0.0.1:8000"


class AsyncArgusClient:
    """Asynchronous developer client for interacting with the ARGUS AI evaluation platform.

    Uses non-blocking httpx.AsyncClient transports with automatic retry and error translation.
    Supports environment variable fallbacks (ARGUS_API_URL, ARGUS_API_KEY).
    """

    def __init__(
        self,
        base_url: str | None = None,
        *,
        api_key: str | None = None,
        use_x_api_key: bool = False,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        app: Any = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("ARGUS_API_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key or os.environ.get("ARGUS_API_KEY")
        self.use_x_api_key = use_x_api_key
        self.timeout = timeout
        self.max_retries = max_retries

        self._transport = AsyncTransport(
            base_url=self.base_url,
            api_key=self.api_key,
            use_x_api_key=use_x_api_key,
            timeout=timeout,
            max_retries=max_retries,
            app=app,
        )

        self.evaluations = AsyncEvaluationsResource(self._transport)
        self.credentials = AsyncCredentialsResource(self._transport)
        self.health = AsyncHealthResource(self._transport)

    def __repr__(self) -> str:
        return (
            f"AsyncArgusClient(base_url={self.base_url!r}, "
            f"api_key={_mask_key(self.api_key)!r}, "
            f"timeout={self.timeout}, max_retries={self.max_retries})"
        )

    async def aclose(self) -> None:
        """Close the underlying async HTTP transport session."""
        await self._transport.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()
