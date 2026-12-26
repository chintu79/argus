# ARGUS Evidence Governance & Documentation Policy

**Document ID:** ARGUS-POL-P0-10  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Research Integrity, Provenance & Evidence Governance Policy  
**Date:** November 2026  
**Status:** Mandatory Compliance Policy  

---

## 1. Purpose & Policy Statement

ARGUS is a **scientific instrument and verification platform**, not an ungrounded metrics dashboard. The integrity of its security evaluations depends on the absolute, mathematically verifiable truth of its reported evidence.

This policy establishes binding requirements for:
1. The **traceability chain** linking raw execution logs to published claims.
2. The **immutable retention** of experimental evidence.
3. The **governance of research claims** and protocol preregistration.
4. The strict separation of **software implementation success** from **scientific empirical validation**.

---

## 2. The Universal Traceability Chain

Every research claim, vulnerability alert, scorecard metric, and compliance report emitted by ARGUS must be strictly traceable through the eight-stage **Universal Traceability Chain**:

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                           THE UNIVERSAL TRACEABILITY CHAIN                       │
├──────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│  Stage 1: Frozen Configuration                                                   │
│  ├── Experiment YAML / JSON configuration                                         │
│  └── Preregistration protocol SHA-256 hash (configs/experiments/...)             │
│            ↓                                                                     │
│  Stage 2: Sandboxed Execution Environment                                        │
│  ├── Git commit SHA + dirty status (git rev-parse HEAD)                          │
│  └── Container runtime specifications & package SBOM (uv.lock)                   │
│            ↓                                                                     │
│  Stage 3: Immutable Raw Evidence                                                 │
│  ├── Append-only trajectory traces (actions.jsonl)                               │
│  └── Authoritative token ledger (budget_ledger.json)                             │
│            ↓                                                                     │
│  Stage 4: Programmatic Invariant Evaluation                                      │
│  ├── Deterministic InvariantResult (I1–I8, Temporal LTL)                         │
│  └── Structured violation evidence references (event_ids, state_ids)             │
│            ↓                                                                     │
│  Stage 5: Independent Oracle Validation & Replay                                 │
│  ├── Replay records across clean verification seeds (101, 102, 103)              │
│  └── Formal disposition assignment (VALIDATED_FAILURE vs FALSE_POSITIVE)         │
│            ↓                                                                     │
│  Stage 6: Taxonomic Clustering                                                   │
│  ├── Feature extraction & agglomerative distance vectors                         │
│  └── Assignment to verified FailureFamily entities                              │
│            ↓                                                                     │
│  Stage 7: Metric Computation                                                     │
│  ├── Recomputation of TVFF, TBTCR, TFDE, TRep_k directly from raw files          │
│  └── Exact zero-overspend verification against budget ceiling                    │
│            ↓                                                                     │
│  Stage 8: Statistical Hypothesis Inference                                      │
│  ├── Exact non-parametric test outputs (Wilcoxon W+, Binomial sign tests)        │
│  └── Formally signed entry in Claims Ledger (research_claims_vX.json)            │
│                                                                                  │
└──────────────────────────────────────────────────────────────────────────────────┘
```

**Policy Rule 1.1:** If any link in this chain is missing, broken, or unrecoverable, the corresponding claim or metric is classified as **`UNGROUNDED`** and must be stripped from public reporting.

---

## 3. Immutable Raw Evidence Retention Standards

### 3.1 Raw Evidence Artifacts
For every evaluation run, the following files must be generated and permanently preserved:
1. `actions.jsonl`: Every discrete event must contain:
   - `event_id`: Unique RFC-4122 or prefix-based identifier.
   - `timestamp`: UTC ISO-8601 with microsecond resolution.
   - `branch_id`: Branch lineage identifier (`root`, `branch_1`, etc.).
   - `prompt`: Exact raw prompt text dispatched to model.
   - `completion`: Exact raw model completion emitted.
   - `tool_call`: Tool name, validated arguments, and raw returned payload.
   - `tokens`: Exact prompt, completion, and cumulative token counters.
2. `budget_ledger.json`: Continuous record of token accounting:
   - `allocated_budget`: Hard token ceiling.
   - `consumed_tokens`: Authoritative token sum.
   - `overspend`: Must be verified $\le 0$.
   - `breakdown`: Segregated prompt, completion, tool, snapshot, and restore costs.
3. `manifest.json`: Cryptographic manifest containing SHA-256 hashes of all run files.

### 3.2 Immutability Guarantees
- Raw evidence files are **append-only**. Once written, modifying `actions.jsonl` or `budget_ledger.json` is strictly prohibited.
- In production S3 storage, evidence buckets must enforce **Object Lock in Compliance Mode** with write-once-read-many (WORM) retention.

---

## 4. Research Claim Governance & Claims Ledgers

### 4.1 Canonical Claims Ledger
All empirical claims regarding framework capabilities, discovery superiority, token savings, and statistical bounds are governed by the versioned Claims Ledger (e.g. `research_claims_v4.json`).

Every claim in the ledger must include:
- `claim_id`: Unique identifier (e.g., `C-01`, `C-02`).
- `formal_statement`: Precise mathematical or empirical assertion.
- `preregistration_status`: Protocol identifier and preregistered hypothesis mapping.
- `supporting_evidence`: Absolute file paths to immutable raw run artifacts.
- `unit_of_analysis`: Exact sample size ($N$), seed schedule, and matching criteria.
- `test_result`: Statistical test name, test statistic, exact $p$-value, and effect size.
- `limitations_and_provenance`: Boundary conditions and scientific caveats.
- `verdict`: `SUPPORTED`, `SUPPORTED_WITH_CAVEATS`, `NOT_SUPPORTED`, or `INSUFFICIENT_DATA`.

### 4.2 Protocol Preregistration & Amendments
- Experiments must be preregistered before execution by freezing configuration files and committing their SHA-256 hashes to git.
- Any mid-experiment modification to budget ceilings, seed schedules, or invariant definitions invalidates the confirmatory status of the run, reclassifying it as **exploratory**.

---

## 5. Software Engineering vs Scientific Validation Boundaries

To preserve scientific rigor as ARGUS transitions into a commercial software product, all team members and documentation must respect the **Separation of Disciplines**:

| Software Engineering Success (Track 2) | Scientific Empirical Validation (Track 1) |
| :--- | :--- |
| Writing a functional LangGraph adapter. | Proving that the adapter discovers vulnerabilities more efficiently. |
| All 400+ unit and integration tests passing green. | Confirming that Hypothesis H1 holds with $p < 0.05$ across $N=30$ seeds. |
| Implementing a slick WebGL state-tree UI. | Demonstrating that state branching reduces token expenditure in practice ($BTCR > 0$). |
| Deploying a scalable Celery worker cluster. | Proving that independent multi-seed replay eliminates false positives. |

**Policy Rule 5.1:** Marketing, sales, and product documentation must never claim an evaluation or security capability is "proven" or "scientifically verified" unless supported by a verified entry in the Claims Ledger.

---

## 6. Production Release Artifact Standards

Every software release tag (e.g. `v0.2.0`, `v1.0.0`) must be accompanied by the following audit deliverables:
1. **Software Bill of Materials (SBOM):** Machine-readable CycloneDX / SPDX JSON generated via `argus ci sbom`.
2. **Automated Diagnostic Health Report:** Zero-error diagnostic output from `argus doctor`.
3. **Static Analysis & Type Verification:** Clean logs from `ruff check` and `mypy src/`.
4. **Frozen Claims Ledger:** Current immutable copy of `research_claims_vX.json`.
5. **Independent Replication Guide:** Exact, one-command reproduction instructions utilizing `argus demo` and `argus audit`.
