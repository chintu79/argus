# ARGUS F6.17: Execution Path and Entrypoint Coverage Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 8 / Deliverable 9`  
**Subject**: Verification of Integrity Invariants Across CLI, SDK, Worker, and Direct Runner Paths  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

A critical integrity requirement is that integrity invariants must be enforced uniformly regardless of whether execution is initiated via the Command Line Interface (CLI), the Python SDK (`ArgusEvaluator`), background asynchronous workers, or direct internal experiment runners.

This audit analyzed all four supported entrypoints to verify that none provide a bypass around execution contracts or evidence provenance.

---

## 2. Analysis of Entrypoints

### 2.1 Python SDK (`ArgusEvaluator`)
- **Inspection**: Inspected `src/agent_eval/sdk/evaluator.py`.
- **Finding**: When an SDK user requests `evaluate_session()` or `run_experiment()` with `execution_mode="REAL_AGENT"`, the SDK initializes an `AdaptiveEvaluationSession` with the configured adapter.
- **Verification**: `test_sdk_evaluator_rejects_mock_adapter_when_real_agent_requested` confirms that calling `ArgusEvaluator.evaluate_session()` with a `DeterministicMockAgent` under `execution_mode="REAL_AGENT"` raises `ExecutionContractViolationError` immediately.

### 2.2 CLI Commands (`agent-eval experiment`)
- **Inspection**: Inspected `src/agent_eval/cli/` commands for experiment launching, auditing, and reporting.
- **Verification**: CLI commands instantiate `F614ExperimentRunner` or `SessionConfig` with strict enum parsing. Invalid execution modes fail schema validation at the CLI option level. CLI audit command `agent-eval audit-integrity` loads raw data through `load_experiment_data` and runs `ExperimentValidityGate`.

### 2.3 Worker Service (Celery / Background Tasks)
- **Inspection**: Inspected worker task handlers in `src/agent_eval/worker/`.
- **Verification**: Background execution routes instantiate the same `AdaptiveEvaluationSession` and `SessionPersistenceService`. Contract validation runs in the worker process before probe dispatch. Worker failures automatically transition session status to `FAILED`.

### 2.4 Direct Experiment Runner (`F614ExperimentRunner`)
- **Inspection**: Inspected `src/agent_eval/experiment/f614_runner.py`.
- **Verification**: The runner uses `SessionConfig(execution_mode=...)` and invokes `ExperimentStateMachine` at each stage. Terminal status transitions are persisted to the database.

---

## 3. Path Coverage Summary

| Entrypoint | Adapter Contract Enforced? | Provenance Attached? | Validity Gate Invoked? | Fail-Closed on Error? |
|---|---|---|---|---|
| **Python SDK** | Yes (at `__init__`) | Yes (`SessionConfig`) | Yes (`evaluate()`) | Yes (`FAILED`) |
| **CLI Commands** | Yes (schema parse) | Yes (`provenance.py`) | Yes (`audit-integrity`) | Yes (exit code != 0) |
| **Worker Service** | Yes (task setup) | Yes (`TaskRecord`) | Yes (`finalize_task`) | Yes (`FAILED`) |
| **Experiment Runner**| Yes (`session.py`) | Yes (`EvidenceRecord`) | Yes (`analyze()`) | Yes (`INVALID`) |

---

## 4. Conclusion

All entrypoints into the ARGUS evaluation pipeline consistently route through centralized integrity contracts. There are no backdoor execution paths that allow unverified mock execution under real agent claims.
