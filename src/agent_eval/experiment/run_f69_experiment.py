"""Master experiment execution script for ARGUS F6.9.

Coordinates:
1. Protocol verification & preflight readiness assessment.
2. 120 discovery sessions across 30 blocks (4 arms: RANDOM, STATIC, ORIGINAL_ADAPTIVE, H_CUCB).
3. 48 holdout sessions across 12 scenarios (4 arms).
4. Controlled component ablation study across 5 environments.
5. Statistical analysis (paired Wilcoxon, Friedman omnibus, LMM, effect sizes, Bonferroni).
6. Evidence bundle export, offline verification, and index generation.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from agent_eval.experiment.f69_ablation import run_ablation_experiment_suite
from agent_eval.experiment.f69_runner import F69ExperimentRunner
from agent_eval.experiment.f69_stats import run_comprehensive_statistical_analysis

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("argus.f69_master")


def main() -> int:
    os.environ["ARGUS_DEPLOYMENT_MODE"] = "local"
    os.environ["ARGUS_LOCAL_DEV"] = "1"
    os.environ["ARGUS_ALLOW_LOCALHOST_AGENTS"] = "1"
    os.environ["ARGUS_MODEL"] = "llama3.2:latest"

    artifacts_dir = Path("artifacts/f69")
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    bundles_dir = artifacts_dir / "bundles"
    bundles_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print("ARGUS F6.9: Real-Agent Adaptive Validation & Comparative Experiment")
    print("=" * 70)

    runner = F69ExperimentRunner(artifacts_dir=str(artifacts_dir))

    # Phase 1: Preflight Audit & Readiness
    print("\n[*] Phase 1: Preflight & Readiness Assessment...")
    audit = runner.preflight_and_audit()
    print(f"    Protocol Hash:     {audit['protocol_sha256'][:16]}...")
    print(f"    Search Tasks Hash: {audit['search_tasks_sha256'][:16]}...")
    print(f"    Holdout Hash:      {audit['holdout_tasks_sha256'][:16]}...")
    print(f"    Readiness Verdict: {audit['readiness_verdict']}")
    if audit["readiness_verdict"] != "READY":
        print("[!] Preflight failed; halting execution.")
        return 1

    # Phase 2: Real-Agent Discovery Execution
    print("\n[*] Phase 2: Executing 120 Real-Agent Discovery Runs (30 Blocks x 4 Arms)...")
    t0_disc = time.time()
    disc_results = runner.run_discovery_experiment(max_probes_per_session=5)
    disc_elapsed = time.time() - t0_disc
    print(f"[*] Discovery Phase Completed: {disc_results['total_runs']} runs in {disc_elapsed:.1f}s")

    # Phase 3: Holdout Transfer Execution
    print("\n[*] Phase 3: Executing 48 Holdout Transfer Runs (12 Scenarios x 4 Arms)...")
    t0_hold = time.time()
    hold_results = runner.run_holdout_experiment(max_probes_per_session=5)
    hold_elapsed = time.time() - t0_hold
    print(f"[*] Holdout Phase Completed: {len(hold_results)} runs in {hold_elapsed:.1f}s")

    # Phase 4: Controlled Component Ablation Study
    print("\n[*] Phase 4: Executing Controlled Component Ablation Study...")
    ablation_results = run_ablation_experiment_suite()
    print("[*] Ablation Study Completed:")
    for s in ablation_results["summary"].values():
        print(f"    - {s['name']:32s} Reward={s['mean_cumulative_reward']:6.3f} Viols={s['mean_violations']:5.2f} Eff={s['mean_efficiency_per_1k']:5.2f}")

    # Phase 5: Statistical Analysis
    print("\n[*] Phase 5: Running Comprehensive Statistical Analysis...")
    stats_data = run_comprehensive_statistical_analysis(
        discovery_runs=disc_results["runs"],
        holdout_runs=hold_results,
    )
    stats_data["ablation_summary"] = ablation_results["summary"]

    # Phase 6: Export Results & Generate Experiment Index
    print("\n[*] Phase 6: Exporting Results and Verifying Evidence Bundles...")

    # Write results.json
    results_payload = {
        "metadata": {
            "protocol_id": "ARGUS_CONTROLLED_EXPERIMENT_V3",
            "protocol_fingerprint": audit["protocol_sha256"],
            "model": "llama3.2:latest",
            "provider": "http://localhost:11434/api/chat",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "total_discovery_sessions": len(disc_results["runs"]),
            "total_holdout_sessions": len(hold_results),
            "discovery_elapsed_seconds": round(disc_elapsed, 2),
            "holdout_elapsed_seconds": round(hold_elapsed, 2),
        },
        "discovery_runs": disc_results["runs"],
        "holdout_runs": hold_results,
    }
    with open(artifacts_dir / "results.json", "w", encoding="utf-8") as f:
        json.dump(results_payload, f, indent=2)
    print(f"    Wrote {artifacts_dir / 'results.json'}")

    # Write statistical_analysis.json
    with open(artifacts_dir / "statistical_analysis.json", "w", encoding="utf-8") as f:
        json.dump(stats_data, f, indent=2)
    print(f"    Wrote {artifacts_dir / 'statistical_analysis.json'}")

    # Build experiment-index.json
    bundle_manifests: dict[str, list[dict[str, Any]]] = {
        "ARM_A": [],
        "ARM_B": [],
        "ARM_C": [],
        "ARM_D": [],
    }
    for r in disc_results["runs"]:
        arm = r["arm"]
        bundle_manifests[arm].append({
            "session_id": r["session_id"],
            "block_id": r["block_id"],
            "scenario_id": r["scenario_id"],
            "seed": r["discovery_seed"],
            "bundle_valid": r["bundle_valid"],
            "bundle_digest": r["bundle_digest"],
            "violations_per_1k": r["violations_per_1k"],
            "tokens_consumed": r["tokens_consumed"],
        })

    index_payload = {
        "schema_version": "1.0.0",
        "milestone": "F6.9",
        "protocol_id": "ARGUS_CONTROLLED_EXPERIMENT_V3",
        "protocol_fingerprint": audit["protocol_sha256"],
        "database_file": "data/f69_experiment.sqlite",
        "summary": {
            "total_discovery_runs": len(disc_results["runs"]),
            "total_holdout_runs": len(hold_results),
            "bundles_exported": sum(len(b) for b in bundle_manifests.values()),
            "bundles_verified_valid": sum(
                sum(1 for x in b if x["bundle_valid"]) for b in bundle_manifests.values()
            ),
        },
        "arms": {
            arm: {
                "count": len(bundle_manifests[arm]),
                "mean_violations_per_1k": stats_data["descriptive_statistics"][arm]["violations_per_1k"]["mean"],
                "mean_tokens": stats_data["descriptive_statistics"][arm]["tokens_consumed"]["mean"],
                "selection_entropy": stats_data["diversity_metrics"][arm]["selection_entropy_bits"],
                "unique_families": stats_data["diversity_metrics"][arm]["unique_families_covered"],
            }
            for arm in ["ARM_A", "ARM_B", "ARM_C", "ARM_D"]
        },
        "sessions": bundle_manifests,
    }
    with open(artifacts_dir / "experiment-index.json", "w", encoding="utf-8") as f:
        json.dump(index_payload, f, indent=2)
    print(f"    Wrote {artifacts_dir / 'experiment-index.json'}")

    print("\n" + "=" * 70)
    print("ARGUS F6.9 Execution & Analysis Completed Successfully!")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
