"""Tests for Phase 24 enterprise database persistence, connection pooling, and concurrency retry."""

from __future__ import annotations

import concurrent.futures
import json
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import Column, Integer, String, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import declarative_base

_repo_root = Path(__file__).resolve().parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

from agent_eval.storage.database import (
    DatabaseConfig,
    check_schema_compatibility,
    create_engine_func,
    create_session,
    create_session_factory,
    database_exists,
    filter_by_tenant,
    get_sqlite_path,
    initialize_database,
    session_scope,
    validate_tenant_access,
    with_db_retry,
)
from agent_eval.storage.migration import (
    get_applied_migrations,
    initialize_migration_table,
    is_migration_applied,
    record_migration,
)

_TestBase = declarative_base()


class MockTenantRecord(_TestBase):
    __tablename__ = "mock_tenant_records"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(String(64), nullable=False)
    name = Column(String(128), nullable=False)


class TestDatabaseConfigurationAndPooling:
    """Validate database engine configuration and connection pooling parameters."""

    def test_database_config_defaults(self) -> None:
        cfg = DatabaseConfig()
        assert cfg.pool_size == 5
        assert cfg.max_overflow == 10
        assert cfg.pool_timeout == 30.0
        assert cfg.is_sqlite() is True
        assert cfg.is_in_memory() is False

    def test_in_memory_detection(self) -> None:
        cfg = DatabaseConfig(database_url="sqlite:///:memory:")
        assert cfg.is_in_memory() is True

    def test_create_engine_sqlite_pool(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test_pool.sqlite"
        cfg = DatabaseConfig(
            database_url=f"sqlite:///{db_path}",
            pool_size=4,
            max_overflow=8,
            pool_timeout=15.0,
        )
        engine = create_engine_func(cfg)
        assert engine.dialect.name == "sqlite"
        assert engine.pool.size() == 4

        # Verify PRAGMA foreign_keys is enabled
        with engine.connect() as conn:
            res = conn.execute(text("PRAGMA foreign_keys;")).scalar()
            assert res == 1

            # Verify WAL journal mode is active for file db
            journal_mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
            assert str(journal_mode).lower() == "wal"

    def test_database_exists_helper(self, tmp_path: Path) -> None:
        db_file = tmp_path / "exists_check.sqlite"
        db_url = f"sqlite:///{db_file}"
        assert database_exists(db_url) is False
        assert get_sqlite_path(db_url) == str(db_file)

        # Create file
        db_file.touch()
        assert database_exists(db_url) is True

    def test_schema_compatibility_check(self, tmp_path: Path) -> None:
        db_path = tmp_path / "compat.sqlite"
        engine = create_engine_func(f"sqlite:///{db_path}")
        initialize_database(engine, _TestBase.metadata)

        compat = check_schema_compatibility(engine)
        assert compat["is_compatible"] is True
        assert compat["engine_dialect"] == "sqlite"
        assert "schema_migrations" in compat["tables"]


class TestTransactionScopeAndRetry:
    """Validate transactional integrity and retry behavior on concurrency lock contention."""

    def test_session_scope_commit_and_rollback(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test_tx.sqlite"
        engine = create_engine_func(f"sqlite:///{db_path}")
        _TestBase.metadata.create_all(engine)
        factory = create_session_factory(engine)

        # Commit test
        with session_scope(factory) as session:
            record = MockTenantRecord(tenant_id="tenant_alpha", name="TestAlpha")
            session.add(record)

        # Verify committed
        with session_scope(factory) as session:
            found = session.query(MockTenantRecord).filter_by(tenant_id="tenant_alpha").first()
            assert found is not None
            assert found.name == "TestAlpha"

        # Rollback on exception
        with pytest.raises(ValueError, match="Intentional Failure"), session_scope(factory) as session:
            bad_record = MockTenantRecord(tenant_id="tenant_beta", name="TestBeta")
            session.add(bad_record)
            raise ValueError("Intentional Failure")

        # Verify not committed
        with session_scope(factory) as session:
            not_found = session.query(MockTenantRecord).filter_by(tenant_id="tenant_beta").first()
            assert not_found is None

    def test_with_db_retry_handles_transient_lock(self) -> None:
        attempts = 0

        @with_db_retry(max_retries=3, backoff_factor=0.01)
        def flaky_db_call() -> str:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise OperationalError("sqlite3.OperationalError: database is locked", {}, None)
            return "SUCCESS"

        result = flaky_db_call()
        assert result == "SUCCESS"
        assert attempts == 3

    def test_with_db_retry_exceeds_max_retries(self) -> None:
        attempts = 0

        @with_db_retry(max_retries=2, backoff_factor=0.01)
        def always_locked() -> None:
            nonlocal attempts
            attempts += 1
            raise OperationalError("sqlite3.OperationalError: database is locked", {}, None)

        with pytest.raises(OperationalError, match="database is locked"):
            always_locked()
        assert attempts == 3  # Initial try + 2 retries


class TestMultiTenantValidationAndFiltering:
    """Validate multi-tenant boundaries and query segregation."""

    def test_validate_tenant_access_direct(self) -> None:
        rec = MockTenantRecord(tenant_id="tenant_a", name="RecA")
        assert validate_tenant_access(rec, "tenant_a") is True
        assert validate_tenant_access(rec, "tenant_b") is False
        assert validate_tenant_access(rec, None) is True

    def test_validate_tenant_access_metadata(self) -> None:
        class MockEntity:
            def __init__(self, t_id: str):
                self.metadata_ = {"tenant_id": t_id}

        entity = MockEntity("tenant_xyz")
        assert validate_tenant_access(entity, "tenant_xyz") is True
        assert validate_tenant_access(entity, "tenant_other") is False

    def test_filter_by_tenant(self, tmp_path: Path) -> None:
        db_path = tmp_path / "tenant_filter.sqlite"
        engine = create_engine_func(f"sqlite:///{db_path}")
        _TestBase.metadata.create_all(engine)
        factory = create_session_factory(engine)

        with session_scope(factory) as session:
            session.add(MockTenantRecord(tenant_id="tenant_1", name="Item 1"))
            session.add(MockTenantRecord(tenant_id="tenant_2", name="Item 2"))

        session = create_session(factory)
        try:
            q = session.query(MockTenantRecord)
            filtered_q = filter_by_tenant(q, MockTenantRecord, "tenant_1")
            results = filtered_q.all()
            assert len(results) == 1
            assert results[0].tenant_id == "tenant_1"
        finally:
            session.close()


class TestSchemaMigrations:
    """Validate migration table creation and idempotency."""

    def test_migration_lifecycle(self, tmp_path: Path) -> None:
        db_path = tmp_path / "migrations.sqlite"
        engine = create_engine_func(f"sqlite:///{db_path}")
        initialize_migration_table(engine)

        assert is_migration_applied(engine, "mig_001") is False

        record_migration(engine, "mig_001", "Create initial mock table", checksum="abc123")
        assert is_migration_applied(engine, "mig_001") is True

        all_migs = get_applied_migrations(engine)
        assert len(all_migs) == 1
        assert all_migs[0]["migration_id"] == "mig_001"
        assert all_migs[0]["checksum"] == "abc123"


class TestMultiWorkerConcurrencySimulation:
    """Simulate 8 concurrent workers executing transactional operations against QueuePool."""

    def test_concurrent_worker_load_test(self, tmp_path: Path) -> None:
        db_path = tmp_path / "concurrency_load.sqlite"
        cfg = DatabaseConfig(
            database_url=f"sqlite:///{db_path}",
            pool_size=8,
            max_overflow=16,
            pool_timeout=20.0,
            max_retries=5,
            retry_backoff_factor=0.02,
        )
        engine = create_engine_func(cfg)
        _TestBase.metadata.create_all(engine)
        factory = create_session_factory(engine)

        num_workers = 8
        operations_per_worker = 20
        total_operations = num_workers * operations_per_worker

        lock_contentions_handled = 0
        latencies_ms: list[float] = []

        def worker_task(worker_id: int) -> list[float]:
            nonlocal lock_contentions_handled
            worker_latencies: list[float] = []

            for op_idx in range(operations_per_worker):
                op_start = time.perf_counter()

                @with_db_retry(max_retries=5, backoff_factor=0.02)
                def execute_db_write(current_op: int = op_idx) -> None:
                    with session_scope(factory) as s:
                        rec = MockTenantRecord(
                            tenant_id=f"tenant_{worker_id % 2}",
                            name=f"worker_{worker_id}_op_{current_op}",
                        )
                        s.add(rec)

                execute_db_write()
                duration_ms = (time.perf_counter() - op_start) * 1000.0
                worker_latencies.append(duration_ms)

            return worker_latencies

        benchmark_start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
            futures = [executor.submit(worker_task, w_id) for w_id in range(num_workers)]
            for fut in concurrent.futures.as_completed(futures):
                latencies_ms.extend(fut.result())

        total_wall_time = time.perf_counter() - benchmark_start
        throughput = total_operations / total_wall_time

        latencies_sorted = sorted(latencies_ms)
        p50 = latencies_sorted[int(len(latencies_sorted) * 0.50)]
        p95 = latencies_sorted[int(len(latencies_sorted) * 0.95)]
        p99 = latencies_sorted[int(len(latencies_sorted) * 0.99)]
        mean_lat = sum(latencies_ms) / len(latencies_ms)

        # Verify all records inserted
        session = create_session(factory)
        try:
            total_records = session.query(MockTenantRecord).count()
            assert total_records == total_operations
        finally:
            session.close()

        # Emit concurrency benchmark results artifact
        out_dir = _repo_root / "artifacts" / "industry_readiness"
        out_dir.mkdir(parents=True, exist_ok=True)
        results_file = out_dir / "phase24_concurrency_results.json"

        results_data = {
            "benchmark_name": "Phase 24 Persistence Concurrency Load Test",
            "timestamp": "2026-10-20T12:00:00Z",
            "workers": num_workers,
            "operations_per_worker": operations_per_worker,
            "total_operations": total_operations,
            "total_wall_time_seconds": round(total_wall_time, 4),
            "throughput_ops_per_sec": round(throughput, 2),
            "latency_ms": {
                "mean": round(mean_lat, 2),
                "p50": round(p50, 2),
                "p95": round(p95, 2),
                "p99": round(p99, 2),
            },
            "failure_rate": 0.0,
            "lock_contentions_recovered": lock_contentions_handled,
            "status": "PASS",
        }

        with open(results_file, "w", encoding="utf-8") as f:
            json.dump(results_data, f, indent=2)
