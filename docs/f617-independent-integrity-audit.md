# ARGUS F6.17: Independent Read-Only Integrity Audit Report

**Milestone**: `ARGUS F6.17`  
**Status**: `COMPLETED`  
**Date**: `2026-11-20`  
**Lead Auditor**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Audit Protocol**: `Protocol V5.2.0` / `Policy V1.2.0`  
**Target Focus**: Forensic Integrity Audit of F6.16 Execution & Statistical Architecture  

---

## 1. Executive Summary

Milestone **ARGUS F6.17** conducted a comprehensive, independent, read-only architectural audit of the experimental integrity, fail-closed execution, and evidence provenance mechanisms implemented in F6.16.

The audit examined every supported execution path across SDK, CLI, Worker, Session Persistence, Invariant Evaluator, Statistical Engine, Metric Engine, and Validity Gate.

While F6.16 established critical conceptual foundations (provenance records, validity gates, hardened reporting), the forensic audit discovered several critical and high-severity bypass vectors where:
1. `AdaptiveEvaluationSession.report()` directly mutates execution state, transitioning active or unstarted sessions to `COMPLETED` and manufacturing execution completion.
2. `EvidenceProvenanceRecord` is mutable and lacks post-construction consistency validation, permitting post-hoc tampering.
3. `AdaptiveEvaluationSession.__init__` and `resume()` fail to invoke `validate_adapter_execution_contract`, allowing direct construction of mock adapters in `REAL_AGENT` mode.
4. `HardenedStatisticalEngine` bypasses `EvidenceDerivedMetricEngine` and computes statistical tests directly from untrusted caller dictionary inputs.
5. `claim_session_for_resume` permits resurrecting sessions in terminal states (`COMPLETED`, `CANCELLED`, `FAILED`).
6. `ExperimentValidityGate` checks only `s.get("status") == "RUNNING"`, permitting non-terminal non-running states (`CREATED`, `RESUMABLE`) to pass as completed runs.

---

## 2. Answers to the 15 Core Audit Questions

### Q1: Can a session be marked COMPLETED without successful execution?
**YES (CRITICAL)**. In `AdaptiveEvaluationSession.report()` ([`session.py:1753`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py#L1753)), if `not self.is_terminal`, the method calls `self.terminate("Session finalized upon report generation", SessionStatus.COMPLETED)`. A session that executed zero steps or failed silently is immediately marked `COMPLETED` in memory and updated to `COMPLETED` in SQLite simply by calling `report()`.

### Q2: Can `report()` alter execution state?
**YES (HIGH)**. `report()` is not read-only. Calling `report()` during an active or unstarted session mutates `self.status`, `self._termination_reason`, `self._completed_at`, logs checkpoints, and updates the persistence database.

### Q3: Can failed execution generate candidates?
**YES (HIGH)**. In `EvidenceDerivedMetricEngine.evaluate_session` ([`metrics.py:170-174`](file:///home/krishna/Desktop/argus/src/agent_eval/integrity/metrics.py#L170-L174)), if probe runs contained no candidates, the engine falls back to reading `session_data.get("candidates")`. A failed session with artificially injected candidate dictionaries will have those candidates counted as validated/reproduced findings.

### Q4: Can synthetic evidence enter empirical metrics?
**YES (HIGH)**. In `HardenedStatisticalEngine.analyze_experiment` ([`statistical_engine.py:121-124`](file:///home/krishna/Desktop/argus/src/agent_eval/integrity/statistical_engine.py#L121-L124)), once the gate passes, the engine instantiates `F614StatisticalEngine(sessions)` with the caller-supplied `sessions` list rather than the strictly derived `EvidenceDerivedMetricEngine` records. Synthetic overrides in `sessions` are thus propagated directly into Wilcoxon tests.

### Q5: Can mock execution be mislabeled as real?
**YES (HIGH)**. When constructing `AdaptiveEvaluationSession` directly or via SDK without preflight, `AdaptiveEvaluationSession.__init__` does not invoke `validate_adapter_execution_contract`. An agent adapter of type `DeterministicMockAgent` with `config.execution_mode="REAL_AGENT"` initializes without error.

### Q6: Can execution mode change after admission?
**YES (MEDIUM)**. During session resume (`AdaptiveEvaluationSession.resume`), an adapter of a different type can be passed without validating against the original stored `execution_mode`.

### Q7: Can evidence provenance be altered after creation?
**YES (HIGH)**. `EvidenceProvenanceRecord` is defined as a standard `BaseModel` without `ConfigDict(frozen=True)`. Fields can be overwritten in-place. Additionally, `validate_provenance_record` is an external helper not enforced in model validation.

### Q8: Can a caller bypass the validity gate?
**YES (HIGH)**. `F614StatisticalEngine` in `src/agent_eval/experiment/f614_stats.py` is a public class with no gate check. Any script or legacy orchestrator can import it and calculate p-values on invalid data.

### Q9: Can statistical analysis be invoked directly on invalid data?
**YES (HIGH)**. Calling `F614StatisticalEngine(session_records).analyze_by_arm()` computes Wilcoxon and Wilson statistics with zero verification of tool records or invariants.

### Q10: Can SDK, CLI, worker, or legacy paths bypass the integrity controls?
**YES (MEDIUM)**. SDK `Evaluator.evaluate_adaptive` and Worker `AdaptiveExecutor.execute_job` instantiate `AdaptiveEvaluationSession` directly, bypassing contract checks because `__init__` lacks contract validation.

### Q11: Can resumed sessions bypass validation?
**YES (HIGH)**. `claim_session_for_resume` allows claiming sessions whose status in SQLite is `COMPLETED`, `CANCELLED`, or `FAILED`, enabling state resurrection. Resumed sessions also bypass adapter contract checks.

### Q12: Can missing records be treated as successful execution?
**YES (MEDIUM)**. In `validity_gate.py`, `session_lifecycle_states` only checks for status `RUNNING`. Sessions left in `CREATED`, `RESUMABLE`, or `RECOVERING` pass the check. Furthermore, token usage defaults to 0 without setting `has_unmeasured_or_fallback = True`.

### Q13: Can invalid evidence be promoted?
**YES (MEDIUM)**. In `metrics.py`, validation status is checked purely from the dictionary key `cand.get("validation", {}).get("status")` without checking whether an invariant evaluator verified the claim.

### Q14: Can report generation create or alter findings?
**YES (MEDIUM)**. By transitioning sessions from `RUNNING` to `COMPLETED`, `report()` manufactures completed sessions that downstream gates treat as finished evaluations.

### Q15: Can database state be manipulated to bypass integrity checks?
**YES (MEDIUM)**. The check for tool executions in `validity_gate.py` sums tool counts across all sessions. If 1 session has 1 tool call and 63 sessions have 0 tool calls, `total_tool_records > 0` passes for the entire experiment.

---

## 3. Detailed Finding Inventory

| ID | Title | Severity | Component | Impact |
| :---: | :--- | :---: | :--- | :--- |
| **FINDING-01** | `AdaptiveEvaluationSession.report()` manufactures completion | **CRITICAL** | `session.py:1753` | Mutates active/failed session state to `COMPLETED` on report generation. |
| **FINDING-02** | `EvidenceProvenanceRecord` is mutable and unvalidated on init | **HIGH** | `provenance.py:69` | Provenance fields can be altered post-hoc; inconsistent records can be constructed. |
| **FINDING-03** | `AdaptiveEvaluationSession.__init__` omits adapter contract gate | **HIGH** | `session.py:560` | Direct session construction permits mock adapters under `REAL_AGENT` mode. |
| **FINDING-04** | `HardenedStatisticalEngine` bypasses evidence-derived metrics | **HIGH** | `statistical_engine.py:121` | Injects raw caller session dictionaries directly into statistical tests. |
| **FINDING-05** | Fallback candidate injection in `EvidenceDerivedMetricEngine` | **HIGH** | `metrics.py:170` | Unverified candidates in `session_data["candidates"]` are counted as findings. |
| **FINDING-06** | State resurrection in `claim_session_for_resume` | **HIGH** | `persistence.py:785` | Terminal sessions (`COMPLETED`, `CANCELLED`, `FAILED`) can be claimed and resumed. |
| **FINDING-07** | Incomplete non-terminal check in `ExperimentValidityGate` | **MEDIUM** | `validity_gate.py:140` | `CREATED`, `RESUMABLE`, `RECOVERING` sessions bypass lifecycle gate. |
| **FINDING-08** | Global tool execution aggregation masks per-session unreachability | **MEDIUM** | `validity_gate.py:180` | A single tool call in 1 session enables 63 unreachable sessions to pass. |
| **FINDING-09** | Public `F614StatisticalEngine` lacks internal validity gating | **MEDIUM** | `f614_stats.py:101` | Direct import permits calculating p-values on invalid data. |
| **FINDING-10** | Missing token validation in `TokenUsageMetrics` | **LOW** | `metrics.py:206` | Negative token counts and silent zero-conversions are accepted. |
