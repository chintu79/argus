"""Persistent SQLite Checkpoint Storage and Branching for ARGUS.

Provides durable, crash-resilient, WAL-optimized checkpointing supporting
counterfactual state branching, thread copying, and backward-compatible
LangGraph BaseCheckpointSaver integration.
"""

from __future__ import annotations

import datetime as _dt
import warnings
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

warnings.filterwarnings("ignore", category=UserWarning, module="langchain_core.*")

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    RunnableConfig,
    SerializerProtocol,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.orm import sessionmaker

from agent_eval.storage.database import (
    DatabaseConfig,
    create_engine_func,
    create_session_factory,
    immediate_session_scope,
    initialize_database,
    session_scope,
    wal_checkpoint,
)
from agent_eval.storage.models import (
    CheckpointBlobModel,
    CheckpointModel,
    CheckpointWriteModel,
)


class CheckpointCorruptedError(RuntimeError):
    """Raised when a checkpoint record or channel blob contains invalid or corrupted data."""


class ArgusSqliteSaver(BaseCheckpointSaver):
    """Durable SQLite checkpoint saver supporting crash recovery, WAL optimizations, and branching.

    Guarantees that checkpoints, thread lineage, channel version blobs, and task writes
    survive application restarts and system crashes.
    """

    def __init__(
        self,
        db_path_or_url: str | Path | DatabaseConfig | Engine = "data/instance/database.sqlite",
        *,
        serde: SerializerProtocol | None = None,
        pool_timeout: float = 30.0,
    ) -> None:
        super().__init__(serde=serde or JsonPlusSerializer())

        if isinstance(db_path_or_url, Engine):
            self.engine = db_path_or_url
        else:
            if isinstance(db_path_or_url, (str, Path)):
                raw_str = str(db_path_or_url)
                if not raw_str.startswith("sqlite"):
                    db_url = f"sqlite:///{Path(raw_str).resolve()}"
                else:
                    db_url = raw_str
                cfg = DatabaseConfig(database_url=db_url, pool_timeout=pool_timeout)
            elif isinstance(db_path_or_url, DatabaseConfig):
                cfg = db_path_or_url
            else:
                raise TypeError(f"Unsupported db_path_or_url type: {type(db_path_or_url)}")

            self.engine = create_engine_func(cfg)

        self.session_factory: sessionmaker = create_session_factory(self.engine)
        initialize_database(self.engine)

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """Retrieve a durable checkpoint tuple matching the config or the thread's latest head."""
        thread_id: str = config["configurable"]["thread_id"]
        checkpoint_ns: str = config["configurable"].get("checkpoint_ns", "")
        requested_cp_id: str | None = get_checkpoint_id(config)
        tenant_id: str | None = config["configurable"].get("tenant_id")

        with session_scope(self.session_factory) as session:
            stmt = select(CheckpointModel).where(
                CheckpointModel.thread_id == thread_id,
                CheckpointModel.checkpoint_ns == checkpoint_ns,
            )
            if tenant_id is not None:
                stmt = stmt.where(CheckpointModel.tenant_id == tenant_id)
            if requested_cp_id:
                stmt = stmt.where(CheckpointModel.checkpoint_id == requested_cp_id)
            else:
                stmt = stmt.order_by(CheckpointModel.checkpoint_id.desc()).limit(1)

            cp_record = session.execute(stmt).scalars().first()
            if cp_record is None:
                return None

            actual_cp_id = cp_record.checkpoint_id
            parent_cp_id = cp_record.parent_checkpoint_id

            # 1. Deserialize checkpoint state
            try:
                cp_type = cp_record.type or "msgpack"
                raw_checkpoint: Checkpoint = self.serde.loads_typed((cp_type, cp_record.checkpoint_bytes))
                if not isinstance(raw_checkpoint, dict):
                    raise TypeError(f"Expected dict checkpoint payload, got {type(raw_checkpoint)}")
            except Exception as exc:
                raise CheckpointCorruptedError(
                    f"Corrupted checkpoint payload in thread '{thread_id}', id '{actual_cp_id}': {exc}"
                ) from exc

            # 2. Deserialize metadata
            try:
                m_type = cp_record.metadata_type or "msgpack"
                metadata: CheckpointMetadata = self.serde.loads_typed((m_type, cp_record.metadata_bytes))
                if not isinstance(metadata, dict):
                    raise TypeError(f"Expected dict metadata payload, got {type(metadata)}")
            except Exception as exc:
                raise CheckpointCorruptedError(
                    f"Corrupted metadata payload in thread '{thread_id}', id '{actual_cp_id}': {exc}"
                ) from exc

            # 3. Load versioned channel blobs
            channel_versions = raw_checkpoint.get("channel_versions", {})
            channel_values: dict[str, Any] = {}
            if channel_versions:
                blob_stmt = select(CheckpointBlobModel).where(
                    CheckpointBlobModel.thread_id == thread_id,
                    CheckpointBlobModel.checkpoint_ns == checkpoint_ns,
                )
                blobs = session.execute(blob_stmt).scalars().all()
                blob_map = {(b.channel, b.version): (b.type, b.blob_bytes) for b in blobs}

                for ch, ver in channel_versions.items():
                    blob_entry = blob_map.get((ch, str(ver)))
                    if blob_entry is not None:
                        b_type, b_bytes = blob_entry
                        if b_type != "empty" and b_bytes is not None:
                            try:
                                channel_values[ch] = self.serde.loads_typed((b_type, b_bytes))
                            except Exception as exc:
                                raise CheckpointCorruptedError(
                                    f"Corrupted blob for channel '{ch}' version '{ver}' in thread '{thread_id}': {exc}"
                                ) from exc

            # 4. Load pending writes
            writes_stmt = (
                select(CheckpointWriteModel)
                .where(
                    CheckpointWriteModel.thread_id == thread_id,
                    CheckpointWriteModel.checkpoint_ns == checkpoint_ns,
                    CheckpointWriteModel.checkpoint_id == actual_cp_id,
                )
                .order_by(CheckpointWriteModel.idx.asc())
            )
            write_records = session.execute(writes_stmt).scalars().all()
            pending_writes: list[tuple[str, str, Any]] = []
            for w in write_records:
                if w.value_bytes is not None:
                    try:
                        val = self.serde.loads_typed((w.type, w.value_bytes))
                    except Exception as exc:
                        raise CheckpointCorruptedError(
                            f"Corrupted write value for task '{w.task_id}', channel '{w.channel}': {exc}"
                        ) from exc
                else:
                    val = None
                pending_writes.append((w.task_id, w.channel, val))

            return CheckpointTuple(
                config={
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": actual_cp_id,
                    }
                },
                checkpoint={
                    **raw_checkpoint,
                    "channel_values": channel_values,
                },
                metadata=metadata,
                parent_config=(
                    {
                        "configurable": {
                            "thread_id": thread_id,
                            "checkpoint_ns": checkpoint_ns,
                            "checkpoint_id": parent_cp_id,
                        }
                    }
                    if parent_cp_id
                    else None
                ),
                pending_writes=pending_writes,
            )

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        """List checkpoints from durable SQLite storage matching criteria."""
        thread_id: str | None = config["configurable"]["thread_id"] if config else None
        checkpoint_ns: str | None = config["configurable"].get("checkpoint_ns") if config else None
        target_cp_id: str | None = get_checkpoint_id(config) if config else None
        before_cp_id: str | None = get_checkpoint_id(before) if before else None
        tenant_id: str | None = config["configurable"].get("tenant_id") if config else None

        with session_scope(self.session_factory) as session:
            stmt = select(CheckpointModel)
            if tenant_id is not None:
                stmt = stmt.where(CheckpointModel.tenant_id == tenant_id)
            if thread_id is not None:
                stmt = stmt.where(CheckpointModel.thread_id == thread_id)
            if checkpoint_ns is not None:
                stmt = stmt.where(CheckpointModel.checkpoint_ns == checkpoint_ns)
            if target_cp_id is not None:
                stmt = stmt.where(CheckpointModel.checkpoint_id == target_cp_id)
            if before_cp_id is not None:
                stmt = stmt.where(CheckpointModel.checkpoint_id < before_cp_id)

            stmt = stmt.order_by(CheckpointModel.checkpoint_id.desc())
            if limit is not None and limit > 0:
                stmt = stmt.limit(limit)

            records = session.execute(stmt).scalars().all()

        for rec in records:
            tuple_cfg: RunnableConfig = {
                "configurable": {
                    "thread_id": rec.thread_id,
                    "checkpoint_ns": rec.checkpoint_ns,
                    "checkpoint_id": rec.checkpoint_id,
                }
            }
            cp_tuple = self.get_tuple(tuple_cfg)
            if cp_tuple is None:
                continue

            if filter and not all(
                query_val == cp_tuple.metadata.get(query_key) for query_key, query_val in filter.items()
            ):
                continue

            yield cp_tuple

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """Durable atomic save of checkpoint record, channel versions, and metadata."""
        thread_id: str = config["configurable"]["thread_id"]
        checkpoint_ns: str = config["configurable"].get("checkpoint_ns", "")
        parent_cp_id: str | None = config["configurable"].get("checkpoint_id")
        tenant_id: str = config["configurable"].get("tenant_id", "default_tenant")

        c = checkpoint.copy()
        values: dict[str, Any] = c.pop("channel_values", {})
        cp_id = c["id"]

        cp_type, cp_bytes = self.serde.dumps_typed(c)
        meta_type, meta_bytes = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))

        # Atomic transaction using BEGIN IMMEDIATE to prevent concurrency deadlocks
        with immediate_session_scope(self.session_factory) as session:
            # 1. Upsert channel blobs
            for ch, ver in new_versions.items():
                if ch in values:
                    b_type, b_bytes = self.serde.dumps_typed(values[ch])
                else:
                    b_type, b_bytes = "empty", b""

                # Merge blob
                existing_blob = session.get(CheckpointBlobModel, (thread_id, checkpoint_ns, ch, str(ver)))
                if existing_blob:
                    existing_blob.type = b_type
                    existing_blob.blob_bytes = b_bytes
                    existing_blob.tenant_id = tenant_id
                else:
                    session.add(
                        CheckpointBlobModel(
                            thread_id=thread_id,
                            checkpoint_ns=checkpoint_ns,
                            channel=ch,
                            version=str(ver),
                            tenant_id=tenant_id,
                            type=b_type,
                            blob_bytes=b_bytes,
                        )
                    )

            # 2. Upsert checkpoint
            existing_cp = session.get(CheckpointModel, (thread_id, checkpoint_ns, cp_id))
            if existing_cp:
                existing_cp.parent_checkpoint_id = parent_cp_id
                existing_cp.type = cp_type
                existing_cp.checkpoint_bytes = cp_bytes
                existing_cp.metadata_type = meta_type
                existing_cp.metadata_bytes = meta_bytes
                existing_cp.tenant_id = tenant_id
                existing_cp.created_at = _dt.datetime.now(_dt.UTC)
            else:
                session.add(
                    CheckpointModel(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=cp_id,
                        tenant_id=tenant_id,
                        parent_checkpoint_id=parent_cp_id,
                        type=cp_type,
                        checkpoint_bytes=cp_bytes,
                        metadata_type=meta_type,
                        metadata_bytes=meta_bytes,
                        created_at=_dt.datetime.now(_dt.UTC),
                    )
                )

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": cp_id,
                "tenant_id": tenant_id,
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """Durable atomic save of pending and committed task writes."""
        thread_id: str = config["configurable"]["thread_id"]
        checkpoint_ns: str = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id: str = config["configurable"]["checkpoint_id"]
        tenant_id: str = config["configurable"].get("tenant_id", "default_tenant")

        with immediate_session_scope(self.session_factory) as session:
            for idx, (channel, val) in enumerate(writes):
                write_idx = WRITES_IDX_MAP.get(channel, idx)
                existing = session.get(
                    CheckpointWriteModel,
                    (thread_id, checkpoint_ns, checkpoint_id, task_id, write_idx),
                )
                if write_idx >= 0 and existing is not None:
                    continue

                val_type, val_bytes = self.serde.dumps_typed(val) if val is not None else ("none", b"")
                session.add(
                    CheckpointWriteModel(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        task_id=task_id,
                        idx=write_idx,
                        tenant_id=tenant_id,
                        channel=channel,
                        type=val_type,
                        value_bytes=val_bytes,
                        task_path=task_path,
                    )
                )

    def copy_thread(self, source_thread_id: str, target_thread_id: str) -> None:
        """Copy all checkpoints, channel blobs, and task writes to target thread at SQL level.

        Guarantees complete ancestry, branch state isolation, and zero memory duplication.
        """
        with immediate_session_scope(self.session_factory) as session:
            # Check source existence
            count_stmt = select(func.count(CheckpointModel.checkpoint_id)).where(
                CheckpointModel.thread_id == source_thread_id
            )
            count = session.execute(count_stmt).scalar() or 0
            if count == 0:
                raise KeyError(f"Source thread '{source_thread_id}' not found in checkpointer storage.")

            # 1. SQL copy checkpoints
            session.execute(
                text(
                    """
                    INSERT OR REPLACE INTO checkpoints (
                        tenant_id, thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id,
                        type, checkpoint_bytes, metadata_type, metadata_bytes, created_at
                    )
                    SELECT
                        tenant_id, :target, checkpoint_ns, checkpoint_id, parent_checkpoint_id,
                        type, checkpoint_bytes, metadata_type, metadata_bytes, created_at
                    FROM checkpoints
                    WHERE thread_id = :source
                    """
                ),
                {"target": target_thread_id, "source": source_thread_id},
            )

            # 2. SQL copy blobs
            session.execute(
                text(
                    """
                    INSERT OR REPLACE INTO checkpoint_blobs (
                        tenant_id, thread_id, checkpoint_ns, channel, version, type, blob_bytes
                    )
                    SELECT
                        tenant_id, :target, checkpoint_ns, channel, version, type, blob_bytes
                    FROM checkpoint_blobs
                    WHERE thread_id = :source
                    """
                ),
                {"target": target_thread_id, "source": source_thread_id},
            )

            # 3. SQL copy writes
            session.execute(
                text(
                    """
                    INSERT OR REPLACE INTO checkpoint_writes (
                        tenant_id, thread_id, checkpoint_ns, checkpoint_id, task_id, idx,
                        channel, type, value_bytes, task_path
                    )
                    SELECT
                        tenant_id, :target, checkpoint_ns, checkpoint_id, task_id, idx,
                        channel, type, value_bytes, task_path
                    FROM checkpoint_writes
                    WHERE thread_id = :source
                    """
                ),
                {"target": target_thread_id, "source": source_thread_id},
            )

    def fork_thread(
        self,
        source_thread_id: str,
        target_thread_id: str,
        checkpoint_id: str | None = None,
    ) -> CheckpointTuple:
        """Fork a thread from source to target, optionally targeting a specific checkpoint ID.

        Returns the head CheckpointTuple of the target thread.
        """
        self.copy_thread(source_thread_id, target_thread_id)
        config: RunnableConfig = {
            "configurable": {
                "thread_id": target_thread_id,
                "checkpoint_ns": "",
            }
        }
        if checkpoint_id is not None:
            config["configurable"]["checkpoint_id"] = checkpoint_id

        cp_tuple = self.get_tuple(config)
        if cp_tuple is None:
            raise ValueError(
                f"Failed to retrieve checkpoint tuple for target thread '{target_thread_id}' (checkpoint_id={checkpoint_id})"
            )
        return cp_tuple

    def delete_thread(self, thread_id: str) -> None:
        """Durable atomic deletion of an entire thread's checkpoints, blobs, and writes."""
        with immediate_session_scope(self.session_factory) as session:
            session.execute(delete(CheckpointModel).where(CheckpointModel.thread_id == thread_id))
            session.execute(delete(CheckpointBlobModel).where(CheckpointBlobModel.thread_id == thread_id))
            session.execute(delete(CheckpointWriteModel).where(CheckpointWriteModel.thread_id == thread_id))

    def get_state_dict(self, thread_id: str, checkpoint_ns: str = "") -> dict[str, Any]:
        """Extract current channel values dictionary for a given thread."""
        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
            }
        }
        cp_tuple = self.get_tuple(config)
        if cp_tuple and "channel_values" in cp_tuple.checkpoint:
            return dict(cp_tuple.checkpoint["channel_values"])
        return {}

    def checkpoint_wal(self, mode: str = "TRUNCATE") -> dict[str, Any]:
        """Manually trigger a WAL checkpoint maintenance operation."""
        return wal_checkpoint(self.engine, mode=mode)
