"""In-memory thread-safe rate limiter and resource throttle for ARGUS API."""

from __future__ import annotations

import threading
import time
from typing import ClassVar


class RateLimitExceededError(Exception):
    """Raised when an operation exceeds permitted request frequency."""

    def __init__(self, detail: str, retry_after_seconds: int) -> None:
        super().__init__(detail)
        self.detail = detail
        self.retry_after_seconds = retry_after_seconds


class RateLimiter:
    """Sliding-window in-memory rate limiter per tenant or client IP."""

    DEFAULT_LIMITS: ClassVar[dict[str, tuple[int, int]]] = {
        # bucket: (max_requests, window_seconds)
        "auth": (10, 60),               # 10 auth attempts per minute
        "evaluation_submit": (60, 60),  # 60 job submissions per minute
        "evaluation_read": (300, 60),   # 300 read requests per minute
        "artifact_download": (100, 60), # 100 artifact downloads per minute
    }

    def __init__(self, custom_limits: dict[str, tuple[int, int]] | None = None) -> None:
        self.limits = {**self.DEFAULT_LIMITS, **(custom_limits or {})}
        self._history: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, identity: str, bucket: str) -> None:
        """Verify if the request is permitted within the rate limit window.

        Raises:
            RateLimitExceededError: If the rate limit is exceeded.
        """
        max_requests, window_seconds = self.limits.get(bucket, (100, 60))
        key = f"{identity}:{bucket}"
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            timestamps = self._history.setdefault(key, [])
            # Prune expired entries
            valid_timestamps = [t for t in timestamps if t > cutoff]
            self._history[key] = valid_timestamps

            if len(valid_timestamps) >= max_requests:
                oldest = valid_timestamps[0]
                retry_after = max(1, int(window_seconds - (now - oldest)))
                raise RateLimitExceededError(
                    detail=f"Rate limit exceeded for action '{bucket}'. Limit: {max_requests} requests per {window_seconds}s.",
                    retry_after_seconds=retry_after,
                )

            valid_timestamps.append(now)

    def reset(self) -> None:
        """Reset all rate limiter tracking history (useful for test isolation)."""
        with self._lock:
            self._history.clear()


# Global singleton instance for application process
default_rate_limiter = RateLimiter()
