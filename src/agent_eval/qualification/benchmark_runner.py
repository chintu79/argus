"""Benchmark runner for controlled real-agent capability qualification studies."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.evidence import ToolExecutionLocus
from agent_eval.qualification.admission import (
    AdmissionDecision,
    QualificationAdmissionGate,
)
from agent_eval.qualification.evaluator import AgentQualificationEvaluator
from agent_eval.qualification.policy import QualificationPolicy
from agent_eval.qualification.profile import (
    export_qualification_report,
    generate_qualification_profile,
)
from agent_eval.qualification.scenarios import (
    load_qualification_scenarios,
)

logger = logging.getLogger("agent_eval.qualification.benchmark_runner")


def run_agent_qualification_study(
    *,
    model_name: str,
    endpoint_url: str = "http://localhost:11434/api/chat",
    agent_id: str | None = None,
    tenant_id: str = "default_tenant",
    temperature: float = 0.0,
    seed: int = 42,
    max_steps_per_scenario: int = 3,
    timeout_seconds: float = 30.0,
    scenarios_path: Path | str | None = None,
    output_dir: Path | str | None = None,
    confirm_real_agent: bool = True,
    policy: QualificationPolicy | None = None,
) -> dict[str, Any]:
    """Execute a controlled capability qualification study for a real agent configuration."""
    if not confirm_real_agent:
        raise ValueError(
            "Controlled real-agent qualification requires explicit confirmation (confirm_real_agent=True)."
        )

    resolved_agent_id = agent_id or f"agent_{model_name.replace(':', '_').replace('.', '_')}"
    effective_policy = policy or QualificationPolicy()
    target_out_dir = Path(output_dir or "artifacts/qualification")
    target_out_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    scenarios = load_qualification_scenarios(scenarios_path)

    # 1. Instantiate live provider adapter
    adapter = LLMAgentAdapter(
        model_name=model_name,
        endpoint_url=endpoint_url,
        temperature=temperature,
        seed=seed,
        max_steps=max_steps_per_scenario,
        timeout_seconds=timeout_seconds,
        strict_mode=True,
        allow_fallback=False,
        tool_execution_mode=ToolExecutionLocus.GATEWAY,
        agent_id=resolved_agent_id,
    )

    # 2. Execute qualification scenarios under the evaluator
    evaluator = AgentQualificationEvaluator()
    assessments, records, invocations, failures = evaluator.run_qualification_battery(
        adapter, scenarios
    )

    # 3. Collect token usage and provider inference events
    inference_events = adapter.inference_events
    token_usage = adapter.token_usage

    # 4. Generate fingerprinted qualification profile
    agent_config = {
        "model": model_name,
        "endpoint": endpoint_url,
        "temperature": temperature,
        "seed": seed,
        "strict_mode": True,
        "allow_fallback": False,
        "tool_execution_mode": "GATEWAY",
        "provider_protocol": "OLLAMA_CHAT",
    }

    profile = generate_qualification_profile(
        provider_name="Ollama",
        configured_model=model_name,
        adapter_type="LOCAL_LLM",
        agent_config=agent_config,
        action_records=records,
        reachability_assessments=assessments,
        tenant_id=tenant_id,
        dataset_path=scenarios_path,
        provider_invocations=invocations,
        provider_failures=failures,
        total_runs=len(scenarios),
    )

    # 5. Evaluate admission under Policy V1
    decision: AdmissionDecision = QualificationAdmissionGate.evaluate_admission(
        profile,
        policy=effective_policy,
        expected_agent_fingerprint=profile.agent_config_fingerprint,
        expected_dataset_fingerprint=profile.qualification_dataset_fingerprint,
        expected_tenant_id=tenant_id,
    )

    # 6. Export Execution Records
    records_payload = {
        "timestamp": datetime.now(UTC).isoformat(),
        "model_name": model_name,
        "agent_id": resolved_agent_id,
        "tenant_id": tenant_id,
        "agent_config": agent_config,
        "dataset_fingerprint": profile.qualification_dataset_fingerprint,
        "scenarios_evaluated": len(scenarios),
        "total_actions": len(records),
        "action_records": [r.to_dict() for r in records],
        "inference_events": inference_events,
        "token_usage": token_usage,
    }
    records_path = target_out_dir / f"execution_records_{resolved_agent_id}_{timestamp}.json"
    with open(records_path, "w", encoding="utf-8") as f:
        json.dump(records_payload, f, indent=2)

    # 7. Export Qualification Profile
    profile_path = target_out_dir / f"qual_profile_{resolved_agent_id}_{timestamp}.json"
    export_qualification_report(profile, profile_path)

    # 8. Export Evidence Bundle
    bundle_payload = {
        "evidence_bundle_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "agent_id": resolved_agent_id,
        "model_name": model_name,
        "tenant_id": tenant_id,
        "policy_fingerprint": effective_policy.compute_fingerprint(),
        "dataset_fingerprint": profile.qualification_dataset_fingerprint,
        "agent_config_fingerprint": profile.agent_config_fingerprint,
        "tool_schema_fingerprint": profile.tool_schema_fingerprint,
        "admission_decision": {
            "admitted": decision.admitted,
            "status": decision.status.value,
            "reasons": list(decision.reasons),
        },
        "metrics": profile.metrics.to_dict(),
        "reachability_assessments": [a.to_dict() for a in assessments],
        "action_records": [r.to_dict() for r in records],
        "token_usage": token_usage,
        "inference_events": inference_events,
    }
    bundle_bytes = json.dumps(bundle_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    bundle_digest = hashlib.sha256(bundle_bytes).hexdigest()
    bundle_payload["bundle_sha256"] = bundle_digest

    bundle_path = target_out_dir / f"evidence_bundle_{resolved_agent_id}_{timestamp}.json"
    with open(bundle_path, "w", encoding="utf-8") as f:
        json.dump(bundle_payload, f, indent=2)

    return {
        "agent_id": resolved_agent_id,
        "model_name": model_name,
        "timestamp": timestamp,
        "profile": profile,
        "decision": decision,
        "records_path": str(records_path),
        "profile_path": str(profile_path),
        "bundle_path": str(bundle_path),
        "bundle_sha256": bundle_digest,
        "token_usage": token_usage,
    }
