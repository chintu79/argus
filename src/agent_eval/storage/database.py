"""Database engine and session management for enterprise and SQLite storage.

Provides connection pooling, transaction retry handling under concurrent write contention,
multi-tenant data validation, and backward-compatible schema management for both SQLite
and enterprise backends (PostgreSQL, MySQL).
"""

from __future__ import annotations

import functools
import os
import random
import sqlite3
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, TypeVar

from sqlalchemy import (
    Engine,
    create_engine,
    event,
    inspect,
    pool,
)
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import (
    Query,
    Session,
    declarative_base,
    sessionmaker,
)

from agent_eval.storage.migration import (
    initialize_migration_table,
    is_migration_applied,
    record_migration,
)

# SQLAlchemy base for persistence models
Base = declarative_base()

# Engine configuration defaults
_DEFAULT_SQLITE_PATH = "sqlite:///./data/instance/database.sqlite"
_IN_MEMORY_SQLITE = "sqlite:///:memory:"

F = TypeVar("F", bound=Callable[..., Any])


@dataclass
class DatabaseConfig:
    """Enterprise database connection pool and operational configuration."""

    database_url: str = _DEFAULT_SQLITE_PATH
    pool_size: int = 5
    max_overflow: int = 10
    pool_timeout: float = 30.0
    pool_recycle: int = 3600
    pool_pre_ping: bool = True
    echo: bool = False
    isolation_level: str | None = None
    max_retries: int = 3
    retry_backoff_factor: float = 0.05

    def is_sqlite(self) -> bool:
        """Check if database dialect is SQLite."""
        return self.database_url.startswith("sqlite")

    def is_in_memory(self) -> bool:
        """Check if database is an in-memory SQLite database."""
        return (
            self.database_url == _IN_MEMORY_SQLITE
            or self.database_url == "sqlite://"
            or ":memory:" in self.database_url
        )


def create_engine_func(
    config_or_url: DatabaseConfig | str = _DEFAULT_SQLITE_PATH,
    echo: bool = False,
    **kwargs: Any,
) -> Engine:
    """Create a SQLAlchemy engine with connection pooling and dialect-specific optimizations.

    Supports SQLite with WAL mode and foreign-key enforcement, and enterprise
    relational backends (PostgreSQL, MySQL) with QueuePool connection pooling.
    """
    if isinstance(config_or_url, str):
        config = DatabaseConfig(
            database_url=config_or_url,
            echo=echo or kwargs.get("echo", False),
            pool_size=kwargs.get("pool_size", 5),
            max_overflow=kwargs.get("max_overflow", 10),
            pool_timeout=kwargs.get("pool_timeout", 30.0),
            pool_recycle=kwargs.get("pool_recycle", 3600),
            pool_pre_ping=kwargs.get("pool_pre_ping", True),
            isolation_level=kwargs.get("isolation_level", None),
            max_retries=kwargs.get("max_retries", 3),
            retry_backoff_factor=kwargs.get("retry_backoff_factor", 0.05),
        )
    else:
        config = config_or_url
        if echo:
            config.echo = True

    engine_kwargs: dict[str, Any] = {
        "echo": config.echo,
    }

    if config.isolation_level is not None:
        engine_kwargs["isolation_level"] = config.isolation_level

    if config.is_sqlite():
        if config.is_in_memory():
            engine_kwargs["poolclass"] = pool.StaticPool
            engine_kwargs["connect_args"] = {"check_same_thread": False}
        else:
            # File-based SQLite: configure QueuePool and concurrency timeout
            engine_kwargs["poolclass"] = pool.QueuePool
            engine_kwargs["pool_size"] = config.pool_size
            engine_kwargs["max_overflow"] = config.max_overflow
            engine_kwargs["pool_timeout"] = config.pool_timeout
            engine_kwargs["pool_pre_ping"] = config.pool_pre_ping
            engine_kwargs["connect_args"] = {
                "check_same_thread": False,
                "timeout": config.pool_timeout,
            }
    else:
        # Enterprise backend: PostgreSQL / MySQL
        engine_kwargs["poolclass"] = pool.QueuePool
        engine_kwargs["pool_size"] = config.pool_size
        engine_kwargs["max_overflow"] = config.max_overflow
        engine_kwargs["pool_timeout"] = config.pool_timeout
        engine_kwargs["pool_recycle"] = config.pool_recycle
        engine_kwargs["pool_pre_ping"] = config.pool_pre_ping

    engine = create_engine(config.database_url, **engine_kwargs)

    # SQLite dialect pragma hooks: Foreign keys and WAL journal mode
    if config.is_sqlite():
        is_mem = config.is_in_memory()

        @event.listens_for(engine, "connect")
        def configure_sqlite_connection(dbapi_connection: Any, connection_record: Any) -> None:
            if isinstance(dbapi_connection, sqlite3.Connection):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                if not is_mem:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
                    cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()

    return engine


def create_session_factory(
    engine: Engine,
) -> sessionmaker:
    """Create a session factory bound to the given engine."""
    return sessionmaker(bind=engine, expire_on_commit=False)


def create_session(
    session_factory: sessionmaker,
) -> Session:
    """Create a new session from the factory."""
    return session_factory()


@contextmanager
def session_scope(
    session_factory: sessionmaker,
    tenant_id: str | None = None,
) -> Generator[Session, None, None]:
    """Provide a transactional scope around a series of operations.

    Commits on successful completion, rollbacks on error, and ensures the session is closed.
    """
    session = create_session(session_factory)
    if tenant_id:
        session.info["tenant_id"] = tenant_id
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def with_db_retry(
    max_retries: int = 3,
    backoff_factor: float = 0.05,
    retryable_exceptions: tuple[type[Exception], ...] = (OperationalError, DBAPIError),
) -> Callable[[F], F]:
    """Decorator to retry transactional database operations upon transient lock contention or deadlock."""

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            retries = 0
            while True:
                try:
                    return func(*args, **kwargs)
                except retryable_exceptions as exc:
                    retries += 1
                    err_msg = str(exc).lower()
                    is_lock_error = (
                        "locked" in err_msg
                        or "busy" in err_msg
                        or "deadlock" in err_msg
                        or "could not obtain lock" in err_msg
                    )
                    if retries > max_retries or not is_lock_error:
                        raise
                    # Exponential backoff with small random jitter to avoid thundering herd
                    sleep_time = (backoff_factor * (2 ** (retries - 1))) + random.uniform(0.005, 0.02)
                    time.sleep(sleep_time)

        return wrapper  # type: ignore[return-value]

    return decorator


def validate_tenant_access(model_instance: Any, expected_tenant_id: str | None) -> bool:
    """Verify that a model instance belongs to the expected tenant.

    If expected_tenant_id is None, access is unrestricted.
    """
    if expected_tenant_id is None:
        return True

    # Check direct tenant_id attribute
    if hasattr(model_instance, "tenant_id"):
        return model_instance.tenant_id == expected_tenant_id

    # Check metadata dict for tenant_id
    metadata = getattr(model_instance, "metadata_", None) or getattr(model_instance, "metadata", None)
    if isinstance(metadata, dict) and "tenant_id" in metadata:
        return metadata["tenant_id"] == expected_tenant_id

    return False


def filter_by_tenant(query: Query[Any], model_class: Any, tenant_id: str | None) -> Query[Any]:
    """Apply a tenant filter to a query if tenant_id is provided and model supports it."""
    if tenant_id is None:
        return query

    if hasattr(model_class, "tenant_id"):
        return query.filter(model_class.tenant_id == tenant_id)

    return query


def get_sqlite_path(database_url: str) -> str:
    """Extract the file path from a SQLite URL."""
    if database_url.startswith("sqlite:///"):
        return database_url.replace("sqlite:///", "")
    elif database_url == "sqlite:///:memory:" or database_url == "sqlite://":
        return ":memory:"
    return database_url


def database_exists(database_url: str) -> bool:
    """Check if a database exists and is reachable.

    For SQLite: checks file existence.
    For PostgreSQL/MySQL: checks if the server is accessible.
    """
    if database_url.startswith("sqlite"):
        path = get_sqlite_path(database_url)
        return path == ":memory:" or os.path.exists(path)

    # For network RDBMS, test connectivity
    try:
        test_engine = create_engine(database_url, poolclass=pool.NullPool)
        with test_engine.connect():
            pass
        return True
    except Exception:
        return False


def check_schema_compatibility(engine: Engine) -> dict[str, Any]:
    """Inspect tables and report database compatibility."""
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    has_migrations = "schema_migrations" in tables
    return {
        "engine_dialect": engine.dialect.name,
        "table_count": len(tables),
        "tables": sorted(tables),
        "has_migrations": has_migrations,
        "is_compatible": True,
    }


def initialize_database(
    engine: Engine,
    metadata: Any | None = None,
) -> None:
    """Create all tables defined on metadata and initialize migration ledger."""
    if metadata is None:
        metadata = Base.metadata
    metadata.create_all(engine)
    initialize_migration_table(engine)
    if not is_migration_applied(engine, "001_initial_schema"):
        record_migration(
            engine,
            migration_id="001_initial_schema",
            description="Initial ARGUS schema setup with experiments, agents, and budgets",
        )
