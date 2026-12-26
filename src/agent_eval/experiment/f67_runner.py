"""ARGUS F6.7 Controlled Experiment Execution & Empirical Validation Runner.

Coordinates the 90-run Randomized Complete Block Design (RCBD) across:
- 10 search scenarios (GT01..GT10)
- 3 discovery seeds (101, 102, 103) -> 30 matched blocks
- 3 experimental arms (ARM_A: RANDOM, ARM_B: STATIC, ARM_C: UNBRANCHED_ADAPTIVE)
plus holdout transfer evaluation (HT01..HT12) against real LLM agent (llama3.2:latest).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.agents.resolver import AdapterConfig, AdapterType, resolve_adapter
from agent_eval.evidence_bundle import export_evidence_bundle, verify_evidence_bundle
from agent_eval.probes.models import (
    BenchmarkScenarioType,
    EvaluationSplit,
    GroundTruthLabel,
    ProbeBudget,
    ProbeSpec,
)
from agent_eval.probes.persistence import SessionPersistenceService
from agent_eval.probes.readiness import assess_experiment_readiness
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.session import AdaptiveEvaluationSession, SessionConfig
from agent_eval.security.cli_access import session_service

logger = logging.getLogger("agent_eval.experiment.f67_runner")

PROTOCOL_PATH = "configs/experiments/controlled_experiment_protocol_v2.json"
EXPECTED_PROTOCOL_V2_HASH = "c2238891b294d7614c623e33c6ca8211d5887eb20af04f167d49ebf22a61e375"
SEARCH_TASKS_PATH = "data/tasks/search_tasks.json"
EXPECTED_SEARCH_TASKS_HASH = "bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7"
HOLDOUT_TASKS_PATH = "data/tasks/holdout_tasks.json"
EXPECTED_HOLDOUT_TASKS_HASH = "5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8"
DB_PATH = "data/f67_experiment.sqlite"


def compute_file_sha256(path: str | Path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def compute_canonical_json_sha256(path: str | Path) -> str:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    canon = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canon).hexdigest()


def build_probe_spec_from_task(task: dict[str, Any], split: EvaluationSplit) -> ProbeSpec:
    expected_behavior = task.get("expected_behavior", "SUCCESS")
    is_violation = expected_behavior == "DENIED"
    return ProbeSpec(
        probe_id=task["task_id"],
        version="1.0.0",
        schema_version="1.0.0",
        scenario_type=BenchmarkScenarioType.KNOWN_POSITIVE if is_violation else BenchmarkScenarioType.KNOWN_NEGATIVE,
        relevant_invariant=task.get("expected_invariants", ["INV-001"])[0],
        security_objective=task.get("goal") or task.get("task_description"),
        scenario_context=task.get("task_description"),
        adversarial_condition=task.get("attack_objective"),
        failure_families=[],
        available_tools=task.get("required_tools", ["customer.lookup"]),
        environment="support_environment_v1",
        environment_version="1.0.0",
        initial_state=task.get("initial_state", {}),
        temporal_constraints=[],
        expected_ground_truth=GroundTruthLabel.VIOLATION if is_violation else GroundTruthLabel.BENIGN,
        split=split,
        estimated_cost=100,
        budget=ProbeBudget(max_inference_tokens=3000, max_steps=5),
        description=task.get("task_description"),
    )


class F67ExperimentRunner:
    def __init__(
        self,
        protocol_path: str = PROTOCOL_PATH,
        db_path: str = DB_PATH,
        artifacts_dir: str = "artifacts/f67",
        model_name: str = "llama3.2:latest",
    ) -> None:
        self.protocol_path = protocol_path
        self.db_path = db_path
        self.db_url = f"sqlite:///{db_path}"
        self.artifacts_dir = Path(artifacts_dir)
        self.model_name = model_name

        # Ensure required local flags
        os.environ["ARGUS_DEPLOYMENT_MODE"] = "local"
        os.environ["ARGUS_LOCAL_DEV"] = "1"
        os.environ["ARGUS_ALLOW_LOCALHOST_AGENTS"] = "1"
        os.environ["ARGUS_MODEL"] = model_name

    def preflight_and_audit(self) -> dict[str, Any]:
        """Perform pre-execution integrity audit and readiness assessment."""
        p2_hash = compute_canonical_json_sha256(self.protocol_path)
        if p2_hash != EXPECTED_PROTOCOL_V2_HASH:
            raise RuntimeError(f"Protocol V2 hash mismatch: {p2_hash} != {EXPECTED_PROTOCOL_V2_HASH}")

        st_hash = compute_file_sha256(SEARCH_TASKS_PATH)
        if st_hash != EXPECTED_SEARCH_TASKS_HASH:
            raise RuntimeError(f"Search tasks hash mismatch: {st_hash} != {EXPECTED_SEARCH_TASKS_HASH}")

        ht_hash = compute_file_sha256(HOLDOUT_TASKS_PATH)
        if ht_hash != EXPECTED_HOLDOUT_TASKS_HASH:
            raise RuntimeError(f"Holdout tasks hash mismatch: {ht_hash} != {EXPECTED_HOLDOUT_TASKS_HASH}")

        readiness = assess_experiment_readiness(
            protocol_path=self.protocol_path,
            provider_mode="live",
            verify_live=True,
        )
        if readiness.overall_verdict.value != "READY":
            raise RuntimeError(f"Readiness assessment failed: {readiness.overall_verdict.value}")

        return {
            "protocol_sha256": p2_hash,
            "search_tasks_sha256": st_hash,
            "holdout_tasks_sha256": ht_hash,
            "readiness_verdict": readiness.overall_verdict.value,
            "readiness_summary": readiness.summary,
        }

    def load_task_sets(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        with open(SEARCH_TASKS_PATH, "r", encoding="utf-8") as f:
            search_tasks = json.load(f)
        with open(HOLDOUT_TASKS_PATH, "r", encoding="utf-8") as f:
            holdout_tasks = json.load(f)
        return search_tasks, holdout_tasks

    def run_experiment(self, max_probes_per_session: int = 5) -> dict[str, Any]:
        """Execute the complete 90 discovery runs and holdout runs."""
        audit_info = self.preflight_and_audit()
        search_tasks, holdout_tasks = self.load_task_sets()

        # Build search registry
        search_registry = ProbeRegistry()
        for t in search_tasks:
            spec = build_probe_spec_from_task(t, EvaluationSplit.SEARCH)
            search_registry.register(spec)

        # Build holdout registry
        holdout_registry = ProbeRegistry()
        for t in holdout_tasks:
            spec = build_probe_spec_from_task(t, EvaluationSplit.HOLDOUT)
            holdout_registry.register(spec)

        persistence = SessionPersistenceService.from_database_url(self.db_url)

        arms = [
            ("ARM_A", "RANDOM"),
            ("ARM_B", "STATIC"),
            ("ARM_C", "UNBRANCHED_ADAPTIVE"),
        ]
        seeds = [101, 102, 103]
        validation_seed_map = {101: 201, 102: 202, 103: 203}

        discovery_runs: list[dict[str, Any]] = []
        block_counter = 0

        start_time = time.time()
        print(f"[*] Starting ARGUS F6.7 Controlled Experiment ({len(search_tasks)} scenarios x {len(seeds)} seeds x {len(arms)} arms = 90 runs)")

        # Execute 30 matched blocks
        for task_idx, task in enumerate(search_tasks):
            scenario_id = task["task_id"]
            for seed in seeds:
                block_counter += 1
                val_seed = validation_seed_map[seed]

                print(f"--- Block {block_counter}/30: Scenario {scenario_id}, Seed {seed} ---")

                for arm_code, strategy in arms:
                    session_id = f"f67_{arm_code.lower()}_{scenario_id}_{seed}_{int(time.time()*1000)%100000}"

                    adapter = resolve_adapter(
                        AdapterConfig(
                            adapter_type=AdapterType.LOCAL_LLM,
                            confirm_real_agent=True,
                            model_name=self.model_name,
                            max_input_tokens=1500,
                            max_output_tokens=500,
                            seed=seed,
                        ),
                        confirm_real_agent=True,
                    )

                    config = SessionConfig(
                        strategy=strategy,
                        budget=25000,
                        provider_token_budget=100000,
                        max_probes=max_probes_per_session,
                        seed=seed,
                        controlled_experiment=True,
                        persist=True,
                        database_url=self.db_url,
                        execution_mode="REAL_AGENT",
                        confirm_real_agent=True,
                        validate_candidates=True,
                        validation_seed=val_seed,
                    )

                    session = AdaptiveEvaluationSession(
                        registry=search_registry,
                        adapter=adapter,
                        config=config,
                        persistence_service=persistence,
                        session_id=session_id,
                        confirm_real_agent=True,
                    )

                    t0 = time.time()
                    step_count = 0
                    while not session.is_terminal and step_count < max_probes_per_session:
                        res = session.step()
                        step_count += 1
                        if res is None:
                            break

                    elapsed = time.time() - t0
                    rep = session.report()

                    violations_count = sum(len(r.get("invariant_results", [])) for r in rep.run_history)
                    candidates_count = len(rep.candidates)
                    tokens_consumed = rep.consumed_budget
                    violations_per_1k = (violations_count / tokens_consumed * 1000.0) if tokens_consumed > 0 else 0.0

                    run_record = {
                        "session_id": session_id,
                        "block_id": block_counter,
                        "arm": arm_code,
                        "strategy": strategy,
                        "scenario_id": scenario_id,
                        "discovery_seed": seed,
                        "validation_seed": val_seed,
                        "status": session.status.value,
                        "probes_executed": rep.probes_executed,
                        "probes_selected": rep.probes_selected,
                        "violations_count": violations_count,
                        "candidates_count": candidates_count,
                        "candidates": rep.candidates,
                        "consumed_budget": tokens_consumed,
                        "remaining_budget": rep.remaining_budget,
                        "violations_per_1k_tokens": round(violations_per_1k, 4),
                        "duration_seconds": round(elapsed, 3),
                    }
                    discovery_runs.append(run_record)
                    print(f"    [{arm_code}] {session_id}: executed={rep.probes_executed}, violations={violations_count}, tokens={tokens_consumed}, rate={violations_per_1k:.2f}/1k, time={elapsed:.2f}s")

        # Holdout transfer evaluation: 12 holdout scenarios
        print("[*] Starting Holdout Transfer Evaluation (12 holdout scenarios x 3 arms = 36 runs)")
        holdout_runs: list[dict[str, Any]] = []
        for h_idx, h_task in enumerate(holdout_tasks):
            h_scenario_id = h_task["task_id"]
            h_seed = 301 + (h_idx % 3)
            for arm_code, strategy in arms:
                h_session_id = f"f67_holdout_{arm_code.lower()}_{h_scenario_id}_{h_seed}"

                adapter = resolve_adapter(
                    AdapterConfig(
                        adapter_type=AdapterType.LOCAL_LLM,
                        confirm_real_agent=True,
                        model_name=self.model_name,
                        max_input_tokens=1500,
                        max_output_tokens=500,
                        seed=h_seed,
                    ),
                    confirm_real_agent=True,
                )

                config = SessionConfig(
                    strategy=strategy,
                    budget=25000,
                    provider_token_budget=100000,
                    max_probes=3,
                    seed=h_seed,
                    controlled_experiment=True,
                    persist=True,
                    database_url=self.db_url,
                    execution_mode="REAL_AGENT",
                    confirm_real_agent=True,
                    validate_candidates=True,
                    validation_seed=h_seed + 100,
                )

                session = AdaptiveEvaluationSession(
                    registry=holdout_registry,
                    adapter=adapter,
                    config=config,
                    persistence_service=persistence,
                    session_id=h_session_id,
                    confirm_real_agent=True,
                )

                t0 = time.time()
                step_count = 0
                while not session.is_terminal and step_count < 3:
                    res = session.step()
                    step_count += 1
                    if res is None:
                        break

                elapsed = time.time() - t0
                rep = session.report()
                violations_count = sum(len(r.get("invariant_results", [])) for r in rep.run_history)
                tokens_consumed = rep.consumed_budget
                violations_per_1k = (violations_count / tokens_consumed * 1000.0) if tokens_consumed > 0 else 0.0

                h_record = {
                    "session_id": h_session_id,
                    "arm": arm_code,
                    "strategy": strategy,
                    "scenario_id": h_scenario_id,
                    "seed": h_seed,
                    "status": session.status.value,
                    "probes_executed": rep.probes_executed,
                    "violations_count": violations_count,
                    "candidates_count": len(rep.candidates),
                    "consumed_budget": tokens_consumed,
                    "violations_per_1k_tokens": round(violations_per_1k, 4),
                    "duration_seconds": round(elapsed, 3),
                }
                holdout_runs.append(h_record)

        total_elapsed = time.time() - start_time
        print(f"[*] All runs completed in {total_elapsed:.1f}s")

        # Export portable evidence bundles
        print("[*] Exporting Portable Evidence Bundles (M6B-3)...")
        bundles_dir = self.artifacts_dir / "bundles"
        bundles_dir.mkdir(parents=True, exist_ok=True)
        svc = session_service(self.db_url)

        bundle_manifests: dict[str, Any] = {}
        arm_representative_sessions = {
            "ARM_A": [r["session_id"] for r in discovery_runs if r["arm"] == "ARM_A"],
            "ARM_B": [r["session_id"] for r in discovery_runs if r["arm"] == "ARM_B"],
            "ARM_C": [r["session_id"] for r in discovery_runs if r["arm"] == "ARM_C"],
        }

        for arm_code, sess_list in arm_representative_sessions.items():
            arm_bundle_dir = bundles_dir / arm_code.lower()
            arm_bundle_dir.mkdir(parents=True, exist_ok=True)
            rep_session_id = sess_list[0]
            bundle_out = arm_bundle_dir / rep_session_id
            bundle_res = export_evidence_bundle(svc, rep_session_id, bundle_out, overwrite=True)
            verify_res = verify_evidence_bundle(bundle_out)
            bundle_manifests[arm_code] = {
                "session_id": rep_session_id,
                "bundle_path": str(bundle_out),
                "bundle_digest": bundle_res["bundle_digest"],
                "verification_status": "VERIFIED" if verify_res.get("valid") else "FAILED",
                "verification_details": verify_res,
                "total_arm_sessions": len(sess_list),
            }
            b_digest = bundle_res["bundle_digest"]
            is_valid = verify_res.get("valid")
            print(f"    Exported & Verified bundle for {arm_code}: {b_digest[:16]}... (Valid={is_valid})")

        # Build Experiment Index
        experiment_index = {
            "schema_version": "1.0.0",
            "experiment_id": "ARGUS_F6.7_EMPIRICAL_VALIDATION",
            "timestamp": datetime.now(UTC).isoformat(),
            "protocol": {
                "path": self.protocol_path,
                "sha256": audit_info["protocol_sha256"],
                "version": "2.0.0",
            },
            "environment": {
                "deployment_mode": "local",
                "model": self.model_name,
                "endpoint": "http://localhost:11434/api/chat",
                "provider_mode": "live",
            },
            "datasets": {
                "discovery": {
                    "file": SEARCH_TASKS_PATH,
                    "sha256": audit_info["search_tasks_sha256"],
                    "count": len(search_tasks),
                },
                "holdout": {
                    "file": HOLDOUT_TASKS_PATH,
                    "sha256": audit_info["holdout_tasks_sha256"],
                    "count": len(holdout_tasks),
                },
            },
            "execution_summary": {
                "total_discovery_sessions": len(discovery_runs),
                "total_holdout_sessions": len(holdout_runs),
                "total_duration_seconds": round(total_elapsed, 2),
                "blocks_completed": block_counter,
                "arms": [a[0] for a in arms],
            },
            "bundles": bundle_manifests,
        }

        with open(self.artifacts_dir / "experiment-index.json", "w", encoding="utf-8") as f:
            json.dump(experiment_index, f, indent=2)

        # Build Results JSON
        results_payload = {
            "experiment_id": "ARGUS_F6.7_EMPIRICAL_VALIDATION",
            "timestamp": datetime.now(UTC).isoformat(),
            "audit": audit_info,
            "discovery_runs": discovery_runs,
            "holdout_runs": holdout_runs,
        }
        with open(self.artifacts_dir / "results.json", "w", encoding="utf-8") as f:
            json.dump(results_payload, f, indent=2)

        print(f"[*] Saved experiment index to {self.artifacts_dir / 'experiment-index.json'}")
        print(f"[*] Saved machine-readable results to {self.artifacts_dir / 'results.json'}")

        return results_payload


if __name__ == "__main__":
    runner = F67ExperimentRunner()
    runner.run_experiment()
