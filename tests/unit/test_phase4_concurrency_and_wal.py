"""Unit tests for SQLite WAL optimization, concurrency safety, and maintenance pragmas."""

from __future__ import annotations

import concurrent.futures

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from sqlalchemy import text

from agent_eval.storage import (
    ArgusSqliteSaver,
    create_engine_func,
    database_integrity_check,
    immediate_session_scope,
    initialize_database,
    wal_checkpoint,
)


@pytest.fixture
def temp_db_path(tmp_path):
    """Fixture providing a temporary SQLite database file path."""
    return str(tmp_path / "wal_concurrency.db")


@pytest.fixture
def db_engine(temp_db_path):
    """Fixture providing a configured WAL engine."""
    engine = create_engine_func(f"sqlite:///{temp_db_path}")
    initialize_database(engine)
    return engine


def test_sqlite_wal_pragmas_active(db_engine):
    """Verify that WAL mode, synchronous=NORMAL, and busy timeout pragmas are applied."""
    with db_engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        synchronous = conn.execute(text("PRAGMA synchronous")).scalar()
        busy_timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar()

    assert str(journal_mode).lower() == "wal"
    # synchronous: 1 is NORMAL, 2 is FULL
    assert synchronous == 1
    assert busy_timeout >= 5000
    assert foreign_keys == 1


def test_concurrent_readers_and_writers(temp_db_path, db_engine):
    """Test 10 concurrent readers and 5 concurrent writers without deadlocks or lock timeouts."""
    saver = ArgusSqliteSaver(db_engine)

    # Initialize a baseline checkpoint
    init_cp = empty_checkpoint()
    init_cp["channel_values"]["v"] = 0
    init_cp["channel_versions"]["v"] = 1
    saver.put({"configurable": {"thread_id": "seed", "checkpoint_ns": ""}}, init_cp, {}, {"v": 1})

    writer_errors = []
    reader_errors = []
    num_writes_per_thread = 20

    def writer_task(writer_id: int):
        try:
            # Each writer uses a dedicated engine / connection pool to simulate separate processes/threads
            w_engine = create_engine_func(f"sqlite:///{temp_db_path}")
            w_saver = ArgusSqliteSaver(w_engine)
            thread_id = f"writer-thread-{writer_id}"

            for step in range(num_writes_per_thread):
                cp = empty_checkpoint()
                cp["channel_values"]["val"] = f"w{writer_id}-s{step}"
                cp["channel_versions"]["val"] = step + 1
                cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
                w_saver.put(cfg, cp, {"step": step}, {"val": step + 1})
            w_engine.dispose()
        except Exception as exc:
            writer_errors.append(exc)

    def reader_task(reader_id: int):
        try:
            r_engine = create_engine_func(f"sqlite:///{temp_db_path}")
            r_saver = ArgusSqliteSaver(r_engine)
            cfg = {"configurable": {"thread_id": "seed", "checkpoint_ns": ""}}

            for _ in range(30):
                tup = r_saver.get_tuple(cfg)
                assert tup is not None
                assert tup.checkpoint["channel_values"]["v"] == 0
            r_engine.dispose()
        except Exception as exc:
            reader_errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=15) as executor:
        writer_futures = [executor.submit(writer_task, i) for i in range(5)]
        reader_futures = [executor.submit(reader_task, i) for i in range(10)]
        concurrent.futures.wait(writer_futures + reader_futures)

    assert not writer_errors, f"Writer encountered errors: {writer_errors}"
    assert not reader_errors, f"Reader encountered errors: {reader_errors}"

    # Verify all writer threads have written all checkpoints
    for w_id in range(5):
        t_id = f"writer-thread-{w_id}"
        tuples = list(saver.list({"configurable": {"thread_id": t_id, "checkpoint_ns": ""}}))
        assert len(tuples) == num_writes_per_thread


def test_concurrent_branch_creation(temp_db_path, db_engine):
    """Test concurrent thread forks from the same active parent thread."""
    saver = ArgusSqliteSaver(db_engine)
    root_thread = "root-trunk"

    # Seed root thread with 10 steps
    parent_id = None
    for step in range(10):
        cp = empty_checkpoint()
        cp["channel_values"]["step"] = step
        cp["channel_versions"]["step"] = step + 1
        cfg = {"configurable": {"thread_id": root_thread, "checkpoint_ns": ""}}
        if parent_id:
            cfg["configurable"]["checkpoint_id"] = parent_id
        res = saver.put(cfg, cp, {"step": step}, {"step": step + 1})
        parent_id = res["configurable"]["checkpoint_id"]

    fork_errors = []

    def fork_worker(branch_id: int):
        try:
            b_engine = create_engine_func(f"sqlite:///{temp_db_path}")
            b_saver = ArgusSqliteSaver(b_engine)
            branch_thread = f"branch-{branch_id}"
            forked_tup = b_saver.fork_thread(root_thread, branch_thread)
            assert forked_tup.checkpoint["channel_values"]["step"] == 9

            # Append to fork
            b_cp = empty_checkpoint()
            b_cp["channel_values"]["branch_marker"] = branch_id
            b_cp["channel_versions"]["branch_marker"] = 1
            b_cfg = {
                "configurable": {
                    "thread_id": branch_thread,
                    "checkpoint_ns": "",
                    "checkpoint_id": forked_tup.checkpoint["id"],
                }
            }
            b_saver.put(b_cfg, b_cp, {}, {"branch_marker": 1})
            b_engine.dispose()
        except Exception as exc:
            fork_errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(fork_worker, i) for i in range(8)]
        concurrent.futures.wait(futures)

    assert not fork_errors, f"Branch forking errors: {fork_errors}"

    # Verify root thread remains intact with 10 checkpoints
    root_tuples = list(saver.list({"configurable": {"thread_id": root_thread, "checkpoint_ns": ""}}))
    assert len(root_tuples) == 10

    # Verify each branch thread has 11 checkpoints (10 copied + 1 appended)
    for b_id in range(8):
        b_tuples = list(saver.list({"configurable": {"thread_id": f"branch-{b_id}", "checkpoint_ns": ""}}))
        assert len(b_tuples) == 11


def test_atomic_transaction_rollback(db_engine):
    """Test that failure mid-operation rolls back transaction cleanly with immediate_session_scope."""
    saver = ArgusSqliteSaver(db_engine)
    thread_id = "atomic-fail-thread"

    # Seed baseline
    cp = empty_checkpoint()
    cp["channel_values"]["initial"] = 10
    cp["channel_versions"]["initial"] = 1
    cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    saver.put(cfg, cp, {}, {"initial": 1})

    # Attempt an operation that fails halfway inside immediate_session_scope
    with (
        pytest.raises(RuntimeError, match="Simulated crash during write"),
        immediate_session_scope(saver.session_factory) as session,
    ):
            session.execute(
                text(
                    "INSERT INTO checkpoint_blobs (thread_id, checkpoint_ns, channel, version, type, blob_bytes) "
                    "VALUES (:tid, '', 'temp_ch', '1', 'msgpack', :b)"
                ),
                {"tid": thread_id, "b": b"temp_blob"},
            )
            # Simulate unexpected failure before commit
            raise RuntimeError("Simulated crash during write")

    # Verify that the uncommitted blob was rolled back
    with db_engine.connect() as conn:
        res = conn.execute(
            text("SELECT COUNT(*) FROM checkpoint_blobs WHERE channel = 'temp_ch'")
        ).scalar()
        assert res == 0


def test_wal_checkpoint_modes(db_engine):
    """Test manual wal_checkpoint invocation across PASSIVE, RESTART, and TRUNCATE modes."""
    # Write some data to generate WAL logs
    saver = ArgusSqliteSaver(db_engine)
    for i in range(15):
        cp = empty_checkpoint()
        cp["channel_values"]["idx"] = i
        cp["channel_versions"]["idx"] = i + 1
        saver.put(
            {"configurable": {"thread_id": "wal-thread", "checkpoint_ns": ""}},
            cp,
            {},
            {"idx": i + 1},
        )

    # 1. PASSIVE checkpoint
    res_passive = wal_checkpoint(db_engine, mode="PASSIVE")
    assert res_passive["busy"] == 0
    assert "log_pages" in res_passive
    assert "checkpointed_pages" in res_passive

    # 2. RESTART checkpoint
    res_restart = wal_checkpoint(db_engine, mode="RESTART")
    assert res_restart["busy"] == 0

    # 3. TRUNCATE checkpoint
    res_truncate = wal_checkpoint(db_engine, mode="TRUNCATE")
    assert res_truncate["busy"] == 0
    assert res_truncate["log_pages"] == 0  # Truncated to 0


def test_database_integrity_check_valid_and_invalid(db_engine, temp_db_path):
    """Test that database_integrity_check returns ['ok'] on clean DB and detects errors on corrupt DB."""
    # Healthy DB check
    status = database_integrity_check(db_engine)
    assert status == ["ok"]

    # Saver operation
    saver = ArgusSqliteSaver(db_engine)
    cp = empty_checkpoint()
    saver.put({"configurable": {"thread_id": "ok-thread", "checkpoint_ns": ""}}, cp, {}, {})
    wal_checkpoint(db_engine, mode="TRUNCATE")

    # Dispose before file corruption
    db_engine.dispose()

    # Corrupt database header/page directly in the file
    with open(temp_db_path, "r+b") as f:
        f.seek(100)  # Byte 100 is start of SQLite page 1 data
        f.write(b"\x00" * 256)

    # Reopen and check integrity
    corrupt_engine = create_engine_func(f"sqlite:///{temp_db_path}")
    corrupt_status = database_integrity_check(corrupt_engine)
    assert corrupt_status != ["ok"]
    assert any("error" in msg.lower() or "damaged" in msg.lower() or "malformed" in msg.lower() for msg in corrupt_status)
    corrupt_engine.dispose()
