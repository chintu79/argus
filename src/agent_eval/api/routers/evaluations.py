"""Evaluations router for authenticated, tenant-isolated job submission, monitoring, results, and artifacts."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import FileResponse

from agent_eval.api.dependencies import (
    get_evaluation_service,
    get_rate_limiter,
    require_role,
)
from agent_eval.api.rate_limiting import RateLimiter
from agent_eval.api.schemas.common import PaginatedResponse
from agent_eval.api.schemas.evaluations import (
    EvaluationCancelResponse,
    EvaluationDetailResponse,
    EvaluationEvidenceResponse,
    EvaluationResultsResponse,
    EvaluationSubmitRequest,
    EvaluationSubmitResponse,
)
from agent_eval.api.services.evaluation_service import EvaluationService
from agent_eval.security.auth import AuthenticatedPrincipal, Role

router = APIRouter(prefix="/api/v1/evaluations", tags=["Evaluations"])


@router.post(
    "",
    response_model=EvaluationSubmitResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit evaluation task for asynchronous execution",
    description=(
        "Enqueues a durable evaluation job into the SQLite persistent queue scoped to the authenticated tenant. "
        "Requires DEVELOPER or ADMIN privilege."
    ),
)
async def submit_evaluation(
    request: EvaluationSubmitRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.DEVELOPER))],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> EvaluationSubmitResponse:
    """Submit a new evaluation job asynchronously."""
    rate_limiter.check(principal.tenant_id, "evaluation_submit")
    return service.submit_evaluation(request)


@router.get(
    "",
    response_model=PaginatedResponse[EvaluationDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="List evaluation jobs with filtering and pagination",
    description="Returns a paginated list of evaluation jobs strictly scoped to the authenticated tenant.",
)
async def list_evaluations(
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.READ_ONLY))],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    status_filter: Annotated[
        str | None,
        Query(
            alias="status",
            description="Filter jobs by lifecycle status (QUEUED, RUNNING, COMPLETED, FAILED, CANCELLED, TIMED_OUT).",
        ),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100, description="Page item limit.")] = 20,
    offset: Annotated[int, Query(ge=0, description="Page item offset.")] = 0,
    created_after: Annotated[
        datetime | None,
        Query(description="Filter jobs created at or after timestamp."),
    ] = None,
    created_before: Annotated[
        datetime | None,
        Query(description="Filter jobs created at or before timestamp."),
    ] = None,
) -> PaginatedResponse[EvaluationDetailResponse]:
    """List evaluation jobs for current tenant."""
    rate_limiter.check(principal.tenant_id, "evaluation_read")
    return service.list_evaluations(
        status=status_filter,
        limit=limit,
        offset=offset,
        created_after=created_after,
        created_before=created_before,
    )


@router.get(
    "/{job_id}",
    response_model=EvaluationDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve evaluation job details and status",
    description="Returns lifecycle metadata for a tenant job. Returns 404 if not found or owned by another tenant.",
)
async def get_evaluation(
    job_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.READ_ONLY))],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> EvaluationDetailResponse:
    """Get single evaluation job status."""
    rate_limiter.check(principal.tenant_id, "evaluation_read")
    return service.get_evaluation(job_id)


@router.post(
    "/{job_id}/cancel",
    response_model=EvaluationCancelResponse,
    status_code=status.HTTP_200_OK,
    summary="Request cooperative evaluation cancellation",
    description="Initiates cooperative cancellation within tenant boundary. Requires DEVELOPER or ADMIN privilege.",
)
async def cancel_evaluation(
    job_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.DEVELOPER))],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> EvaluationCancelResponse:
    """Request job cancellation."""
    return service.cancel_evaluation(job_id)


@router.get(
    "/{job_id}/results",
    response_model=EvaluationResultsResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve completed evaluation results",
    description="Returns execution summary and findings for completed jobs. Returns 409 if incomplete.",
)
async def get_evaluation_results(
    job_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.READ_ONLY))],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> EvaluationResultsResponse:
    """Retrieve evaluation results."""
    rate_limiter.check(principal.tenant_id, "evaluation_read")
    return service.get_evaluation_results(job_id)


@router.get(
    "/{job_id}/evidence",
    response_model=EvaluationEvidenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve evidence metadata and reproducibility reference",
    description="Returns invariant violation evidence and sanitized reproduction commands without exposing server paths.",
)
async def get_evaluation_evidence(
    job_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.READ_ONLY))],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> EvaluationEvidenceResponse:
    """Retrieve evaluation evidence."""
    rate_limiter.check(principal.tenant_id, "evaluation_read")
    return service.get_evaluation_evidence(job_id)


@router.get(
    "/{job_id}/artifacts/{artifact_name}",
    response_class=FileResponse,
    status_code=status.HTTP_200_OK,
    summary="Download protected evaluation artifact file",
    description=(
        "Safely streams an evaluation artifact file. Validates tenant ownership, path jail containment, "
        "and file extension whitelist. Prevents path traversal and symlink escapes."
    ),
)
async def get_evaluation_artifact(
    job_id: str,
    artifact_name: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_role(Role.READ_ONLY))],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> FileResponse:
    """Stream protected artifact file."""
    rate_limiter.check(principal.tenant_id, "artifact_download")
    resolved_path, media_type = service.get_artifact(job_id=job_id, artifact_name=artifact_name)
    return FileResponse(
        path=str(resolved_path),
        media_type=media_type,
        filename=resolved_path.name,
    )
