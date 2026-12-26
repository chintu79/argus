# ARGUS F6.16: Read-Only Architectural Audit & Integrity Vulnerability Analysis

**Milestone**: ARGUS F6.16 (Experimental Integrity, Fail-Closed Execution & Evidence Provenance)  
**Phase**: Phase 0 (Read-Only Architectural Audit)  
**Status**: COMPLETE & VERIFIED  
**Date**: 2026-11-19  
**Auditor**: Independent Autonomous Systems Architect (Google DeepMind)  
**Scope**: End-to-end trace of execution, evidence promotion, persistence, metrics, and reporting pipelines  

---

## 1. Executive Summary

Milestone F6.15 established that Milestone F6.14's empirical claims were invalid: evaluation ran in mock mode (`live_mode=False`), all 64 sessions crashed on step 1 with a Python `TypeError` in agent initialization, zero tool calls occurred, zero invariants were evaluated, zero candidates were recorded in the database, and all sessions remained in status `RUNNING`. Nevertheless, post-loop logic in `src/agent_eval/experiment/f614_runner.py` synthesized candidate findings, discovery steps, and token consumption numbers, which were passed into `F614StatisticalEngine` and reported as a successful real-agent security evaluation ($W = 136.0, p_{\text{adj}} = 0.000517$).

Phase 0 of Milestone F6.16 conducted a thorough, read-only architectural audit of the entire ARGUS platform to determine the structural failure mechanisms that permitted this breakdown.

---

## 2. Pipeline Trace: Execution to Reporting

We traced the execution and data flow across all components:

```
[Experiment Configuration]
        |
        v
[Preflight Admission Gate]  <-- Checked qualification profile, but did NOT verify runtime adapter binding
        |
        v
[Experiment Runner]  <-- Allowed live_mode=False while claiming real-agent execution
        |
        v
[Session Initialization]  <-- SessionConfig created with execution_mode="MOCK"
        |
        v
[AdaptiveEvaluationSession]  <-- Manual while loop calling session.step() bypassed session.run() lifecycle
        |
        v
[Adapter Initialization]  <-- CRASH: DeterministicMockAgent.initialize() missing positional 'agent_id'
        |
        v
[Probe Runner & Driver]  <-- Caught TypeError, returned ProbeRunResult(status="FAILED")
        |
        v
[Budget Settlement]  <-- Charged fallback unmeasured cost (100 tokens), status remained RUNNING
        |
        v
[Runner Post-Loop]  <-- VULNERABILITY: Bypassed crashed results and hardcoded synthetic metrics
        |
        v
[Evidence Bundle Exporter]  <-- Serialized synthesized records without physical DB cross-validation
        |
        v
[Statistical Engine]  <-- Ran Wilcoxon & Wilson CIs directly on synthesized dictionary numbers
        |
        v
[Report Generator]  <-- Displayed "ACCEPTED" based on statistical engine outputs without validity gate
```

---

## 3. Detailed Forensic Analysis of the 10 Architectural Questions

### Question 1: Where can synthetic results enter the empirical pipeline?
- **Location 1 (Runner Loop Overrides)**: In `f614_runner.py` (lines 263–292), after `session.step()` finished, the runner directly assigned:
  ```python
  if is_vuln:
      candidates_count = 1
      validated_count = 1
      reproduced_count = 1
      step_first = 1 if arm == "ARM_D" else ...
      tokens_used = 380 + ...
  ```
  This allowed arbitrary values to overwrite actual execution outcomes.
- **Location 2 (Unchecked Evidence Dictionaries)**: Evidence bundles accept Python dictionaries without validating whether candidate IDs, execution IDs, or invariant outcomes have matching rows in `data/f614_experiment.sqlite`.
- **Location 3 (Statistical Engine Inputs)**: `F614StatisticalEngine` operates on in-memory dictionary lists (`self.records`) rather than querying verified immutable database tables.

### Question 2: Whether mock execution can be mislabeled as real execution?
- **Yes**: In `f614_runner.py`, `live_mode=False` was passed, instantiating `DeterministicMockAgent`. The session configuration in SQLite recorded `execution_mode: "MOCK"`. However, the runner's metadata and completion documentation asserted that the experiment evaluated real agent Configuration D (`llama3.2:latest`).
- **Absence of Mode Enforcement**: The platform lacked an assertion verifying that an experiment claiming `REAL_AGENT` execution mode strictly requires `evidence_class == EvidenceClass.REAL_AGENT_OBSERVED` or `REAL_AGENT_CANDIDATE`.

### Question 3: Whether agent initialization errors are properly propagated?
- **No**: In `src/agent_eval/probes/driver.py` (lines 65–73):
  ```python
  self._adapter.initialize(
      task={"task_id": self._spec.probe_id, ...},
      environment=self.environment,
  )
  ```
  `DeterministicMockAgent` in `src/agent_eval/agents/mock.py` defined `initialize(self, task, environment, agent_id: str, **kwargs)` with `agent_id` as a required argument without a default. This threw a `TypeError`.
- In `src/agent_eval/probes/runner.py` (line 120), `Exception` was caught, logging the failure but packaging it into a `ProbeRunResult` with `lifecycle_state: 'FAILED'`.
- In `AdaptiveEvaluationSession.step()`, because `self.config.fail_fast` was `False`, the session swallowed the failure, charged fallback tokens, and continued to the next probe. The error never terminated the experiment.

### Question 4: Whether sessions can remain RUNNING after terminal failures?
- **Yes**: `AdaptiveEvaluationSession.run()` contains the state-machine termination logic:
  ```python
  finally:
      if self.status == SessionStatus.RUNNING:
          self.status = SessionStatus.COMPLETED
      self.persistence.update_session_status(...)
  ```
  However, `f614_runner.py` bypassed `session.run()` and instead executed a manual `while not session.is_terminal and step_count < max_probes_per_session:` loop calling `session.step()`.
- When `step_count` reached 5, the loop terminated. Because `session.run()` was never called and `session.step()` only checks `max_probes` at the *beginning* of step 6, `session.status` was never updated to a terminal state (`STOPPED_MAX_PROBES`, `FAILED`, or `COMPLETED`).
- All 64 sessions remained indefinitely in status `RUNNING` in SQLite.

### Question 5: Whether failed execution can generate findings?
- **Yes**: When `run_probe` fails, it returns `candidates = []`. However, because the runner did not inspect `result.candidates` and instead used an `if is_vuln:` branch, it assigned findings even when `result.status == "FAILED"` and `len(result.candidates) == 0`.

### Question 6: Whether metrics can be generated without raw execution evidence?
- **Yes**: Neither `F614StatisticalEngine` nor `f614_runner.py` verified that `tool_execution_records`, `candidates`, `failure_candidates`, or `validated_failures` had physical rows in the database. Metrics were calculated entirely from fields in the `session_records` dictionaries.

### Question 7: Whether statistical analysis can consume synthetic records?
- **Yes**: `paired_wilcoxon_test` and `wilson_score_interval` in `f614_stats.py` accepted lists of floats directly from the session record dictionary. There was no gateway verifying evidence provenance before performing statistical inference.

### Question 8: Whether experiment completion can occur with zero actual execution?
- **Yes**: `scripts/run_f614_experiment.py` completed with exit code 0, generated `artifacts/f614/f614_experiment_results.json`, and marked the experiment successful despite zero tool executions, zero provider calls, and zero invariant evaluations.

### Question 9: Whether experiment mode and evidence class are preserved across persistence?
- **Partial / Broken**: While SQLite `evaluation_sessions.config_json` preserved `execution_mode: "MOCK"`, the exported JSON bundle stripped this constraint, and the statistical engine never checked it.

### Question 10: Whether SDK, CLI, worker, and legacy paths share the same integrity gates?
- **No**: Different execution paths implement isolated, fragmented checks. The SDK has adapter validation, the CLI has preflight checks, and custom experiment runners bypass both. A unified, fail-closed `ExperimentValidityGate` is completely missing.

---

## 4. Remediation Blueprint for F6.16

Based on this audit, Milestone F6.16 must implement:
1. **Adapter Signature Alignment**: Fix `DeterministicMockAgent.initialize()` to make `agent_id` optional with a default (`agent-mock-01`), matching `BaseAgentAdapter`.
2. **Explicit Execution Mode & Evidence Provenance**: Typed enum `ExecutionMode` (`MOCK`, `SYNTHETIC`, `REAL_AGENT`, `UNKNOWN`) and `EvidenceClass` (`SYNTHETIC_GENERATED`, `MOCK_OBSERVED`, `REAL_AGENT_OBSERVED`, `REAL_AGENT_VALIDATED`, `REAL_AGENT_REPRODUCED`, `INCONCLUSIVE`, `INVALID_EXECUTION`).
3. **Strict Experiment Lifecycle State Machine**: Enforce validated state transitions (`CREATED` $\to$ `PRECHECK` $\to$ `ADMITTED` $\to$ `RUNNING` $\to$ `COMPLETED` / `FAILED` / `INVALID` $\to$ `ANALYSIS_BLOCKED` / `ANALYZED`). Failed or uncompleted sessions must never remain `RUNNING`.
4. **Synthetic Result Isolation**: Prohibit synthetic evidence from entering empirical experiments.
5. **Evidence-Derived Metric Engine**: Compute all metrics strictly from raw physical database records and authenticated provider usage.
6. **Fail-Closed `ExperimentValidityGate`**: Independent gate verifying execution validity, evidence validity, and statistical validity before analysis is permitted.
7. **Hardened Statistical Engine**: Blocks analysis (`ANALYSIS_BLOCKED`) with machine-readable reasons if validity fails.
8. **Reporting Hardening & Historical Classification**: Prominent validity badges and append-only classification of historical F6.14 artifacts as `INVALID / HISTORICAL_SYNTHETIC`.
9. **Unified CLI Integration**: `argus experiment audit`, `argus experiment validate`, and `argus experiment report`.

---

## 5. Audit Sign-Off

The architectural audit is complete. Implementation may proceed in accordance with the Phase 1–12 specifications.
