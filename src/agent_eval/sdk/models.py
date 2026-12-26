"""Public typed models for the ARGUS Developer SDK.

Exposes Pydantic v2 data models matching the ARGUS OpenAPI specification
and provides developer-friendly convenience helpers.
"""

from __future__ import annotations

from agent_eval.api.schemas.auth import (
    CredentialCreateRequest,
    CredentialCreateResponse,
    CredentialRevokeResponse,
    CredentialSummaryResponse,
)
from agent_eval.api.schemas.common import (
    PaginatedResponse,
    PaginationParams,
    ProblemDetail,
)
from agent_eval.api.schemas.evaluations import (
    AgentConfigRequest,
    AgentType,
    EvaluationCancelResponse,
    EvaluationConfigRequest,
    EvaluationDetailResponse,
    EvaluationEvidenceResponse,
    EvaluationResultsResponse,
    EvaluationSubmitRequest,
    EvaluationSubmitResponse,
)
from agent_eval.api.schemas.system import (
    HealthResponse,
    ReadyResponse,
)
from agent_eval.queue.models import JobStatus


# Enhanced EvaluationJob model with convenience lifecycle properties
class EvaluationJob(EvaluationDetailResponse):
    """Developer-friendly view of an evaluation job with lifecycle state properties."""

    @property
    def is_terminal(self) -> bool:
        """Return True if job is in a final, immutable lifecycle state."""
        return self.status in ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT")

    @property
    def is_running(self) -> bool:
        """Return True if worker is currently executing the job."""
        return self.status == "RUNNING"

    @property
    def is_queued(self) -> bool:
        """Return True if job is awaiting worker claim."""
        return self.status == "QUEUED"

    @property
    def is_completed(self) -> bool:
        """Return True if evaluation finished successfully."""
        return self.status == "COMPLETED"

    @property
    def is_failed(self) -> bool:
        """Return True if evaluation encountered an unrecoverable failure."""
        return self.status == "FAILED"

    @property
    def is_cancelled(self) -> bool:
        """Return True if evaluation was cooperatively cancelled."""
        return self.status == "CANCELLED"

    @property
    def is_timed_out(self) -> bool:
        """Return True if evaluation exceeded server lease retry budget."""
        return self.status == "TIMED_OUT"


__all__ = [
    "AgentConfigRequest",
    "AgentType",
    "CredentialCreateRequest",
    "CredentialCreateResponse",
    "CredentialRevokeResponse",
    "CredentialSummaryResponse",
    "EvaluationCancelResponse",
    "EvaluationConfigRequest",
    "EvaluationDetailResponse",
    "EvaluationEvidenceResponse",
    "EvaluationJob",
    "EvaluationResultsResponse",
    "EvaluationSubmitRequest",
    "EvaluationSubmitResponse",
    "HealthResponse",
    "JobStatus",
    "PaginatedResponse",
    "PaginationParams",
    "ProblemDetail",
    "ReadyResponse",
]
