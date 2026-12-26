"""Configuration settings for the ARGUS FastAPI service tier."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class APISettings:
    """Configuration settings for the ARGUS REST API service.

    Enforces loopback-only binding by default for security, prevents
    unauthenticated public exposure, and limits request payload sizes.
    """

    host: str = "127.0.0.1"
    port: int = 8000
    database_url: str = "sqlite:///./data/instance/database.sqlite"
    max_request_payload_bytes: int = 1_048_576  # 1 MB max payload
    cors_origins: list[str] = field(
        default_factory=lambda: ["http://127.0.0.1", "http://localhost"]
    )
    title: str = "ARGUS Evaluation Service API"
    version: str = "1.0.0"
    description: str = (
        "Versioned REST API for asynchronous AI agent security evaluations and job orchestration."
    )
    docs_url: str | None = "/docs"
    redoc_url: str | None = "/redoc"
    openapi_url: str | None = "/openapi.json"

    @classmethod
    def from_env(cls) -> APISettings:
        """Create APISettings populated from environment variables with safe defaults."""
        host = os.getenv("ARGUS_API_HOST", "127.0.0.1")
        # Explicit guard against default 0.0.0.0 exposure
        if host in ("0.0.0.0", "::"):
            # If explicitly requested via ARGUS_ALLOW_INSECURE_BIND, allow it, otherwise reject/fallback
            allow_insecure = os.getenv("ARGUS_ALLOW_INSECURE_BIND", "false").lower() in ("true", "1")
            if not allow_insecure:
                host = "127.0.0.1"

        port = int(os.getenv("ARGUS_API_PORT", "8000"))
        database_url = os.getenv("ARGUS_DATABASE_URL", "sqlite:///./data/instance/database.sqlite")
        max_bytes = int(os.getenv("ARGUS_MAX_REQUEST_BYTES", str(1_048_576)))
        raw_cors = os.getenv("ARGUS_CORS_ORIGINS", "")
        if raw_cors:
            cors_origins = [o.strip() for o in raw_cors.split(",") if o.strip()]
        else:
            cors_origins = ["http://127.0.0.1", "http://localhost"]

        return cls(
            host=host,
            port=port,
            database_url=database_url,
            max_request_payload_bytes=max_bytes,
            cors_origins=cors_origins,
        )
