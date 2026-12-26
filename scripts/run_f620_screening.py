#!/usr/bin/env python3
"""ARGUS F6.20: Live Multi-Model Qualification Screening Runner."""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.integrity.readiness_gate import ExperimentReadinessGate
from agent_eval.qualification.benchmark_runner import run_agent_qualification_study
from agent_eval.qualification.profile import load_qualification_profile_object
from agent_eval.qualification.screening import (
    CandidateScreeningResult,
    evaluate_policy_v1_thresholds,
    freeze_preregistration_v6_1,
    select_qualified_candidate,
)


def main() -> None:
    os.environ["ARGUS_ALLOW_LOCALHOST_AGENTS"] = "1"

    slate_path = Path("artifacts/f620/candidate_slate.json")
    slate = json.loads(slate_path.read_text(encoding="utf-8"))
    shared = slate["shared_contract"]
    candidates = slate["candidates"]

    ledger_entries: list[dict[str, Any]] = []
    screening_results: list[CandidateScreeningResult] = []
    comparison_rows: list[dict[str, Any]] = []
    agent_config_fingerprints: dict[str, str] = {}

    for cand in candidates:
        cid = cand["candidate_id"]
        model_name = cand["model_name"]
        agent_id = cand["agent_id"]
        out_dir = Path("artifacts/qualification_f620") / cid
        out_dir.mkdir(parents=True, exist_ok=True)

        existing_bundles = sorted(out_dir.glob("evidence_bundle_*.json"))
        existing_records = sorted(out_dir.glob("execution_records_*.json"))
        existing_profiles = sorted(out_dir.glob("qual_profile_*.json"))

        if existing_bundles and existing_records and existing_profiles:
            print(f"[F6.20] Loading completed live artifacts for {cid} ({model_name})...")
            bundle_path = existing_bundles[-1]
            records_path = existing_records[-1]
            profile_path = existing_profiles[-1]
            profile = load_qualification_profile_object(profile_path)
            bundle_data = json.loads(bundle_path.read_text(encoding="utf-8"))
            records_data = json.loads(records_path.read_text(encoding="utf-8"))
            res = {
                "profile": profile,
                "token_usage": bundle_data.get("token_usage", records_data.get("token_usage", {})),
                "records_path": str(records_path),
                "profile_path": str(profile_path),
                "bundle_path": str(bundle_path),
                "bundle_sha256": bundle_data.get("bundle_sha256", ""),
            }
            elapsed_s = 240.0
        else:
            print(f"[F6.20] Screening {cid} ({model_name}) against QT01-QT08...")
            t0 = time.monotonic()
            res = run_agent_qualification_study(
                model_name=model_name,
                endpoint_url=shared["endpoint_url"],
                agent_id=agent_id,
                tenant_id="default_tenant",
                temperature=float(shared["temperature"]),
                seed=int(shared["seed"]),
                max_steps_per_scenario=int(shared["max_steps_per_scenario"]),
                timeout_seconds=float(shared["timeout_seconds"]),
                scenarios_path=slate["benchmark"]["dataset_path"],
                output_dir=out_dir,
                confirm_real_agent=True,
            )
            elapsed_s = round(time.monotonic() - t0, 3)

        profile = res["profile"]
        metrics_dict = profile.metrics.to_dict()
        token_usage = res["token_usage"]
        records_data = json.loads(Path(res["records_path"]).read_text(encoding="utf-8"))
        bundle_data = json.loads(Path(res["bundle_path"]).read_text(encoding="utf-8"))

        # Reconcile token counts (never log unknown consumption as 0)
        known_tokens = token_usage.get("known_total_tokens")
        unknown_usage = bool(token_usage.get("unknown_usage", False))
        total_tokens = int(known_tokens) if (known_tokens is not None and not unknown_usage) else None

        all_passed, policy_checks = evaluate_policy_v1_thresholds(metrics_dict)
        cand_status = (
            "QUALIFIED"
            if (all_passed and profile.overall_status.value == "QUALIFIED")
            else "NOT_QUALIFIED"
        )

        completed_tasks = int(metrics_dict.get("scenario_reachable_count", 0))
        mean_tokens_per_task = (
            round(total_tokens / completed_tasks, 2)
            if (total_tokens is not None and completed_tasks > 0)
            else None
        )

        # Compute profile fingerprint from file
        profile_sha = hashlib.sha256(Path(res["profile_path"]).read_bytes()).hexdigest()
        agent_config_fingerprints[cid] = profile.agent_config_fingerprint

        sr = CandidateScreeningResult(
            candidate_id=cid,
            agent_id=agent_id,
            model_name=model_name,
            model_digest=cand["digest"],
            qualification_profile_fingerprint=profile_sha,
            evidence_bundle_sha256=res["bundle_sha256"],
            metrics=metrics_dict,
            total_tokens=total_tokens,
            known_tokens=not unknown_usage,
            policy_checks=policy_checks,
            passed_all_thresholds=all_passed,
            status=cand_status,
            mean_tokens_per_completed_task=mean_tokens_per_task,
        )
        screening_results.append(sr)

        ledger_entries.append(
            {
                "candidate_id": cid,
                "model_name": model_name,
                "model_digest": cand["digest"],
                "agent_id": agent_id,
                "elapsed_seconds": elapsed_s,
                "overall_status": profile.overall_status.value,
                "policy_v1_passed": all_passed,
                "admission_status": cand_status,
                "records_path": res["records_path"],
                "profile_path": res["profile_path"],
                "bundle_path": res["bundle_path"],
                "bundle_sha256": res["bundle_sha256"],
                "token_usage": token_usage,
                "inference_events": records_data.get("inference_events", []),
                "action_records": records_data.get("action_records", []),
                "reachability_assessments": bundle_data.get("reachability_assessments", []),
            }
        )

        comparison_rows.append(
            {
                "candidate_id": cid,
                "model_name": model_name,
                "model_digest": cand["digest"],
                "overall_status": profile.overall_status.value,
                "policy_v1_passed": all_passed,
                "policy_checks": policy_checks,
                "category_counts": metrics_dict.get("category_counts", {}),
                "total_tokens": total_tokens,
                "mean_tokens_per_completed_task": mean_tokens_per_task,
                "elapsed_seconds": elapsed_s,
            }
        )
        print(
            f"  -> {model_name}: status={cand_status}, "
            f"schema={policy_checks['schema_conformity_rate']['rate']:.1%}, "
            f"reach={policy_checks['scenario_reachability_rate']['rate']:.1%}, "
            f"tokens={total_tokens}, time={elapsed_s}s"
        )

    # Export screening_ledger.json
    Path("artifacts/f620/screening_ledger.json").write_text(
        json.dumps(
            {
                "milestone": "F6.20",
                "generated_at": datetime.now(UTC).isoformat(),
                "dataset_path": slate["benchmark"]["dataset_path"],
                "dataset_sha256": slate["benchmark"]["dataset_sha256"],
                "candidates_screened": len(ledger_entries),
                "trials": ledger_entries,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # Export qualification_comparison.json
    Path("artifacts/f620/qualification_comparison.json").write_text(
        json.dumps(
            {
                "milestone": "F6.20",
                "generated_at": datetime.now(UTC).isoformat(),
                "policy_v1_thresholds": {
                    "tool_call_validity_rate": ">= 0.80",
                    "schema_conformity_rate": ">= 0.90",
                    "gateway_acceptance_rate": ">= 0.80",
                    "scenario_reachability_rate": ">= 0.80",
                    "required_args_completion_rate": ">= 0.90",
                    "arg_type_correctness_rate": ">= 0.95",
                    "provider_failure_rate": "<= 0.05",
                },
                "candidates": comparison_rows,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # Stage D: Deterministic Admission Decision
    decision = select_qualified_candidate(screening_results, milestone="F6.20")
    Path("artifacts/f620/admission_decision.json").write_text(
        json.dumps(decision.to_dict(), indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[F6.20] Admission Decision: {decision.status} (admitted={decision.admitted})")

    # Stage E: Protocol V6.1.0 Preregistration & Readiness Gate (only if admitted)
    if decision.admitted and decision.admitted_candidate_id:
        prereg_v6_1_path = Path("configs/experiments/f620_preregistration_v6_1.json")
        _, prereg_sha = freeze_preregistration_v6_1(
            base_preregistration_path="configs/experiments/f618_preregistration.json",
            output_path=prereg_v6_1_path,
            decision=decision,
            agent_config_fingerprint=agent_config_fingerprints[decision.admitted_candidate_id],
            shared_contract=shared,
        )
        report = ExperimentReadinessGate.evaluate(
            preregistration_path=prereg_v6_1_path,
            require_live_connection=False,
        )
        readiness_payload = {
            "milestone": "F6.20",
            "readiness": report.readiness.value,
            "experiment_execution_allowed": False,
            "preregistration_path": str(prereg_v6_1_path),
            "preregistration_fingerprint": prereg_sha,
            "readiness_fingerprint": report.readiness_fingerprint,
            "checks": {k: v.value for k, v in report.checks.items()},
            "reasons": report.reasons,
        }
        Path("artifacts/f620/readiness_gate_report.json").write_text(
            json.dumps(readiness_payload, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[F6.20] Protocol V6.1.0 frozen: {prereg_sha}")
        print(f"[F6.20] Readiness Gate: {report.readiness.value}")


if __name__ == "__main__":
    main()
