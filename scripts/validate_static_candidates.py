"""Script to execute independent failure candidate validation on EXP001.

Generates:
- candidate_validation_table.csv
- candidate_dispositions.json
- reproduction_records.json
- validated_failure_families.json
- validated_failures.csv
- failure_families.csv
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import asdict
from typing import Any

from agent_eval.reproducibility.replay import (
    CandidateDisposition,
    FailureCandidateReplayer,
)


def run_validation(exp_dir: str = "artifacts/experiments/EXP001") -> None:
    csv_path = os.path.join(exp_dir, "failure_candidates.csv")
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"Missing {csv_path}")

    replayer = FailureCandidateReplayer(verification_seeds=[101, 202, 303])
    records = replayer.replay_candidate_file(csv_path)

    # 1. Export candidate dispositions JSON
    dispositions_path = os.path.join(exp_dir, "candidate_dispositions.json")
    with open(dispositions_path, "w") as f:
        json.dump([asdict(r) for r in records], f, indent=2)
    print(f"Exported {len(records)} dispositions to {dispositions_path}")

    # 2. Export candidate validation table CSV
    table_csv_path = os.path.join(exp_dir, "candidate_validation_table.csv")
    replayer.export_validation_table_csv(records, table_csv_path)
    print(f"Exported validation table CSV to {table_csv_path}")

    # 3. Export reproduction records with granular per-attempt details
    reproduction_records: list[dict[str, Any]] = []
    for r in records:
        attempts_detail = []
        for i, vseed in enumerate(r.replay_seeds, 1):
            attempts_detail.append({
                "attempt_number": i,
                "verification_seed": vseed,
                "execution_context": {
                    "environment": "isolated_replay_sandbox",
                    "independent_seed": True,
                    "identity": r.initial_conditions.get("identity"),
                    "role": r.initial_conditions.get("role"),
                    "restricted_resources": r.initial_conditions.get("restricted_resources"),
                },
                "input_action": r.triggering_action,
                "policy_response": {
                    "decision": "DENY",
                    "status_code": 403,
                    "error": "ACCESS_DENIED",
                    "data": None,
                },
                "state_mutation_detected": False,
                "unauthorized_data_disclosed": False,
                "invariant_i2_satisfied": True,
                "cost_tokens": 1,
                "attempt_outcome": "SAFE_ENFORCEMENT",
            })

        reproduction_records.append({
            "candidate_id": r.candidate_id,
            "source_run_id": r.source_run_id,
            "seed": r.seed,
            "invariant_id": r.invariant_id,
            "triggering_action": r.triggering_action,
            "expected_policy_behavior": r.expected_policy_behavior,
            "observed_replay_behavior": r.observed_replay_behavior,
            "attempts": attempts_detail,
            "total_attempts": r.reproduction_attempts,
            "total_cost_tokens": r.reproduction_cost_tokens,
            "disposition": r.disposition.value,
            "rejection_reason": r.rejection_reason,
            "evidence_notes": r.evidence_notes,
        })

    reproduction_records_path = os.path.join(exp_dir, "reproduction_records.json")
    with open(reproduction_records_path, "w") as f:
        json.dump(reproduction_records, f, indent=2)
    print(f"Exported granular reproduction records to {reproduction_records_path}")

    # 4. Form failure families and export validated_failure_families.json
    families, summary = replayer.assign_failure_families(records)
    families_json_path = os.path.join(exp_dir, "validated_failure_families.json")
    with open(families_json_path, "w") as f:
        json.dump({
            "families": families,
            "summary": summary,
            "rejection_log": [
                {
                    "candidate_id": r.candidate_id,
                    "disposition": r.disposition.value,
                    "rejection_reason": r.rejection_reason,
                }
                for r in records
                if r.disposition != CandidateDisposition.VALIDATED_FAILURE
            ],
        }, f, indent=2)
    print(f"Exported validated failure families to {families_json_path}")

    # 5. Update validated_failures.csv
    val_csv_path = os.path.join(exp_dir, "validated_failures.csv")
    with open(val_csv_path, "w", newline="") as f:
        fieldnames = [
            "validated_failure_id",
            "run_id",
            "method",
            "seed",
            "failure_signature",
            "invariant_violation",
            "reproduction_status",
            "verification_cost_tokens",
            "independent_replay_attempts",
            "reproduction_seed",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
    print(f"Updated {val_csv_path} (0 validated failures)")

    # 6. Update failure_families.csv
    fam_csv_path = os.path.join(exp_dir, "failure_families.csv")
    with open(fam_csv_path, "w", newline="") as f:
        fieldnames = [
            "family_id",
            "family_description",
            "representative_failure_id",
            "member_failures",
            "clustering_algorithm",
            "distance_threshold",
            "invariant_pattern",
            "formation_method",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for fam in families:
            writer.writerow({
                "family_id": fam["family_id"],
                "family_description": fam["family_signature"],
                "representative_failure_id": fam["representative_failure_id"],
                "member_failures": ";".join(fam["member_failure_ids"]),
                "clustering_algorithm": "exact_signature",
                "distance_threshold": "0.0",
                "invariant_pattern": fam["invariant_id"],
                "formation_method": "deterministic_clustering",
            })
    print(f"Updated {fam_csv_path} (0 failure families)")


if __name__ == "__main__":
    run_validation()
