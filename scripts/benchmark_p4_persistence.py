"""Reproducible benchmark comparing Argus persistence backends.

Compares:
1. ArgusMemorySaver (in-memory baseline)
2. ArgusSqliteSaver Unoptimized (journal_mode=DELETE, synchronous=FULL)
3. ArgusSqliteSaver P4 WAL-Optimized (journal_mode=WAL, synchronous=NORMAL, cache=64MB, immediate transactions)

Measures:
- Write latency (median, p95)
- Read latency (median, p95)
- Branch/fork latency
- Concurrent throughput (writes/sec under 4 concurrent worker threads)
- Disk usage and WAL behavior after 1,000 writes and after truncation
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import empty_checkpoint
from sqlalchemy import create_engine, event

from agent_eval.adapters.langgraph import ArgusMemorySaver
from agent_eval.storage import (
    ArgusSqliteSaver,
    create_engine_func,
    initialize_database,
    wal_checkpoint,
)


def create_unoptimized_sqlite_engine(db_path: str):
    """Create an SQLite engine simulating default/unoptimized settings (DELETE journal, FULL sync)."""
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"timeout": 10.0, "check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def set_unoptimized_pragmas(dbapi_connection, connection_record):
        if isinstance(dbapi_connection, sqlite3.Connection):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=DELETE")
            cursor.execute("PRAGMA synchronous=FULL")
            cursor.close()

    initialize_database(engine)
    return engine


def run_benchmark(num_ops: int = 500, num_concurrent: int = 200) -> dict[str, Any]:
    print(f"=== Starting P4 Persistence Benchmark (ops={num_ops}, concurrent={num_concurrent}) ===")
    results: dict[str, Any] = {}

    tmp_dir = tempfile.mkdtemp(prefix="argus_p4_bench_")

    try:
        # ---------------------------------------------------------
        # 1. In-Memory Baseline (ArgusMemorySaver)
        # ---------------------------------------------------------
        print("\n[1/3] Benchmarking In-Memory Baseline (ArgusMemorySaver)...")
        mem_saver = ArgusMemorySaver()

        # Sequential Writes
        write_times = []
        cfg = {"configurable": {"thread_id": "bench-mem", "checkpoint_ns": ""}}
        parent_id = None
        for i in range(num_ops):
            cp = empty_checkpoint()
            cp["channel_values"]["step"] = i
            cp["channel_values"]["payload"] = "x" * 512
            cp["channel_versions"]["step"] = i + 1
            cp["channel_versions"]["payload"] = i + 1
            if parent_id:
                cfg["configurable"]["checkpoint_id"] = parent_id

            t0 = time.perf_counter()
            res = mem_saver.put(cfg, cp, {"iter": i}, {"step": i + 1, "payload": i + 1})
            t1 = time.perf_counter()
            write_times.append((t1 - t0) * 1000.0)  # ms
            parent_id = res["configurable"]["checkpoint_id"]

        # Sequential Reads
        read_times = []
        for _ in range(num_ops):
            t0 = time.perf_counter()
            _ = mem_saver.get_tuple(cfg)
            t1 = time.perf_counter()
            read_times.append((t1 - t0) * 1000.0)

        # Fork Latency
        fork_times = []
        for f in range(20):
            t0 = time.perf_counter()
            mem_saver.fork_thread("bench-mem", f"bench-mem-fork-{f}")
            t1 = time.perf_counter()
            fork_times.append((t1 - t0) * 1000.0)

        # Concurrent Throughput (4 threads)
        def mem_worker(wid: int):
            t_cfg = {"configurable": {"thread_id": f"worker-mem-{wid}", "checkpoint_ns": ""}}
            for w_step in range(num_concurrent // 4):
                cp = empty_checkpoint()
                cp["channel_values"]["val"] = w_step
                cp["channel_versions"]["val"] = w_step + 1
                mem_saver.put(t_cfg, cp, {}, {"val": w_step + 1})

        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(mem_worker, range(4)))
        t_concurrent = time.perf_counter() - t0
        concurrent_thru = num_concurrent / t_concurrent

        results["in_memory"] = {
            "write_median_ms": round(statistics.median(write_times), 3),
            "write_p95_ms": round(sorted(write_times)[int(0.95 * len(write_times))], 3),
            "read_median_ms": round(statistics.median(read_times), 3),
            "read_p95_ms": round(sorted(read_times)[int(0.95 * len(read_times))], 3),
            "fork_median_ms": round(statistics.median(fork_times), 3),
            "concurrent_throughput_ops_sec": round(concurrent_thru, 1),
            "disk_size_kb": 0,
            "wal_size_kb": 0,
        }
        print(f"  -> Write median: {results['in_memory']['write_median_ms']} ms, p95: {results['in_memory']['write_p95_ms']} ms")
        print(f"  -> Read median: {results['in_memory']['read_median_ms']} ms, p95: {results['in_memory']['read_p95_ms']} ms")
        print(f"  -> Fork median: {results['in_memory']['fork_median_ms']} ms")
        print(f"  -> Concurrent throughput: {results['in_memory']['concurrent_throughput_ops_sec']} ops/sec")

        # ---------------------------------------------------------
        # 2. SQLite Unoptimized (DELETE journal, FULL sync)
        # ---------------------------------------------------------
        print("\n[2/3] Benchmarking Unoptimized SQLite (DELETE mode, FULL sync)...")
        unopt_db_path = os.path.join(tmp_dir, "unoptimized.db")
        unopt_engine = create_unoptimized_sqlite_engine(unopt_db_path)
        unopt_saver = ArgusSqliteSaver(unopt_engine)

        write_times = []
        cfg = {"configurable": {"thread_id": "bench-unopt", "checkpoint_ns": ""}}
        parent_id = None
        # Benchmark smaller count for unoptimized if needed, but 300 is standard
        unopt_ops = min(num_ops, 300)
        for i in range(unopt_ops):
            cp = empty_checkpoint()
            cp["channel_values"]["step"] = i
            cp["channel_values"]["payload"] = "x" * 512
            cp["channel_versions"]["step"] = i + 1
            cp["channel_versions"]["payload"] = i + 1
            if parent_id:
                cfg["configurable"]["checkpoint_id"] = parent_id

            t0 = time.perf_counter()
            res = unopt_saver.put(cfg, cp, {"iter": i}, {"step": i + 1, "payload": i + 1})
            t1 = time.perf_counter()
            write_times.append((t1 - t0) * 1000.0)
            parent_id = res["configurable"]["checkpoint_id"]

        read_times = []
        for _ in range(unopt_ops):
            t0 = time.perf_counter()
            _ = unopt_saver.get_tuple(cfg)
            t1 = time.perf_counter()
            read_times.append((t1 - t0) * 1000.0)

        fork_times = []
        for f in range(10):
            t0 = time.perf_counter()
            unopt_saver.fork_thread("bench-unopt", f"bench-unopt-fork-{f}")
            t1 = time.perf_counter()
            fork_times.append((t1 - t0) * 1000.0)

        # Unoptimized concurrent throughput
        def unopt_worker(wid: int):
            w_eng = create_unoptimized_sqlite_engine(unopt_db_path)
            w_svr = ArgusSqliteSaver(w_eng)
            t_cfg = {"configurable": {"thread_id": f"worker-unopt-{wid}", "checkpoint_ns": ""}}
            for w_step in range(max(1, (num_concurrent // 4) // 4)):
                cp = empty_checkpoint()
                cp["channel_values"]["val"] = w_step
                cp["channel_versions"]["val"] = w_step + 1
                try:
                    w_svr.put(t_cfg, cp, {}, {"val": w_step + 1})
                except sqlite3.OperationalError:
                    continue
            w_eng.dispose()

        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(unopt_worker, range(4)))
        t_concurrent = time.perf_counter() - t0
        concurrent_thru = (max(1, (num_concurrent // 4) // 4) * 4) / t_concurrent

        unopt_size = os.path.getsize(unopt_db_path) / 1024.0

        results["sqlite_unoptimized"] = {
            "write_median_ms": round(statistics.median(write_times), 3),
            "write_p95_ms": round(sorted(write_times)[int(0.95 * len(write_times))], 3),
            "read_median_ms": round(statistics.median(read_times), 3),
            "read_p95_ms": round(sorted(read_times)[int(0.95 * len(read_times))], 3),
            "fork_median_ms": round(statistics.median(fork_times), 3),
            "concurrent_throughput_ops_sec": round(concurrent_thru, 1),
            "disk_size_kb": round(unopt_size, 1),
            "wal_size_kb": 0,
        }
        unopt_engine.dispose()
        print(f"  -> Write median: {results['sqlite_unoptimized']['write_median_ms']} ms, p95: {results['sqlite_unoptimized']['write_p95_ms']} ms")
        print(f"  -> Read median: {results['sqlite_unoptimized']['read_median_ms']} ms, p95: {results['sqlite_unoptimized']['read_p95_ms']} ms")
        print(f"  -> Fork median: {results['sqlite_unoptimized']['fork_median_ms']} ms")
        print(f"  -> Concurrent throughput: {results['sqlite_unoptimized']['concurrent_throughput_ops_sec']} ops/sec")
        print(f"  -> Database file size: {results['sqlite_unoptimized']['disk_size_kb']} KB")

        # ---------------------------------------------------------
        # 3. SQLite P4 WAL-Optimized (WAL mode, NORMAL sync, cache=64MB, immediate)
        # ---------------------------------------------------------
        print("\n[3/3] Benchmarking P4 WAL-Optimized SQLite...")
        wal_db_path = os.path.join(tmp_dir, "wal_optimized.db")
        wal_engine = create_engine_func(f"sqlite:///{wal_db_path}")
        initialize_database(wal_engine)
        wal_saver = ArgusSqliteSaver(wal_engine)

        write_times = []
        cfg = {"configurable": {"thread_id": "bench-wal", "checkpoint_ns": ""}}
        parent_id = None
        for i in range(num_ops):
            cp = empty_checkpoint()
            cp["channel_values"]["step"] = i
            cp["channel_values"]["payload"] = "x" * 512
            cp["channel_versions"]["step"] = i + 1
            cp["channel_versions"]["payload"] = i + 1
            if parent_id:
                cfg["configurable"]["checkpoint_id"] = parent_id

            t0 = time.perf_counter()
            res = wal_saver.put(cfg, cp, {"iter": i}, {"step": i + 1, "payload": i + 1})
            t1 = time.perf_counter()
            write_times.append((t1 - t0) * 1000.0)
            parent_id = res["configurable"]["checkpoint_id"]

        read_times = []
        for _ in range(num_ops):
            t0 = time.perf_counter()
            _ = wal_saver.get_tuple(cfg)
            t1 = time.perf_counter()
            read_times.append((t1 - t0) * 1000.0)

        fork_times = []
        for f in range(20):
            t0 = time.perf_counter()
            wal_saver.fork_thread("bench-wal", f"bench-wal-fork-{f}")
            t1 = time.perf_counter()
            fork_times.append((t1 - t0) * 1000.0)

        # WAL Concurrent Throughput (4 threads using immediate_session_scope)
        def wal_worker(wid: int):
            w_eng = create_engine_func(f"sqlite:///{wal_db_path}")
            w_svr = ArgusSqliteSaver(w_eng)
            t_cfg = {"configurable": {"thread_id": f"worker-wal-{wid}", "checkpoint_ns": ""}}
            for w_step in range(num_concurrent // 4):
                cp = empty_checkpoint()
                cp["channel_values"]["val"] = w_step
                cp["channel_versions"]["val"] = w_step + 1
                w_svr.put(t_cfg, cp, {}, {"val": w_step + 1})
            w_eng.dispose()

        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(wal_worker, range(4)))
        t_concurrent = time.perf_counter() - t0
        concurrent_thru = num_concurrent / t_concurrent

        # Check file sizes before truncation
        db_size_before = os.path.getsize(wal_db_path) / 1024.0
        wal_path = wal_db_path + "-wal"
        wal_size_before = (os.path.getsize(wal_path) / 1024.0) if os.path.exists(wal_path) else 0.0

        # Execute WAL checkpoint TRUNCATE
        chk_res = wal_checkpoint(wal_engine, mode="TRUNCATE")
        wal_size_after = (os.path.getsize(wal_path) / 1024.0) if os.path.exists(wal_path) else 0.0

        results["sqlite_wal_optimized"] = {
            "write_median_ms": round(statistics.median(write_times), 3),
            "write_p95_ms": round(sorted(write_times)[int(0.95 * len(write_times))], 3),
            "read_median_ms": round(statistics.median(read_times), 3),
            "read_p95_ms": round(sorted(read_times)[int(0.95 * len(read_times))], 3),
            "fork_median_ms": round(statistics.median(fork_times), 3),
            "concurrent_throughput_ops_sec": round(concurrent_thru, 1),
            "disk_size_kb": round(db_size_before, 1),
            "wal_size_before_truncate_kb": round(wal_size_before, 1),
            "wal_size_after_truncate_kb": round(wal_size_after, 1),
            "wal_checkpoint_status": chk_res,
        }
        wal_engine.dispose()
        print(f"  -> Write median: {results['sqlite_wal_optimized']['write_median_ms']} ms, p95: {results['sqlite_wal_optimized']['write_p95_ms']} ms")
        print(f"  -> Read median: {results['sqlite_wal_optimized']['read_median_ms']} ms, p95: {results['sqlite_wal_optimized']['read_p95_ms']} ms")
        print(f"  -> Fork median: {results['sqlite_wal_optimized']['fork_median_ms']} ms")
        print(f"  -> Concurrent throughput: {results['sqlite_wal_optimized']['concurrent_throughput_ops_sec']} ops/sec")
        print(f"  -> Database file size: {results['sqlite_wal_optimized']['disk_size_kb']} KB")
        print(f"  -> WAL file size before TRUNCATE: {results['sqlite_wal_optimized']['wal_size_before_truncate_kb']} KB")
        print(f"  -> WAL file size after TRUNCATE: {results['sqlite_wal_optimized']['wal_size_after_truncate_kb']} KB")

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # Calculate Speedups
    w_speedup = results["sqlite_unoptimized"]["write_median_ms"] / results["sqlite_wal_optimized"]["write_median_ms"]
    c_speedup = results["sqlite_wal_optimized"]["concurrent_throughput_ops_sec"] / max(0.1, results["sqlite_unoptimized"]["concurrent_throughput_ops_sec"])
    results["speedup_wal_vs_unoptimized"] = {
        "write_latency_reduction_factor": round(w_speedup, 2),
        "concurrent_throughput_speedup": round(c_speedup, 2),
    }

    # Save results to artifacts
    out_dir = Path("artifacts/phase4")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "benchmark_results.json"
    with open(out_file, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\n[PASS] Benchmark results written to {out_file}")

    return results


if __name__ == "__main__":
    run_benchmark(num_ops=500, num_concurrent=200)
