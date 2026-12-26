"""Reproducible multi-process benchmark for ARGUS P5.1 Persistent Job Queue & State Engine.

Measures:
- Enqueue latency (median, p95)
- Claim latency (median, p95)
- Heartbeat latency (median, p95)
- Completion latency (median, p95)
- Recovery scan latency (median, p95)
- Concurrent claiming & completion throughput across 4, 8, and 12 real worker processes.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from agent_eval.queue import JobQueueRepository


def _worker_process_loop(
    db_path: str,
    worker_id: str,
    result_queue: mp.Queue,
) -> None:
    """Worker process loop that claims, heartbeats, and completes jobs from the queue."""
    repo = JobQueueRepository(db_path)
    claim_times: list[float] = []
    completed_count = 0

    while True:
        t0 = time.perf_counter()
        job = repo.claim_next_job(worker_id=worker_id, lease_duration_seconds=30)
        t1 = time.perf_counter()

        if job is None:
            # Queue drained
            break

        claim_times.append((t1 - t0) * 1000.0)  # ms

        # Simulate evaluation step + heartbeat
        repo.heartbeat(job.job_id, worker_id, job.fencing_token, lease_duration_seconds=30)

        # Complete job
        repo.complete_job(
            job_id=job.job_id,
            worker_id=worker_id,
            fencing_token=job.fencing_token,
            result_summary={"worker": worker_id, "status": "PASS"},
        )
        completed_count += 1

    result_queue.put({
        "worker_id": worker_id,
        "completed_count": completed_count,
        "claim_times": claim_times,
    })


def run_job_queue_benchmark() -> dict[str, Any]:
    print("=== Starting ARGUS P5.1 Job Queue & State Engine Benchmark ===")
    results: dict[str, Any] = {}
    tmp_dir = tempfile.mkdtemp(prefix="argus_p5_bench_")

    try:
        db_path = os.path.join(tmp_dir, "bench_queue.db")
        repo = JobQueueRepository(db_path)

        # -----------------------------------------------------------------
        # 1. Single-Operation Latency Benchmarks (300 iterations)
        # -----------------------------------------------------------------
        print("\n[1/4] Measuring Sequential Operation Latencies (N=300)...")
        enqueue_times: list[float] = []
        claim_times: list[float] = []
        heartbeat_times: list[float] = []
        complete_times: list[float] = []

        for i in range(300):
            t0 = time.perf_counter()
            _ = repo.enqueue_job({"eval_id": f"eval-{i}", "seed": i}, priority=10)
            t1 = time.perf_counter()
            enqueue_times.append((t1 - t0) * 1000.0)

            t0 = time.perf_counter()
            claimed = repo.claim_next_job(worker_id="bench-worker-seq", lease_duration_seconds=60)
            t1 = time.perf_counter()
            claim_times.append((t1 - t0) * 1000.0)

            assert claimed is not None
            t0 = time.perf_counter()
            repo.heartbeat(claimed.job_id, "bench-worker-seq", claimed.fencing_token)
            t1 = time.perf_counter()
            heartbeat_times.append((t1 - t0) * 1000.0)

            t0 = time.perf_counter()
            repo.complete_job(
                claimed.job_id,
                "bench-worker-seq",
                claimed.fencing_token,
                {"status": "DONE"},
            )
            t1 = time.perf_counter()
            complete_times.append((t1 - t0) * 1000.0)

        # -----------------------------------------------------------------
        # 2. Recovery Scan Latency Benchmark (100 iterations)
        # -----------------------------------------------------------------
        print("[2/4] Measuring Orphan Recovery Scan Latencies (N=100)...")
        recovery_times: list[float] = []
        for _ in range(100):
            t0 = time.perf_counter()
            repo.recover_expired_jobs()
            t1 = time.perf_counter()
            recovery_times.append((t1 - t0) * 1000.0)

        results["single_operation_latencies_ms"] = {
            "enqueue": {
                "median": round(statistics.median(enqueue_times), 3),
                "p95": round(sorted(enqueue_times)[int(0.95 * len(enqueue_times))], 3),
            },
            "claim": {
                "median": round(statistics.median(claim_times), 3),
                "p95": round(sorted(claim_times)[int(0.95 * len(claim_times))], 3),
            },
            "heartbeat": {
                "median": round(statistics.median(heartbeat_times), 3),
                "p95": round(sorted(heartbeat_times)[int(0.95 * len(heartbeat_times))], 3),
            },
            "complete": {
                "median": round(statistics.median(complete_times), 3),
                "p95": round(sorted(complete_times)[int(0.95 * len(complete_times))], 3),
            },
            "recovery_scan": {
                "median": round(statistics.median(recovery_times), 3),
                "p95": round(sorted(recovery_times)[int(0.95 * len(recovery_times))], 3),
            },
        }

        print(f"  -> Enqueue: median {results['single_operation_latencies_ms']['enqueue']['median']} ms, p95 {results['single_operation_latencies_ms']['enqueue']['p95']} ms")
        print(f"  -> Claim:   median {results['single_operation_latencies_ms']['claim']['median']} ms, p95 {results['single_operation_latencies_ms']['claim']['p95']} ms")
        print(f"  -> Heartbeat: median {results['single_operation_latencies_ms']['heartbeat']['median']} ms, p95 {results['single_operation_latencies_ms']['heartbeat']['p95']} ms")
        print(f"  -> Complete: median {results['single_operation_latencies_ms']['complete']['median']} ms, p95 {results['single_operation_latencies_ms']['complete']['p95']} ms")
        print(f"  -> Recovery Scan: median {results['single_operation_latencies_ms']['recovery_scan']['median']} ms, p95 {results['single_operation_latencies_ms']['recovery_scan']['p95']} ms")

        # -----------------------------------------------------------------
        # 3. Multi-Process Concurrency Throughput (4, 8, 12 Worker Processes)
        # -----------------------------------------------------------------
        print("\n[3/4] Measuring Multi-Process Concurrent Throughput (4, 8, 12 workers)...")
        results["multiprocess_concurrency"] = {}

        for num_workers in (4, 8, 12):
            total_jobs = 120
            # Pre-enqueue jobs
            for j in range(total_jobs):
                repo.enqueue_job({"worker_scaling_test": j}, priority=10)

            result_q: mp.Queue = mp.Queue()
            processes: list[mp.Process] = []

            for w_idx in range(num_workers):
                p = mp.Process(
                    target=_worker_process_loop,
                    args=(db_path, f"worker-proc-{num_workers}-{w_idx}", result_q),
                )
                processes.append(p)

            t0 = time.perf_counter()
            for p in processes:
                p.start()
            for p in processes:
                p.join()
            total_time = time.perf_counter() - t0

            # Gather metrics
            all_claim_times: list[float] = []
            total_completed = 0
            while not result_q.empty():
                worker_data = result_q.get()
                total_completed += worker_data["completed_count"]
                all_claim_times.extend(worker_data["claim_times"])

            thru = round(total_completed / max(0.001, total_time), 1)
            med_claim = round(statistics.median(all_claim_times), 3) if all_claim_times else 0.0
            p95_claim = round(sorted(all_claim_times)[int(0.95 * len(all_claim_times))], 3) if all_claim_times else 0.0

            results["multiprocess_concurrency"][f"{num_workers}_workers"] = {
                "worker_count": num_workers,
                "jobs_completed": total_completed,
                "total_duration_sec": round(total_time, 3),
                "throughput_jobs_sec": thru,
                "claim_latency_median_ms": med_claim,
                "claim_latency_p95_ms": p95_claim,
            }
            print(f"  -> {num_workers} Workers: {total_completed} jobs in {total_time:.2f}s | Throughput: {thru} jobs/sec | Claim median: {med_claim} ms, p95: {p95_claim} ms")

        # -----------------------------------------------------------------
        # 4. Save Artifacts
        # -----------------------------------------------------------------
        print("\n[4/4] Writing Benchmark Results...")
        out_dir = Path("artifacts/phase5")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "benchmark_p5_results.json"
        with open(out_file, "w") as f:
            json.dump(results, f, indent=2)
        print(f"[PASS] Benchmark results saved to {out_file}")

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return results


if __name__ == "__main__":
    run_job_queue_benchmark()
