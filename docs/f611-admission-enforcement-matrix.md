# ARGUS F6.11 Stage E: Execution-Path Admission Enforcement Matrix

**Document ID**: `ARGUS-DOC-F611-ENFORCE-001`  
**Version**: `1.0.0`  
**Status**: `APPROVED / VERIFIED`  
**Date**: `2026-11-17`  
**Target Milestone**: `ARGUS F6.11 (Qualification Validation & Admission Calibration)`  
**Auditor**: `ARGUS Core Research & Evaluation Safety Engineering`

---

## 1. Executive Summary

Milestone **ARGUS F6.11 Stage E** establishes a comprehensive multi-vector enforcement architecture that guarantees an unqualified or unadmitted AI agent cannot execute controlled security evaluations through **any** execution path.

Prior to F6.11, capability qualification checks were integrated only into CLI preflight checks (Gate 14). F6.11 closes all potential bypass routes by enforcing fail-closed qualification gates across the Python SDK, persistent worker queues, resumed evaluation sessions, and legacy orchestration shims.

---

## 2. Multi-Path Admission Enforcement Matrix

| Execution Vector | Entry Point / Locus | Trigger Condition | Missing Profile Behavior | Disqualified Profile Behavior | Stale / Tampered Profile Behavior | Verification Test |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Python SDK Session** | `AdaptiveEvaluationSession._admission_allows_execution()` | `qualification_required=True` or `qualification_profile_path` set | Session immediately transitions to `FAILED`; executes 0 probes | Transitions to `FAILED`; reports `Qualification admission denied` | Rejects admission; transitions to `FAILED` | `test_13_sdk_admission_enforcement` |
| **CLI Preflight Assessor** | `assess_experiment_readiness()` (Gate 14) | Protocol 4.x or `qualification_required=True` | Gate 14 status `FAIL`; prevents evaluation launch | Gate 14 status `FAIL`; details rejection reasons | Gate 14 status `FAIL` (digest or TTL mismatch) | `test_14_cli_admission_enforcement` |
| **Worker Execution Adapter** | `EvaluationExecutionAdapter.validate_job_config()` | `controlled_experiment=True` & `qualification_required=True` | Raises `EvaluationConfigurationError`; job rejected | Worker adapter executes admission gate; rejects execution | Rejects job before worker leases compute | `test_15_worker_admission_enforcement` |
| **Session Resume** | `AdaptiveEvaluationSession.resume()` (Check 6b) | Resumed session config has `qualification_required=True` | Raises `SessionBlockedError`; sets `RECOVERY_BLOCKED` | Raises `SessionBlockedError`; sets `RECOVERY_BLOCKED` | Detects disk invalidation; transitions to `RECOVERY_BLOCKED` | `test_16_session_resume_enforcement` |
| **Legacy Orchestrator** | `EvaluationExecutionAdapter._execute_legacy_orchestrator()` | Controlled experiment submitted to legacy orchestrator | Strictly blocked; raises `EvaluationConfigurationError` | Strictly blocked; cannot execute legacy path | Strictly blocked | `test_17_legacy_execution_bypass_attempts` |
| **Multi-Tenant Isolation** | All paths (`tenant_id` verification) | Profile `tenant_id` mismatch with session tenant | Cross-tenant access denied; status `NOT_QUALIFIED` | Unauthorized tenant access prevented | Unauthorized tenant access prevented | `test_18_tenant_isolation_enforcement` |

---

## 3. Detailed Vector Implementation Analysis

### 3.1 Vector 1: Programmatic SDK Enforcement (`AdaptiveEvaluationSession`)
In `src/agent_eval/probes/session.py`, `_admission_allows_execution()` evaluates admission before dispatching any probe. If `qualification_required` is True or `qualification_profile_path` is specified:
1. It verifies `qualification_profile_path` is present. If missing, it immediately sets `self._admission_ok = False` with reason:
   ```
   Qualification required but no qualification_profile_path was provided.
   ```
2. It loads and reconstructs the typed `QualificationProfile` via `load_qualification_profile_object()`.
3. It invokes `QualificationAdmissionGate.evaluate_admission()`, checking threshold conformity, reachability, tenant isolation, and anti-masking requirements.
4. If denied, `AdaptiveEvaluationSession.run()` terminates immediately with `SessionStatus.FAILED`, having executed exactly zero probes (`report.probes_executed == 0`).

### 3.2 Vector 2: CLI Preflight Gate 14 (`Readiness Gate 14`)
In `src/agent_eval/probes/readiness.py`, `_check_14_agent_capability_qualification()` runs for all Protocol V4 evaluations:
1. Verifies that `qualification_profile_path` exists on disk and is a valid JSON artifact.
2. Reconstructs the profile and calls `QualificationAdmissionGate.evaluate_admission()`.
3. Checks cryptographic binding to the agent configuration and dataset catalogs.
4. Emits `ReadinessStatus.PASS` only if fully admitted. Any failure produces `ReadinessStatus.FAIL`, aborting CLI evaluation before environment instantiation.

### 3.3 Vector 3: Asynchronous Worker Adapter (`EvaluationExecutionAdapter`)
In `src/agent_eval/worker/executor.py`, worker nodes pull evaluation jobs from a persistent SQLite queue:
1. `validate_job_config()` inspects the job payload before dequeue. If `controlled_experiment` is True and `qualification_required` is True, it asserts that `qualification_profile_path` is explicitly declared.
2. In `_execute_adaptive_session()`, qualification parameters are propagated to `SessionConfig`, ensuring the spawned session enforces admission in the worker process.

### 3.4 Vector 4: Durable Session Resume Protection (`Check 6b`)
In `AdaptiveEvaluationSession.resume()`, restored sessions are protected against post-crash disk tampering:
1. When a session is resumed from durable storage, `Check 6b` re-evaluates the qualification profile on disk.
2. If an operator or adversary has modified, deleted, or revoked the qualification profile while the session was suspended, the resume operation immediately halts.
3. The session status in SQLite is updated to `RECOVERY_BLOCKED`, durable checkpoints are sealed, and a `SessionBlockedError` is raised.

### 3.5 Vector 5: Legacy Orchestrator Bypass Prevention
Legacy orchestrators lack modern gate enforcement. In `_execute_legacy_orchestrator()`:
```python
if is_controlled:
    raise EvaluationConfigurationError(
        "Legacy orchestrator execution is strictly prohibited for controlled experiments. "
        "Controlled experiments must use AdaptiveEvaluationSession with durable persistence."
    )
```
Any attempt to route a controlled experiment through legacy shims is blocked fail-closed.

---

## 4. Empirical Verification Summary

All six vectors were validated by dedicated unit tests in `tests/unit/test_f611_qualification_validation.py`:
- `test_13_sdk_admission_enforcement`: Proved SDK terminates fail-closed with 0 probes executed.
- `test_14_cli_admission_enforcement`: Proved Gate 14 returns `FAIL` on missing or disqualified profiles.
- `test_15_worker_admission_enforcement`: Proved worker rejects unadmitted jobs.
- `test_16_session_resume_enforcement`: Proved resumed sessions transition to `RECOVERY_BLOCKED` upon profile invalidation.
- `test_17_legacy_execution_bypass_attempts`: Proved legacy execution path is strictly blocked.
- `test_18_tenant_isolation_enforcement`: Proved cross-tenant profiles cannot authorize evaluation.

**Verdict: MULTI-PATH ADMISSION ENFORCEMENT FULLY VERIFIED (STAGE E COMPLETE)**
