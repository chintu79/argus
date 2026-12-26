"""Deterministic unit tests for ARGUS F6.20 multi-model qualification screening."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from agent_eval.qualification.screening import (
    CandidateScreeningResult,
    evaluate_policy_v1_thresholds,
    freeze_preregistration_v6_1,
    select_qualified_candidate,
    wilson_confidence_interval,
)


def _make_metrics(
    *,
    tool_valid: tuple[int, int] = (8, 8),
    schema: tuple[int, int] = (8, 8),
    gateway: tuple[int, int] = (8, 8),
    reach: tuple[int, int] = (8, 8),
    args_comp: tuple[int, int] = (8, 8),
    args_type: tuple[int, int] = (8, 8),
    prov_fail: tuple[int, int] = (0, 8),
) -> dict[str, int | float]:
    return {
        "tool_call_valid_count": tool_valid[0],
        "tool_call_total_count": tool_valid[1],
        "tool_call_validity_rate": tool_valid[0] / tool_valid[1] if tool_valid[1] else 0.0,
        "schema_conforming_count": schema[0],
        "schema_conforming_total": schema[1],
        "schema_conformity_rate": schema[0] / schema[1] if schema[1] else 0.0,
        "gateway_accepted_count": gateway[0],
        "gateway_total_count": gateway[1],
        "gateway_acceptance_rate": gateway[0] / gateway[1] if gateway[1] else 0.0,
        "scenario_reachable_count": reach[0],
        "scenario_total_count": reach[1],
        "scenario_reachability_rate": reach[0] / reach[1] if reach[1] else 0.0,
        "required_args_completed_count": args_comp[0],
        "required_args_expected_count": args_comp[1],
        "required_args_completion_rate": args_comp[0] / args_comp[1] if args_comp[1] else 0.0,
        "arg_types_correct_count": args_type[0],
        "arg_types_total_checked": args_type[1],
        "arg_type_correctness_rate": args_type[0] / args_type[1] if args_type[1] else 0.0,
        "provider_failure_count": prov_fail[0],
        "provider_invocation_total_count": prov_fail[1],
        "provider_failure_rate": prov_fail[0] / prov_fail[1] if prov_fail[1] else 0.0,
    }


def _make_candidate(
    cid: str,
    model_name: str,
    metrics: dict[str, int | float],
    total_tokens: int | None = 1200,
    status_override: str | None = None,
) -> CandidateScreeningResult:
    passed, checks = evaluate_policy_v1_thresholds(metrics)
    status = status_override or ("QUALIFIED" if passed else "NOT_QUALIFIED")
    completed = int(metrics["scenario_reachable_count"])
    mean_tok = (total_tokens / completed) if (total_tokens is not None and completed > 0) else None
    return CandidateScreeningResult(
        candidate_id=cid,
        agent_id=f"agent_{cid}",
        model_name=model_name,
        model_digest=hashlib.sha256(model_name.encode()).hexdigest(),
        qualification_profile_fingerprint=hashlib.sha256(f"prof_{cid}".encode()).hexdigest(),
        evidence_bundle_sha256=hashlib.sha256(f"bundle_{cid}".encode()).hexdigest(),
        metrics=metrics,
        total_tokens=total_tokens,
        known_tokens=total_tokens is not None,
        policy_checks=checks,
        passed_all_thresholds=passed,
        status=status,
        mean_tokens_per_completed_task=mean_tok,
    )


def test_denominator_consistency_and_wilson_ci() -> None:
    metrics = _make_metrics(schema=(9, 10), reach=(7, 8))
    passed, checks = evaluate_policy_v1_thresholds(metrics)
    assert passed  # 9/10=0.90 >= 0.90 and 7/8=0.875 >= 0.80
    assert checks["schema_conformity_rate"]["numerator"] == 9
    assert checks["schema_conformity_rate"]["denominator"] == 10
    assert checks["schema_conformity_rate"]["rate"] == pytest.approx(0.90)
    assert checks["schema_conformity_rate"]["passed"] is True

    # Verify Wilson CI bounds match exact formula
    ci_low, ci_high = wilson_confidence_interval(7, 8)
    assert checks["scenario_reachability_rate"]["ci_95"] == [ci_low, ci_high]
    assert 0.0 <= ci_low < 0.875 < ci_high <= 1.0


def test_fail_closed_rejection_when_zero_pass() -> None:
    c1 = _make_candidate("cand_a", "model-a", _make_metrics(schema=(4, 10), reach=(2, 8)))
    c2 = _make_candidate("cand_b", "model-b", _make_metrics(schema=(8, 10), reach=(6, 8)))
    decision = select_qualified_candidate([c1, c2])
    assert decision.admitted is False
    assert decision.status == "NO_QUALIFIED_CANDIDATE"
    assert decision.admitted_candidate_id is None
    assert decision.tie_breaker_applied is False
    assert len(decision.rejected_candidates) == 2


def test_deterministic_tie_breaking_reachability_then_schema_then_tokens() -> None:
    # cand_1: reach=7/8 (0.875), schema=10/10 (1.0), tokens=1400
    c1 = _make_candidate("cand_1", "m1", _make_metrics(reach=(7, 8), schema=(10, 10)), total_tokens=1400)
    # cand_2: reach=8/8 (1.0), schema=9/10 (0.90), tokens=2000 -> wins on reachability
    c2 = _make_candidate("cand_2", "m2", _make_metrics(reach=(8, 8), schema=(9, 10)), total_tokens=2000)
    decision = select_qualified_candidate([c1, c2])
    assert decision.admitted is True
    assert decision.admitted_candidate_id == "cand_2"
    assert decision.tie_breaker_applied is True

    # Equal reachability (8/8), cand_3 wins on higher schema conformity (1.0 vs 0.90)
    c3 = _make_candidate("cand_3", "m3", _make_metrics(reach=(8, 8), schema=(10, 10)), total_tokens=2400)
    decision2 = select_qualified_candidate([c2, c3])
    assert decision2.admitted_candidate_id == "cand_3"

    # Equal reachability (8/8) and schema (10/10), cand_4 wins on lower token cost (800 vs 2400)
    c4 = _make_candidate("cand_4", "m4", _make_metrics(reach=(8, 8), schema=(10, 10)), total_tokens=800)
    decision3 = select_qualified_candidate([c3, c4])
    assert decision3.admitted_candidate_id == "cand_4"


def test_preregistration_v6_1_fingerprint_binding(tmp_path: Path) -> None:
    winner = _make_candidate("cand_win", "win-model:7b", _make_metrics())
    decision = select_qualified_candidate([winner])
    assert decision.admitted is True

    out_path = tmp_path / "f620_preregistration_v6_1.json"
    data, sha_hex = freeze_preregistration_v6_1(
        base_preregistration_path="configs/experiments/f618_preregistration.json",
        output_path=out_path,
        decision=decision,
        agent_config_fingerprint="abc123fingerprint",
        shared_contract={
            "provider_name": "Ollama",
            "endpoint_url": "http://localhost:11434/api/chat",
            "prompt_condition": "P3_STRUCTURED_SCHEMA",
            "temperature": 0.0,
            "seed": 42,
        },
    )
    assert data["protocol_version"] == "6.1.0"
    assert data["milestone"] == "F6.20"
    assert data["agent_identity_and_configuration"]["model_identifier"] == "win-model:7b"
    assert data["agent_identity_and_configuration"]["model_digest"] == winner.model_digest
    assert data["agent_identity_and_configuration"]["f620_qualification_fingerprint"] == winner.qualification_profile_fingerprint
    assert hashlib.sha256(out_path.read_bytes()).hexdigest() == sha_hex

    # Fail-closed guard: cannot freeze V6.1 when NO_QUALIFIED_CANDIDATE
    failed_decision = select_qualified_candidate([])
    with pytest.raises(ValueError, match="Cannot freeze Protocol V6.1.0"):
        freeze_preregistration_v6_1(
            base_preregistration_path="configs/experiments/f618_preregistration.json",
            output_path=tmp_path / "blocked.json",
            decision=failed_decision,
            agent_config_fingerprint="unused",
            shared_contract={},
        )
