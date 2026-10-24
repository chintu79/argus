"""Lightweight schema migration and version tracking for ARGUS persistence.

Ensures backward-compatible schema evolutions across SQLite and enterprise
relational backends (PostgreSQL, MySQL).
"""

from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import Engine, text


def initialize_migration_table(engine: Engine) -> None:
    """Create the schema_migrations tracking table if it does not exist."""
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    migration_id VARCHAR(128) PRIMARY KEY,
                    applied_at TIMESTAMP NOT NULL,
                    description VARCHAR(255) NOT NULL,
                    checksum VARCHAR(64) DEFAULT ''
                );
                """
            )
        )


def is_migration_applied(engine: Engine, migration_id: str) -> bool:
    """Check if a specific migration has already been applied."""
    initialize_migration_table(engine)
    with engine.connect() as conn:
        res = conn.execute(
            text("SELECT 1 FROM schema_migrations WHERE migration_id = :mid"),
            {"mid": migration_id},
        )
        return res.scalar() is not None


def record_migration(
    engine: Engine,
    migration_id: str,
    description: str,
    checksum: str = "",
) -> None:
    """Record an applied migration in the migration ledger."""
    initialize_migration_table(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO schema_migrations (migration_id, applied_at, description, checksum)
                VALUES (:mid, :applied_at, :desc, :chk)
                """
            ),
            {
                "mid": migration_id,
                "applied_at": datetime.datetime.now(datetime.UTC),
                "desc": description,
                "chk": checksum,
            },
        )


def get_applied_migrations(engine: Engine) -> list[dict[str, Any]]:
    """Return all recorded migrations ordered by application time."""
    initialize_migration_table(engine)
    with engine.connect() as conn:
        res = conn.execute(
            text("SELECT migration_id, applied_at, description, checksum FROM schema_migrations ORDER BY applied_at ASC")
        )
        return [
            {
                "migration_id": row[0],
                "applied_at": str(row[1]),
                "description": row[2],
                "checksum": row[3],
            }
            for row in res.fetchall()
        ]
