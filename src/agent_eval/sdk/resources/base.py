"""Base resource clients for synchronous and asynchronous operations."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent_eval.sdk.transport import AsyncTransport, SyncTransport


class SyncResource:
    """Base class for synchronous SDK resource clients."""

    def __init__(self, transport: SyncTransport) -> None:
        self._transport = transport


class AsyncResource:
    """Base class for asynchronous SDK resource clients."""

    def __init__(self, transport: AsyncTransport) -> None:
        self._transport = transport
