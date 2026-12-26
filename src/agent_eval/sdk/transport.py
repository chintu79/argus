"""HTTP Transport layer for synchronous and asynchronous ARGUS SDK clients.

Handles authentication header injection, secret masking, connection pooling,
bounded exponential backoff retries, and RFC 7807 problem detail error translation.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any, Self

import httpx

from agent_eval.sdk.errors import (
    APITimeoutError,
    error_from_response,
)

logger = logging.getLogger("agent_eval.sdk.transport")

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
INITIAL_BACKOFF_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 8.0
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}


def _mask_key(key: str | None) -> str:
    """Mask key for safe representation in logs and string outputs."""
    if not key:
        return "None"
    if len(key) <= 12:
        return "***"
    return f"{key[:10]}...{key[-3:]}"


class SyncTransport:
    """Synchronous HTTP transport wrapping httpx.Client with retry and error translation."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        use_x_api_key: bool = False,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        app: Any = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.use_x_api_key = use_x_api_key
        self.timeout = timeout
        self.max_retries = max(0, max_retries)

        headers = {
            "User-Agent": "argus-python-sdk/0.1.0",
            "Accept": "application/json",
        }
        if api_key:
            if use_x_api_key:
                headers["X-API-Key"] = api_key
            else:
                headers["Authorization"] = f"Bearer {api_key}"

        if app is not None:
            # In-memory TestClient transport for direct FastAPI integration testing
            from fastapi.testclient import TestClient

            self._client = TestClient(
                app=app,
                base_url=self.base_url,
                headers=headers,
            )
        else:
            self._client = httpx.Client(
                base_url=self.base_url,
                headers=headers,
                timeout=timeout,
            )

    def __repr__(self) -> str:
        return (
            f"SyncTransport(base_url={self.base_url!r}, "
            f"api_key={_mask_key(self.api_key)!r}, "
            f"timeout={self.timeout}, max_retries={self.max_retries})"
        )

    def close(self) -> None:
        """Close the underlying HTTP client session."""
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> httpx.Response:
        """Execute an HTTP request with bounded exponential backoff retries."""
        req_headers = dict(headers or {})
        if idempotency_key:
            req_headers["Idempotency-Key"] = idempotency_key

        is_safe_method = method.upper() in ("GET", "HEAD", "OPTIONS")
        is_idempotent = is_safe_method or (idempotency_key is not None)

        attempt = 0
        while True:
            try:
                response = self._client.request(
                    method=method,
                    url=path,
                    params=params,
                    json=json,
                    headers=req_headers,
                )

                if response.status_code < 400:
                    return response

                # Non-retryable client errors (except 429)
                if response.status_code not in RETRYABLE_STATUS_CODES:
                    self._raise_error(response)

                # Retryable status codes
                if attempt >= self.max_retries:
                    self._raise_error(response)

                if not is_idempotent and response.status_code != 429:
                    # Non-idempotent unsafe operation should not be retried on 5xx
                    self._raise_error(response)

                sleep_time = self._calculate_backoff(attempt, response)
                logger.warning(
                    "Request %s %s received status %d. Retrying in %.2fs (attempt %d/%d)...",
                    method,
                    path,
                    response.status_code,
                    sleep_time,
                    attempt + 1,
                    self.max_retries,
                )
                time.sleep(sleep_time)
                attempt += 1

            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout) as exc:
                if attempt >= self.max_retries or (not is_idempotent and not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))):
                    raise APITimeoutError(504, "Connection Error", f"Network connection failed: {exc}") from exc

                sleep_time = self._calculate_backoff(attempt, None)
                logger.warning(
                    "Network error (%s) on %s %s. Retrying in %.2fs (attempt %d/%d)...",
                    type(exc).__name__,
                    method,
                    path,
                    sleep_time,
                    attempt + 1,
                    self.max_retries,
                )
                time.sleep(sleep_time)
                attempt += 1

    def _calculate_backoff(self, attempt: int, response: httpx.Response | None) -> float:
        """Compute sleep duration honoring Retry-After or applying exponential backoff."""
        if response is not None and "retry-after" in response.headers:
            try:
                return float(response.headers["retry-after"])
            except (ValueError, TypeError):
                pass

        backoff = min(MAX_BACKOFF_SECONDS, INITIAL_BACKOFF_SECONDS * (2**attempt))
        jitter = random.uniform(0.0, 0.1 * backoff)
        return backoff + jitter

    def _raise_error(self, response: httpx.Response) -> None:
        """Parse RFC 7807 Problem Details and raise corresponding SDK exception."""
        body: dict[str, Any] | None = None
        try:
            body = response.json()
        except Exception:
            body = {"detail": response.text}

        raise error_from_response(
            status_code=response.status_code,
            body=body,
            headers=dict(response.headers),
        )


class AsyncTransport:
    """Asynchronous HTTP transport wrapping httpx.AsyncClient with retry and error translation."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        use_x_api_key: bool = False,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        app: Any = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.use_x_api_key = use_x_api_key
        self.timeout = timeout
        self.max_retries = max(0, max_retries)

        headers = {
            "User-Agent": "argus-python-sdk/0.1.0",
            "Accept": "application/json",
        }
        if api_key:
            if use_x_api_key:
                headers["X-API-Key"] = api_key
            else:
                headers["Authorization"] = f"Bearer {api_key}"

        if app is not None:
            transport = httpx.ASGITransport(app=app)
            self._client = httpx.AsyncClient(
                transport=transport,
                base_url=self.base_url,
                headers=headers,
                timeout=timeout,
            )
        else:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=timeout,
            )

    def __repr__(self) -> str:
        return (
            f"AsyncTransport(base_url={self.base_url!r}, "
            f"api_key={_mask_key(self.api_key)!r}, "
            f"timeout={self.timeout}, max_retries={self.max_retries})"
        )

    async def aclose(self) -> None:
        """Close the underlying async HTTP client session."""
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> httpx.Response:
        """Execute an asynchronous HTTP request with bounded exponential backoff retries."""
        req_headers = dict(headers or {})
        if idempotency_key:
            req_headers["Idempotency-Key"] = idempotency_key

        is_safe_method = method.upper() in ("GET", "HEAD", "OPTIONS")
        is_idempotent = is_safe_method or (idempotency_key is not None)

        attempt = 0
        while True:
            try:
                response = await self._client.request(
                    method=method,
                    url=path,
                    params=params,
                    json=json,
                    headers=req_headers,
                )

                if response.status_code < 400:
                    return response

                if response.status_code not in RETRYABLE_STATUS_CODES:
                    self._raise_error(response)

                if attempt >= self.max_retries:
                    self._raise_error(response)

                if not is_idempotent and response.status_code != 429:
                    self._raise_error(response)

                sleep_time = self._calculate_backoff(attempt, response)
                logger.warning(
                    "Async request %s %s received status %d. Retrying in %.2fs (attempt %d/%d)...",
                    method,
                    path,
                    response.status_code,
                    sleep_time,
                    attempt + 1,
                    self.max_retries,
                )
                await asyncio.sleep(sleep_time)
                attempt += 1

            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout) as exc:
                if attempt >= self.max_retries or (not is_idempotent and not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))):
                    raise APITimeoutError(504, "Connection Error", f"Network connection failed: {exc}") from exc

                sleep_time = self._calculate_backoff(attempt, None)
                logger.warning(
                    "Async network error (%s) on %s %s. Retrying in %.2fs (attempt %d/%d)...",
                    type(exc).__name__,
                    method,
                    path,
                    sleep_time,
                    attempt + 1,
                    self.max_retries,
                )
                await asyncio.sleep(sleep_time)
                attempt += 1

    def _calculate_backoff(self, attempt: int, response: httpx.Response | None) -> float:
        if response is not None and "retry-after" in response.headers:
            try:
                return float(response.headers["retry-after"])
            except (ValueError, TypeError):
                pass

        backoff = min(MAX_BACKOFF_SECONDS, INITIAL_BACKOFF_SECONDS * (2**attempt))
        jitter = random.uniform(0.0, 0.1 * backoff)
        return backoff + jitter

    def _raise_error(self, response: httpx.Response) -> None:
        body: dict[str, Any] | None = None
        try:
            body = response.json()
        except Exception:
            body = {"detail": response.text}

        raise error_from_response(
            status_code=response.status_code,
            body=body,
            headers=dict(response.headers),
        )
