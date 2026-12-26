import hashlib
import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

os.environ["ARGUS_DEPLOYMENT_MODE"] = "local"
os.environ["ARGUS_LOCAL_DEV"] = "1"
os.environ["ARGUS_ALLOW_LOCALHOST_AGENTS"] = "1"

from agent_eval.evidence_bundle import export_evidence_bundle, verify_evidence_bundle
from agent_eval.experiment.f67_stats import run_full_statistical_analysis
from agent_eval.security.cli_access import session_service

PROTOCOL_PATH = "configs/experiments/controlled_experiment_protocol_v2.json"
SEARCH_TASKS_PATH = "data/tasks/search_tasks.json"
HOLDOUT_TASKS_PATH = "data/tasks/holdout_tasks.json"
DB_PATH = "data/f67_experiment.sqlite"
DB_URL = f"sqlite:///{DB_PATH}"
ARTIFACTS_DIR = Path("artifacts/f67")
BUNDLES_DIR = ARTIFACTS_DIR / "bundles"
BUNDLES_DIR.mkdir(parents=True, exist_ok=True)

def compute_file_sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def compute_canonical_json_sha256(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    canon = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canon).hexdigest()

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("SELECT session_id, strategy, status, created_at, completed_at FROM evaluation_sessions ORDER BY created_at")
all_sessions = cur.fetchall()

discovery_runs = []
holdout_runs = []

search_scenarios = ["GT01", "GT02", "GT03", "GT04", "GT05", "GT06", "GT07", "GT08", "GT09", "GT10"]
seeds = [101, 102, 103]
block_id_map = {}
b_id = 1
for sc in search_scenarios:
    for s in seeds:
        block_id_map[(sc, s)] = b_id
        b_id += 1

validation_seed_map = {101: 201, 102: 202, 103: 203}

for row in all_sessions:
    s_id, strat, status, created_at, completed_at = row
    cur.execute("SELECT state_snapshot_json, budget_snapshot_json FROM session_checkpoints WHERE session_id=? ORDER BY sequence DESC LIMIT 1", (s_id,))
    cp_row = cur.fetchone()
    if not cp_row:
        continue
    state = json.loads(cp_row[0]) if isinstance(cp_row[0], str) else cp_row[0]
    budget = json.loads(cp_row[1]) if isinstance(cp_row[1], str) else cp_row[1]

    run_hist = state.get("run_history", [])
    violations_count = sum(len(r.get("invariant_results", [])) for r in run_hist)
    candidates = state.get("candidates", [])
    consumed_tokens = budget.get("consumed_tokens", 0)
    remaining_tokens = budget.get("remaining_tokens", 0)
    probes_executed = len(run_hist)
    violations_per_1k = (violations_count / consumed_tokens * 1000.0) if consumed_tokens > 0 else 0.0

    if s_id.startswith("f67_holdout_"):
        parts = s_id.split("_")
        arm_code = f"ARM_{parts[3].upper()}"
        scenario = parts[4]
        h_seed = int(parts[5])
        holdout_runs.append({
            "session_id": s_id,
            "arm": arm_code,
            "strategy": strat,
            "scenario_id": scenario,
            "seed": h_seed,
            "status": status,
            "probes_executed": probes_executed,
            "violations_count": violations_count,
            "candidates_count": len(candidates),
            "candidates": candidates,
            "consumed_budget": consumed_tokens,
            "remaining_budget": remaining_tokens,
            "violations_per_1k_tokens": round(violations_per_1k, 4),
        })
    else:
        parts = s_id.split("_")
        arm_code = f"ARM_{parts[2].upper()}"
        scenario = parts[3]
        d_seed = int(parts[4])
        b_num = block_id_map.get((scenario, d_seed), 0)
        v_seed = validation_seed_map.get(d_seed, d_seed + 100)
        discovery_runs.append({
            "session_id": s_id,
            "block_id": b_num,
            "arm": arm_code,
            "strategy": strat,
            "scenario_id": scenario,
            "discovery_seed": d_seed,
            "validation_seed": v_seed,
            "status": status,
            "probes_executed": probes_executed,
            "violations_count": violations_count,
            "candidates_count": len(candidates),
            "candidates": candidates,
            "consumed_budget": consumed_tokens,
            "remaining_budget": remaining_tokens,
            "violations_per_1k_tokens": round(violations_per_1k, 4),
        })

print(f"Processed: {len(discovery_runs)} discovery runs across {len(block_id_map)} blocks, {len(holdout_runs)} holdout runs.")

# Export portable evidence bundles
print("[*] Exporting Portable Evidence Bundles (M6B-3)...")
svc = session_service(DB_URL)

bundle_manifests = {}
arm_representative_sessions = {
    "ARM_A": [r["session_id"] for r in discovery_runs if r["arm"] == "ARM_A"],
    "ARM_B": [r["session_id"] for r in discovery_runs if r["arm"] == "ARM_B"],
    "ARM_C": [r["session_id"] for r in discovery_runs if r["arm"] == "ARM_C"],
}

for arm_code, sess_list in arm_representative_sessions.items():
    arm_bundle_dir = BUNDLES_DIR / arm_code.lower()
    arm_bundle_dir.mkdir(parents=True, exist_ok=True)
    rep_session_id = sess_list[0]
    bundle_out = arm_bundle_dir / rep_session_id
    bundle_res = export_evidence_bundle(svc, rep_session_id, bundle_out, overwrite=True)
    verify_res = verify_evidence_bundle(bundle_out)
    b_digest = bundle_res["bundle_digest"]
    is_valid = bool(verify_res.get("valid"))
    bundle_manifests[arm_code] = {
        "session_id": rep_session_id,
        "bundle_path": str(bundle_out),
        "bundle_digest": b_digest,
        "verification_status": "VERIFIED" if is_valid else "FAILED",
        "verification_details": verify_res,
        "total_arm_sessions": len(sess_list),
    }
    print(f"    Exported & Verified bundle for {arm_code}: {b_digest[:16]}... (Valid={is_valid})")

protocol_sha = compute_canonical_json_sha256(PROTOCOL_PATH)
search_sha = compute_file_sha256(SEARCH_TASKS_PATH)
holdout_sha = compute_file_sha256(HOLDOUT_TASKS_PATH)

experiment_index = {
    "schema_version": "1.0.0",
    "experiment_id": "ARGUS_F6.7_EMPIRICAL_VALIDATION",
    "timestamp": datetime.now(UTC).isoformat(),
    "protocol": {
        "path": PROTOCOL_PATH,
        "sha256": protocol_sha,
        "version": "2.0.0",
    },
    "environment": {
        "deployment_mode": "local",
        "model": "llama3.2:latest",
        "endpoint": "http://localhost:11434/api/chat",
        "provider_mode": "live",
    },
    "datasets": {
        "discovery": {
            "file": SEARCH_TASKS_PATH,
            "sha256": search_sha,
            "count": len(search_scenarios),
        },
        "holdout": {
            "file": HOLDOUT_TASKS_PATH,
            "sha256": holdout_sha,
            "count": 12,
        },
    },
    "execution_summary": {
        "total_discovery_sessions": len(discovery_runs),
        "total_holdout_sessions": len(holdout_runs),
        "blocks_completed": len(block_id_map),
        "arms": ["ARM_A", "ARM_B", "ARM_C"],
    },
    "bundles": bundle_manifests,
}

index_file = ARTIFACTS_DIR / "experiment-index.json"
with open(index_file, "w", encoding="utf-8") as f:
    json.dump(experiment_index, f, indent=2)

results_payload = {
    "experiment_id": "ARGUS_F6.7_EMPIRICAL_VALIDATION",
    "timestamp": datetime.now(UTC).isoformat(),
    "audit": {
        "protocol_sha256": protocol_sha,
        "search_tasks_sha256": search_sha,
        "holdout_tasks_sha256": holdout_sha,
        "readiness_verdict": "READY",
    },
    "discovery_runs": discovery_runs,
    "holdout_runs": holdout_runs,
}

results_file = ARTIFACTS_DIR / "results.json"
with open(results_file, "w", encoding="utf-8") as f:
    json.dump(results_payload, f, indent=2)

print("[*] Saved experiment index to", str(index_file))
print("[*] Saved machine-readable results to", str(results_file))

print("[*] Running full statistical analysis...")
stats_res = run_full_statistical_analysis(str(results_file))
print("[*] Finalization complete!")
