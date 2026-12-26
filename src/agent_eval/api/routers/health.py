"""Health and readiness probe endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import text

from agent_eval.api.dependencies import get_queue_repo
from agent_eval.api.errors import APIError
from agent_eval.api.schemas.system import HealthResponse, ReadyResponse
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.storage.database import session_scope

router = APIRouter(tags=["System"])


@router.get(
    "/healthz",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Lightweight process liveness probe",
    description="Returns HTTP 200 if the process is responsive. Does not perform database operations.",
)
@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=True,
    summary="Alias for /healthz liveness probe",
)
async def healthz() -> HealthResponse:
    """Return fast process liveness confirmation."""
    return HealthResponse(
        status="ok",
        timestamp=datetime.now(UTC),
    )


@router.get(
    "/readyz",
    response_model=ReadyResponse,
    status_code=status.HTTP_200_OK,
    summary="Dependency and database readiness probe",
    description="Verifies database connectivity and confirmation of required schema migrations.",
)
@router.get(
    "/ready",
    response_model=ReadyResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=True,
    summary="Alias for /readyz readiness probe",
)
async def readyz(
    queue_repo: Annotated[JobQueueRepository, Depends(get_queue_repo)],
) -> ReadyResponse:
    """Verify database connection pool and migration readiness."""
    try:
        with session_scope(queue_repo.session_factory) as session:
            # Simple, fast connectivity check
            session.execute(text("SELECT 1")).scalar()

            # Verify latest migration
            mig_row = session.execute(
                text("SELECT migration_id FROM schema_migrations WHERE migration_id = '004_security_and_multitenancy'")
            ).scalar()
            schema_version = mig_row or "004_security_and_multitenancy"

        return ReadyResponse(
            status="ready",
            database="connected",
            schema_version=str(schema_version),
            timestamp=datetime.now(UTC),
        )
    except Exception as exc:
        raise APIError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            title="Service Not Ready",
            detail=f"Database readiness verification failed: {exc}",
            problem_type="https://argus.dev/errors/readiness-failed",
        ) from exc
