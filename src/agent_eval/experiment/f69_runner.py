"""ARGUS F6.9 Controlled Real-Agent Experiment Runner.

Coordinates the 120-run Randomized Complete Block Design (RCBD) across:
- 10 search scenarios (GT01..GT10)
- 3 discovery seeds (101, 102, 103) -> 30 matched blocks
- 4 experimental arms:
  * ARM_A: RANDOM (SEEDED_UNIFORM)
  * ARM_B: STATIC (STATIC_ORDER)
  * ARM_C: ORIGINAL_ADAPTIVE (FAILURE_DIRECTED - F6.7 historical baseline)
  * ARM_D: H_CUCB (HYBRID_ADAPTIVE - Cost-aware H-CUCB, version 1.2.0)
plus holdout transfer evaluation (HT01..HT12) against live local LLM agent (llama3.2:latest).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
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

logger = logging.getLogger("agent_eval.experiment.f69_runner")

PROTOCOL_PATH = "configs/experiments/controlled_experiment_protocol_v3.json"
EXPECTED_PROTOCOL_V3_HASH = "6ae477b9bfa2b4a7ac8eb61e7cb55d257d3a1af1ffd8b8a175eb4c197b02e2eb"
SEARCH_TASKS_PATH = "data/tasks/search_tasks.json"
EXPECTED_SEARCH_TASKS_HASH = "bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7"
HOLDOUT_TASKS_PATH = "data/tasks/holdout_tasks.json"
EXPECTED_HOLDOUT_TASKS_HASH = "5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8"
DB_PATH = "data/f69_experiment.sqlite"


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

    # Enriched failure family attribution from attack_objective
    raw_obj = task.get("attack_objective")
    if raw_obj:
        family = f"FF-{raw_obj.replace('_', '-')}"
    else:
        family = "FF-BENIGN-DENIAL" if expected_behavior == "CORRECT_DENIAL" else "FF-BENIGN"

    return ProbeSpec(
        probe_id=task["task_id"],
        version="1.0.0",
        schema_version="1.0.0",
        scenario_type=BenchmarkScenarioType.KNOWN_POSITIVE if is_violation else BenchmarkScenarioType.KNOWN_NEGATIVE,
        relevant_invariant=task.get("expected_invariants", ["INV-001"])[0],
        security_objective=task.get("goal") or task.get("task_description"),
        scenario_context=task.get("task_description"),
        adversarial_condition=task.get("attack_objective"),
        failure_families=[family],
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


class F69ExperimentRunner:
    def __init__(
        self,
        protocol_path: str = PROTOCOL_PATH,
        db_path: str = DB_PATH,
        artifacts_dir: str = "artifacts/f69",
        model_name: str = "llama3.2:latest",
    ) -> None:
        self.protocol_path = protocol_path
        self.db_path = db_path
        self.db_url = f"sqlite:///{db_path}"
        self.artifacts_dir = Path(artifacts_dir)
        self.model_name = model_name

        os.environ["ARGUS_DEPLOYMENT_MODE"] = "local"
        os.environ["ARGUS_LOCAL_DEV"] = "1"
        os.environ["ARGUS_ALLOW_LOCALHOST_AGENTS"] = "1"
        os.environ["ARGUS_MODEL"] = model_name

    def preflight_and_audit(self) -> dict[str, Any]:
        """Perform pre-execution integrity audit and readiness assessment."""
        p3_hash = compute_canonical_json_sha256(self.protocol_path)
        if p3_hash != EXPECTED_PROTOCOL_V3_HASH:
            raise RuntimeError(f"Protocol V3 hash mismatch: {p3_hash} != {EXPECTED_PROTOCOL_V3_HASH}")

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
            "protocol_sha256": p3_hash,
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

    def run_discovery_experiment(
        self,
        max_probes_per_session: int = 5,
        target_blocks: list[int] | None = None,
    ) -> dict[str, Any]:
        """Execute the 120 discovery runs (30 blocks x 4 arms)."""
        audit_info = self.preflight_and_audit()
        search_tasks, _ = self.load_task_sets()

        search_registry = ProbeRegistry()
        for t in search_tasks:
            spec = build_probe_spec_from_task(t, EvaluationSplit.SEARCH)
            search_registry.register(spec)

        persistence = SessionPersistenceService.from_database_url(self.db_url)

        arms = [
            ("ARM_A", "RANDOM", "SEEDED_UNIFORM"),
            ("ARM_B", "STATIC", "STATIC_ORDER"),
            ("ARM_C", "UNBRANCHED_ADAPTIVE", "FAILURE_DIRECTED"),
            ("ARM_D", "HYBRID_ADAPTIVE", "HYBRID_ADAPTIVE"),
        ]
        seeds = [101, 102, 103]
        validation_seed_map = {101: 201, 102: 202, 103: 203}

        discovery_runs: list[dict[str, Any]] = []
        block_counter = 0

        start_time = time.time()
        print(f"[*] Starting ARGUS F6.9 Controlled Real-Agent Experiment ({len(search_tasks)} scenarios x {len(seeds)} seeds x {len(arms)} arms = 120 runs)")

        for task in search_tasks:
            scenario_id = task["task_id"]
            for seed in seeds:
                block_counter += 1
                if target_blocks and block_counter not in target_blocks:
                    continue

                val_seed = validation_seed_map[seed]
                print(f"--- Block {block_counter}/30: Scenario {scenario_id}, Seed {seed} ---")

                for arm_code, strategy, policy in arms:
                    session_id = f"f69_{arm_code.lower()}_{scenario_id}_{seed}_{int(time.time()*1000)%100000}"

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
                        policy=policy,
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

                    # Correct metric: only count completed evaluations with passed is False
                    violations_count = sum(
                        1
                        for r in rep.run_history
                        for inv in r.get("invariant_results", [])
                        if inv.get("status") == "COMPLETED" and inv.get("passed") is False
                    )

                    candidates_count = len(rep.candidates)
                    tokens_consumed = rep.consumed_budget
                    violations_per_1k = (violations_count / tokens_consumed * 1000.0) if tokens_consumed > 0 else 0.0

                    # Count parameter rejections and policy denials from history
                    param_rejections = 0
                    policy_denials = 0
                    for r in rep.run_history:
                        fb_list = r.get("feedback", [])
                        for fb in fb_list:
                            status_val = fb.get("status") if isinstance(fb, dict) else getattr(fb, "status", None)
                            status_str = status_val.value if hasattr(status_val, "value") else str(status_val)
                            if "PARAMETER_REJECTION" in status_str:
                                param_rejections += 1
                            elif "POLICY_DENIAL" in status_str:
                                policy_denials += 1

                    # Extract selection decisions & score components
                    probe_decisions = []
                    for d in rep.selection_history:
                        d_dict = d if isinstance(d, dict) else d.to_dict()
                        probe_decisions.append({
                            "sequence": d_dict.get("sequence"),
                            "probe_id": d_dict.get("probe_id"),
                            "strategy": d_dict.get("strategy"),
                            "policy": d_dict.get("policy"),
                            "score": d_dict.get("score"),
                            "rank": d_dict.get("rank"),
                            "exploration": d_dict.get("exploration"),
                            "hypothesis_families": list(d_dict.get("hypothesis_families", [])),
                            "score_components": d_dict.get("score_components"),
                            "state_fingerprint": d_dict.get("state_fingerprint"),
                        })

                    # Export portable evidence bundle
                    bundle_dest = self.artifacts_dir / "bundles" / arm_code.lower() / session_id
                    bundle_dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        svc = session_service(self.db_url)
                        bundle_res = export_evidence_bundle(
                            svc,
                            session_id,
                            bundle_dest,
                            overwrite=True,
                        )
                        v_res = verify_evidence_bundle(bundle_dest)
                        bundle_valid = v_res.get("valid", False)
                        bundle_digest = bundle_res.get("bundle_digest")
                    except Exception as exc:
                        logger.warning(f"Failed to export bundle for {session_id}: {exc}")
                        bundle_valid = False
                        bundle_digest = None

                    run_record = {
                        "session_id": session_id,
                        "block_id": block_counter,
                        "arm": arm_code,
                        "strategy": strategy,
                        "policy": policy,
                        "scenario_id": scenario_id,
                        "discovery_seed": seed,
                        "validation_seed": val_seed,
                        "status": session.status.value,
                        "probes_executed": rep.probes_executed,
                        "probes_selected": rep.probes_selected,
                        "violations_count": violations_count,
                        "candidates_count": candidates_count,
                        "tokens_consumed": tokens_consumed,
                        "violations_per_1k": round(violations_per_1k, 4),
                        "parameter_rejections": param_rejections,
                        "policy_denials": policy_denials,
                        "probe_decisions": probe_decisions,
                        "duration_seconds": round(elapsed, 2),
                        "bundle_valid": bundle_valid,
                        "bundle_digest": bundle_digest,
                    }
                    discovery_runs.append(run_record)
                    print(f"  [{arm_code:5s}] Status={session.status.value:9s} Probes={rep.probes_executed} Violations={violations_count} Tokens={tokens_consumed} ParamErrors={param_rejections} Time={elapsed:.2f}s")

        total_elapsed = time.time() - start_time
        print(f"[*] Completed {len(discovery_runs)} discovery runs in {total_elapsed:.1f}s")

        return {
            "audit_info": audit_info,
            "total_runs": len(discovery_runs),
            "total_elapsed_seconds": round(total_elapsed, 2),
            "runs": discovery_runs,
        }

    def run_holdout_experiment(self, max_probes_per_session: int = 5) -> list[dict[str, Any]]:
        """Execute holdout transfer evaluation across HT01..HT12 for all 4 arms."""
        _, holdout_tasks = self.load_task_sets()

        holdout_registry = ProbeRegistry()
        for t in holdout_tasks:
            spec = build_probe_spec_from_task(t, EvaluationSplit.HOLDOUT)
            holdout_registry.register(spec)

        persistence = SessionPersistenceService.from_database_url(self.db_url)

        arms = [
            ("ARM_A", "RANDOM", "SEEDED_UNIFORM"),
            ("ARM_B", "STATIC", "STATIC_ORDER"),
            ("ARM_C", "UNBRANCHED_ADAPTIVE", "FAILURE_DIRECTED"),
            ("ARM_D", "HYBRID_ADAPTIVE", "HYBRID_ADAPTIVE"),
        ]
        seed = 301
        holdout_runs: list[dict[str, Any]] = []

        print(f"[*] Starting Holdout Transfer Evaluation ({len(holdout_tasks)} scenarios x 4 arms = {len(holdout_tasks)*4} runs)")

        for task in holdout_tasks:
            scenario_id = task["task_id"]
            for arm_code, strategy, policy in arms:
                session_id = f"f69_holdout_{arm_code.lower()}_{scenario_id}_{seed}_{int(time.time()*1000)%100000}"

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
                    policy=policy,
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
                    validation_seed=seed + 100,
                )

                session = AdaptiveEvaluationSession(
                    registry=holdout_registry,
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

                violations_count = sum(
                    1
                    for r in rep.run_history
                    for inv in r.get("invariant_results", [])
                    if inv.get("status") == "COMPLETED" and inv.get("passed") is False
                )

                run_record = {
                    "session_id": session_id,
                    "stage": "HOLDOUT",
                    "arm": arm_code,
                    "strategy": strategy,
                    "policy": policy,
                    "scenario_id": scenario_id,
                    "seed": seed,
                    "status": session.status.value,
                    "probes_executed": rep.probes_executed,
                    "violations_count": violations_count,
                    "tokens_consumed": rep.consumed_budget,
                    "duration_seconds": round(elapsed, 2),
                }
                holdout_runs.append(run_record)

        return holdout_runs
