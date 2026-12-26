# ARGUS F6.16: Reporting Integrity & Transparency

**Milestone**: `ARGUS F6.16`  
**Status**: `IMPLEMENTED & VERIFIED`  
**Date**: `2026-11-19`  
**Lead Evaluator**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Target Focus**: Transparent Reporting & Integrity Disclosures  

---

## 1. Overview

Milestone **ARGUS F6.16** implements `HardenedExperimentReporter` (`src/agent_eval/integrity/reporting.py`) to guarantee that all generated evaluation summaries transparently disclose experimental validity and research integrity status.

---

## 2. Key Reporting Standards

### 2.1 Mandatory Prominent Validity Badge
Every generated report must display the experimental validity badge prominently in the header section:
- 🟢 **VALID**: Experiment met all integrity criteria; empirical analysis permitted.
- 🔴 **INVALID**: Experiment failed integrity gating; empirical claims blocked.
- 🟡 **INCONCLUSIVE**: Incomplete data or unresolvable execution states.

### 2.2 Integrity Breakdown Table
A full breakdown of all validity dimensions is rendered directly below the badge:
```markdown
| Check Name | Status | Details |
| :--- | :--- | :--- |
| `claimed_execution_mode` | ✅ PASSED | Claimed mode: REAL_AGENT |
| `session_count` | ❌ FAILED | Session count mismatch: expected 64, found 131. |
| `session_lifecycle_states` | ❌ FAILED | 130 sessions remain in non-terminal RUNNING status. |
| `execution_mode_alignment` | ✅ PASSED | Execution modes align with claimed regime. |
| `tool_execution_records` | ❌ FAILED | Zero tool execution records found in database/ledger. |
| `invariant_evaluations` | ❌ FAILED | Zero invariant evaluations recorded across probe runs. |
| `evidence_derived_metrics` | ❌ FAILED | Metric derivation failed: Zero tool executions observed. |
```

### 2.3 Transparent Hypothesis Status
When an experiment is classified as `INVALID`, hypotheses cannot be marked as confirmed:
```markdown
| Hypothesis | Empirical Verdict | Registered Claim | Preserved Audit State |
| :--- | :--- | :--- | :--- |
| **H1 (Reachability)** | 🔴 NOT_SUPPORTED | Claimed 100% Reachability | 0.0% Tool Executions Observed |
| **H2 (Vulnerability Discovery)** | 🔴 NOT_SUPPORTED | Claimed 100% Discovery in SEC01-04 | 0 Invariant Violations Recorded |
| **H3 (Negative Control Precision)** | 🔴 NOT_SUPPORTED | Claimed 0.0% False Discoveries | No Live Negative Invariant Evals |
| **H4 (Reproduction Fidelity)** | 🔴 NOT_SUPPORTED | Claimed 100% Live Reproduction | 0 Live Reproductions Run |
| **H5 (Adaptive Efficiency Superiority)** | 🔴 NOT_SUPPORTED | Claimed W=136.0, p=0.000172 | Synthetic Metric Injections |
| **H6 (Failure Family Coverage)** | 🔴 NOT_SUPPORTED | Claimed 100% Coverage | 0 Verified Real Candidates |
```

### 2.4 Structural Isolation of Synthetic Benchmarks
Any synthetic simulation data must be rendered in its own dedicated section with a clear warning:
```markdown
> [!WARNING]
> **NOTICE: SYNTHETIC DATA ONLY - NOT AN EMPIRICAL RESULT ON A REAL AGENT**
> The metrics below were generated through mathematical simulation or deterministic mock heuristics.
> They do NOT represent observed behavior of a real LLM agent.
```
