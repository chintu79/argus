"""Exception hierarchy for asynchronous job queue and state engine."""

from __future__ import annotations


class JobQueueError(Exception):
    """Base exception for all job queue and state engine errors."""


class JobNotFoundError(JobQueueError):
    """Raised when an operation references a non-existent job ID."""


class InvalidStateTransitionError(JobQueueError):
    """Raised when attempting an illegal lifecycle state transition."""


class StaleWorkerError(JobQueueError):
    """Raised when a worker attempts an operation with an expired lease or obsolete fencing token."""


class IdempotencyConflictError(JobQueueError):
    """Raised when an idempotency key is reused with conflicting configuration."""


class InvalidJobConfigError(JobQueueError):
    """Raised when an evaluation job configuration is malformed or invalid."""


class CancellationNotRequestedError(JobQueueError):
    """Raised when a worker attempts to acknowledge cancellation without a prior request."""
