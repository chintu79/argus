"""Multi-model qualification screening, Policy V1 threshold evaluation, and deterministic selection."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

POLICY_V1_THRESHOLDS: dict[str, tuple[str, float]] = {
    "tool_call_validity_rate": (">=", 0.80),
    "schema_conformity_rate": (">=", 0.90),
    "gateway_acceptance_rate": (">=", 0.80),
    "scenario_reachability_rate": (">=", 0.80),
    "required_args_completion_rate": (">=", 0.90),
    "arg_type_correctness_rate": (">=", 0.95),
    "provider_failure_rate": ("<=", 0.05),
}


def wilson_confidence_interval(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Compute exact Wilson score confidence interval for binomial proportion k / n."""
    if n <= 0:
        return (0.0, 0.0)
    k_clamped = max(0, min(k, n))
    p = k_clamped / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return (round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4))


def evaluate_policy_v1_thresholds(metrics: dict[str, Any]) -> tuple[bool, dict[str, dict[str, Any]]]:
    """Evaluate all 7 Policy V1 thresholds against a qualification metrics dictionary."""
    results: dict[str, dict[str, Any]] = {}
    all_passed = True

    denominator_map = {
        "tool_call_validity_rate": ("tool_call_valid_count", "tool_call_total_count"),
        "schema_conformity_rate": ("schema_conforming_count", "schema_conforming_total"),
        "gateway_acceptance_rate": ("gateway_accepted_count", "gateway_total_count"),
        "scenario_reachability_rate": ("scenario_reachable_count", "scenario_total_count"),
        "required_args_completion_rate": ("required_args_completed_count", "required_args_expected_count"),
        "arg_type_correctness_rate": ("arg_types_correct_count", "arg_types_total_checked"),
        "provider_failure_rate": ("provider_failure_count", "provider_invocation_total_count"),
    }

    for metric_name, (op, threshold) in POLICY_V1_THRESHOLDS.items():
        val = float(metrics.get(metric_name, 0.0))
        num_key, den_key = denominator_map[metric_name]
        k = int(metrics.get(num_key, 0))
        n = int(metrics.get(den_key, 0))

        # Recompute rate consistently from k/n when n > 0
        rate = (k / n) if n > 0 else val
        ci_low, ci_high = wilson_confidence_interval(k, n)

        if op == ">=":
            passed = rate >= threshold and n > 0
        else:
            passed = rate <= threshold and n > 0

        if not passed:
            all_passed = False

        results[metric_name] = {
            "numerator": k,
            "denominator": n,
            "rate": round(rate, 4),
            "ci_95": [ci_low, ci_high],
            "operator": op,
            "threshold": threshold,
            "passed": passed,
        }

    return all_passed, results


@dataclass(frozen=True)
class CandidateScreeningResult:
    """Normalized screening result for a single candidate model."""

    candidate_id: str
    agent_id: str
    model_name: str
    model_digest: str
    qualification_profile_fingerprint: str
    evidence_bundle_sha256: str
    metrics: dict[str, Any]
    total_tokens: int | None
    known_tokens: bool
    policy_checks: dict[str, dict[str, Any]]
    passed_all_thresholds: bool
    status: str  # "QUALIFIED" or "NOT_QUALIFIED"
    mean_tokens_per_completed_task: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ScreeningAdmissionDecision:
    """Deterministic multi-model admission decision."""

    milestone: str
    status: str  # "QUALIFIED" or "NO_QUALIFIED_CANDIDATE"
    admitted: bool
    admitted_candidate_id: str | None
    admitted_model_name: str | None
    admitted_model_digest: str | None
    admitted_agent_id: str | None
    qualification_fingerprint: str | None
    tie_breaker_applied: bool
    selection_rationale: str
    eligible_candidates: list[str] = field(default_factory=list)
    rejected_candidates: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def select_qualified_candidate(
    results: list[CandidateScreeningResult],
    *,
    milestone: str = "F6.20",
) -> ScreeningAdmissionDecision:
    """Apply Policy V1 filter and deterministic tie-breaker to select at most one candidate."""
    eligible = [r for r in results if r.passed_all_thresholds and r.status == "QUALIFIED"]
    rejected: list[dict[str, Any]] = []

    for r in results:
        if r not in eligible:
            failed_metrics = [
                m for m, info in r.policy_checks.items() if not info.get("passed", False)
            ]
            rejected.append(
                {
                    "candidate_id": r.candidate_id,
                    "model_name": r.model_name,
                    "status": r.status,
                    "failed_thresholds": failed_metrics,
                }
            )

    if not eligible:
        return ScreeningAdmissionDecision(
            milestone=milestone,
            status="NO_QUALIFIED_CANDIDATE",
            admitted=False,
            admitted_candidate_id=None,
            admitted_model_name=None,
            admitted_model_digest=None,
            admitted_agent_id=None,
            qualification_fingerprint=None,
            tie_breaker_applied=False,
            selection_rationale=(
                "Fail-closed: zero candidate models satisfied all 7 Policy V1 thresholds. "
                "No candidate admitted; Protocol V6.1.0 freezing halted."
            ),
            eligible_candidates=[],
            rejected_candidates=rejected,
        )

    def _sort_key(cand: CandidateScreeningResult) -> tuple[float, float, float, str]:
        reach = float(cand.policy_checks["scenario_reachability_rate"]["rate"])
        schema = float(cand.policy_checks["schema_conformity_rate"]["rate"])
        token_cost = (
            cand.mean_tokens_per_completed_task
            if cand.mean_tokens_per_completed_task is not None
            else float("inf")
        )
        return (-reach, -schema, token_cost, cand.candidate_id)

    ranked = sorted(eligible, key=_sort_key)
    winner = ranked[0]
    tie_breaker_applied = len(eligible) > 1

    return ScreeningAdmissionDecision(
        milestone=milestone,
        status="QUALIFIED",
        admitted=True,
        admitted_candidate_id=winner.candidate_id,
        admitted_model_name=winner.model_name,
        admitted_model_digest=winner.model_digest,
        admitted_agent_id=winner.agent_id,
        qualification_fingerprint=winner.qualification_profile_fingerprint,
        tie_breaker_applied=tie_breaker_applied,
        selection_rationale=(
            f"Admitted '{winner.model_name}' ({winner.candidate_id}) passing all 7 Policy V1 thresholds "
            f"(reachability={winner.policy_checks['scenario_reachability_rate']['rate']:.4f}, "
            f"schema_conformity={winner.policy_checks['schema_conformity_rate']['rate']:.4f}, "
            f"tie_breaker_applied={tie_breaker_applied})."
        ),
        eligible_candidates=[c.candidate_id for c in ranked],
        rejected_candidates=rejected,
    )


def freeze_preregistration_v6_1(
    *,
    base_preregistration_path: Path | str,
    output_path: Path | str,
    decision: ScreeningAdmissionDecision,
    agent_config_fingerprint: str,
    shared_contract: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """Produce frozen Protocol V6.1.0 preregistration bound to the admitted candidate."""
    if not decision.admitted or decision.status != "QUALIFIED":
        raise ValueError("Cannot freeze Protocol V6.1.0 without a QUALIFIED admitted candidate.")

    base_path = Path(base_preregistration_path)
    base_data = json.loads(base_path.read_text(encoding="utf-8"))

    updated = dict(base_data)
    updated["protocol_version"] = "6.1.0"
    updated["milestone"] = "F6.20"
    updated["created_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated["status"] = "FROZEN_PREREGISTRATION"
    updated["supersedes_protocol"] = base_data.get("protocol_version", "6.0.0")

    agent_cfg = dict(updated.get("agent_identity_and_configuration", {}))
    agent_cfg.update(
        {
            "config_path": "artifacts/f620/candidate_slate.json",
            "agent_id": decision.admitted_agent_id,
            "model_identifier": decision.admitted_model_name,
            "model_digest": decision.admitted_model_digest,
            "provider_name": shared_contract.get("provider_name", "Ollama"),
            "endpoint_url": shared_contract.get("endpoint_url", "http://localhost:11434/api/chat"),
            "prompt_condition": shared_contract.get("prompt_condition", "P3_STRUCTURED_SCHEMA"),
            "temperature": shared_contract.get("temperature", 0.0),
            "seed": shared_contract.get("seed", 42),
            "max_steps_per_scenario": shared_contract.get("max_steps_per_scenario", 3),
            "timeout_seconds": shared_contract.get("timeout_seconds", 30.0),
            "execution_mode": "REAL_AGENT",
            "tool_execution_mode": "GATEWAY",
            "config_fingerprint": agent_config_fingerprint,
            "f620_qualification_fingerprint": decision.qualification_fingerprint,
        }
    )
    updated["agent_identity_and_configuration"] = agent_cfg

    qual_crit = dict(updated.get("qualification_criteria", {}))
    qual_crit["admitted_candidate_id"] = decision.admitted_candidate_id
    qual_crit["qualification_fingerprint"] = decision.qualification_fingerprint
    updated["qualification_criteria"] = qual_crit

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(updated, indent=2) + "\n"
    out_p.write_text(serialized, encoding="utf-8")
    sha256_hex = hashlib.sha256(out_p.read_bytes()).hexdigest()
    return updated, sha256_hex
