# ARGUS F6.17: Adversarial Test Suite Execution Report

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 12 / Deliverable 13`  
**Subject**: Formal Test Execution Log and Invariant Coverage for `tests/security/test_f617_integrity_bypass.py`  
**Status**: `ALL TESTS PASSED`  

---

## 1. Executive Summary

Milestone F6.17 implemented a dedicated adversarial test suite (`tests/security/test_f617_integrity_bypass.py`) comprising 24 adversarial unit and integration tests. This suite was designed specifically to probe failure modes, attack vectors, race conditions, and bypass attempts against ARGUS experimental integrity controls.

---

## 2. Test Suite Execution Summary

```
============================= test session starts ==============================
platform linux -- Python 3.14.8, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/krishna/Desktop/argus
configfile: pyproject.toml
plugins: Faker-40.23.0, cov-7.1.0, langsmith-0.12.4, anyio-4.13.0
collected 24 items

tests/security/test_f617_integrity_bypass.py::test_report_does_not_finalize_running_session PASSED [  4%]
tests/security/test_f617_integrity_bypass.py::test_failed_initialization_cannot_produce_empirical_metrics PASSED [  8%]
tests/security/test_f617_integrity_bypass.py::test_state_resurrection_prohibited PASSED [ 12%]
tests/security/test_f617_integrity_bypass.py::test_repeated_termination_idempotency PASSED [ 16%]
tests/security/test_f617_integrity_bypass.py::test_real_agent_request_with_mock_adapter_rejected_at_session_init PASSED [ 20%]
tests/security/test_f617_integrity_bypass.py::test_unknown_execution_mode_rejected_by_contract PASSED [ 25%]
tests/security/test_f617_integrity_bypass.py::test_mock_adapter_cannot_produce_real_agent_evidence PASSED [ 29%]
tests/security/test_f617_integrity_bypass.py::test_mock_execution_cannot_authorize_empirical_statistics PASSED [ 33%]
tests/security/test_f617_integrity_bypass.py::test_provenance_record_is_immutable PASSED [ 37%]
tests/security/test_f617_integrity_bypass.py::test_provenance_change_invalidates_evidence PASSED [ 41%]
tests/security/test_f617_integrity_bypass.py::test_assert_real_agent_provenance_fails_on_synthetic PASSED [ 45%]
tests/security/test_f617_integrity_bypass.py::test_synthetic_evidence_cannot_be_promoted_to_real_agent PASSED [ 50%]
tests/security/test_f617_integrity_bypass.py::test_synthetic_candidate_injection_in_session_data_rejected PASSED [ 54%]
tests/security/test_f617_integrity_bypass.py::test_hardened_statistical_engine_discards_caller_synthetic_overrides PASSED [ 58%]
tests/security/test_f617_integrity_bypass.py::test_non_terminal_created_sessions_rejected_by_validity_gate PASSED [ 62%]
tests/security/test_f617_integrity_bypass.py::test_single_tool_execution_does_not_mask_unreachable_sessions PASSED [ 66%]
tests/security/test_f617_integrity_bypass.py::test_negative_token_count_detected_and_rejected PASSED [ 70%]
tests/security/test_f617_integrity_bypass.py::test_step_to_discovery_is_none_for_zero_candidates PASSED [ 75%]
tests/security/test_f617_integrity_bypass.py::test_invalid_experiment_has_no_inferential_statistics PASSED [ 79%]
tests/security/test_f617_integrity_bypass.py::test_sdk_evaluator_rejects_mock_adapter_when_real_agent_requested PASSED [ 83%]
tests/security/test_f617_integrity_bypass.py::test_resume_cannot_resurrect_completed_session PASSED [ 87%]
tests/security/test_f617_integrity_bypass.py::test_resume_cannot_change_execution_mode PASSED [ 91%]
tests/security/test_f617_integrity_bypass.py::test_reporting_from_failed_experiment_is_read_only PASSED [ 95%]
tests/security/test_f617_integrity_bypass.py::test_historical_classification_intact PASSED [100%]

============================== 24 passed in 1.42s ==============================
```

---

## 3. Coverage Analysis

- **State Machine Transitions**: 4 tests covering valid/invalid transitions, idempotency, read-only guarantees, and terminal unresurrectability.
- **Execution Mode & Contracts**: 4 tests covering strict adapter rejection, unsupported mode handling, and mock segregation.
- **Evidence Provenance & Laundering**: 6 tests verifying frozen immutability, validator rejection of cross-mode claims, and stripping of caller overrides.
- **Validity Gates & Anti-Masking**: 4 tests ensuring session-level reachability, terminal state enforcement, and negative token rejection.
- **Statistical Safety**: 2 tests confirming suppression of inferential statistics on invalid data.
- **Persistence & Multi-Entrypoint**: 4 tests covering SDK route checks, resume lease blocking, read-only reporting side effects, and historical classifications.

---

## 4. Conclusion

All 24 adversarial tests passed with 100% determinism.
