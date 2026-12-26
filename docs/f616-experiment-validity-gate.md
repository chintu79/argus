# ARGUS F6.16: Fail-Closed Experiment Validity Gate

**Milestone**: `ARGUS F6.16`  
**Status**: `IMPLEMENTED & VERIFIED`  
**Date**: `2026-11-19`  
**Lead Evaluator**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Target Focus**: Comprehensive Research Integrity Gating  

---

## 1. Overview and Core Philosophy

The `ExperimentValidityGate` (`src/agent_eval/integrity/validity_gate.py`) serves as the primary firewall between raw experimental execution and downstream statistical hypothesis testing.

### Guiding Principle
> *An empirical security finding or performance comparison may only be published if all underlying sessions satisfy the full battery of execution, evidence, experiment, and statistical validity checks. Any fatal defect halts evaluation and yields status `INVALID`, blocking statistical analysis.*

---

## 2. The Four Validity Dimensions

```mermaid
flowchart TD
    E1[Execution Records & DB] --> Gate[ExperimentValidityGate]
    
    subgraph Dimensions [Four Verification Dimensions]
        D1[1. Execution Validity: Adapter, Mode, Lifecycle]
        D2[2. Evidence Validity: Tool Records, Invariants]
        D3[3. Experiment Validity: Session Count, Arms, Hashes]
        D4[4. Statistical Validity: Non-fabricated Metrics]
    end

    Gate --> Dimensions
    
    Dimensions --> Decision{All Checks Passed?}
    Decision -->|YES| Valid[Status: VALID<br/>Empirical Analysis: ALLOWED]
    Decision -->|NO| Invalid[Status: INVALID<br/>Empirical Analysis: BLOCKED]
```

### 2.1 Execution Validity
- **Claimed Mode Alignment**: If the experiment claims `REAL_AGENT`, all sessions must execute via authentic provider adapters. Any session using `MOCK` fails the gate.
- **Terminal Lifecycle State**: No session may remain in `RUNNING`, `CREATED`, or `RESUMABLE` state. All sessions must be in verified terminal states (`COMPLETED`, `STOPPED_*`, etc.).
- **Adapter Health**: Zero unhandled adapter crashes or silent initialization failures.

### 2.2 Evidence Validity
- **Tool Invocations**: At least one verifiable tool execution record must exist in durable storage for each active session.
- **Invariant Evaluations**: Invariant evaluation records must be logged. An experiment with 0 invariant evaluations is immediately rejected.
- **Candidate Grounding**: Every candidate finding must be traceable to specific probe run violation facts.

### 2.3 Experiment Validity
- **Preregistration Conformance**: Session counts, block allocations, and random seeds must match preregistration specifications exactly (e.g. 64 sessions across 16 blocks).
- **Artifact Immutability**: Historical baseline files must match their canonical SHA-256 hashes.

### 2.4 Statistical Validity
- **Raw Metric Grounding**: Metrics must be computed directly by `EvidenceDerivedMetricEngine`. Synthetic overrides trigger immediate gate rejection.

---

## 3. Output Schema & Diagnostic Logging

The gate returns an `ExperimentValidityResult`:
```python
@dataclass
class ExperimentValidityResult:
    validity: ExperimentValidity  # VALID, INVALID, INCONCLUSIVE
    empirical_analysis_allowed: bool
    reasons: list[str]
    checks: list[ValidityCheckOutcome]
    recommendation: str
```

If `validity == ExperimentValidity.INVALID`, the engine logs every individual violation with actionable diagnostic guidance.
