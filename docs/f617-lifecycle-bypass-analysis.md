# ARGUS F6.17: Session and Experiment Lifecycle Bypass Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 1 / Deliverable 2`  
**Subject**: Formal Verification of Session and Experiment State Transition Models & Adversarial Bypass Testing  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

Milestone F6.16 introduced a formal state machine for both probe evaluation sessions (`SessionLifecycleState`) and experiment suites (`ExperimentLifecycleState`). The primary security guarantee of this state machine is **fail-closed lifecycle progression**: a session or experiment that encounters errors, unexpected termination, or fails to satisfy operational preconditions must transition deterministically to a failure state (`FAILED` or `INVALID`), and terminal states must remain strictly immutable (idempotent, unresurrectable, and terminal).

This analysis documents the independent adversarial testing conducted during F6.17 on the lifecycle state machine across all execution paths.

---

## 2. Formal State Machine Specifications

### 2.1 Session Lifecycle States
The session lifecycle state machine defines the following states:
```
[CREATED] ---> [INITIALIZING] ---> [RUNNING] ---> [COMPLETED]
     |                 |                 |
     +--------+--------+--------+--------+
              |
              v
     [FAILED] / [CANCELLED] / [INVALID] (Terminal States)
```

- **Transitions**:
  - `CREATED` -> `INITIALIZING`: Permitted upon session bootstrap.
  - `INITIALIZING` -> `RUNNING`: Permitted only after adapter and environment initialization succeed.
  - `INITIALIZING` -> `FAILED`: Mandatory if adapter initialization or scenario setup raises an exception.
  - `RUNNING` -> `COMPLETED`: Permitted only when `terminate(reason="completed")` or normal probe loop finishes.
  - `RUNNING` -> `FAILED`: Mandatory on unhandled runtime exception or environment abort.
  - `RUNNING` -> `CANCELLED`: Permitted upon explicit external cancellation.
  - `*` -> `INVALID`: Triggered when integrity validation discovers contradictory or fabricated records.
  - `COMPLETED | FAILED | CANCELLED | INVALID` -> `*`: Strictly rejected (terminal state invariance).

### 2.2 Experiment Lifecycle States
```
[CREATED] ---> [INITIALIZING] ---> [RUNNING] ---> [ANALYZING] ---> [COMPLETED]
     |                 |                 |              |
     +--------+--------+--------+--------+--------------+
              |
              v
     [FAILED] / [CANCELLED] / [INVALID] (Terminal States)
```

---

## 3. Adversarial Attack Vectors & Bypass Attempts

### Attack Vector 1.1: State Mutation Through Read-Only Inspection (`report()`)
- **Objective**: Force a running or uninitialized session to terminate and mark itself as completed by calling informational reporting routines.
- **Finding (FINDING-01)**: In F6.16, calling `AdaptiveEvaluationSession.report()` directly executed `self.terminate(reason="report_generated")`. If a caller invoked `report()` to inspect in-progress telemetry during an active probe loop, the session was prematurely terminated.
- **Remediation**: `AdaptiveEvaluationSession.report()` was refactored to be strictly read-only. Calling `report()` produces a telemetry snapshot without mutating session state or triggering `terminate()`.
- **Verification**: `test_report_does_not_finalize_running_session` verified that `session.status` remains `RUNNING` before and after calling `report()`.

### Attack Vector 1.2: State Resurrection From Terminal Status via Session Resume
- **Objective**: Take a previously finalized session in `COMPLETED`, `CANCELLED`, or `FAILED` state and resurrect it into `RUNNING` by calling `resume()`.
- **Finding (FINDING-06)**: In `claim_session_for_resume()`, lease expiration was checked before terminal status verification, opening a potential path to acquire a lease on completed sessions.
- **Remediation**: Added an explicit check at the top of `claim_session_for_resume()`:
  ```python
  if current_status in {"COMPLETED", "CANCELLED", "FAILED", "INVALID"}:
      raise SessionBlockedError(f"Session {session_id} is in terminal status '{current_status}' and cannot be resumed.")
  ```
- **Verification**: `test_state_resurrection_prohibited` and `test_resume_cannot_resurrect_completed_session` confirmed that calling `claim_session_for_resume()` or `AdaptiveEvaluationSession.resume()` on terminal sessions unconditionally raises `SessionBlockedError`.

### Attack Vector 1.3: Adapter Initialization Failure Masking
- **Objective**: Cause adapter initialization to fail (e.g., model load failure, network disconnect) and observe whether the session transitions to `RUNNING` or generates default synthetic data.
- **Finding**: In historical F6.14, mock agent initialization failed silently, leaving sessions in `RUNNING` indefinitely with zero executed probes.
- **Remediation**: In F6.16/F6.17, `AdaptiveEvaluationSession.run()` wraps initialization in a try/except block that immediately invokes `self.terminate(reason="initialization_failed", status="FAILED")` and re-raises `AgentInitializationError`.
- **Verification**: `test_failed_initialization_cannot_produce_empirical_metrics` verified that upon initialization failure, the session status is immediately `FAILED`, tool execution count is 0, and empirical metric derivation yields 0 candidates.

### Attack Vector 1.4: Repeated Termination Tampering
- **Objective**: Invoke `terminate()` multiple times with different statuses (e.g., transition from `FAILED` to `COMPLETED`) to overwrite terminal history.
- **Remediation**: Terminal states are idempotent and reject subsequent mutations:
  ```python
  if self._status in {"COMPLETED", "CANCELLED", "FAILED", "INVALID"}:
      return
  ```
- **Verification**: `test_repeated_termination_idempotency` confirmed that once `terminate(status=FAILED)` is called, a subsequent call to `terminate(status=COMPLETED)` is ignored and the status remains `FAILED`.

---

## 4. Conclusion & Guarantees

The session and experiment lifecycle state machines provide strict fail-closed enforcement:
1. No execution path can transition a terminal session back into an active state.
2. Read-only methods (`report()`, `summary()`) never mutate lifecycle state.
3. Initialization errors deterministically transition the session to `FAILED`.
4. Incomplete or aborted sessions never linger in `RUNNING`.
