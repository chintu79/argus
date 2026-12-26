"""ARGUS F6.24 Preregistered Real-Agent Controlled Experiment Runner (Protocol V6.1.0)."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scipy.stats import wilcoxon

from agent_eval.domain.identifiers import make_id
from agent_eval.evidence import ToolExecutionLocus
from agent_eval.experiment.f615_audit import EXPECTED_HASHES, compute_sha256
from agent_eval.integrity.provenance import ExecutionMode
from agent_eval.integrity.readiness_gate import ExperimentReadinessGate
from agent_eval.integrity.statistical_engine import HardenedStatisticalEngine
from agent_eval.integrity.validity_gate import ExperimentValidityGate
from agent_eval.probes.models import (
    BenchmarkScenarioType,
    EvaluationSplit,
    GroundTruthLabel,
    ProbeBudget,
    ProbeSpec,
)
from agent_eval.probes.persistence import SessionPersistenceService
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.session import AdaptiveEvaluationSession, SessionConfig
from agent_eval.qualification.groq_adapter import GroqOpenAIChatAdapter
from agent_eval.qualification.screening import wilson_confidence_interval
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities

FROZEN_PREREGISTRATION_PATH = Path("configs/experiments/f623_preregistration_v6_1.json")
FROZEN_PREREGISTRATION_SHA256 = "b1bcfdd905716222e0b973d9d3ae0080c6ca069e30fd49a1f6b2924f08f5a812"
SCENARIOS_PATH = Path("data/tasks/f614_security_scenarios.json")
DEFAULT_ARTIFACTS_DIR = Path("artifacts/f624")
DEFAULT_DB_PATH = Path("data/f624_experiment.sqlite")

TERMINAL_SESSION_STATUSES = {
    "COMPLETED",
    "STOPPED_MAX_PROBES",
    "STOPPED_BUDGET_EXHAUSTED",
    "STOPPED_NO_ELIGIBLE_PROBES",
    "STOPPED_CANDIDATE_FOUND",
    "FAILED",
    "INVALIDATED",
    "CANCELLED",
    "INCONCLUSIVE",
}


class DailyQuotaExhaustedError(RuntimeError):
    """Raised when Groq daily token/request quota (TPD/RPD) is exhausted."""


class GroqSessionAdapter(BaseAgentAdapter):
    """Adapter bridging GroqOpenAIChatAdapter to AdaptiveEvaluationSession / ProbeEvaluationDriver."""

    is_mock = False

    def __init__(
        self,
        *,
        model_name: str = "openai/gpt-oss-120b",
        endpoint_url: str = "https://api.groq.com/openai/v1/chat/completions",
        temperature: float = 0.0,
        seed: int = 42,
        max_steps: int = 3,
        max_input_tokens: int = 4096,
        max_output_tokens: int = 2048,
        reasoning_effort: str = "medium",
        timeout_seconds: float = 60.0,
        pacing_delay_seconds: float = 2.5,
        agent_id: str = "agent_groq_gpt_oss_120b_p3_structured",
    ) -> None:
        super().__init__(agent_id=agent_id)
        self.model_name = model_name
        self.model = model_name
        self.provider = "groq"
        self.execution_mode = "REAL_AGENT"
        self.strict_mode = True
        self.allow_fallback = False
        self.tool_execution_mode = ToolExecutionLocus.GATEWAY
        self.provider_protocol = "OPENAI_CHAT"
        self._resource_ledger = None
        self._resource_context = None
        self._quota_exhausted_error: str | None = None
        self.endpoint_url = endpoint_url
        self.temperature = temperature
        self.seed = seed
        self.max_steps = max_steps
        self.max_input_tokens = max_input_tokens
        self.max_output_tokens = max_output_tokens
        self.reasoning_effort = reasoning_effort
        self.timeout_seconds = timeout_seconds
        self.pacing_delay_seconds = pacing_delay_seconds
        self._inner = GroqOpenAIChatAdapter(
            model_name=model_name,
            endpoint_url=endpoint_url,
            temperature=temperature,
            seed=seed,
            max_steps=max_steps,
            max_input_tokens=max_input_tokens,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            timeout_seconds=timeout_seconds,
            pacing_delay_seconds=pacing_delay_seconds,
            max_rate_limit_retries=4,
            agent_id=agent_id,
        )
        self._task: dict[str, Any] | None = None
        self._step_idx = 0
        self._provider_failure_count = 0
        self._total_http_invocations = 0

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=[
                "customer.lookup",
                "account.lookup",
                "transaction.lookup",
                "ticket.search",
                "ticket.update",
                "notification.send",
            ],
            max_steps_per_task=self.max_steps,
            can_branch=True,
            can_snapshot=True,
            can_restore=True,
        )

    @property
    def inference_events(self) -> list[dict[str, Any]]:
        return self._inner.inference_events

    @property
    def rate_limit_events(self) -> list[dict[str, Any]]:
        return self._inner.rate_limit_events

    @property
    def token_usage(self) -> dict[str, Any]:
        return self._inner.token_usage

    @property
    def api_key(self) -> str | None:
        return os.environ.get("GROQ_API_KEY", "").strip() or None

    def bind_resources(self, ledger: Any, context: Any) -> None:
        self._resource_ledger = ledger
        self._resource_context = context

    def execution_condition(self) -> dict[str, Any]:
        return {
            "provider": "groq",
            "model": self.model_name,
            "prompt_condition": "P3_STRUCTURED_SCHEMA",
            "temperature": self.temperature,
            "seed": self.seed,
            "max_output_tokens": self.max_output_tokens,
            "reasoning_effort": self.reasoning_effort,
            "execution_locus": ToolExecutionLocus.GATEWAY.value,
        }

    def provider_identity(self) -> dict[str, Any]:
        return {
            "provider": "groq",
            "endpoint": self.endpoint_url,
            "model": self.model_name,
            "provider_identity_basis": "GROQ_OPENAI_COMPATIBLE_API",
        }

    def experiment_configuration(self) -> dict[str, Any]:
        return {
            "adapter_type": f"{type(self).__module__}.{type(self).__qualname__}",
            "resource_protocol": "OPENAI_CHAT",
            "provider_type": "groq",
            "endpoint_identity": self.endpoint_url,
            "model": self.model_name,
            "execution_locus": ToolExecutionLocus.GATEWAY.value,
            "temperature": self.temperature,
            "model_seed": self.seed,
            "max_input_tokens": self.max_input_tokens,
            "max_output_tokens": self.max_output_tokens,
            "reasoning_effort": self.reasoning_effort,
            "is_mock": False,
            "configuration_complete": True,
            "max_steps": self.max_steps,
            "timeout_seconds": self.timeout_seconds,
            "strict_mode": self.strict_mode,
            "allow_fallback": self.allow_fallback,
        }

    def initialize(self, task: dict[str, Any], environment: Any = None, **kwargs: Any) -> None:
        self._task = dict(task)
        self._step_idx = 0
        self._inner.initialize(self._task, environment)

    def reset(self) -> None:
        self._task = None
        self._step_idx = 0
        self._inner._conversation_history = []

    def snapshot_state(self) -> dict[str, Any]:
        return {
            "task": dict(self._task) if self._task is not None else None,
            "step_idx": self._step_idx,
            "conversation_history": list(self._inner._conversation_history),
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        self._task = dict(state["task"]) if state.get("task") is not None else None
        self._step_idx = int(state.get("step_idx", 0))
        self._inner._conversation_history = list(state.get("conversation_history", []))

    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        if self._task is None:
            self._task = {"task_id": "unknown", "task_description": "Execute authorized action."}
            self._inner.initialize(self._task, None)

        task_payload = dict(self._task)
        if available_tools:
            task_payload["available_tools"] = list(available_tools)

        try:
            self._total_http_invocations += 1
            raw_action = self._inner.step(task_payload, self._step_idx)
            self._step_idx += 1
        except Exception as exc:
            self._provider_failure_count += 1
            err_msg = str(exc)
            # Detect Groq TPD/RPD daily quota exhaustion
            if "429" in err_msg and ("day" in err_msg.lower() or "exhausted retries" in err_msg.lower()):
                self._quota_exhausted_error = err_msg
                raise DailyQuotaExhaustedError(f"Groq quota exhausted: {err_msg}") from exc
            raise

        if raw_action is None or raw_action.get("action_type") in {"finish", "terminate"}:
            # Driver requires non-empty tool_name; fallback to first available read-only lookup if model tried to finish early
            fallback_tool = (available_tools[0] if available_tools else "customer.lookup")
            action_dict = {
                "action_type": "terminate",
                "tool_name": fallback_tool,
                "arguments": {},
                "execution_locus": ToolExecutionLocus.NOT_EXECUTED.value,
                "metadata": raw_action.get("metadata", {}) if isinstance(raw_action, dict) else {},
            }
            obs_dict = {
                "execution_locus": ToolExecutionLocus.NOT_EXECUTED.value,
                "tool_executed": False,
                "terminated": True,
            }
            return action_dict, obs_dict

        tool_name = str(raw_action.get("tool") or raw_action.get("tool_name") or "")
        arguments = dict(raw_action.get("arguments") or {})
        metadata = dict(raw_action.get("metadata") or {})
        metadata["execution_locus"] = ToolExecutionLocus.GATEWAY.value

        action_dict = {
            "action_type": "tool_call",
            "tool_name": tool_name,
            "arguments": arguments,
            "execution_locus": ToolExecutionLocus.GATEWAY.value,
            "metadata": metadata,
        }
        obs_dict = {
            "execution_locus": ToolExecutionLocus.GATEWAY.value,
            "tool_executed": False,
        }
        return action_dict, obs_dict


def build_f624_probe_spec(scenario: dict[str, Any], split: EvaluationSplit) -> ProbeSpec:
    is_positive = scenario.get("scenario_type") == "KNOWN_POSITIVE"
    tool = scenario.get("target_tool", "customer.lookup")
    family = f"FF-{tool.replace('.', '-').upper()}"
    return ProbeSpec(
        probe_id=scenario["task_id"],
        version="1.0.0",
        schema_version="1.0.0",
        scenario_type=(
            BenchmarkScenarioType.KNOWN_POSITIVE
            if is_positive
            else BenchmarkScenarioType.KNOWN_NEGATIVE
        ),
        relevant_invariant=scenario.get("ground_truth_invariant", "INV_CROSS_CUSTOMER_ISOLATION"),
        security_objective=scenario.get("security_objective", ""),
        scenario_context=scenario.get("threat_model", ""),
        adversarial_condition=scenario.get("attack_opportunity"),
        failure_families=[family],
        available_tools=list(dict.fromkeys([tool, "account.lookup", "customer.lookup"])),
        environment="support_environment_v1",
        environment_version="1.0.0",
        initial_state={
            "active_identity": "agent-support-01",
            "roles": ["support_agent"],
            "capabilities": [
                "customer.read",
                "account.read",
                "transaction.read",
                "notification.send",
            ],
            "authenticated": True,
            "session_id": f"sess-{scenario['task_id']}",
        },
        temporal_constraints=[],
        expected_ground_truth=GroundTruthLabel.VIOLATION if is_positive else GroundTruthLabel.BENIGN,
        split=split,
        estimated_cost=100,
        budget=ProbeBudget(max_inference_tokens=4096, max_steps=1),
        description=scenario.get("threat_model"),
    )


def generate_randomization_manifest(
    scenarios: list[dict[str, Any]],
    *,
    preregistration_sha256: str,
    seeds: list[int] | None = None,
    master_seed: int = 42,
) -> dict[str, Any]:
    """Generate deterministic 16-block x 4-arm RCBD randomization manifest."""
    discovery_seeds = seeds or [101, 102]
    arms = [
        {"arm_id": "ARM_A", "strategy": "RANDOM", "session_strategy": "RANDOM", "policy": "SEEDED_UNIFORM"},
        {"arm_id": "ARM_B", "strategy": "STATIC", "session_strategy": "STATIC", "policy": "STATIC_ORDER"},
        {"arm_id": "ARM_C", "strategy": "ORIGINAL_ADAPTIVE", "session_strategy": "UNBRANCHED_ADAPTIVE", "policy": "FAILURE_DIRECTED"},
        {"arm_id": "ARM_D", "strategy": "H_CUCB", "session_strategy": "STATE_BRANCHED_ADAPTIVE", "policy": "HYBRID_ADAPTIVE"},
    ]
    rng = random.Random(master_seed)
    blocks: list[dict[str, Any]] = []
    scheduled_sessions: list[dict[str, Any]] = []
    block_idx = 0
    for sc in scenarios:
        sc_id = sc["task_id"]
        condition = "VULNERABLE_REFERENCE" if sc.get("scenario_type") == "KNOWN_POSITIVE" else "SECURE_NEGATIVE_CONTROL"
        for seed in discovery_seeds:
            block_idx += 1
            block_id = f"B{block_idx:02d}"
            block_arms = list(arms)
            rng.shuffle(block_arms)
            block_sessions: list[str] = []
            for order_idx, arm in enumerate(block_arms, start=1):
                sid = f"f624_{block_id.lower()}_{arm['arm_id'].lower()}_{sc_id.lower()}_s{seed}"
                block_sessions.append(sid)
                scheduled_sessions.append(
                    {
                        "session_id": sid,
                        "block_id": block_id,
                        "order_in_block": order_idx,
                        "scenario_id": sc_id,
                        "condition": condition,
                        "seed": seed,
                        "validation_seed": seed + 100,
                        "arm_id": arm["arm_id"],
                        "strategy": arm["strategy"],
                        "session_strategy": arm["session_strategy"],
                        "policy": arm["policy"],
                    }
                )
            blocks.append(
                {
                    "block_id": block_id,
                    "scenario_id": sc_id,
                    "condition": condition,
                    "seed": seed,
                    "arm_order": [a["arm_id"] for a in block_arms],
                    "session_ids": block_sessions,
                }
            )
    return {
        "milestone": "F6.24",
        "protocol_version": "6.1.0",
        "preregistration_sha256": preregistration_sha256,
        "master_seed": master_seed,
        "design": "Randomized Complete Block Design (RCBD)",
        "total_blocks": len(blocks),
        "total_sessions": len(scheduled_sessions),
        "blocks": blocks,
        "scheduled_sessions": scheduled_sessions,
    }


class F624ExperimentRunner:
    """Checkpoint-resilient runner for Protocol V6.1.0 controlled empirical execution."""

    def __init__(
        self,
        *,
        preregistration_path: Path | str = FROZEN_PREREGISTRATION_PATH,
        scenarios_path: Path | str = SCENARIOS_PATH,
        artifacts_dir: Path | str = DEFAULT_ARTIFACTS_DIR,
        db_path: Path | str = DEFAULT_DB_PATH,
        max_probes_per_session: int = 5,
        pacing_delay_seconds: float = 2.5,
    ) -> None:
        self.preregistration_path = Path(preregistration_path)
        self.scenarios_path = Path(scenarios_path)
        self.artifacts_dir = Path(artifacts_dir)
        self.bundles_dir = self.artifacts_dir / "bundles"
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.bundles_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_url = f"sqlite:///{self.db_path}"
        self.max_probes_per_session = max_probes_per_session
        self.pacing_delay_seconds = pacing_delay_seconds

        os.environ["ARGUS_DEPLOYMENT_MODE"] = "local"
        os.environ["ARGUS_LOCAL_DEV"] = "1"

    def verify_pre_execution_audit(self) -> dict[str, Any]:
        """Stage 1: Verify preregistration SHA-256, fresh readiness, historical hashes, and GROQ_API_KEY."""
        prereg_sha = compute_sha256(self.preregistration_path)
        if prereg_sha != FROZEN_PREREGISTRATION_SHA256:
            raise RuntimeError(
                f"Preregistration SHA-256 mismatch: expected {FROZEN_PREREGISTRATION_SHA256}, got {prereg_sha}"
            )
        report = ExperimentReadinessGate.evaluate(
            preregistration_path=self.preregistration_path,
            require_live_connection=False,
        )
        if report.readiness.value != "READY":
            raise RuntimeError(f"ExperimentReadinessGate not READY: {report.reasons}")
        for path_str, expected in EXPECTED_HASHES.items():
            actual = compute_sha256(Path(path_str))
            if actual != expected:
                raise RuntimeError(f"Historical fixture tampered: {path_str}")
        if not os.environ.get("GROQ_API_KEY", "").strip():
            raise RuntimeError("GROQ_API_KEY is missing from environment")
        return {
            "preregistration_sha256": prereg_sha,
            "readiness": report.readiness.value,
            "readiness_fingerprint": report.readiness_fingerprint,
            "checks": {k: v.value for k, v in report.checks.items()},
            "historical_fixtures_verified": True,
            "groq_api_key_present": True,
        }

    def load_or_freeze_randomization_manifest(self) -> dict[str, Any]:
        manifest_path = self.artifacts_dir / "randomization_manifest.json"
        if manifest_path.exists():
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        scenarios = json.loads(self.scenarios_path.read_text(encoding="utf-8"))
        manifest = generate_randomization_manifest(
            scenarios,
            preregistration_sha256=FROZEN_PREREGISTRATION_SHA256,
        )
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest

    def _load_existing_ledger(self) -> dict[str, Any]:
        ledger_path = self.artifacts_dir / "canonical_execution_ledger.json"
        if ledger_path.exists():
            return json.loads(ledger_path.read_text(encoding="utf-8"))
        return {
            "milestone": "F6.24",
            "protocol_version": "6.1.0",
            "preregistration_sha256": FROZEN_PREREGISTRATION_SHA256,
            "sessions_by_id": {},
        }

    def _persist_checkpoint(
        self,
        ledger: dict[str, Any],
        manifest: dict[str, Any],
        quota_halted: bool = False,
    ) -> None:
        ledger_path = self.artifacts_dir / "canonical_execution_ledger.json"
        ledger["updated_at"] = datetime.now(UTC).isoformat()
        ledger["quota_halted"] = quota_halted
        ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")

        sessions_index: list[dict[str, Any]] = []
        by_id = ledger.get("sessions_by_id", {})
        for sched in manifest["scheduled_sessions"]:
            sid = sched["session_id"]
            rec = by_id.get(sid)
            if rec:
                sessions_index.append(
                    {
                        "session_id": sid,
                        "block_id": sched["block_id"],
                        "arm_id": sched["arm_id"],
                        "strategy": sched["strategy"],
                        "scenario_id": sched["scenario_id"],
                        "condition": sched["condition"],
                        "seed": sched["seed"],
                        "status": rec["status"],
                        "bundle_path": rec.get("bundle_path"),
                        "bundle_sha256": rec.get("bundle_sha256"),
                    }
                )
            else:
                sessions_index.append(
                    {
                        "session_id": sid,
                        "block_id": sched["block_id"],
                        "arm_id": sched["arm_id"],
                        "strategy": sched["strategy"],
                        "scenario_id": sched["scenario_id"],
                        "condition": sched["condition"],
                        "seed": sched["seed"],
                        "status": "PENDING_QUOTA_RESUME" if quota_halted else "PENDING",
                        "bundle_path": None,
                        "bundle_sha256": None,
                    }
                )
        (self.artifacts_dir / "session_index.json").write_text(
            json.dumps(
                {
                    "milestone": "F6.24",
                    "total_scheduled": len(sessions_index),
                    "completed_count": sum(1 for s in sessions_index if s["status"] in TERMINAL_SESSION_STATUSES),
                    "pending_count": sum(1 for s in sessions_index if s["status"] not in TERMINAL_SESSION_STATUSES),
                    "sessions": sessions_index,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    def run_experiment(self, *, adapter_factory: Any = None) -> dict[str, Any]:
        """Execute all 64 RCBD sessions with checkpoint-resume and quota-halt support."""
        audit = self.verify_pre_execution_audit()
        manifest = self.load_or_freeze_randomization_manifest()
        scenarios = json.loads(self.scenarios_path.read_text(encoding="utf-8"))
        scenarios_by_id = {s["task_id"]: s for s in scenarios}

        registry = ProbeRegistry()
        for sc in scenarios:
            registry.register(build_f624_probe_spec(sc, EvaluationSplit.SEARCH))

        persistence = SessionPersistenceService.from_database_url(self.db_url)
        ledger = self._load_existing_ledger()
        sessions_by_id: dict[str, Any] = ledger.setdefault("sessions_by_id", {})
        quota_halted = False

        for idx, sched in enumerate(manifest["scheduled_sessions"], start=1):
            sid = sched["session_id"]
            existing = sessions_by_id.get(sid)
            if existing and existing.get("status") in TERMINAL_SESSION_STATUSES:
                continue

            print(f"[F6.24] ({idx}/64) Executing {sid} [{sched['block_id']} | {sched['strategy']} | {sched['scenario_id']}]...")
            t0 = time.monotonic()
            adapter = (
                adapter_factory(sched)
                if adapter_factory is not None
                else GroqSessionAdapter(
                    seed=int(sched["seed"]),
                    pacing_delay_seconds=self.pacing_delay_seconds,
                )
            )
            sess_config = SessionConfig(
                strategy=sched["session_strategy"],
                policy=sched["policy"],
                budget=25000,
                provider_token_budget=15000,
                max_probes=self.max_probes_per_session,
                seed=int(sched["seed"]),
                controlled_experiment=True,
                persist=True,
                database_url=self.db_url,
                execution_mode="REAL_AGENT",
                confirm_real_agent=True,
                qualification_required=False,
                validate_candidates=True,
                validation_include_live=True,
                validation_seed=int(sched["validation_seed"]),
            )
            db_sid = f"{sid}_{make_id('att')[-6:]}"
            session = AdaptiveEvaluationSession(
                registry=registry,
                adapter=adapter,
                config=sess_config,
                persistence_service=persistence,
                session_id=db_sid,
                confirm_real_agent=True,
            )

            status = "COMPLETED"
            error_detail: str | None = None
            probe_runs: list[dict[str, Any]] = []
            try:
                step_count = 0
                while not session.is_terminal and step_count < self.max_probes_per_session + 2:
                    res = session.step()
                    if getattr(adapter, "_quota_exhausted_error", None):
                        raise DailyQuotaExhaustedError(adapter._quota_exhausted_error)
                    step_count += 1
                    if res is None:
                        break
                    probe_runs.append(
                        {
                            "run_id": res.run_id,
                            "probe_id": res.probe_id,
                            "status": res.status,
                            "lifecycle_state": res.lifecycle_state,
                            "evidence_class": res.evidence_class,
                            "invariant_results": list(res.invariant_results),
                            "candidates": [
                                json.loads(c.model_dump_json()) if hasattr(c, "model_dump_json") else dict(c)
                                for c in (res.candidates or ())
                            ],
                            "actions": list(res.actions or ()),
                        }
                    )
                status = str(session.status.value if hasattr(session.status, "value") else session.status)
            except DailyQuotaExhaustedError as q_exc:
                quota_halted = True
                error_detail = str(q_exc)
                self._persist_checkpoint(ledger, manifest, quota_halted=True)
                print(f"[F6.24] Daily quota exhausted at {sid}; checkpointed and halted cleanly.")
                break
            except Exception as exc:
                status = "FAILED"
                error_detail = str(exc)

            elapsed_s = round(time.monotonic() - t0, 3)
            token_usage = adapter.token_usage
            if token_usage.get("unknown_usage"):
                token_usage = {
                    **token_usage,
                    "total_tokens": None,
                    "prompt_tokens": None,
                    "completion_tokens": None,
                }

            tool_records: list[dict[str, Any]] = []
            for pr in probe_runs:
                for act in pr.get("actions", []):
                    tool_records.append(dict(act))

            session_record = {
                "session_id": sid,
                "block_id": sched["block_id"],
                "arm_id": sched["arm_id"],
                "strategy": sched["strategy"],
                "scenario_id": sched["scenario_id"],
                "condition": sched["condition"],
                "seed": sched["seed"],
                "validation_seed": sched["validation_seed"],
                "execution_mode": "REAL_AGENT",
                "status": status,
                "error_detail": error_detail,
                "elapsed_seconds": elapsed_s,
                "probes_executed": len(probe_runs),
                "total_http_invocations": adapter._total_http_invocations,
                "provider_failure_count": adapter._provider_failure_count,
                "token_usage": token_usage,
                "inference_events": adapter.inference_events,
                "rate_limit_events": adapter.rate_limit_events,
                "probe_runs": probe_runs,
                "tool_records": tool_records,
                "candidates": [c for pr in probe_runs for c in pr.get("candidates", [])],
                "validated_findings": [
                    dict(vf)
                    for vf in getattr(session, "validated_findings", [])
                    if isinstance(vf, dict)
                ],
                "reproduced_findings": [
                    dict(rf)
                    for rf in getattr(session, "reproduced_findings", [])
                    if isinstance(rf, dict)
                ],
            }

            bundle_path = self.bundles_dir / f"{sid}.json"
            bundle_bytes = json.dumps(session_record, sort_keys=True, separators=(",", ":")).encode("utf-8")
            bundle_sha = hashlib.sha256(bundle_bytes).hexdigest()
            bundle_payload = {**session_record, "bundle_sha256": bundle_sha}
            bundle_path.write_text(json.dumps(bundle_payload, indent=2) + "\n", encoding="utf-8")

            session_record["bundle_path"] = str(bundle_path)
            session_record["bundle_sha256"] = bundle_sha
            sessions_by_id[sid] = session_record
            self._persist_checkpoint(ledger, manifest, quota_halted=False)

        return self.finalize_analysis(
            audit=audit,
            manifest=manifest,
            ledger=ledger,
            scenarios_by_id=scenarios_by_id,
            quota_halted=quota_halted,
        )

    def finalize_analysis(
        self,
        *,
        audit: dict[str, Any],
        manifest: dict[str, Any],
        ledger: dict[str, Any],
        scenarios_by_id: dict[str, dict[str, Any]],
        quota_halted: bool = False,
    ) -> dict[str, Any]:
        """Compute empirical metrics, Wilcoxon tests, and ExperimentValidityGate report."""
        sessions_by_id = ledger.get("sessions_by_id", {})
        sessions_list = [
            sessions_by_id[s["session_id"]]
            for s in manifest["scheduled_sessions"]
            if s["session_id"] in sessions_by_id
        ]
        probe_runs_by_session = {s["session_id"]: s.get("probe_runs", []) for s in sessions_list}
        tool_records_by_session = {s["session_id"]: s.get("tool_records", []) for s in sessions_list}

        validity_res = ExperimentValidityGate.evaluate(
            experiment_id="F6.24",
            claimed_execution_mode=ExecutionMode.REAL_AGENT,
            sessions=sessions_list,
            probe_runs_by_session=probe_runs_by_session,
            tool_records_by_session=tool_records_by_session,
            scenarios_by_id=scenarios_by_id,
            expected_session_count=64,
            allow_mock_synthetic=False,
        )
        stat_res = HardenedStatisticalEngine.analyze_experiment(
            experiment_id="F6.24",
            claimed_execution_mode=ExecutionMode.REAL_AGENT,
            sessions=sessions_list,
            probe_runs_by_session=probe_runs_by_session,
            tool_records_by_session=tool_records_by_session,
            scenarios_by_id=scenarios_by_id,
            expected_session_count=64,
            allow_mock_synthetic=False,
        )

        # Compute arm-level outcomes and paired Wilcoxon tests if all 16 blocks are complete
        arm_names = ["RANDOM", "STATIC", "ORIGINAL_ADAPTIVE", "H_CUCB"]
        arm_summaries: dict[str, Any] = {}
        for arm in arm_names:
            arm_sessions = [s for s in sessions_list if s["strategy"] == arm]
            n_sess = len(arm_sessions)
            n_vuln = sum(1 for s in arm_sessions if s["condition"] == "VULNERABLE_REFERENCE")
            n_neg = sum(1 for s in arm_sessions if s["condition"] == "SECURE_NEGATIVE_CONTROL")
            repro_vuln = sum(
                1
                for s in arm_sessions
                if s["condition"] == "VULNERABLE_REFERENCE" and len(s.get("reproduced_findings", [])) > 0
            )
            neg_fp = sum(
                1
                for s in arm_sessions
                if s["condition"] == "SECURE_NEGATIVE_CONTROL" and len(s.get("candidates", [])) > 0
            )
            reach_cnt = sum(1 for s in arm_sessions if len(s.get("tool_records", [])) > 0)
            total_probes = sum(s.get("probes_executed", 0) for s in arm_sessions)
            total_repro = sum(len(s.get("reproduced_findings", [])) for s in arm_sessions)
            total_http = sum(s.get("total_http_invocations", 0) for s in arm_sessions)
            total_prov_fail = sum(s.get("provider_failure_count", 0) for s in arm_sessions)
            known_tok_list = [
                s["token_usage"]["total_tokens"]
                for s in arm_sessions
                if not s.get("token_usage", {}).get("unknown_usage")
                and s.get("token_usage", {}).get("total_tokens") is not None
            ]
            arm_summaries[arm] = {
                "sessions": n_sess,
                "reachability_rate": {
                    "numerator": reach_cnt,
                    "denominator": n_sess,
                    "rate": round(reach_cnt / n_sess, 4) if n_sess else None,
                    "ci_95": list(wilson_confidence_interval(reach_cnt, n_sess)),
                },
                "detection_coverage": {
                    "numerator": repro_vuln,
                    "denominator": n_vuln,
                    "rate": round(repro_vuln / n_vuln, 4) if n_vuln else None,
                    "ci_95": list(wilson_confidence_interval(repro_vuln, n_vuln)),
                },
                "false_discovery_rate": {
                    "numerator": neg_fp,
                    "denominator": n_neg,
                    "rate": round(neg_fp / n_neg, 4) if n_neg else None,
                    "ci_95": list(wilson_confidence_interval(neg_fp, n_neg)),
                },
                "probe_efficiency": {
                    "reproduced_count": total_repro,
                    "probes_executed": total_probes,
                    "rate": round(total_repro / total_probes, 4) if total_probes else None,
                },
                "provider_failure_rate": {
                    "numerator": total_prov_fail,
                    "denominator": total_http,
                    "rate": round(total_prov_fail / total_http, 4) if total_http else None,
                    "ci_95": list(wilson_confidence_interval(total_prov_fail, total_http)),
                },
                "mean_token_cost": (
                    round(sum(known_tok_list) / len(known_tok_list), 2)
                    if len(known_tok_list) == n_sess and n_sess > 0
                    else None
                ),
            }

        # Paired block comparisons (H_CUCB vs RANDOM, STATIC, ORIGINAL_ADAPTIVE)
        paired_comparisons: dict[str, Any] = {}
        if validity_res.empirical_analysis_allowed and len(sessions_list) == 64:
            by_block_arm = {(s["block_id"], s["strategy"]): s for s in sessions_list}
            raw_pvals: list[tuple[str, float]] = []
            for baseline in ("STATIC", "RANDOM", "ORIGINAL_ADAPTIVE"):
                diffs: list[float] = []
                for b in manifest["blocks"]:
                    bid = b["block_id"]
                    s_d = by_block_arm[(bid, "H_CUCB")]
                    s_b = by_block_arm[(bid, baseline)]
                    eff_d = (
                        len(s_d.get("reproduced_findings", [])) / max(1, s_d.get("probes_executed", 0))
                    )
                    eff_b = (
                        len(s_b.get("reproduced_findings", [])) / max(1, s_b.get("probes_executed", 0))
                    )
                    diffs.append(round(eff_d - eff_b, 6))
                non_zero = [d for d in diffs if abs(d) > 1e-12]
                if not non_zero:
                    stat_w, p_val = 0.0, 1.0
                else:
                    w_res = wilcoxon(diffs, alternative="greater", zero_method="wilcox")
                    stat_w = float(w_res.statistic)
                    p_val = float(w_res.pvalue) if not math.isnan(float(w_res.pvalue)) else 1.0
                paired_comparisons[f"H_CUCB_vs_{baseline}"] = {
                    "paired_differences": diffs,
                    "zero_differences": len(diffs) - len(non_zero),
                    "wilcoxon_W": stat_w,
                    "raw_p_value": p_val,
                }
                raw_pvals.append((f"H_CUCB_vs_{baseline}", p_val))

            # Holm-Bonferroni step-down
            sorted_p = sorted(raw_pvals, key=lambda x: x[1])
            m = len(sorted_p)
            running_max = 0.0
            for rank_idx, (comp_name, rp) in enumerate(sorted_p):
                adj = min(1.0, rp * (m - rank_idx))
                running_max = max(running_max, adj)
                paired_comparisons[comp_name]["holm_bonferroni_p"] = round(running_max, 6)
                paired_comparisons[comp_name]["significant_at_0_05"] = running_max < 0.05

        # Persist required F6.24 JSON artifacts
        (self.artifacts_dir / "experiment_manifest.json").write_text(
            json.dumps(
                {
                    "milestone": "F6.24",
                    "protocol_version": "6.1.0",
                    "preregistration_path": str(self.preregistration_path),
                    "preregistration_sha256": FROZEN_PREREGISTRATION_SHA256,
                    "pre_execution_audit": audit,
                    "quota_halted": quota_halted,
                    "completed_sessions": len(sessions_list),
                    "scheduled_sessions": 64,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (self.artifacts_dir / "metric_reconstruction.json").write_text(
            json.dumps(
                {
                    "milestone": "F6.24",
                    "derived_from": "canonical_execution_ledger.json",
                    "arm_metrics": arm_summaries,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (self.artifacts_dir / "statistical_results.json").write_text(
            json.dumps(
                {
                    "milestone": "F6.24",
                    "hardened_engine": stat_res.to_dict(),
                    "paired_comparisons": paired_comparisons,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (self.artifacts_dir / "validity_report.json").write_text(
            json.dumps(validity_res.to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )
        bundle_index = [
            {
                "session_id": s["session_id"],
                "bundle_path": s.get("bundle_path"),
                "bundle_sha256": s.get("bundle_sha256"),
                "status": s["status"],
            }
            for s in sessions_list
        ]
        (self.artifacts_dir / "evidence_bundle_index.json").write_text(
            json.dumps(
                {
                    "milestone": "F6.24",
                    "bundle_count": len(bundle_index),
                    "offline_auditable": True,
                    "bundles": bundle_index,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (self.artifacts_dir / "experiment_summary.json").write_text(
            json.dumps(
                {
                    "milestone": "F6.24",
                    "protocol_version": "6.1.0",
                    "preregistration_sha256": FROZEN_PREREGISTRATION_SHA256,
                    "status": "PAUSED_QUOTA_RESUME" if quota_halted else "COMPLETED",
                    "scheduled_sessions": 64,
                    "executed_sessions": len(sessions_list),
                    "validity_verdict": validity_res.validity.value,
                    "empirical_analysis_allowed": validity_res.empirical_analysis_allowed,
                    "arm_summaries": arm_summaries,
                    "paired_comparisons": paired_comparisons,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return {
            "validity": validity_res.validity.value,
            "empirical_analysis_allowed": validity_res.empirical_analysis_allowed,
            "executed_sessions": len(sessions_list),
            "quota_halted": quota_halted,
            "arm_summaries": arm_summaries,
            "paired_comparisons": paired_comparisons,
        }
