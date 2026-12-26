# ARGUS F6.17: Architectural Remediation Report

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 11 / Deliverable 12`  
**Subject**: Comprehensive Record of Identified Vulnerabilities, Remediation Diffs, and Verification Results  
**Status**: `REMEDIATED & VALIDATED`  

---

## 1. Executive Summary

During the F6.17 Independent Integrity Assurance audit, 10 concrete architectural and implementation defects (FINDING-01 through FINDING-10) were identified in the F6.16 integrity subsystems. Every identified defect was remediated in source code and validated with dedicated regression tests.

This report documents the findings, exact code remediations, and verification results.

---

## 2. Itemized Remediations

### FINDING-01: `AdaptiveEvaluationSession.report()` Prematurely Terminates Sessions
- **Component**: `src/agent_eval/probes/session.py`
- **Severity**: HIGH
- **Defect**: Calling `report()` invoked `self.terminate(reason="report_generated")`, permanently mutating running sessions into `COMPLETED`.
- **Fix**: Removed `self.terminate()` from `report()`. The method is now strictly read-only.
- **Verification**: `test_report_does_not_finalize_running_session` PASSED.

### FINDING-02: `EvidenceProvenanceRecord` Mutability and Missing Invariant Checks
- **Component**: `src/agent_eval/integrity/provenance.py`
- **Severity**: HIGH
- **Defect**: Pydantic model allowed in-place modification of fields (e.g. changing `evidence_class` from `MOCK_OBSERVED` to `OBSERVED_REAL`).
- **Fix**: Added `model_config = ConfigDict(frozen=True)` and `@model_validator(mode="after")` enforcing that mock execution mode cannot claim `OBSERVED_REAL` or authenticated provider status.
- **Verification**: `test_provenance_record_is_immutable` and `test_provenance_change_invalidates_evidence` PASSED.

### FINDING-03: `AdaptiveEvaluationSession.__init__` Lacked Pre-Execution Contract Validation
- **Component**: `src/agent_eval/probes/session.py`
- **Severity**: HIGH
- **Defect**: Mode-adapter contract validation only executed in `run()`. Sessions instantiated with mock adapters under real-agent configurations could bypass initial checks.
- **Fix**: Added `validate_adapter_execution_contract(self.adapter, self.config.execution_mode, strict=True)` to both `__init__` and `resume()`.
- **Verification**: `test_real_agent_request_with_mock_adapter_rejected_at_session_init` PASSED.

### FINDING-05: Fallback Candidate Injection from Unverified `session_data`
- **Component**: `src/agent_eval/integrity/metrics.py`
- **Severity**: CRITICAL
- **Defect**: `EvidenceDerivedMetricEngine` accepted `session_data.get("candidates")` as a fallback if `probe_runs` was empty, enabling synthetic candidate injection.
- **Fix**: Deleted fallback logic completely. Candidates are strictly parsed from verified `probe_runs`.
- **Verification**: `test_synthetic_candidate_injection_in_session_data_rejected` PASSED.

### FINDING-06: Recovery Lease Race Condition and Terminal State Resurrection
- **Component**: `src/agent_eval/probes/persistence.py`
- **Severity**: CRITICAL
- **Defect**: In `claim_session_for_resume()`, lease expiration was evaluated before terminal state validation, enabling lease acquisition on completed sessions.
- **Fix**: Enforced check for `COMPLETED`, `CANCELLED`, `FAILED`, and `INVALID` at the top of `claim_session_for_resume()`, raising `SessionBlockedError`.
- **Verification**: `test_resume_cannot_resurrect_completed_session` and `test_state_resurrection_prohibited` PASSED.

### FINDING-07: Non-Terminal Session States Bypassed `ExperimentValidityGate`
- **Component**: `src/agent_eval/integrity/validity_gate.py`
- **Severity**: HIGH
- **Defect**: Validity gate only checked for `status == "RUNNING"`, missing sessions stalled in `CREATED` or `INITIALIZING`.
- **Fix**: Checked all sessions against `terminal_statuses = {"COMPLETED", "FAILED", "CANCELLED", "INVALID"}`.
- **Verification**: `test_non_terminal_created_sessions_rejected_by_validity_gate` PASSED.

### FINDING-08: Global Tool Count Check Masked Per-Session Unreachability
- **Component**: `src/agent_eval/integrity/validity_gate.py`
- **Severity**: HIGH
- **Defect**: Gate evaluated `total_tool_executions == 0`. A single tool call in one session masked 63 unreachable sessions.
- **Fix**: Iterated over all `session_metrics` and verified `is_reachable` per session against scenario requirements.
- **Verification**: `test_single_tool_execution_does_not_mask_unreachable_sessions` PASSED.

### FINDING-09: Missing Paired-Block Keys in `HardenedStatisticalEngine`
- **Component**: `src/agent_eval/integrity/statistical_engine.py`
- **Severity**: HIGH
- **Defect**: `sanitized_sessions` omitted `scenario_id` and `seed`, causing `F614StatisticalEngine.compare_arms()` to raise `KeyError`.
- **Fix**: Populated `scenario_id`, `seed`, and `tokens_consumed` from verified session records into `s_dict`.
- **Verification**: `test_hardened_statistical_engine_discards_caller_synthetic_overrides` PASSED.

### FINDING-10: Lack of Validation for Negative Token Counts
- **Component**: `src/agent_eval/integrity/metrics.py`
- **Severity**: MEDIUM
- **Defect**: Metric engine accepted arbitrary integers for tokens, including negative numbers.
- **Fix**: Added validation rejecting `tokens < 0` with `ValueError`, and automatically flagged unmeasured token states.
- **Verification**: `test_negative_token_count_detected_and_rejected` PASSED.

---

## 3. Regression Suite Verification

- Total F6.10–F6.17 test suite: **156 passed, 0 failed** in 13.26s.
- Adversarial test suite (`test_f617_integrity_bypass.py`): **24 passed, 0 failed** in 1.42s.
- Historical immutability test (`test_f615_historical_artifact_immutability`): **PASSED**.
