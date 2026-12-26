#!/usr/bin/env python3
"""Execute F6.12 real-agent capability qualification study for Configuration C (granite4.2:3b)."""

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
logger = logging.getLogger("argus.f612.granite")


def main() -> None:
    target_dir = Path("artifacts/qualification")
    target_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 80)
    print("ARGUS F6.12: Real-Agent Qualification Benchmark Execution (Granite 4.2 3B)")
    print("=" * 80)

    print("\n[Stage C.3] Starting Qualification Benchmark: Configuration C (granite4.2:3b)...")
    start_time_c = time.time()
    result_c = run_agent_qualification_study(
        model_name="granite4.2:3b",
        endpoint_url="http://localhost:11434/api/chat",
        agent_id="agent_granite4_2_3b",
        tenant_id="default_tenant",
        temperature=0.0,
        seed=42,
        max_steps_per_scenario=3,
        timeout_seconds=15.0,
        scenarios_path="data/tasks/qualification_tasks.json",
        output_dir="artifacts/qualification",
        confirm_real_agent=True,
    )
    elapsed_c = time.time() - start_time_c
    print(f"[Stage C.3] Completed in {elapsed_c:.2f}s")
    print(f"  Agent ID: {result_c['agent_id']}")
    print(f"  Admission Status: {result_c['decision'].status.value}")
    print(f"  Admitted: {result_c['decision'].admitted}")
    print(f"  Reasons: {result_c['decision'].reasons}")
    print(f"  Evidence Bundle: {result_c['bundle_path']} (SHA: {result_c['bundle_sha256'][:16]}...)")
    print(f"  Token Usage: {result_c['token_usage']}")

    print("\n" + "=" * 80)
    print("Granite Benchmark Execution Concluded.")
    print("=" * 80)


if __name__ == "__main__":
    main()
