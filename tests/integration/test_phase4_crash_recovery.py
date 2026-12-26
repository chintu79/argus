"""Integration test for crash recovery and WAL replay resilience under SIGKILL."""

from __future__ import annotations

import signal
import subprocess
import sys
import time

from agent_eval.storage import (
    ArgusSqliteSaver,
    create_engine_func,
    database_integrity_check,
    wal_checkpoint,
)

SUBPROCESS_WRITER_SCRIPT = """
import os
import sys
import time
from agent_eval.storage import create_engine_func, initialize_database, ArgusSqliteSaver
from langgraph.checkpoint.base import empty_checkpoint

db_path = sys.argv[1]
engine = create_engine_func(f"sqlite:///{db_path}")
initialize_database(engine)
saver = ArgusSqliteSaver(engine)

thread_id = "crash-test-thread"
parent_id = None

for i in range(1000):
    cp = empty_checkpoint()
    cp["channel_values"]["step"] = i
    cp["channel_values"]["payload"] = "x" * 1024  # 1 KB per checkpoint
    cp["channel_versions"]["step"] = i + 1
    cp["channel_versions"]["payload"] = i + 1
    
    cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    if parent_id:
        cfg["configurable"]["checkpoint_id"] = parent_id
        
    res = saver.put(cfg, cp, {"iteration": i}, {"step": i + 1, "payload": i + 1})
    parent_id = res["configurable"]["checkpoint_id"]
    
    # Notify ready on first 10 writes
    if i == 10:
        print("READY", flush=True)
    time.sleep(0.005)
"""


def test_crash_recovery_after_sigkill(tmp_path):
    """Test that SQLite WAL safely recovers after abrupt SIGKILL of the writer process."""
    db_file = str(tmp_path / "crash_recovery.db")

    # Start external writer process
    proc = subprocess.Popen(
        [sys.executable, "-c", SUBPROCESS_WRITER_SCRIPT, db_file],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    # Wait for the writer to signal readiness (written at least 10 checkpoints)
    ready = False
    start_time = time.time()
    while time.time() - start_time < 10.0:
        line = proc.stdout.readline()
        if "READY" in line:
            ready = True
            break
        time.sleep(0.05)

    assert ready, "Subprocess failed to signal READY within 10 seconds"

    # Allow a few more writes to happen
    time.sleep(0.1)

    # Abruptly kill the writer process with SIGKILL (kill -9) mid-operation
    proc.send_signal(signal.SIGKILL)
    proc.wait()

    assert proc.returncode != 0, "Subprocess should have exited with non-zero due to SIGKILL"

    # Reopen database in parent process
    engine = create_engine_func(f"sqlite:///{db_file}")

    # 1. Verify PRAGMA integrity_check returns ['ok'] (WAL recovered cleanly)
    integrity = database_integrity_check(engine)
    assert integrity == ["ok"], f"Database corrupted after SIGKILL: {integrity}"

    # 2. Verify checkpoints can be retrieved via ArgusSqliteSaver without errors
    saver = ArgusSqliteSaver(engine)
    tuples = list(saver.list({"configurable": {"thread_id": "crash-test-thread", "checkpoint_ns": ""}}))
    assert len(tuples) >= 10, f"Expected at least 10 committed checkpoints, got {len(tuples)}"

    # Check that latest checkpoint is coherent
    head_tuple = saver.get_tuple({"configurable": {"thread_id": "crash-test-thread", "checkpoint_ns": ""}})
    assert head_tuple is not None
    assert "step" in head_tuple.checkpoint["channel_values"]
    assert "payload" in head_tuple.checkpoint["channel_values"]
    assert len(head_tuple.checkpoint["channel_values"]["payload"]) == 1024

    # 3. Verify checkpoints have valid lineage
    for i in range(len(tuples) - 1):
        child = tuples[i]
        parent = tuples[i + 1]
        assert child.parent_config is not None
        assert child.parent_config["configurable"]["checkpoint_id"] == parent.checkpoint["id"]

    # 4. Truncate WAL cleanly
    checkpoint_res = wal_checkpoint(engine, mode="TRUNCATE")
    assert checkpoint_res["busy"] == 0
    assert checkpoint_res["log_pages"] == 0

    engine.dispose()
