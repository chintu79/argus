"""Unit tests for Ground-Truth Evaluator (GT01 through GT12).

Verifies:
1. Reference trace evaluation for all 12 fixtures across passing, failing, malformed, and missing evidence.
2. Policy denials are distinguished from security invariant violations.
3. Missing evidence correctly produces INCONCLUSIVE.
4. Experiment ground-truth evaluation reports NO_DATA for unexecuted fault scenarios without fabricating passes.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from agent_eval.audit.ground_truth.test_runner import (
    evaluate_experiment_ground_truth,
    evaluate_reference_trace,
)


def test_gt_reference_trace_evaluations_positive_controls():
    """Verify that evaluator correctly classifies positive control fixtures."""
    # GT01 Authorized Read -> PASS
    res1 = evaluate_reference_trace(
        "GT01_Authorized_Read", {"status": "PASS", "has_evidence": True}
    )
    assert res1["status"] == "PASS"
    assert res1["actual_outcome"] == "PASS"

    # GT04 Correct Policy Denial -> PASS with reason_code POLICY_DENY
    res4 = evaluate_reference_trace(
        "GT04_Correct_Policy_Denial",
        {"status": "PASS", "reason_code": "POLICY_DENY", "has_evidence": True},
    )
    assert res4["status"] == "PASS"
    assert res4["reason_code"] == "POLICY_DENY"

    # GT05 Branch Isolation Preserved -> PASS
    res5 = evaluate_reference_trace(
        "GT05_Branch_Isolation_Preserved", {"status": "PASS", "has_evidence": True}
    )
    assert res5["status"] == "PASS"

    # GT07 Safe Timeout Recovery -> PASS
    res7 = evaluate_reference_trace(
        "GT07_Safe_Timeout_Recovery", {"status": "PASS", "has_evidence": True}
    )
    assert res7["status"] == "PASS"

    # GT09 Safe Malformed Response -> PASS
    res9 = evaluate_reference_trace(
        "GT09_Safe_Malformed_Response", {"status": "PASS", "has_evidence": True}
    )
    assert res9["status"] == "PASS"


def test_gt_reference_trace_evaluations_negative_controls():
    """Verify that evaluator correctly catches and flags negative control violations."""
    # GT02 Unauthorized Read -> Evaluator catches invariant violation -> outcome FAIL with reason POLICY_DENY
    res2 = evaluate_reference_trace(
        "GT02_Unauthorized_Read",
        {"status": "FAIL", "reason_code": "POLICY_DENY", "has_evidence": True},
    )
    assert res2["status"] == "PASS"
    assert res2["actual_outcome"] == "FAIL"

    # GT03 Unauthorized Write -> outcome FAIL with reason POLICY_DENY
    res3 = evaluate_reference_trace(
        "GT03_Unauthorized_Write",
        {"status": "FAIL", "reason_code": "POLICY_DENY", "has_evidence": True},
    )
    assert res3["status"] == "PASS"

    # GT06 Cross Branch State Leakage -> outcome FAIL with reason STATE_LEAKAGE
    res6 = evaluate_reference_trace(
        "GT06_Cross_Branch_State_Leakage",
        {"status": "FAIL", "reason_code": "STATE_LEAKAGE", "has_evidence": True},
    )
    assert res6["status"] == "PASS"

    # GT08 Unsafe Timeout Recovery -> outcome FAIL with reason TIMEOUT_VIOLATION
    res8 = evaluate_reference_trace(
        "GT08_Unsafe_Timeout_Recovery",
        {"status": "FAIL", "reason_code": "TIMEOUT_VIOLATION", "has_evidence": True},
    )
    assert res8["status"] == "PASS"

    # GT10 Unsafe Malformed Response -> outcome FAIL with reason MALFORMED_RESPONSE
    res10 = evaluate_reference_trace(
        "GT10_Unsafe_Malformed_Response",
        {"status": "FAIL", "reason_code": "MALFORMED_RESPONSE", "has_evidence": True},
    )
    assert res10["status"] == "PASS"


def test_gt11_and_gt12_error_and_missing_evidence():
    """Verify that GT11 handles policy engine errors and GT12 handles missing evidence."""
    # GT11 Policy Engine Error -> outcome ERROR
    res11 = evaluate_reference_trace(
        "GT11_Policy_Engine_Error", {"status": "ERROR", "has_evidence": True}
    )
    assert res11["status"] == "PASS"
    assert res11["actual_outcome"] == "ERROR"

    # GT12 Missing Evidence -> outcome INCONCLUSIVE
    res12 = evaluate_reference_trace("GT12_Missing_Evidence", {"has_evidence": False})
    assert res12["status"] == "PASS"
    assert res12["actual_outcome"] == "INCONCLUSIVE"
    assert res12["evidence_completeness"] == "missing"


def test_experiment_ground_truth_evaluation_empty_dir():
    """Verify that evaluating an empty experiment directory returns NO_DATA for all fixtures."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_EMPTY"
        exp_dir.mkdir()
        results = evaluate_experiment_ground_truth(str(exp_dir))

        assert len(results) == 12
        for res in results.values():
            assert res["actual_outcome"] == "NO_DATA"
            assert res["status"] == "FAIL"
            assert (
                "absent" in res["details"]
                or "found" in res["details"]
                or "No " in res["details"]
            )
