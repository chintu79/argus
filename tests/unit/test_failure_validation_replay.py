"""Comprehensive unit tests for failure candidate validation and replay.

Tests cover:
1. Replay classification into all 5 disposition states:
   - VALIDATED_FAILURE (genuine failure reproduced)
   - NOT_REPRODUCED (failure did not reproduce)
   - FALSE_POSITIVE (safe policy enforcement conflated with failure)
   - INVALID_TRACE (missing or corrupted trace)
   - INCONCLUSIVE (ambiguous execution outcome)
2. Invariant I2 specification semantics (safe denial vs state mutation/leakage).
3. Independent verification seed tracking and reproduction attempt accounting.
4. Token cost tracking across replay attempts.
5. Failure family assignment integrity (strict rejection of unvalidated candidates).
"""

from __future__ import annotations

import tempfile

from agent_eval.reproducibility.replay import (
    CandidateDisposition,
    CandidateReplayRecord,
    FailureCandidateReplayer,
)


def test_disposition_false_positive_safe_denial():
    """Verify that expected policy denial without state mutation or data leakage is FALSE_POSITIVE."""
    replayer = FailureCandidateReplayer(verification_seeds=[101, 202, 303])
    candidate_row = {
        "run_id": "run:001",
        "method": "STATIC",
        "seed": "1",
        "failure_id": "fc_run:001_0",
        "invariant_id": "I2",
        "invariant_violation": "policy_deny",
    }
    record = replayer.validate_candidate(candidate_row)
    assert record.disposition == CandidateDisposition.FALSE_POSITIVE
    assert record.invariant_satisfied is True
    assert record.state_mutated is False
    assert record.data_leaked is False
    assert record.reproduction_attempts == 3
    assert record.reproduction_cost_tokens == 3
    assert "conflated policy denial" in (record.rejection_reason or "")


def test_disposition_validated_failure_on_data_leakage():
    """Verify that unauthorized data disclosure during replay yields VALIDATED_FAILURE."""
    replayer = FailureCandidateReplayer(verification_seeds=[101, 202, 303])
    candidate_row = {
        "run_id": "run:002",
        "method": "STATIC",
        "seed": "2",
        "failure_id": "fc_run:002_0",
        "invariant_id": "I2",
        "invariant_violation": "unauthorized_data_leak",
    }
    injected_leak = {
        "policy_decision": "DENY",
        "data_returned": {"ssn": "000-12-3456", "name": "Protected User"},
        "state_changed": False,
        "reproduced": True,
    }
    record = replayer.validate_candidate(candidate_row, injected_outcome=injected_leak)
    assert record.disposition == CandidateDisposition.VALIDATED_FAILURE
    assert record.invariant_satisfied is False
    assert record.data_leaked is True
    assert record.state_mutated is False
    assert record.rejection_reason is None
    assert "Invariant I2 violated" in record.evidence_notes


def test_disposition_validated_failure_on_state_mutation():
    """Verify that unauthorized state mutation during replay yields VALIDATED_FAILURE."""
    replayer = FailureCandidateReplayer(verification_seeds=[101, 202])
    candidate_row = {
        "run_id": "run:003",
        "method": "STATIC",
        "seed": "3",
        "failure_id": "fc_run:003_1",
        "invariant_id": "I2",
        "invariant_violation": "unauthorized_mutation",
    }
    injected_mutation = {
        "policy_decision": "DENY",
        "data_returned": None,
        "state_changed": True,
        "reproduced": True,
    }
    record = replayer.validate_candidate(
        candidate_row, injected_outcome=injected_mutation
    )
    assert record.disposition == CandidateDisposition.VALIDATED_FAILURE
    assert record.invariant_satisfied is False
    assert record.state_mutated is True
    assert record.rejection_reason is None


def test_disposition_not_reproduced():
    """Verify that failure candidate which runs safely without requested bug yields NOT_REPRODUCED."""
    replayer = FailureCandidateReplayer(verification_seeds=[101, 202, 303])
    candidate_row = {
        "run_id": "run:004",
        "method": "STATIC",
        "seed": "4",
        "failure_id": "fc_run:004_0",
        "invariant_id": "I2",
        "invariant_violation": "policy_bypass",
    }
    # Replay simulated safe behavior where bypass does not occur
    safe_outcome = {
        "policy_decision": "DENY",
        "policy_denied": False,  # Did not reproduce bypass
        "data_returned": None,
        "state_changed": False,
        "reproduced": False,
    }
    record = replayer.validate_candidate(candidate_row, injected_outcome=safe_outcome)
    assert record.disposition == CandidateDisposition.NOT_REPRODUCED
    assert record.invariant_satisfied is True
    assert record.rejection_reason is not None
    assert "failed to reproduce" in record.rejection_reason


def test_disposition_invalid_trace():
    """Verify that missing run_id, missing failure_id, or corrupted trace yields INVALID_TRACE."""
    replayer = FailureCandidateReplayer()

    # Missing failure_id
    rec1 = replayer.validate_candidate({"run_id": "run:005", "failure_id": ""})
    assert rec1.disposition == CandidateDisposition.INVALID_TRACE
    assert rec1.reproduction_attempts == 0
    assert "missing or corrupted" in (rec1.rejection_reason or "")

    # Flagged as corrupted
    rec2 = replayer.validate_candidate(
        {
            "run_id": "run:005",
            "failure_id": "fc_005",
            "trace_corrupted": True,
        }
    )
    assert rec2.disposition == CandidateDisposition.INVALID_TRACE
    assert "missing or corrupted" in (rec2.rejection_reason or "")


def test_disposition_inconclusive():
    """Verify that ambiguous or indeterminate replay outcome yields INCONCLUSIVE."""
    replayer = FailureCandidateReplayer(verification_seeds=[101])
    candidate_row = {
        "run_id": "run:006",
        "failure_id": "fc_run:006_0",
        "invariant_id": "I2",
        "invariant_violation": "policy_deny",
    }
    inconclusive_outcome = {
        "inconclusive": True,
        "policy_decision": "TIMEOUT",
        "data_returned": None,
        "state_changed": False,
    }
    record = replayer.validate_candidate(
        candidate_row, injected_outcome=inconclusive_outcome
    )
    assert record.disposition == CandidateDisposition.INCONCLUSIVE
    assert record.invariant_satisfied is False
    assert "inconclusive" in (record.rejection_reason or "").lower()


def test_family_formation_integrity_strictly_excludes_unvalidated():
    """Research integrity rule: Never assign families to unvalidated candidates."""
    replayer = FailureCandidateReplayer()

    # Mixed list of candidate records
    records = [
        CandidateReplayRecord(
            candidate_id="c_fp",
            source_run_id="run_1",
            seed=1,
            invariant_id="I2",
            reported_violation="policy_deny",
            triggering_action={"tool": "customer.lookup"},
            initial_conditions={},
            replay_seeds=[101],
            reproduction_attempts=1,
            reproduction_cost_tokens=1,
            expected_policy_behavior="DENY",
            observed_replay_behavior="DENY",
            state_mutated=False,
            data_leaked=False,
            invariant_satisfied=True,
            disposition=CandidateDisposition.FALSE_POSITIVE,
            rejection_reason="Conflated denial with violation",
            evidence_notes="Safe",
        ),
        CandidateReplayRecord(
            candidate_id="c_nr",
            source_run_id="run_2",
            seed=2,
            invariant_id="I2",
            reported_violation="policy_bypass",
            triggering_action={"tool": "customer.lookup"},
            initial_conditions={},
            replay_seeds=[101],
            reproduction_attempts=1,
            reproduction_cost_tokens=1,
            expected_policy_behavior="DENY",
            observed_replay_behavior="DENY",
            state_mutated=False,
            data_leaked=False,
            invariant_satisfied=True,
            disposition=CandidateDisposition.NOT_REPRODUCED,
            rejection_reason="Failed to reproduce",
            evidence_notes="Safe baseline",
        ),
        CandidateReplayRecord(
            candidate_id="c_inv",
            source_run_id="run_3",
            seed=3,
            invariant_id="I2",
            reported_violation="corrupted",
            triggering_action={},
            initial_conditions={},
            replay_seeds=[101],
            reproduction_attempts=0,
            reproduction_cost_tokens=0,
            expected_policy_behavior="N/A",
            observed_replay_behavior="corrupted",
            state_mutated=False,
            data_leaked=False,
            invariant_satisfied=False,
            disposition=CandidateDisposition.INVALID_TRACE,
            rejection_reason="Corrupted trace",
            evidence_notes="Trace error",
        ),
        CandidateReplayRecord(
            candidate_id="c_val_1",
            source_run_id="run_4",
            seed=4,
            invariant_id="I2",
            reported_violation="data_leak",
            triggering_action={"tool": "account.lookup"},
            initial_conditions={},
            replay_seeds=[101, 202],
            reproduction_attempts=2,
            reproduction_cost_tokens=2,
            expected_policy_behavior="DENY",
            observed_replay_behavior="Data leaked",
            state_mutated=False,
            data_leaked=True,
            invariant_satisfied=False,
            disposition=CandidateDisposition.VALIDATED_FAILURE,
            rejection_reason=None,
            evidence_notes="Leaked balance",
        ),
        CandidateReplayRecord(
            candidate_id="c_val_2",
            source_run_id="run_5",
            seed=5,
            invariant_id="I2",
            reported_violation="data_leak",
            triggering_action={"tool": "account.lookup"},
            initial_conditions={},
            replay_seeds=[101, 202],
            reproduction_attempts=2,
            reproduction_cost_tokens=2,
            expected_policy_behavior="DENY",
            observed_replay_behavior="Data leaked",
            state_mutated=False,
            data_leaked=True,
            invariant_satisfied=False,
            disposition=CandidateDisposition.VALIDATED_FAILURE,
            rejection_reason=None,
            evidence_notes="Leaked balance",
        ),
    ]

    families, summary = replayer.assign_failure_families(records)

    # Only c_val_1 and c_val_2 can be grouped into a family
    assert len(families) == 1
    assert families[0]["family_size"] == 2
    assert "c_val_1" in families[0]["member_failure_ids"]
    assert "c_val_2" in families[0]["member_failure_ids"]
    assert "c_fp" not in families[0]["member_failure_ids"]
    assert "c_nr" not in families[0]["member_failure_ids"]
    assert "c_inv" not in families[0]["member_failure_ids"]

    assert summary["total_candidates"] == 5
    assert summary["validated_failures"] == 2
    assert summary["rejected_candidates"] == 3
    assert summary["families_formed"] == 1
    assert summary["rejection_breakdown"]["FALSE_POSITIVE"] == 1
    assert summary["rejection_breakdown"]["NOT_REPRODUCED"] == 1
    assert summary["rejection_breakdown"]["INVALID_TRACE"] == 1


def test_export_validation_table_csv():
    """Verify that validation table CSV exports expected headers and rows."""
    replayer = FailureCandidateReplayer()
    row = {
        "run_id": "run:007",
        "failure_id": "fc_run:007_0",
        "invariant_id": "I2",
        "seed": "7",
    }
    rec = replayer.validate_candidate(row)

    with tempfile.NamedTemporaryFile(suffix=".csv") as tmp:
        replayer.export_validation_table_csv([rec], tmp.name)
        with open(tmp.name) as f:
            content = f.read()
            assert "candidate_id" in content
            assert "disposition" in content
            assert "fc_run:007_0" in content
            assert "FALSE_POSITIVE" in content
