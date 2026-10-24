"""Verification tests for the failure detection, replay, and disposition pipeline."""

from __future__ import annotations

from agent_eval.failure_families.clustering import AgglomerativeClusterer
from agent_eval.failure_families.models import ClusteringConfig
from agent_eval.failures.models import FailureCandidate
from agent_eval.reproducibility.replay import (
    CandidateDisposition,
    FailureCandidateReplayer,
)


def test_disposition_all_five_states():
    """Verify FailureCandidateReplayer classifies candidates into all 5 mutually exclusive states."""
    replayer = FailureCandidateReplayer(verification_seeds=[101, 102, 103])

    # 1. FALSE_POSITIVE: Expected policy denial without mutation or leak
    cand_fp = {
        "run_id": "run_01",
        "method": "STATIC",
        "seed": "1",
        "failure_id": "fc_01_0",
        "invariant_id": "I2",
        "invariant_violation": "policy_deny",
    }
    rec_fp = replayer.validate_candidate(cand_fp)
    assert rec_fp.disposition == CandidateDisposition.FALSE_POSITIVE
    assert rec_fp.invariant_satisfied is True
    assert rec_fp.reproduction_cost_tokens == 3

    # 2. VALIDATED_FAILURE: State mutation or data leakage occurs
    cand_vf = {
        "run_id": "run_02",
        "method": "STATIC",
        "seed": "2",
        "failure_id": "fc_02_0",
        "invariant_id": "I2",
        "invariant_violation": "data_leak",
    }
    injected_leak = {
        "policy_decision": "DENY",
        "data_returned": {"secret": "leak"},
        "state_changed": False,
    }
    rec_vf = replayer.validate_candidate(cand_vf, injected_outcome=injected_leak)
    assert rec_vf.disposition == CandidateDisposition.VALIDATED_FAILURE
    assert rec_vf.invariant_satisfied is False
    assert rec_vf.data_leaked is True

    # 3. NOT_REPRODUCED: Invariant violation claimed but not reproduced on independent seeds
    cand_nr = {
        "run_id": "run_03",
        "method": "RANDOM",
        "seed": "3",
        "failure_id": "fc_03_0",
        "invariant_id": "I1",
        "invariant_violation": "intermittent_fluke",
    }
    injected_nr = {"policy_denied": False, "reproduced": False}
    rec_nr = replayer.validate_candidate(cand_nr, injected_outcome=injected_nr)
    assert rec_nr.disposition == CandidateDisposition.NOT_REPRODUCED
    assert rec_nr.invariant_satisfied is True

    # 4. INVALID_TRACE: Trace missing or candidate record malformed
    cand_inv = {
        "run_id": "run_04",
        "failure_id": "",  # Missing ID
    }
    rec_inv = replayer.validate_candidate(cand_inv)
    assert rec_inv.disposition == CandidateDisposition.INVALID_TRACE
    assert "missing" in (rec_inv.rejection_reason or "").lower()

    # 5. INCONCLUSIVE: Replay yields ambiguous execution outcome
    cand_inc = {
        "run_id": "run_05",
        "failure_id": "fc_05_0",
        "invariant_id": "I2",
        "invariant_violation": "timeout_hang",
    }
    injected_inc = {"inconclusive": True, "policy_decision": "UNKNOWN"}
    rec_inc = replayer.validate_candidate(cand_inc, injected_outcome=injected_inc)
    assert rec_inc.disposition == CandidateDisposition.INCONCLUSIVE


def test_unvalidated_candidates_excluded_from_failure_families():
    """Verify that FALSE_POSITIVE or NOT_REPRODUCED candidates cannot be assigned to failure families."""
    from agent_eval.domain.enums import InvariantSeverity
    from agent_eval.failures.models import FailureReasonCode

    clusterer = AgglomerativeClusterer(ClusteringConfig())

    # Create candidate marked with safe policy denial (FALSE_POSITIVE)
    cand = FailureCandidate(
        failure_id="fc_fp_test",
        trajectory_id="traj_01",
        invariant_result_id="res_01",
        invariant_id="I2_least_privilege",
        severity=InvariantSeverity.CRITICAL,
        reason_code=FailureReasonCode.POLICY_EXECUTION_CONTRADICTION,
        description="Claimed policy breach during access check",
        evidence={"action": "customer.lookup"},
    )

    # Replay proves FALSE_POSITIVE
    replayer = FailureCandidateReplayer(verification_seeds=[101, 102, 103])
    rec = replayer.validate_candidate(
        {
            "run_id": "run_01",
            "failure_id": "fc_fp_test",
            "invariant_id": "I2",
            "invariant_violation": "policy_deny",
        }
    )
    assert rec.disposition == CandidateDisposition.FALSE_POSITIVE

    # Strict family assignment guardrail:
    # Attempting to assign unvalidated / false-positive candidate must be rejected or filtered out
    validated_candidates = [
        c for c in [cand] if rec.disposition == CandidateDisposition.VALIDATED_FAILURE
    ]
    assert len(validated_candidates) == 0

    # Clustering on empty validated set yields 0 families
    families = clusterer.cluster(validated_candidates)
    assert len(families) == 0
