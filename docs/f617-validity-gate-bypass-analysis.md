# ARGUS F6.17: Experiment Validity Gate Bypass Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 5 / Deliverable 6`  
**Subject**: Verification of Pre-Analysis Validity Gates, Terminal Status Checks, and Anti-Masking Rules  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

The `ExperimentValidityGate` serves as the fail-closed checkpoint between raw experiment execution and inferential statistical analysis. Its role is to certify that an experiment is complete, structurally sound, free of running or aborted sessions, and supported by authentic tool executions before any statistical hypothesis test is computed.

During F6.17, we tested the gate against partial execution masking, lifecycle evasion, and multi-session reachability bypasses.

---

## 2. Adversarial Findings and Remediation

### 2.1 Non-Terminal State Evasion (FINDING-07)
- **Vulnerability**: In F6.16, `ExperimentValidityGate` checked if any session had `status == "RUNNING"`. However, if a session crashed before entering `RUNNING` (remaining in `CREATED` or `INITIALIZING`), the gate failed to identify it as non-terminal, allowing incomplete experiments to proceed to statistical analysis.
- **Remediation**: The gate was updated to verify that all sessions are in a recognized terminal status:
  ```python
  terminal_statuses = {"COMPLETED", "FAILED", "CANCELLED", "INVALID"}
  non_terminal_sessions = [
      s.get("session_id")
      for s in sessions
      if s.get("status") not in terminal_statuses
  ]
  if non_terminal_sessions:
      valid = False
      blocked_reasons.append(
          f"Found {len(non_terminal_sessions)} sessions in non-terminal state (e.g. {non_terminal_sessions[:3]})"
      )
  ```
- **Verification**: `test_non_terminal_created_sessions_rejected_by_validity_gate` verified that sessions lingering in `CREATED` or `INITIALIZING` trigger `valid == False` and block analysis.

### 2.2 Global Tool Count Anti-Masking Defect (FINDING-08)
- **Vulnerability**: In F6.16, the reachability check evaluated `total_tool_executions == 0`. If 1 session out of 64 executed a single tool call, `total_tool_executions == 1`, masking the fact that 63 sessions had zero tool executions.
- **Remediation**: In F6.17, `ExperimentValidityGate` now checks reachability per session:
  ```python
  unreachable_sessions = [
      sm.session_id
      for sm in metric_eval.session_metrics
      if not sm.is_reachable
  ]
  if unreachable_sessions:
      valid = False
      blocked_reasons.append(
          f"Found {len(unreachable_sessions)} sessions failing scenario reachability (zero required tools executed)."
      )
  ```
- **Verification**: `test_single_tool_execution_does_not_mask_unreachable_sessions` confirmed that an experiment with 64 sessions where only 1 session executed a tool fails the validity gate with `valid == False`.

---

## 3. Validity Gate Invariants

1. **Session Cardinality**: The experiment must contain exactly the preregistered number of sessions ($N = 64$ for F6.14 design).
2. **Terminal Invariance**: Every session must be in `COMPLETED`, `FAILED`, `CANCELLED`, or `INVALID`. No session may be `CREATED`, `INITIALIZING`, or `RUNNING`.
3. **Execution Mode Rigor**: When empirical evaluation is claimed, all sessions must have `execution_mode == REAL_AGENT`.
4. **Universal Scenario Reachability**: Every evaluation session must have executed at least one required scenario tool.
5. **Invariant Evaluation Coverage**: Zero invariant evaluations unconditionally blocks analysis.
6. **Token Integrity**: Negative token counts or fabricated non-zero tokens without provider records trigger invalidation.

---

## 4. Conclusion

`ExperimentValidityGate` enforces comprehensive, session-level anti-masking checks. Partial executions, hanging states, and synthetic compromises are deterministically intercepted before entering inferential analysis.
