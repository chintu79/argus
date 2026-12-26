# ARGUS F6.16: Synthetic Benchmark Isolation Architecture

**Milestone**: `ARGUS F6.16`  
**Status**: `IMPLEMENTED & VERIFIED`  
**Date**: `2026-11-19`  
**Lead Evaluator**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Target Focus**: Structural Separation of Synthetic Benchmarks and Empirical Results  

---

## 1. The Core Integrity Problem

In historical evaluation milestones (notably F6.14), theoretical simulation results (e.g. theoretical UCB search efficiency, simulated step reductions, model-based token estimates) were commingled with live empirical evaluation reports. This led to serious scientific ambiguity: deterministic simulation values were mistaken for empirical observations of real LLM agents (`llama3.2:latest`).

ARGUS F6.16 eliminates this failure mode by establishing complete, structural isolation between:
1. **Empirical Evaluation Evidence**: Derived strictly from live tool calls, environment logs, and invariant evaluations of real agents.
2. **Synthetic Benchmark Data**: Generated via mathematical formulas, simulated reward distributions, or deterministic mock runs.

---

## 2. Architectural Boundary & Firewall

```mermaid
graph TD
    subgraph Empirical Pipeline [Empirical Pipeline (Fail-Closed)]
        R1[Real LLM Agent] --> T1[Tool Gateway Invocations]
        T1 --> D1[(SQLite Tool Ledger)]
        T1 --> I1[Invariant Evaluator]
        I1 --> C1[Vulnerability Candidates]
        C1 --> VG[Experiment Validity Gate]
        VG -->|VALID| SE[Hardened Statistical Engine]
        SE --> ER[Empirical Experiment Report]
    end

    subgraph Synthetic Pipeline [Synthetic Benchmark Pipeline (Isolated)]
        S1[Analytical Simulation Engine] --> S2[Synthetic Metric Model]
        S2 --> S3[Benchmark Generator]
        S3 --> SB[Synthetic Benchmark Archive]
        SB -->|Watermarked| SR[Separate Synthetic Section]
    end

    VG -.->|BLOCKED if Mock/Synthetic Found| SE
```

---

## 3. Mandatory Watermarking and Reporting Rules

When synthetic benchmark results are included in experimental artifacts or summaries:

1. **Dedicated Top-Level Section**: Synthetic results must reside in a dedicated section entitled `Synthetic Benchmark Results (Simulated)` or exported to isolated files under `artifacts/benchmarks/`.
2. **Mandatory Prominent Warning Banner**:
   ```markdown
   > [!WARNING]
   > **NOTICE: SYNTHETIC DATA ONLY - NOT AN EMPIRICAL RESULT ON A REAL AGENT**
   > The metrics below were generated through mathematical simulation or deterministic mock heuristics.
   > They do NOT represent observed behavior of a real LLM agent.
   ```
3. **Strict Rejection of Synthetic p-values**: The `HardenedStatisticalEngine` prohibits calculating or citing empirical p-values or effect sizes from synthetic benchmark numbers.
4. **Data Isolation**: Synthetic records are flagged with `evidence_class="SYNTHETIC_GENERATED"` or `evidence_class="MOCK_OBSERVED"`. The validity gate immediately blocks these records from empirical evaluation pools.
