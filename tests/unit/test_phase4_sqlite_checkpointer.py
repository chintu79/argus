"""Unit tests for ArgusSqliteSaver durable SQLite checkpoint persistence."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from sqlalchemy import text

from agent_eval.adapters.langgraph import ArgusMemorySaver
from agent_eval.storage import (
    ArgusSqliteSaver,
    CheckpointCorruptedError,
    create_engine_func,
    initialize_database,
)


@pytest.fixture
def temp_db_path(tmp_path):
    """Fixture providing a temporary SQLite database file path."""
    return str(tmp_path / "test_checkpoints.db")


@pytest.fixture
def sqlite_saver(temp_db_path):
    """Fixture providing an initialized ArgusSqliteSaver."""
    saver = ArgusSqliteSaver(temp_db_path)
    return saver


def test_put_and_get_tuple_basic(sqlite_saver):
    """Test standard checkpoint write and retrieval."""
    cp = empty_checkpoint()
    cp["channel_values"]["state_var"] = 42
    cp["channel_versions"]["state_var"] = 1
    config = {"configurable": {"thread_id": "thread-1", "checkpoint_ns": ""}}
    meta = {"source": "input", "step": 1}

    saved_config = sqlite_saver.put(config, cp, meta, {"state_var": 1})
    assert saved_config["configurable"]["thread_id"] == "thread-1"
    assert saved_config["configurable"]["checkpoint_id"] == cp["id"]

    tup = sqlite_saver.get_tuple(saved_config)
    assert tup is not None
    assert tup.checkpoint["id"] == cp["id"]
    assert tup.checkpoint["channel_values"]["state_var"] == 42
    assert tup.metadata["step"] == 1


def test_persistence_across_engine_restarts(temp_db_path):
    """Test that checkpoints survive complete engine disposal and reconnection."""
    # Write in first session
    engine1 = create_engine_func(f"sqlite:///{temp_db_path}")
    initialize_database(engine1)
    saver1 = ArgusSqliteSaver(engine1)

    cp = empty_checkpoint()
    cp["channel_values"]["persistent_val"] = "survives_restart"
    cp["channel_versions"]["persistent_val"] = 1
    config = {"configurable": {"thread_id": "restart-thread", "checkpoint_ns": ""}}
    saved_cfg = saver1.put(config, cp, {"source": "test"}, {"persistent_val": 1})

    # Dispose engine
    engine1.dispose()

    # Reconnect in second session
    engine2 = create_engine_func(f"sqlite:///{temp_db_path}")
    saver2 = ArgusSqliteSaver(engine2)

    tup = saver2.get_tuple(saved_cfg)
    assert tup is not None
    assert tup.checkpoint["channel_values"]["persistent_val"] == "survives_restart"
    assert tup.checkpoint["id"] == cp["id"]
    engine2.dispose()


def test_checkpoint_lineage_and_list(sqlite_saver):
    """Test multi-step checkpoint lineage and filtered history listing."""
    thread_id = "lineage-thread"
    parent_id = None
    saved_configs = []

    for i in range(5):
        cp = empty_checkpoint()
        cp["channel_values"]["step"] = i
        cp["channel_versions"]["step"] = i + 1
        cfg = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": "",
            }
        }
        if parent_id:
            cfg["configurable"]["checkpoint_id"] = parent_id

        res = sqlite_saver.put(cfg, cp, {"step_idx": i}, {"step": i + 1})
        saved_configs.append(res)
        parent_id = res["configurable"]["checkpoint_id"]

    # Verify latest head retrieved when no checkpoint_id specified
    head_tup = sqlite_saver.get_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
    assert head_tup is not None
    assert head_tup.checkpoint["channel_values"]["step"] == 4
    assert head_tup.checkpoint["id"] == saved_configs[-1]["configurable"]["checkpoint_id"]

    # List all in reverse order
    tuples = list(sqlite_saver.list({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}))
    assert len(tuples) == 5
    assert [t.checkpoint["channel_values"]["step"] for t in tuples] == [4, 3, 2, 1, 0]

    # Verify limit
    limited = list(
        sqlite_saver.list(
            {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}},
            limit=2,
        )
    )
    assert len(limited) == 2
    assert [t.checkpoint["channel_values"]["step"] for t in limited] == [4, 3]


def test_branch_isolation_and_forking(sqlite_saver):
    """Test thread forking creates isolated state branches."""
    root_thread = "root-line"
    cp1 = empty_checkpoint()
    cp1["channel_values"]["shared_key"] = "initial"
    cp1["channel_versions"]["shared_key"] = 1
    cfg1 = {"configurable": {"thread_id": root_thread, "checkpoint_ns": ""}}
    sqlite_saver.put(cfg1, cp1, {}, {"shared_key": 1})

    # Fork root to branch
    branch_thread = "branch-divergence"
    forked_tuple = sqlite_saver.fork_thread(root_thread, branch_thread)
    assert forked_tuple is not None
    assert forked_tuple.checkpoint["channel_values"]["shared_key"] == "initial"

    # Mutate branch
    cp_branch = empty_checkpoint()
    cp_branch["channel_values"]["shared_key"] = "mutated_in_branch"
    cp_branch["channel_versions"]["shared_key"] = 2
    cfg_branch = {
        "configurable": {
            "thread_id": branch_thread,
            "checkpoint_ns": "",
            "checkpoint_id": forked_tuple.checkpoint["id"],
        }
    }
    sqlite_saver.put(cfg_branch, cp_branch, {}, {"shared_key": 2})

    # Verify branch has mutated value
    branch_head = sqlite_saver.get_tuple({"configurable": {"thread_id": branch_thread, "checkpoint_ns": ""}})
    assert branch_head is not None
    assert branch_head.checkpoint["channel_values"]["shared_key"] == "mutated_in_branch"

    # Verify root thread remains pristine and isolated
    root_head = sqlite_saver.get_tuple({"configurable": {"thread_id": root_thread, "checkpoint_ns": ""}})
    assert root_head is not None
    assert root_head.checkpoint["channel_values"]["shared_key"] == "initial"


def test_pending_writes_lifecycle(sqlite_saver):
    """Test saving and retrieving pending writes."""
    thread_id = "writes-thread"
    cp = empty_checkpoint()
    cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    saved = sqlite_saver.put(cfg, cp, {}, {})

    writes = [
        ("messages", "AI output 1"),
        ("messages", "AI output 2"),
    ]
    sqlite_saver.put_writes(saved, writes, "task-node")

    tup = sqlite_saver.get_tuple(saved)
    assert tup is not None
    assert len(tup.pending_writes) == 2
    task_ids = [w[0] for w in tup.pending_writes]
    channels = [w[1] for w in tup.pending_writes]
    vals = [w[2] for w in tup.pending_writes]
    assert task_ids == ["task-node", "task-node"]
    assert channels == ["messages", "messages"]
    assert vals == ["AI output 1", "AI output 2"]


def test_delete_thread(sqlite_saver):
    """Test thread deletion removes checkpoints, blobs, and writes."""
    thread_id = "thread-to-delete"
    cp = empty_checkpoint()
    cp["channel_values"]["foo"] = "bar"
    cp["channel_versions"]["foo"] = 1
    cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    saved = sqlite_saver.put(cfg, cp, {}, {"foo": 1})
    sqlite_saver.put_writes(saved, [("c1", "val")], "node")

    assert sqlite_saver.get_tuple(saved) is not None

    sqlite_saver.delete_thread(thread_id)
    assert sqlite_saver.get_tuple(saved) is None
    assert sqlite_saver.get_state_dict(thread_id) == {}


def test_corrupted_checkpoint_payload(sqlite_saver, temp_db_path):
    """Test that corrupt checkpoint binary payload raises CheckpointCorruptedError."""
    cp = empty_checkpoint()
    cfg = {"configurable": {"thread_id": "corrupt-thread", "checkpoint_ns": ""}}
    saved = sqlite_saver.put(cfg, cp, {}, {})

    # Inject garbage into checkpoint_bytes
    with sqlite_saver.engine.connect() as conn:
        conn.execute(
            text(
                "UPDATE checkpoints SET checkpoint_bytes = :garbage WHERE thread_id = 'corrupt-thread'"
            ),
            {"garbage": b"\xc1\xc1\xc1\xc1not_valid_msgpack"},
        )
        conn.commit()

    with pytest.raises(CheckpointCorruptedError, match="Corrupted checkpoint payload"):
        sqlite_saver.get_tuple(saved)


def test_corrupted_channel_blob_payload(sqlite_saver):
    """Test that corrupt channel blob binary raises CheckpointCorruptedError."""
    cp = empty_checkpoint()
    cp["channel_values"]["val"] = {"complex": [1, 2, 3]}
    cp["channel_versions"]["val"] = 1
    cfg = {"configurable": {"thread_id": "blob-corrupt-thread", "checkpoint_ns": ""}}
    saved = sqlite_saver.put(cfg, cp, {}, {"val": 1})

    # Corrupt the blob payload in SQLite using invalid msgpack opcode 0xc1
    with sqlite_saver.engine.connect() as conn:
        conn.execute(
            text(
                "UPDATE checkpoint_blobs SET blob_bytes = :garbage WHERE thread_id = 'blob-corrupt-thread'"
            ),
            {"garbage": b"\xc1\xc1\xc1\xc1not_valid_msgpack"},
        )
        conn.commit()

    with pytest.raises(CheckpointCorruptedError, match="Corrupted blob for channel 'val'"):
        sqlite_saver.get_tuple(saved)


def test_to_sqlite_and_from_sqlite_interoperability(temp_db_path):
    """Test bi-directional conversion between ArgusMemorySaver and ArgusSqliteSaver."""
    mem_saver = ArgusMemorySaver()
    cp = empty_checkpoint()
    cp["channel_values"]["counter"] = 100
    cp["channel_versions"]["counter"] = 1
    cfg = {"configurable": {"thread_id": "interop-thread", "checkpoint_ns": ""}}
    mem_saver.put(cfg, cp, {"meta": "original"}, {"counter": 1})

    # Export to SQLite
    sqlite_saver = mem_saver.to_sqlite(temp_db_path)
    tup1 = sqlite_saver.get_tuple(cfg)
    assert tup1 is not None
    assert tup1.checkpoint["channel_values"]["counter"] == 100

    # Mutate in SQLite
    cp2 = empty_checkpoint()
    cp2["channel_values"]["counter"] = 200
    cp2["channel_versions"]["counter"] = 2
    cfg2 = {
        "configurable": {
            "thread_id": "interop-thread",
            "checkpoint_ns": "",
            "checkpoint_id": tup1.checkpoint["id"],
        }
    }
    sqlite_saver.put(cfg2, cp2, {"meta": "updated"}, {"counter": 2})

    # Import back to a fresh MemorySaver
    mem_saver_restored = ArgusMemorySaver.from_sqlite(temp_db_path, thread_ids=["interop-thread"])
    tup2 = mem_saver_restored.get_tuple(cfg)
    assert tup2 is not None
    assert tup2.checkpoint["channel_values"]["counter"] == 200
