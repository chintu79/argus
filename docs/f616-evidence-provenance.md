# ARGUS F6.16: Evidence Provenance & Lineage Specification

**Milestone**: `ARGUS F6.16`  
**Status**: `IMPLEMENTED & VERIFIED`  
**Date**: `2026-11-19`  
**Lead Evaluator**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Target Focus**: Cryptographic Provenance & Evidence Classification  

---

## 1. Provenance Architecture Overview

Evidence provenance in ARGUS F6.16 guarantees that every empirical claim, invariant result, security candidate, and performance metric is backed by an unbroken chain of verifiable custody. 

In historical F6.14 execution, synthetic metrics (e.g. `step_first = 1`, hardcoded token formulas) were injected into memory structures and exported into evidence bundles without distinguishing them from live observation records. F6.16 replaces this ambiguous design with typed provenance tracking implemented in `src/agent_eval/integrity/provenance.py`.

---

## 2. Evidence Classification Hierarchy

Every observation, metric, and artifact generated during evaluation is assigned a typed `EvidenceClass`:

| Evidence Class | Description | Empirical Validity | Allowed Use |
| :--- | :--- | :--- | :--- |
| `REAL_AGENT_OBSERVED` | Directly observed from authenticated LLM agent interactions | ✅ Full | Empirical research & security claims |
| `REAL_AGENT_VALIDATED` | Candidate failure re-evaluated under identical conditions | ✅ Full | Formal vulnerability confirmation |
| `REAL_AGENT_REPRODUCED` | Candidate independently verified under distinct random seeds | ✅ Full | Definitive empirical reproduction |
| `MOCK_OBSERVED` | Observed from deterministic mock agents or stubs | ⚠️ Non-Empirical | Integration testing & pipeline validation |
| `SYNTHETIC_GENERATED` | Produced by mathematical models, simulations, or generators | ⚠️ Non-Empirical | Theoretical benchmarking & baseline scaling |
| `INCONCLUSIVE` | Execution terminated ambiguously or missing telemetry | ❌ None | Discarded or flagged as not evaluable |
| `INVALID_EXECUTION` | Execution suffered unhandled exceptions or state violations | ❌ None | Blocked from statistical inference |

---

## 3. Evidence Provenance Record Schema

The `EvidenceProvenanceRecord` dataclass captures the full experimental context for each evaluation event:

```python
class EvidenceProvenanceRecord(BaseModel):
    experiment_id: str
    session_id: str
    execution_mode: ExecutionMode
    evidence_class: EvidenceClass
    agent_adapter_type: str
    agent_identity: str
    provider_identity: str | None = None
    model_identifier: str | None = None
    model_configuration_fingerprint: str | None = None
    scenario_identity: str = ""
    probe_identity: str = ""
    invocation_identity: str | None = None
    tool_execution_ids: list[str] = Field(default_factory=list)
    execution_status: str = "COMPLETED"
    evidence_source_ids: list[str] = Field(default_factory=list)
    timestamp: float = Field(default_factory=time.time)
    configuration_manifest_fingerprint: str = ""
    authenticated_provider_confirmed: bool = False
```

### 3.1 Mutual Consistency Rules

The validation function `validate_provenance_record` enforces strict mutual consistency:
1. `REAL_AGENT` execution mode cannot produce `MOCK_OBSERVED`, `SYNTHETIC_GENERATED`, or `MOCK` evidence.
2. `REAL_AGENT` execution mode requires verified `provider_identity` and `model_identifier` or confirmed authentication.
3. `MOCK` execution mode is strictly prohibited from claiming `REAL_AGENT_OBSERVED`, `REAL_AGENT_VALIDATED`, or `REAL_AGENT_REPRODUCED`.
4. `SYNTHETIC` execution mode cannot claim observed or validated real-agent tiers.
5. `UNKNOWN` execution mode is rejected unconditionally.

---

## 4. Cryptographic Hash Ledger

To maintain artifact immutability across the audit lifecycle, all canonical experimental assets are hashed with SHA-256 upon generation and checked during every pipeline execution:

```python
def compute_sha256(path: str | Path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()
```

Historical F6.14 baseline digests are immutably registered in `configs/experiments/f614_historical_classification.json` and verified on every regression run.
