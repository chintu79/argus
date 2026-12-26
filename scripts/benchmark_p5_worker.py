"""Reproducible benchmark for ARGUS P5.4 Background Worker Pool & Execution Pipeline.

Measures:
1. Pickup Latency: Time between job enqueue and worker claim (started_at - created_at).
2. Raw Execution Time: Time spent executing evaluation inside worker.
3. Queue Overhead: Total turnaround time minus raw execution time.
4. Concurrency Throughput Scaling: Throughput (jobs/sec) with 1, 2, 4, and 8 worker processes.
5. Percentile Metrics: Median (p50) and 95th percentile (p95) for all measurements.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import statistics
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.queue.models import JobStatus
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import TenantModel
from agent_eval.worker.models import SupervisorConfig, WorkerConfig
from agent_eval.worker.supervisor import WorkerSupervisor
from agent_eval.worker.worker import Worker

logging.basicConfig(level=logging.WARNING)


def _percentile(data: list[float], p: float) -> float:
    """Calculate p-th percentile of data."""
    if not data:
        return 0.0
    sorted_data = sorted(data)
    idx = int(len(sorted_data) * (p / 100.0))
    idx = min(idx, len(sorted_data) - 1)
    return round(sorted_data[idx], 3)


def setup_benchmark_tenant(repo: JobQueueRepository, tenant_id: str = "bench_tenant") -> None:
    """Ensure benchmark tenant exists."""
    with session_scope(repo.session_factory) as session:
        existing = session.get(TenantModel, tenant_id)
        if not existing:
            session.add(TenantModel(tenant_id=tenant_id, name="Benchmark Tenant", is_active=True))


def cleanup_tenant_artifacts(tenant_id: str = "bench_tenant") -> None:
    """Remove benchmark artifacts."""
    target = Path("artifacts/tenants") / tenant_id
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)


def benchmark_pickup_and_execution_latencies(db_url: str, num_jobs: int = 40) -> dict[str, Any]:
    """Measure single-worker pickup latency, execution duration, and queue overhead."""
    print(f"\n[1/2] Measuring Pickup Latency & Execution Breakdown (N={num_jobs})...")
    repo = JobQueueRepository(db_url)
    setup_benchmark_tenant(repo)
    cleanup_tenant_artifacts()

    job_ids = []
    for i in range(num_jobs):
        job = repo.enqueue_job(
            config={
                "strategy": "STATIC",
                "token_budget": 500,
                "max_steps_per_run": 2,
                "fail_on_violation": True,
            },
            tenant_id="bench_tenant",
            priority=10,
        )
        job_ids.append(job.job_id)

    worker = Worker(
        WorkerConfig(
            database_url=db_url,
            worker_id="bench-worker-seq",
            poll_interval_seconds=0.01,
            lease_duration_seconds=10.0,
            heartbeat_interval_seconds=2.0,
        ),
        queue_repo=repo,
    )

    t0 = time.perf_counter()
    for _ in range(num_jobs):
        ran = worker.run_once()
        if not ran:
            break
    total_seq_duration = time.perf_counter() - t0

    pickup_latencies: list[float] = []
    execution_durations: list[float] = []
    turnaround_latencies: list[float] = []
    overhead_latencies: list[float] = []

    for jid in job_ids:
        status = repo.get_job_status(jid)
        if not status or status.status != JobStatus.COMPLETED:
            continue

        created = status.created_at
        started = status.started_at or created
        completed = status.completed_at or started

        pickup_ms = (started - created).total_seconds() * 1000.0
        exec_ms = (completed - started).total_seconds() * 1000.0
        turnaround_ms = (completed - created).total_seconds() * 1000.0
        overhead_ms = max(0.0, turnaround_ms - exec_ms)

        pickup_latencies.append(pickup_ms)
        execution_durations.append(exec_ms)
        turnaround_latencies.append(turnaround_ms)
        overhead_latencies.append(overhead_ms)

    cleanup_tenant_artifacts()

    return {
        "num_jobs": len(pickup_latencies),
        "total_duration_seconds": round(total_seq_duration, 3),
        "pickup_latency_ms": {
            "median": _percentile(pickup_latencies, 50),
            "p95": _percentile(pickup_latencies, 95),
            "mean": round(statistics.mean(pickup_latencies), 3) if pickup_latencies else 0.0,
        },
        "execution_duration_ms": {
            "median": _percentile(execution_durations, 50),
            "p95": _percentile(execution_durations, 95),
            "mean": round(statistics.mean(execution_durations), 3) if execution_durations else 0.0,
        },
        "total_turnaround_ms": {
            "median": _percentile(turnaround_latencies, 50),
            "p95": _percentile(turnaround_latencies, 95),
            "mean": round(statistics.mean(turnaround_latencies), 3) if turnaround_latencies else 0.0,
        },
        "queue_overhead_ms": {
            "median": _percentile(overhead_latencies, 50),
            "p95": _percentile(overhead_latencies, 95),
            "mean": round(statistics.mean(overhead_latencies), 3) if overhead_latencies else 0.0,
        },
    }


def benchmark_multiprocess_throughput_scaling(
    db_dir: str,
    worker_counts: list[int] | None = None,
    jobs_per_pool: int = 32,
) -> dict[str, Any]:
    """Measure throughput and latency scaling across 1, 2, 4, and 8 worker processes."""
    if worker_counts is None:
        worker_counts = [1, 2, 4, 8]

    scaling_results: dict[str, Any] = {}
    print(f"\n[2/2] Measuring Throughput Across Worker Pool Sizes {worker_counts} (N={jobs_per_pool} jobs/pool)...")

    strategies = ["STATIC", "RANDOM", "UNBRANCHED_ADAPTIVE", "STATE_BRANCHED_ADAPTIVE"]

    for w_count in worker_counts:
        pool_db_path = os.path.join(db_dir, f"bench_scaling_{w_count}.db")
        db_url = f"sqlite:///{pool_db_path}"
        repo = JobQueueRepository(db_url)
        setup_benchmark_tenant(repo)
        cleanup_tenant_artifacts()

        job_ids = []
        for i in range(jobs_per_pool):
            strat = strategies[i % len(strategies)]
            job = repo.enqueue_job(
                config={
                    "strategy": strat,
                    "token_budget": 500,
                    "max_steps_per_run": 2,
                    "fail_on_violation": True,
                },
                tenant_id="bench_tenant",
                priority=10,
            )
            job_ids.append(job.job_id)

        supervisor = WorkerSupervisor(
            SupervisorConfig(
                database_url=db_url,
                worker_count=w_count,
                poll_interval_seconds=0.01,
                lease_duration_seconds=5.0,
                heartbeat_interval_seconds=1.0,
            )
        )

        t0 = time.perf_counter()
        supervisor.start()

        # Wait until all jobs completed
        timeout = time.time() + 45.0
        while time.time() < timeout:
            all_done = True
            for jid in job_ids:
                st = repo.get_job_status(jid)
                if not st or st.status != JobStatus.COMPLETED:
                    all_done = False
                    break
            if all_done:
                break
            time.sleep(0.05)

        elapsed = time.perf_counter() - t0
        supervisor.stop()

        # Collect metrics
        completed_count = 0
        turnaround_times: list[float] = []
        pickup_times: list[float] = []

        for jid in job_ids:
            st = repo.get_job_status(jid)
            if st and st.status == JobStatus.COMPLETED:
                completed_count += 1
                c = st.created_at
                s = st.started_at or c
                e = st.completed_at or s
                pickup_times.append((s - c).total_seconds() * 1000.0)
                turnaround_times.append((e - c).total_seconds() * 1000.0)

        throughput = round(completed_count / elapsed, 2) if elapsed > 0 else 0.0

        scaling_results[f"{w_count}_workers"] = {
            "worker_count": w_count,
            "jobs_completed": completed_count,
            "elapsed_seconds": round(elapsed, 3),
            "throughput_jobs_per_sec": throughput,
            "pickup_latency_ms": {
                "median": _percentile(pickup_times, 50),
                "p95": _percentile(pickup_times, 95),
            },
            "turnaround_latency_ms": {
                "median": _percentile(turnaround_times, 50),
                "p95": _percentile(turnaround_times, 95),
            },
        }

        print(
            f"  - Workers: {w_count:2d} | Completed: {completed_count}/{jobs_per_pool} in {elapsed:.2f}s "
            f"| Throughput: {throughput:6.2f} jobs/s | Turnaround p50: {_percentile(turnaround_times, 50):6.2f}ms "
            f"| Turnaround p95: {_percentile(turnaround_times, 95):6.2f}ms"
        )
        cleanup_tenant_artifacts()

    return scaling_results


def run_benchmark() -> dict[str, Any]:
    print("=" * 70)
    print(" ARGUS P5.4 Background Worker Pool & Pipeline Benchmark")
    print("=" * 70)

    with tempfile.TemporaryDirectory(prefix="argus_p5_4_bench_") as tmp_dir:
        db_path = os.path.join(tmp_dir, "bench_primary.db")
        db_url = f"sqlite:///{db_path}"

        latency_metrics = benchmark_pickup_and_execution_latencies(db_url, num_jobs=40)
        scaling_metrics = benchmark_multiprocess_throughput_scaling(tmp_dir, worker_counts=[1, 2, 4, 8], jobs_per_pool=32)

        benchmark_summary = {
            "timestamp": datetime.now(UTC).isoformat(),
            "latency_breakdown": latency_metrics,
            "throughput_scaling": scaling_metrics,
        }

        output_file = Path("artifacts/phase5/benchmark_p5_worker_results.json")
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(benchmark_summary, f, indent=2)

        print(f"\n[OK] Benchmark results written to {output_file}")
        return benchmark_summary


if __name__ == "__main__":
    run_benchmark()
