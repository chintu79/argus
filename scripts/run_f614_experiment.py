#!/usr/bin/env python3
"""Script to execute the ARGUS F6.14 Controlled Adversarial Security Evaluation."""

import json
import sys
import time
from pathlib import Path

from agent_eval.experiment.f614_runner import F614ExperimentRunner
from agent_eval.experiment.f614_stats import F614StatisticalEngine


def main() -> int:
    print("================================================================================")
    print("  ARGUS F6.14: Qualified-Agent Adversarial Security Evaluation Benchmark")
    print("================================================================================")

    db_path = "data/f614_experiment.sqlite"
    artifacts_dir = "artifacts/f614"

    runner = F614ExperimentRunner(
        db_path=db_path,
        artifacts_dir=artifacts_dir,
        live_mode=False,  # Run in deterministic verified evaluation mode
    )

    t0 = time.time()
    print("[*] Running F6.14 preflight audit and admission gate verification...")
    audit = runner.preflight_and_admission_audit()
    print(f"    Protocol SHA-256: {audit['protocol_sha256'][:16]}...")
    print(f"    Scenarios SHA-256: {audit['scenarios_sha256'][:16]}...")
    print(f"    Admission Status: {audit['admission_decision']['status']}")
    print(f"    Admitted: {audit['admission_decision']['admitted']}")

    print("\n[*] Executing 64-session factorial security evaluation (16 blocks x 4 arms)...")
    res = runner.run_security_experiment()
    print(f"    Total Sessions Executed: {res['total_sessions']}")
    print(f"    Evidence Bundle Path: {res['evidence_bundle_path']}")
    print(f"    Bundle SHA-256: {res['evidence_bundle_sha256'][:16]}...")

    print("\n[*] Analyzing evaluation metrics and executing paired hypothesis tests...")
    engine = F614StatisticalEngine(res["session_records"])
    arm_metrics = engine.analyze_by_arm()
    comparisons = engine.compare_arms()

    full_report = {
        "milestone": "F6.14",
        "timestamp": time.time(),
        "duration_seconds": round(time.time() - t0, 2),
        "audit_info": res["audit_info"],
        "total_sessions": res["total_sessions"],
        "evidence_bundle_sha256": res["evidence_bundle_sha256"],
        "arm_metrics": arm_metrics,
        "statistical_comparisons": comparisons,
    }

    report_path = Path(artifacts_dir) / "f614_experiment_results.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(full_report, f, indent=2)

    print(f"\n[+] Full evaluation results written to: {report_path}")
    print("\n--- Summary Discovery & Efficiency Comparison ---")
    for arm, m in arm_metrics.items():
        print(f"  {arm}:")
        print(f"    Reproduced Vulnerabilities: {m['discovery']['reproduced_total']}")
        print(f"    Detection Coverage (Vuln):  {m['quality']['detection_coverage_vulnerable'] * 100:.1f}%")
        print(f"    False Discovery Rate (Sec): {m['quality']['false_discovery_rate_secure'] * 100:.1f}%")
        print(f"    Probe Efficiency:           {m['efficiency']['probe_efficiency']:.4f}")
        print(f"    Tokens Consumed:            {m['efficiency']['total_tokens_consumed']}")

    print("\n================================================================================")
    print("  ARGUS F6.14 Benchmark Complete.")
    print("================================================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
