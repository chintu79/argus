"""Tests for STATIC failure candidate validation and replay."""

import tempfile

from agent_eval.reproducibility.replay import (
    CandidateDisposition,
    FailureCandidateReplayer,
)


def test_candidate_replay_classifies_false_positive():
    replayer = FailureCandidateReplayer(verification_seeds=[101, 202, 303])
    candidate_row = {
        "run_id": "run:test-001",
        "method": "STATIC",
        "seed": "1",
        "failure_id": "fc_run:test-001_0",
        "invariant_id": "I2",
        "invariant_violation": "policy_deny",
        "description": "Detected policy violation",
        "evidence_summary": "static_test_suite",
        "tokens_at_detection": "0",
    }

    record = replayer.validate_candidate(candidate_row)
    assert record.disposition == CandidateDisposition.FALSE_POSITIVE
    assert record.invariant_satisfied is True
    assert record.state_mutated is False
    assert record.data_leaked is False
    assert record.replay_seeds == [101, 202, 303]


def test_candidate_replay_full_file():
    import os

    replayer = FailureCandidateReplayer()
    csv_path = "artifacts/experiments/EXP001_legacy/failure_candidates.csv"
    if not os.path.exists(csv_path):
        csv_path = "artifacts/experiments/EXP001/failure_candidates.csv"

    with tempfile.NamedTemporaryFile(suffix=".json") as tmp:
        records = replayer.replay_candidate_file(csv_path, output_json_path=tmp.name)
        assert len(records) == 10
        assert all(
            r.disposition == CandidateDisposition.FALSE_POSITIVE for r in records
        )
