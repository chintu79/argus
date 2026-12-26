# ARGUS F6.18: Independent Integrity Verification & Invariant Analysis

**Milestone**: `ARGUS F6.18`  
**Deliverable**: `Phase 1 / Deliverable 2`  
**Subject**: Systematic Verification of Execution Lifecycles, Modes, Provenance, Validity Gates, Metrics, and Statistical Contracts  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

Phase 1 of Milestone F6.18 conducted an independent, code-level verification of the platform's integrity controls across all six primary operational dimensions. This verification does not rely on self-assertions or previous test logs; it examines the actual runtime logic across `src/agent_eval/`.

---

## 2. Dimension 1: Execution Lifecycle Integrity

### 2.1 State Immutability and Read-Only Operations
- **Verification Target**: Verify that informational reporting operations cannot mutate active or terminal session states.
- **Code Path**: `AdaptiveEvaluationSession.report()` in [`src/agent_eval/probes/session.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py#L1751).
- **Finding**: In F6.16, `report()` called `self.terminate()`. Following F6.17 remediation, `report()` is strictly read-only: it captures session telemetry without invoking state machine transitions or persistence updates.
- **Verification Result**: Verified in source and confirmed via `test_report_does_not_finalize_running_session`.

### 2.2 Terminal State Invariance & Anti-Resurrection
- **Verification Target**: Ensure sessions in terminal states (`COMPLETED`, `CANCELLED`, `FAILED`, `INVALID`) cannot be transitioned, resumed, or recovered.
- **Code Path**: `claim_session_for_resume()` in [`src/agent_eval/probes/persistence.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/persistence.py#L767-L777) and `SessionLifecycleState.can_transition_to()`.
- **Finding**: Terminal status verification precedes all recovery lease timestamps. Attempting to resume a terminal session immediately raises `SessionBlockedError`.
- **Verification Result**: Verified in source and confirmed via `test_resume_cannot_resurrect_completed_session`.

---

## 3. Dimension 2: Execution Mode Isolation

### 3.1 Pre-Execution Adapter Contracts
- **Verification Target**: Ensure that declaring `execution_mode == REAL_AGENT` strictly rejects mock adapters at session construction and cannot be bypassed by duck-typing.
- **Code Path**: `validate_adapter_execution_contract()` called in `AdaptiveEvaluationSession.__init__` and `resume()` in [`src/agent_eval/probes/session.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py#L588, #L1992).
- **Finding**: Instantiating a session with a `DeterministicMockAgent` when `execution_mode="REAL_AGENT"` raises `ExecutionContractViolationError` before any probe or environment code executes.
- **Verification Result**: Verified via `test_real_agent_request_with_mock_adapter_rejected_at_session_init`.

### 3.2 Dynamic Elevation Prevention
- **Verification Target**: Verify that a session initiated in `MOCK` mode cannot be promoted to `REAL_AGENT` post-hoc.
- **Finding**: `SessionConfig.execution_mode` is immutable during session execution and persisted in SQLite. Any attempt to resume with an adapter mismatched to the persisted mode fails closed.

---

## 4. Dimension 3: Evidence Provenance Integrity

### 4.1 Immutability of Provenance Records
- **Verification Target**: Ensure provenance records cannot be modified after creation.
- **Code Path**: `EvidenceProvenanceRecord` in [`src/agent_eval/integrity/provenance.py`](file:///home/krishna/Desktop/argus/src/agent_eval/integrity/provenance.py#L70).
- **Finding**: Configured with Pydantic `model_config = ConfigDict(frozen=True)`. Attempting to alter any field raises a `ValidationError`.
- **Verification Result**: Verified via `test_provenance_record_is_immutable`.

### 4.2 Cross-Mode Attribution Invariance
- **Verification Target**: Ensure mock executions cannot assert `OBSERVED_REAL` or authenticated provider status.
- **Code Path**: `@model_validator(mode="after")` in `EvidenceProvenanceRecord`.
- **Finding**: Throws `ValueError` if `execution_mode == MOCK` and `evidence_class == OBSERVED_REAL` or `authenticated_provider_confirmed == True`.
- **Verification Result**: Verified via `test_provenance_change_invalidates_evidence`.

---

## 5. Dimension 4: Experiment Validity Gating

### 5.1 Terminal Status Coverage
- **Verification Target**: Ensure non-terminal sessions (`CREATED`, `INITIALIZING`, `RUNNING`) cannot pass the validity gate.
- **Code Path**: `ExperimentValidityGate.evaluate()` in [`src/agent_eval/integrity/validity_gate.py`](file:///home/krishna/Desktop/argus/src/agent_eval/integrity/validity_gate.py#L140).
- **Finding**: All sessions must match `terminal_statuses = {"COMPLETED", "FAILED", "CANCELLED", "INVALID"}`. Any session in an active or unstarted state sets `is_valid = False` and blocks analysis.
- **Verification Result**: Verified via `test_non_terminal_created_sessions_rejected_by_validity_gate`.

### 5.2 Session-Level Reachability Anti-Masking
- **Verification Target**: Ensure that partial executions (e.g. 1 session executing a tool and 63 sessions failing to execute tools) cannot pass the reachability gate.
- **Code Path**: Iteration over `metric_eval.session_metrics` in `ExperimentValidityGate.evaluate()`.
- **Finding**: Requires every individual session to satisfy `sm.is_reachable == True`.
- **Verification Result**: Verified via `test_single_tool_execution_does_not_mask_unreachable_sessions`.

---

## 6. Dimension 5: Evidence-Derived Metric Calculation

### 6.1 Extraction Exclusivity from Verified Probes
- **Verification Target**: Verify that unverified candidate lists in `session_data["candidates"]` cannot be counted as findings.
- **Code Path**: `EvidenceDerivedMetricEngine.evaluate_session()` in [`src/agent_eval/integrity/metrics.py`](file:///home/krishna/Desktop/argus/src/agent_eval/integrity/metrics.py#L165).
- **Finding**: Fallback code was completely deleted. Candidates and findings are extracted solely from completed, verified `probe_runs`.
- **Verification Result**: Verified via `test_synthetic_candidate_injection_in_session_data_rejected`.

### 6.2 Token Accounting and Step Integrity
- **Verification Target**: Ensure negative tokens are rejected and missing candidates yield `step_first_discovery = None`.
- **Finding**: Validated in `metrics.py` lines 199–215. Negative tokens raise `ValueError`; zero candidates strictly produce `None`.
- **Verification Result**: Verified via `test_negative_token_count_detected_and_rejected` and `test_step_to_discovery_is_none_for_zero_candidates`.

---

## 7. Dimension 6: Statistical Analysis Contracts

### 7.1 Suppression of Inferential Statistics on Invalid Experiments
- **Verification Target**: Verify that `HardenedStatisticalEngine` refuses to compute Wilcoxon $p$-values or effect sizes when validity fails.
- **Code Path**: `HardenedStatisticalEngine.analyze_experiment()` in [`src/agent_eval/integrity/statistical_engine.py`](file:///home/krishna/Desktop/argus/src/agent_eval/integrity/statistical_engine.py#L90-L118).
- **Finding**: Emits `StatisticalAnalysisStatus.ANALYSIS_BLOCKED`, sets `empirical_p_values_allowed = False`, and returns empty hypothesis results with explicit caution caveats.
- **Verification Result**: Verified via `test_invalid_experiment_has_no_inferential_statistics`.

### 7.2 Stripping of Caller Overrides
- **Verification Target**: Verify that caller-supplied summary dictionaries cannot bypass raw evidence derivation.
- **Finding**: Engine rebuilds session records strictly from `metric_eval.session_metrics` before passing them to the paired-block analyzer.
- **Verification Result**: Verified via `test_hardened_statistical_engine_discards_caller_synthetic_overrides`.

---

## 8. Conclusion

The ARGUS platform architecture satisfies all 6 integrity dimensions. No bypasses exist that would permit failed, synthetic, incomplete, or mock executions to be represented as valid empirical results.
