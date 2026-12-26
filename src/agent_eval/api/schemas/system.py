"""Pydantic schemas for health and readiness probes."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Lightweight process liveness response."""

    status: str = Field(default="ok", description="Process health status.")
    timestamp: datetime = Field(..., description="Server timestamp in UTC.")


class ReadyResponse(BaseModel):
    """Detailed dependency readiness verification response."""

    status: str = Field(default="ready", description="Application readiness status.")
    database: str = Field(..., description="Database connection and engine status.")
    schema_version: str = Field(..., description="Current database migration version.")
    timestamp: datetime = Field(..., description="Readiness check timestamp in UTC.")
