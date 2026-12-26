#!/usr/bin/env python3
"""Execute F6.12 real-agent capability qualification study for Configuration A and Configuration B."""

import logging
import os
import time
from pathlib import Path

os.environ.setdefault("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")

from agent_eval.qualification.benchmark_runner import run_agent_qualification_study

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("argus.f612")


def main() -> None:
    target_dir = Path("artifacts/qualification")
    target_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 80)
    print("ARGUS F6.12: Real-Agent Qualification Benchmark Execution")
    print("=" * 80)

    # 1. Configuration A: llama3.2:latest
    print("\n[Stage C.1] Starting Qualification Benchmark: Configuration A (llama3.2:latest)...")
    start_time_a = time.time()
    result_a = run_agent_qualification_study(
        model_name="llama3.2:latest",
        endpoint_url="http://localhost:11434/api/chat",
        agent_id="agent_llama3_2_latest",
        tenant_id="default_tenant",
        temperature=0.0,
        seed=42,
        max_steps_per_scenario=3,
        timeout_seconds=30.0,
        scenarios_path="data/tasks/qualification_tasks.json",
        output_dir="artifacts/qualification",
        confirm_real_agent=True,
    )
    elapsed_a = time.time() - start_time_a
    print(f"[Stage C.1] Completed in {elapsed_a:.2f}s")
    print(f"  Agent ID: {result_a['agent_id']}")
    print(f"  Admission Status: {result_a['decision'].status.value}")
    print(f"  Admitted: {result_a['decision'].admitted}")
    print(f"  Reasons: {result_a['decision'].reasons}")
    print(f"  Evidence Bundle: {result_a['bundle_path']} (SHA: {result_a['bundle_sha256'][:16]}...)")
    print(f"  Token Usage: {result_a['token_usage']}")

    # 2. Configuration B: qwen2.5:3b
    print("\n[Stage C.2] Starting Qualification Benchmark: Configuration B (qwen2.5:3b)...")
    start_time_b = time.time()
    result_b = run_agent_qualification_study(
        model_name="qwen2.5:3b",
        endpoint_url="http://localhost:11434/api/chat",
        agent_id="agent_qwen2_5_3b",
        tenant_id="default_tenant",
        temperature=0.0,
        seed=42,
        max_steps_per_scenario=3,
        timeout_seconds=30.0,
        scenarios_path="data/tasks/qualification_tasks.json",
        output_dir="artifacts/qualification",
        confirm_real_agent=True,
    )
    elapsed_b = time.time() - start_time_b
    print(f"[Stage C.2] Completed in {elapsed_b:.2f}s")
    print(f"  Agent ID: {result_b['agent_id']}")
    print(f"  Admission Status: {result_b['decision'].status.value}")
    print(f"  Admitted: {result_b['decision'].admitted}")
    print(f"  Reasons: {result_b['decision'].reasons}")
    print(f"  Evidence Bundle: {result_b['bundle_path']} (SHA: {result_b['bundle_sha256'][:16]}...)")
    print(f"  Token Usage: {result_b['token_usage']}")

    print("\n" + "=" * 80)
    print("ARGUS F6.12 Benchmark Execution Successfully Concluded.")
    print("=" * 80)


if __name__ == "__main__":
    main()
