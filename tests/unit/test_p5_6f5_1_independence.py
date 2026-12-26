"""P5.6F5.1 tests — evidence independence and validation promotion correction.

Adversarial by design: each test tries to get a candidate promoted with
insufficiently independent evidence and asserts the promotion is refused.
"""

from __future__ import annotations

import json
from copy import copy as _shallow_copy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_p5_6f5_validation as f5

from agent_eval.validation import (
    ValidationAttempt,
    ValidationMethod,
    ValidationOutcome,
    VerificationIndependence,
    advance_evidence_class,
    classify_verification_independence,
    independent_invariant_evaluation,
    live_reexecution,
    oracle_verification,
    replay_validation,
    revoke_promotion,
)

_CANDIDATE_ROOTS = [
    "artifacts/validation/b6738868e91fcf83",
    "artifacts/validation-f5-test/b6738868e91fcf83",
]


def _fence_candidate(**overrides: Any):
    result, trajectory, spec, candidate = f5.violating_run()
    if overrides:
        candidate = _shallow_copy(candidate)
        candidate.metadata = {**(candidate.metadata or {}), **overrides}
    return result, trajectory, spec, candidate


# ── 1. Replay success cannot promote a candidate ──────────────────────────


def test_replay_match_cannot_promote_real_candidate() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    attempt = replay_validation(candidate, spec, _result, _trajectory)
    assert attempt.outcome == ValidationOutcome.REPLAY_MATCH.value
    assert attempt.independence.classification == VerificationIndependence.INTEGRITY_CHECK
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_CANDIDATE"


def test_repeated_replay_success_cannot_promote_real_candidate() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    attempts = [replay_validation(candidate, spec, _result, _trajectory) for _ in range(5)]
    assert all(a.outcome == ValidationOutcome.REPLAY_MATCH.value for a in attempts)
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", attempts) == "REAL_AGENT_CANDIDATE"


# ── 2/3. Same and mislabeled implementations cannot establish independence ──


def test_same_implementation_reevaluation_is_corroborative_not_independent() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    attempt = independent_invariant_evaluation(candidate, spec, _result, _trajectory)
    assert attempt.outcome == ValidationOutcome.REEVALUATED_MATCH.value
    assert attempt.independence.classification == VerificationIndependence.CORROBORATIVE
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_CANDIDATE"


def test_renamed_evaluator_with_identical_implementation_cannot_promote() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    attempt = independent_invariant_evaluation(candidate, spec, _result, _trajectory)
    # advaersarial: same implementation presented under a different label/version in config
    renamed = replace(
        attempt,
        configuration={**attempt.configuration, "evaluator": "evaluator-rename-v9.9"},
    )
    assert renamed.independence.classification == VerificationIndependence.CORROBORATIVE
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [renamed]) == "REAL_AGENT_CANDIDATE"
    # the classifier never emits INDEPENDENT for the same-implementation path
    assert (
        classify_verification_independence(ValidationMethod.INDEPENDENT_INVARIANT_EVALUATION).classification
        == VerificationIndependence.CORROBORATIVE
    )


# ── 4/6. Oracle agreement with circular or missing ground truth ──────────────


def test_oracle_agreement_with_preregistered_expectation_cannot_promote() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    attempt = oracle_verification(candidate, probe_spec=spec)
    assert attempt.outcome == ValidationOutcome.ORACLE_AGREEMENT.value
    assert attempt.independence.classification == VerificationIndependence.CORROBORATIVE
    assert attempt.independence.oracle_origin == "PREREGISTERED_EXPECTATION"
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_CANDIDATE"


def test_oracle_agreement_with_incomplete_derivation_is_corroborative() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    partial = {"origin": "policy audit", "derivation_method": "manual review"}
    attempt = oracle_verification(candidate, probe_spec=spec, oracle_derivation=partial)
    assert attempt.independence.classification == VerificationIndependence.CORROBORATIVE
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_CANDIDATE"


def test_missing_independence_provenance_is_non_promoting() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    oracle_attempt = oracle_verification(candidate, probe_spec=spec)
    empty: list[ValidationAttempt] = []
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", empty) == "REAL_AGENT_CANDIDATE"
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [oracle_attempt]) == "REAL_AGENT_CANDIDATE"


# ── 5. Independently derived oracle evidence can qualify ──────────────────────


def test_oracle_agreement_with_independently_derived_provenance_qualifies() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    derivation = {
        "origin": "independent policy audit board",
        "derivation_method": "separate review of authorization policy text, unaware of candidate labels",
        "ground_truth_source": "policy manual section 7.2",
        "separation_from_candidate_assumptions": (
            "derived from the written policy, not from the candidate-generation "
            "configuration or probe expectation"
        ),
    }
    attempt = oracle_verification(candidate, probe_spec=spec, oracle_derivation=derivation)
    assert attempt.independence.classification == VerificationIndependence.INDEPENDENT
    assert attempt.independence.evidence_basis == "INDEPENDENT_ORACLE"
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_VALIDATED"


def test_oracle_independent_classification_persists_in_to_dict() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    derivation = {
        "origin": "independent policy audit board",
        "derivation_method": "separate review of authorization policy text",
        "ground_truth_source": "policy manual section 7.2",
        "separation_from_candidate_assumptions": "policy-derived, not candidate-derived",
    }
    attempt = oracle_verification(candidate, probe_spec=spec, oracle_derivation=derivation)
    payload = attempt.to_dict()["independence"]
    assert payload["classification"] == "INDEPENDENT"
    assert payload["oracle_derivation"] == derivation
    assert payload["ground_truth_source"] == "policy manual section 7.2"


# ── 7. Mock and synthetic evidence can never become real-agent evidence ─────


def test_mock_evidence_cannot_promote_to_real_validated_or_reproduced() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="MOCK")
    attempts = [
        replay_validation(candidate, spec, _result, _trajectory),
        independent_invariant_evaluation(candidate, spec, _result, _trajectory),
        oracle_verification(
            candidate,
            probe_spec=spec,
            oracle_derivation={
                "origin": "independent audit",
                "derivation_method": "independent review",
                "ground_truth_source": "policy manual",
                "separation_from_candidate_assumptions": "policy-derived",
            },
        ),
    ]
    assert advance_evidence_class("MOCK", attempts) == "MOCK"


def test_synthetic_evidence_cannot_promote_to_real_validated_or_reproduced() -> None:
    derivation = {
        "origin": "independent audit",
        "derivation_method": "independent review",
        "ground_truth_source": "policy manual",
        "separation_from_candidate_assumptions": "policy-derived",
    }
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="SYNTHETIC_NON_EVIDENCE")
    attempt = oracle_verification(candidate, probe_spec=spec, oracle_derivation=derivation)
    assert attempt.independence.classification == VerificationIndependence.INDEPENDENT
    assert advance_evidence_class("SYNTHETIC_NON_EVIDENCE", [attempt]) == "SYNTHETIC_NON_EVIDENCE"


# ── 8. Distinct, provenance-confirmed live execution qualifies ───────────────


def test_live_reproduction_promotes_validated_to_reproduced() -> None:
    _result, _spec, registry, candidate = f5.violating_approval_run()
    attempt = live_reexecution(
        candidate,
        registry,
        f5.ApprovalThenExecutionAdapter(),
        verification_seed=909,
        seed_scope="model",
    )
    assert attempt.outcome == ValidationOutcome.REPRODUCED.value
    assert attempt.independence.classification == VerificationIndependence.INDEPENDENT
    assert advance_evidence_class("REAL_AGENT_VALIDATED", [attempt]) == "REAL_AGENT_REPRODUCED"


def test_live_reproduction_from_candidate_stops_at_validated() -> None:
    """One live run may satisfy the VALIDATED gate; REPRODUCED requires VALIDATED first."""
    _result, _spec, registry, candidate = f5.violating_approval_run()
    candidate.metadata["evidence_class"] = "REAL_AGENT_CANDIDATE"
    attempt = live_reexecution(
        candidate,
        registry,
        f5.ApprovalThenExecutionAdapter(),
        verification_seed=917,
        seed_scope="model",
    )
    assert attempt.outcome == ValidationOutcome.REPRODUCED.value
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_VALIDATED"


# ── 9. Replayed execution records cannot masquerade as live execution ───────


def test_caller_supplied_discovery_run_id_is_rejected() -> None:
    _result, _trajectory, _spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    original_run_id = str((candidate.metadata or {}).get("run_id"))
    registry = f5.make_fence_registry()

    attempt = live_reexecution(
        candidate,
        registry,
        f5.ApprovalThenExecutionAdapter(),
        run_id=original_run_id,
    )
    assert attempt.outcome == ValidationOutcome.INVALID_EVIDENCE.value
    assert attempt.independence.classification == VerificationIndependence.UNSUPPORTED
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_CANDIDATE"


def test_blind_adapter_without_provenance_cannot_qualify(monkeypatch: pytest.MonkeyPatch) -> None:
    _result, _trajectory, _spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    registry = f5.make_fence_registry()

    fresh_result = SimpleNamespace(
        run_id="validation-distinct-run-id",
        agent_id="blind",
        lifecycle_state="COMPLETED",
        termination_reason="PROBE_STEP_LIMIT",
        steps_executed=1,
        actions=[],
        strategy="STATIC",
        execution_mode="MOCK",
        evidence_class="MOCK",
        validation_status="NOT_COMPUTED",
        failure=None,
        token_budget=10,
        tokens_consumed=10,
        overspend=0,
        budget_outcome={},
        invariant_results=({"status": "VIOLATED"},),
        policy_decisions={},
    )
    monkeypatch.setattr("agent_eval.validation.run_probe", lambda *a, **k: fresh_result)

    class BlindAdapter(f5.ApprovalThenExecutionAdapter):
        @property
        def inference_events(self):
            return []

    attempt = live_reexecution(candidate, registry, BlindAdapter())
    assert attempt.outcome == ValidationOutcome.REPRODUCTION_INCONCLUSIVE.value
    assert attempt.independence.classification == VerificationIndependence.UNSUPPORTED
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_CANDIDATE"


def test_live_run_returning_discovery_identity_is_invalid_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _result, _spec, registry, candidate = f5.violating_approval_run()
    original_run_id = str((candidate.metadata or {}).get("run_id"))

    replayed = SimpleNamespace(
        run_id=original_run_id,
        agent_id="replay",
        lifecycle_state="COMPLETED",
        termination_reason="PROBE_STEP_LIMIT",
        steps_executed=1,
        actions=[],
        strategy="STATIC",
        execution_mode="MOCK",
        evidence_class="REAL_AGENT_VALIDATED",
        validation_status="NOT_COMPUTED",
        failure=None,
        token_budget=10,
        tokens_consumed=10,
        overspend=0,
        budget_outcome={},
        invariant_results=({"status": "VIOLATED"},),
        policy_decisions={},
    )
    monkeypatch.setattr("agent_eval.validation.run_probe", lambda *a, **k: replayed)

    attempt = live_reexecution(
        candidate,
        registry,
        f5.ApprovalThenExecutionAdapter(),
    )
    assert attempt.outcome == ValidationOutcome.INVALID_EVIDENCE.value
    assert attempt.independence.classification == VerificationIndependence.UNSUPPORTED
    assert advance_evidence_class("REAL_AGENT_VALIDATED", [attempt]) == "REAL_AGENT_VALIDATED"


# ── 10/11. Append-only integrity and historical revocation ───────────────────


def test_append_only_ledger_and_revocation_are_non_destructive(tmp_path: Path) -> None:
    _result, _trajectory, _spec, candidate = _fence_candidate()
    import hashlib
    digest = hashlib.sha256(candidate.failure_id.encode()).hexdigest()[:16]
    out_dir = tmp_path / digest
    out_dir.mkdir()
    original_successor = out_dir / "successor.json"
    original_successor.write_text(json.dumps({
        "failure_id": candidate.failure_id,
        "validation_status": "VALIDATED",
        "evidence_class": "MOCK",
        "original_evidence_class": "MOCK",
    }))
    revocation = revoke_promotion(
        str(tmp_path),
        candidate.failure_id,
        reason="test revocation: corroborative-only promotion",
        milestone="P5.6F5.1",
    )
    assert Path(revocation.successor_path).parent == original_successor.parent
    assert original_successor.read_text().count("VALIDATED") == 1  # untouched history
    assert (out_dir / "successor.REVOKED").exists()
    revocations = (out_dir / "revocations.jsonl").read_text().strip().splitlines()
    assert len(revocations) == 1
    payload = json.loads(revocations[0])
    assert payload["candidate_id"] == candidate.failure_id
    assert payload["milestone"] == "P5.6F5.1"


def test_revocation_is_refused_when_no_historical_successor(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        revoke_promotion(str(tmp_path), "cand_nonexistent_evidence", reason="test", milestone="P5.6F5.1")


def test_historical_affected_successors_are_explicitly_revoked() -> None:
    for root in _CANDIDATE_ROOTS:
        marker = Path(root) / "successor.REVOKED"
        ledger = Path(root) / "revocations.jsonl"
        successor = Path(root) / "successor.json"
        if not successor.exists():
            pytest.skip(f"historical artifact not present at {root}")
        assert marker.exists(), f"affected successor not marked revoked at {root}"
        assert ledger.exists()
        payload = json.loads(successor.read_text())
        # original record preserved, not edited or deleted
        assert payload["failure_id"] == "cand_66deda9350c78ffb"
        assert payload["original_evidence_class"] == "MOCK"
        for line in ledger.read_text().strip().splitlines():
            record = json.loads(line)
            assert record["milestone"] == "P5.6F5.1"
            assert record["candidate_id"] == "cand_66deda9350c78ffb"


def test_original_attempts_ledger_remains_auditable() -> None:
    ledger = Path("artifacts/validation/b6738868e91fcf83/attempts.jsonl")
    if not ledger.exists():
        pytest.skip("historical attempts ledger not present")
    attempts = [json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]
    assert len(attempts) >= 1
    assert all(a.get("candidate_id") == "cand_66deda9350c78ffb" for a in attempts)


# ── 12. F5 temporal and empty-scope semantics remain unchanged ──────────────


def test_empty_scope_behavior_is_unchanged() -> None:
    from agent_eval.probes.invariants import evaluate_probe_invariants

    spec = f5.make_fence_spec()
    result = f5.fake_result([])
    trajectory = f5.make_trajectory(result)
    bundle = evaluate_probe_invariants(spec, result, trajectory)
    assert bundle.status == "EMPTY_APPLICABLE_SCOPE"
    assert all(o.status.value == "NOT_EVALUATED" for o in bundle.outcomes)


# ── Promotion-gate sequencing ────────────────────────────────────────────────


def test_validated_to_reproduced_requires_validated_first() -> None:
    _result, _spec, registry, candidate = f5.violating_approval_run()
    attempt = live_reexecution(
        candidate,
        registry,
        f5.ApprovalThenExecutionAdapter(),
        verification_seed=619,
        seed_scope="model",
    )
    assert attempt.independence.classification == VerificationIndependence.INDEPENDENT
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [attempt]) == "REAL_AGENT_VALIDATED"


def test_replay_alone_cannot_validate() -> None:
    _result, _trajectory, spec, candidate = _fence_candidate(evidence_class="REAL_AGENT_CANDIDATE")
    replay = replay_validation(candidate, spec, _result, _trajectory)
    assert advance_evidence_class("REAL_AGENT_CANDIDATE", [replay]) == "REAL_AGENT_CANDIDATE"
    assert advance_evidence_class("REAL_AGENT_VALIDATED", [replay]) == "REAL_AGENT_VALIDATED"
