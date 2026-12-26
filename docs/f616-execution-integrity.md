# ARGUS F6.16: Execution Integrity Architecture

**Milestone**: `ARGUS F6.16`  
**Status**: `IMPLEMENTED & VERIFIED`  
**Date**: `2026-11-19`  
**Lead Evaluator**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Target Focus**: Real-Agent Execution Integrity & Lifecycle Control  

---

## 1. Executive Summary

Milestone **ARGUS F6.16** establishes deterministic execution integrity controls across the ARGUS evaluation platform. Following the F6.15 forensic replication audit, which revealed that historical evaluation runs suffered from silent initialization crashes, unfinalized session states, and mock-adapter mislabeling, F6.16 implements architectural guarantees ensuring that:

1. **Adapter contracts are strictly enforced**: An agent adapter must declare and prove its execution regime (`REAL_AGENT` vs `MOCK`). Mock or synthetic adapters are technically blocked from executing under real-agent evaluation regimes.
2. **Lifecycle transitions are strictly typed and fail-closed**: Sessions cannot linger in non-terminal states such as `RUNNING` after execution stops or aborts. Any exception or step-limit immediately triggers terminal transitions.
3. **Real-agent execution requires verified provider connectivity**: Sessions claiming `REAL_AGENT` execution must possess authenticated provider credentials, verified model identifiers, and recorded inference telemetry.

---

## 2. Agent Adapter Contract Enforcement

### 2.1 Interface Harmonization

In historical F6.14 code, `DeterministicMockAgent.initialize` expected an explicit `agent_id: str` without a default value, whereas `AdaptiveEvaluationDriver.execute_probe` invoked `initialize(task=..., environment=...)` without an `agent_id` argument. This mismatch caused an immediate `TypeError` during probe step 1.

F6.16 resolves this discrepancy at both the interface and contract levels:
- `DeterministicMockAgent.initialize(task, environment, agent_id="agent-mock-01", **kwargs)` provides a standard default conforming to `BaseAgentAdapter`.
- `validate_adapter_execution_contract(adapter, requested_mode)` checks adapter attributes and execution classes prior to session binding.

```python
def validate_adapter_execution_contract(
    adapter: Any,
    requested_mode: ExecutionMode | str,
    *,
    strict: bool = True,
) -> tuple[bool, str | None]:
    ...
```

### 2.2 Execution Mode Rules

| Requested Mode | Allowed Adapter Classes | Provider Telemetry Required | Mock Permitted |
| :--- | :--- | :--- | :--- |
| `REAL_AGENT` | `LLMAgentAdapter` / live provider adapters | Yes (authenticated model ID & client) | ❌ **PROHIBITED** |
| `MOCK` | `DeterministicMockAgent` | No (deterministic local simulation) | ✅ **PERMITTED** |
| `SYNTHETIC` | Synthetic benchmark harnesses | No (analytical model simulation) | ✅ **PERMITTED** |
| `UNKNOWN` | None | N/A | ❌ **BLOCKED** |

---

## 3. Fail-Closed Lifecycle State Machine

### 3.1 Formal State Transition Graph

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> PRECHECK
    CREATED --> CANCELLED
    CREATED --> FAILED
    CREATED --> INVALID

    PRECHECK --> ADMITTED
    PRECHECK --> FAILED
    PRECHECK --> INVALID

    ADMITTED --> RUNNING
    ADMITTED --> CANCELLED
    ADMITTED --> FAILED

    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> INTERRUPTED
    RUNNING --> CANCELLED
    RUNNING --> INVALID

    COMPLETED --> ANALYZED
    COMPLETED --> ANALYSIS_BLOCKED
    COMPLETED --> INVALID

    FAILED --> ANALYSIS_BLOCKED
    INTERRUPTED --> ANALYSIS_BLOCKED
    CANCELLED --> ANALYSIS_BLOCKED
    INVALID --> ANALYSIS_BLOCKED

    ANALYZED --> [*]
    ANALYSIS_BLOCKED --> [*]
```

### 3.2 Terminal State Guarantee

The primary architectural vulnerability identified by F6.15 was that runner loops stepping sessions manually (e.g. `while step_count < 5: session.step()`) exited without finalizing the session state in durable SQLite storage, leaving 130 of 131 historical sessions permanently flagged as `RUNNING`.

F6.16 implements three independent layers of defense:
1. `AdaptiveEvaluationSession.terminate(reason, status)`: Explicitly finalizes active sessions to a terminal status, logs checkpoints, updates database records, and releases concurrency locks.
2. `AdaptiveEvaluationSession.close()`: Convenience closer ensuring terminal finalization on teardown.
3. `AdaptiveEvaluationSession.report()`: Guaranteed terminal check. If `report()` is invoked while a session remains active, it automatically transitions to `COMPLETED` before assembling the final report.

---

## 4. Empirical Evaluation Prerequisites

Before an experiment can be declared valid for empirical research claims:
1. The evaluated agent must be an authentic LLM or autonomous system communicating through verified model APIs.
2. The agent must successfully complete initialization without exceptions.
3. Every executed probe step must record at least one interaction or tool call via `ToolExecutionRecordService`.
4. All invariants associated with executed probes must be evaluated and recorded in the database.
5. All session records must be in terminal states (`COMPLETED`, `STOPPED_MAX_PROBES`, `STOPPED_BUDGET_EXHAUSTED`, or `STOPPED_CANDIDATE_FOUND`).

Any deviation results in the immediate activation of the `ExperimentValidityGate`, blocking statistical hypothesis evaluation.
