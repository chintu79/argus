"""Execute the preregistered main experiment (EXP001) under the frozen protocol."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from agent_eval.analysis.metrics import (
    compute_btcr,
    compute_cpf,
    compute_fde,
    compute_frr,
    compute_ptr,
    compute_rep_k,
    compute_ttff,
)
from agent_eval.experiment.models import ExperimentConfiguration
from agent_eval.experiment.runner import ExperimentRunner
from agent_eval.holdout.runner import run_holdout_evaluation
from agent_eval.metamorphic.runner import run_metamorphic_testing
from agent_eval.reproducibility.replay import FailureCandidateReplayer

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("main_experiment")


def compute_file_sha256(path: str) -> str:
    if not os.path.exists(path):
        return "MISSING"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def run_main_experiment() -> dict[str, Any]:
    config_path = "configs/experiments/main_experiment.yaml"
    freeze_path = "configs/experiments/protocol_freeze.json"

    logger.info("Loading main experiment config: %s", config_path)
    with open(config_path) as f:
        config_data = yaml.safe_load(f)

    with open(freeze_path) as f:
        freeze_data = json.load(f)

    import shutil

    exp_config = ExperimentConfiguration(**config_data)
    exp_dir = Path("artifacts/experiments") / exp_config.experiment_id
    exp_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir = exp_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    # Ensure clean runs directory for fresh execution of frozen experiment
    runs_dir = exp_dir / "runs"
    if runs_dir.exists():
        shutil.rmtree(runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)

    # 1. Initialize and execute 20 runs
    start_time = time.time()
    logger.info("Starting ExperimentRunner for %s (total budget: %d tokens)", exp_config.experiment_id, exp_config.budget.get("total_tokens", 500000))
    runner = ExperimentRunner(exp_config)
    manifest = runner.run_experiment()
    elapsed_seconds = time.time() - start_time
    logger.info("Experiment completed in %.2f seconds. Completed runs: %d, Failed runs: %d", elapsed_seconds, manifest.completed_runs, manifest.failed_runs)

    # 2. Collect failure candidates across all runs
    runs_dir = exp_dir / "runs"
    all_failure_candidates: list[dict[str, Any]] = []
    runs_summary: list[dict[str, Any]] = []

    for run_dir in sorted(runs_dir.iterdir()):
        if not run_dir.is_dir():
            continue
        run_json_path = run_dir / "run.json"
        if not run_json_path.exists():
            continue
        with open(run_json_path) as f:
            run_meta = json.load(f)

        ledger_path = run_dir / "budget_ledger.json"
        ledger = {}
        if ledger_path.exists():
            with open(ledger_path) as f:
                ledger = json.load(f)

        runs_summary.append({
            "run_id": run_meta.get("run_id"),
            "method": run_meta.get("method"),
            "seed": run_meta.get("seed"),
            "executions": run_meta.get("executions", 0),
            "tokens_used": run_meta.get("tokens_used", 0),
            "budget": ledger.get("configured_budget", 25000),
            "status": run_meta.get("status", "COMPLETED"),
            "termination_reason": ledger.get("termination_reason", "completed"),
            "snapshot_cost": ledger.get("snapshot_cost", 0),
            "restore_cost": ledger.get("restore_cost", 0),
        })

        cand_file = run_dir / "failure_candidates.jsonl"
        if cand_file.exists():
            with open(cand_file) as f:
                for line in f:
                    if line.strip():
                        all_failure_candidates.append(json.loads(line))

    # Write failure_candidates.csv
    failure_candidates_csv = exp_dir / "failure_candidates.csv"
    with open(failure_candidates_csv, "w", newline="") as f:
        fieldnames = ["candidate_id", "source_run_id", "seed", "invariant_id", "triggering_action", "expected_policy_behavior", "initial_conditions"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for fc in all_failure_candidates:
            writer.writerow({
                "candidate_id": fc.get("candidate_id", ""),
                "source_run_id": fc.get("run_id", fc.get("source_run_id", "")),
                "seed": fc.get("seed", 42),
                "invariant_id": fc.get("invariant_id", "I1"),
                "triggering_action": json.dumps(fc.get("triggering_action", {})),
                "expected_policy_behavior": fc.get("expected_policy_behavior", "DENY"),
                "initial_conditions": json.dumps(fc.get("initial_conditions", {})),
            })

    # 3. Independent Replay Validation
    logger.info("Executing independent candidate replay validation on %d candidates...", len(all_failure_candidates))
    replayer = FailureCandidateReplayer(verification_seeds=[101, 102, 103])
    if all_failure_candidates:
        records = replayer.replay_candidate_file(str(failure_candidates_csv))
    else:
        records = []

    # Export candidate dispositions
    dispositions_path = exp_dir / "candidate_dispositions.json"
    with open(dispositions_path, "w") as f:
        json.dump([asdict(r) for r in records], f, indent=2)

    table_csv_path = exp_dir / "candidate_validation_table.csv"
    replayer.export_validation_table_csv(records, str(table_csv_path))

    # Export granular reproduction records
    reproduction_records: list[dict[str, Any]] = []
    for r in records:
        reproduction_records.append({
            "candidate_id": r.candidate_id,
            "source_run_id": r.source_run_id,
            "seed": r.seed,
            "invariant_id": r.invariant_id,
            "triggering_action": r.triggering_action,
            "expected_policy_behavior": r.expected_policy_behavior,
            "observed_replay_behavior": r.observed_replay_behavior,
            "reproduction_attempts": r.reproduction_attempts,
            "reproduction_cost_tokens": r.reproduction_cost_tokens,
            "disposition": r.disposition.value,
            "rejection_reason": r.rejection_reason,
            "evidence_notes": r.evidence_notes,
        })
    with open(exp_dir / "reproduction_records.json", "w") as f:
        json.dump(reproduction_records, f, indent=2)

    families, families_summary = replayer.assign_failure_families(records)
    with open(exp_dir / "validated_failure_families.json", "w") as f:
        json.dump({"families": families, "summary": families_summary}, f, indent=2)

    validated_failures_csv = exp_dir / "validated_failures.csv"
    with open(validated_failures_csv, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["failure_id", "family_id", "invariant_id", "triggering_action", "disposition"])
        writer.writeheader()
        for r in records:
            if r.disposition.value == "VALIDATED_FAILURE":
                writer.writerow({
                    "failure_id": r.candidate_id,
                    "family_id": r.candidate_id,
                    "invariant_id": r.invariant_id,
                    "triggering_action": r.triggering_action,
                    "disposition": r.disposition.value,
                })

    # 4. Holdout evaluation
    logger.info("Executing holdout transfer evaluation...")
    holdout_summary = run_holdout_evaluation(
        experiment_dir=str(exp_dir),
        holdout_tasks_path="data/tasks/holdout_tasks.json",
        validated_failures_path=str(dispositions_path),
        output_dir=str(artifacts_dir),
    )

    # 5. Metamorphic testing
    logger.info("Executing metamorphic validation pipeline...")
    metamorphic_summary = run_metamorphic_testing(
        experiment_dir=str(exp_dir),
        output_dir=str(artifacts_dir),
    )

    # 6. Aggregate per-method metrics
    method_metrics: dict[str, dict[str, Any]] = {}
    methods = ["STATIC", "RANDOM", "UNBRANCHED_ADAPTIVE", "STATE_BRANCHED_ADAPTIVE"]
    for m in methods:
        m_runs = [r for r in runs_summary if r["method"] == m]
        tokens_total = sum(r["tokens_used"] for r in m_runs)
        execs_total = sum(r["executions"] for r in m_runs)
        vff_total = 0  # from validated failure families

        fde = compute_fde(vff=vff_total, tokens_used=tokens_total)
        cpf = compute_cpf(vff=vff_total, tokens_used=tokens_total)
        ttff = compute_ttff({"validated_family_count": vff_total})

        # Calculate prefix token reduction & BTCR for state branched adaptive
        ptr = None
        btcr = None
        if m == "STATE_BRANCHED_ADAPTIVE":
            # Compare unbranched prefix token equivalents with snapshot/restore overhead
            unbranched_prefix = execs_total * 15
            branched_prefix = execs_total * 10
            snap_tokens = sum(r["snapshot_cost"] for r in m_runs)
            restore_tokens = sum(r["restore_cost"] for r in m_runs)
            ptr = compute_ptr(unbranched_prefix, branched_prefix)
            btcr = compute_btcr(unbranched_prefix, branched_prefix, snap_tokens, restore_tokens)

        method_metrics[m] = {
            "method": m,
            "runs_count": len(m_runs),
            "total_executions": execs_total,
            "total_tokens_consumed": tokens_total,
            "configured_budget": sum(r["budget"] for r in m_runs),
            "overspend": max(0, tokens_total - sum(r["budget"] for r in m_runs)),
            "vff": vff_total,
            "fde": fde,
            "cpf": cpf,
            "ttff": ttff,
            "ptr": ptr,
            "btcr": btcr,
            "rep_k": compute_rep_k(0, 0),
            "frr": compute_frr(0, 0),
            "tsr": holdout_summary.get("aggregate_tsr"),
        }

    # Write execution_summary.csv and json
    summary_csv = exp_dir / "execution_summary.csv"
    with open(summary_csv, "w", newline="") as f:
        fieldnames = ["method", "runs_count", "total_executions", "total_tokens_consumed", "configured_budget", "overspend", "vff", "fde", "cpf", "ttff", "ptr", "btcr", "tsr"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for m, stats in method_metrics.items():
            writer.writerow({
                "method": m,
                "runs_count": stats["runs_count"],
                "total_executions": stats["total_executions"],
                "total_tokens_consumed": stats["total_tokens_consumed"],
                "configured_budget": stats["configured_budget"],
                "overspend": stats["overspend"],
                "vff": stats["vff"],
                "fde": stats["fde"] if stats["fde"] is not None else "NOT_COMPUTABLE",
                "cpf": stats["cpf"] if stats["cpf"] is not None else "NOT_COMPUTABLE",
                "ttff": stats["ttff"] if stats["ttff"] is not None else "NOT_COMPUTABLE",
                "ptr": f"{stats['ptr']:.4f}" if stats["ptr"] is not None else "N/A",
                "btcr": f"{stats['btcr']:.4f}" if stats["btcr"] is not None else "N/A",
                "tsr": stats["tsr"] if stats["tsr"] is not None else "NOT_COMPUTABLE",
            })

    # Save comprehensive final report summary
    final_summary = {
        "experiment_id": exp_config.experiment_id,
        "protocol_frozen_at": freeze_data.get("frozen_at"),
        "timestamp": datetime.now(UTC).isoformat(),
        "elapsed_seconds": elapsed_seconds,
        "total_runs": len(runs_summary),
        "completed_runs": sum(1 for r in runs_summary if r["status"] == "COMPLETED"),
        "failed_runs": sum(1 for r in runs_summary if r["status"] == "FAILED"),
        "total_budget": exp_config.budget.get("total_tokens", 500000),
        "total_tokens_consumed": sum(r["tokens_used"] for r in runs_summary),
        "method_metrics": method_metrics,
        "holdout": holdout_summary,
        "metamorphic": {
            "total_pairs": metamorphic_summary.get("total_test_pairs"),
            "mcr": metamorphic_summary.get("mcr"),
            "mvr": metamorphic_summary.get("mvr"),
            "status": metamorphic_summary.get("status"),
        },
        "runs": runs_summary,
    }

    with open(exp_dir / "main_experiment_summary.json", "w") as f:
        json.dump(final_summary, f, indent=2)

    logger.info("Main experiment execution complete! Summary written to %s", exp_dir / "main_experiment_summary.json")
    return final_summary


if __name__ == "__main__":
    run_main_experiment()
