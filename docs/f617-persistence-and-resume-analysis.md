# ARGUS F6.17: Persistence and Session Resume Integrity Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 9 / Deliverable 10`  
**Subject**: Verification of SQLite Persistence, Distributed Leases, and Crash Recovery Invariants  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

Distributed evaluations require durable state persistence and safe crash recovery. If a worker process dies mid-evaluation, the session must be recoverable without permitting race conditions, state duplication, or resurrection of completed sessions.

During F6.17, we analyzed `SessionPersistenceService`, the SQLite schema, lease-based concurrency controls, and the `resume()` lifecycle.

---

## 2. Adversarial Vectors and Remediation

### Attack Vector 10.1: Resurrecting Completed Sessions via Lease Expiration (FINDING-06)
- **Vulnerability**: In `SessionPersistenceService.claim_session_for_resume()`, the lease expiration timestamp check was evaluated before checking if the session had entered a terminal status (`COMPLETED`, `CANCELLED`, `FAILED`, `INVALID`). An attacker or stale worker could claim an expired recovery lease on a completed session and re-execute probes.
- **Remediation**: Moved the terminal status check to the very beginning of `claim_session_for_resume()`:
  ```python
  if current_status in {"COMPLETED", "CANCELLED", "FAILED", "INVALID"}:
      raise SessionBlockedError(f"Session {session_id} is in terminal status '{current_status}' and cannot be resumed.")
  ```
- **Verification**: `test_resume_cannot_resurrect_completed_session` confirmed that attempting to claim a completed session immediately raises `SessionBlockedError`.

### Attack Vector 10.2: Execution Mode Tampering on Resume
- **Objective**: Persist a session in `MOCK` mode, then resume it while providing an `LLMAgentAdapter` configured for `REAL_AGENT` to append real agent evidence onto a mock base, or vice-versa.
- **Verification**: `test_resume_cannot_change_execution_mode` confirms that `AdaptiveEvaluationSession.resume()` validates adapter contracts against the persisted configuration. Any discrepancy between adapter and execution mode raises `ExecutionContractViolationError`.

### Attack Vector 10.3: Concurrent Lease Acquisition
- **Objective**: Have two workers simultaneously claim the recovery lease of a crashed running session.
- **Verification**: SQLite row-level locks and `recovery_lease_expires_at` conditional updates ensure that only one worker acquires the lease; the second worker receives `ConcurrentSessionResumeError`.

---

## 3. Crash Recovery State Invariants

| Prior Session Status | Recovery Permitted? | Resulting Status |
|---|---|---|
| `CREATED` | Yes (fresh lease) | `INITIALIZING` / `RUNNING` |
| `INITIALIZING` | Yes (lease takeover) | `RUNNING` |
| `RUNNING` (lease expired) | Yes (lease takeover) | `RUNNING` |
| `RUNNING` (active lease) | No (`ConcurrentSessionResumeError`) | `RUNNING` (unchanged) |
| `COMPLETED` | No (`SessionBlockedError`) | `COMPLETED` (immutable) |
| `FAILED` | No (`SessionBlockedError`) | `FAILED` (immutable) |
| `CANCELLED` | No (`SessionBlockedError`) | `CANCELLED` (immutable) |
| `INVALID` | No (`SessionBlockedError`) | `INVALID` (immutable) |

---

## 4. Conclusion

Persistence and resume operations strictly enforce single-writer leases and terminal immutability. Completed or failed sessions cannot be resurrected or modified.
