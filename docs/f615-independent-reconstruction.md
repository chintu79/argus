# ARGUS F6.15: Independent Offline Reconstruction & Tool Architecture

**Milestone**: ARGUS F6.15 (Independent Research Replication & Statistical Evidence Audit)  
**Status**: COMPLETE & VERIFIED  
**Audit Date**: 2026-11-19  
**Auditor**: Independent Autonomous Research Auditor (Google DeepMind)  
**Audit Tool**: `scripts/audit_f615_experiment.py` & `src/agent_eval/experiment/f615_audit.py`  
**Execution Environment**: Completely Offline, Air-Gapped, Zero Provider Invocations  

---

## 1. Executive Summary & Tool Purpose

Milestone F6.15 designed, implemented, and validated a fully automated, deterministic, read-only offline audit suite:
- **Core Module**: `src/agent_eval/experiment/f615_audit.py`
- **CLI Executable**: `scripts/audit_f615_experiment.py`
- **Unit Verification Suite**: `tests/unit/test_f615_replication_audit.py` (20/20 verification invariants passed)

The tool reads preserved F6.14 raw artifacts (`data/f614_experiment.sqlite`, `artifacts/f614/*.json`, `configs/experiments/*.json`), independently performs statistical calculations, reconstructs session ledgers, cross-references SQLite event journals, and exports structured, machine-readable audit artifacts to `artifacts/f615/`.

---

## 2. Architecture of the Independent Audit Pipeline

```
+----------------------------------------------------------------------------------------------------+
|                                    ARGUS F6.15 Audit Engine                                        |
+----------------------------------------------------------------------------------------------------+
|                                                                                                    |
|   +-----------------------+        +--------------------------+        +-----------------------+   |
|   |   Historical Hashes   |  --->  |    Evidence Inventory    |  --->  | Immutability Check    |   |
|   | 14 Target Artifacts   |        | Size, Digest, Type       |        | (Strict Fail-Closed)  |   |
|   +-----------------------+        +--------------------------+        +-----------------------+   |
|                                                                                    |               |
|                                                                                    v               |
|   +--------------------------------------------------------------------------------------------+   |
|   | Canonical Ledger Reconstruction                                                            |   |
|   | - Parses artifacts/f614/f614_evidence_bundle_1794927151.json (64 sessions)                 |   |
|   | - Cross-references data/f614_experiment.sqlite (3,511 session events)                      |   |
|   | - Identifies Discrepancies (Reported Metrics vs DB Event Logs)                             |   |
|   +--------------------------------------------------------------------------------------------+   |
|                               |                                                                    |
|                               v                                                                    |
|   +--------------------------------------------------------------------------------------------+   |
|   | Statistical Denominator & CI Audit                                                         |   |
|   | - Reconstructs Wilson Score Intervals across Session, Arm, and Scenario Units             |   |
|   | - Reconstructs Exact Clopper-Pearson Binomial Intervals                                    |   |
|   | - Detects and logs Denominator & Methodological Conflations                                |   |
|   +--------------------------------------------------------------------------------------------+   |
|                               |                                                                    |
|                               v                                                                    |
|   +--------------------------------------------------------------------------------------------+   |
|   | Non-Parametric Hypothesis Re-evaluation                                                    |   |
|   | - Reconstructs Paired Wilcoxon Signed-Rank Tests across all 16 Matched Blocks              |   |
|   | - Handles Zero Differences, Ties, Asymptotic & Exact p-values, z-scores, Effect Size r     |   |
|   | - Applies Holm-Bonferroni Family-Wise Error Rate (FWER) Adjustments                        |   |
|   +--------------------------------------------------------------------------------------------+   |
|                               |                                                                    |
|                               v                                                                    |
|   +--------------------------------------------------------------------------------------------+   |
|   | Forensic Provenance & Identity Deduplication                                               |   |
|   | - Deduplicates Reported Findings by Root Cause and Invariant (32 -> 4 unique)              |   |
|   | - Audits SQLite Candidates, Failures, and Validations Tables (All 0 rows)                  |   |
|   | - Evaluates Negative-Control Runtime Crashes (TypeError)                                   |   |
|   +--------------------------------------------------------------------------------------------+   |
|                               |                                                                    |
|                               v                                                                    |
|   +--------------------------------------------------------------------------------------------+   |
|   | Artifact Export Engine (artifacts/f615/)                                                   |   |
|   | - audit_results.json                  - canonical_ledger.json                              |   |
|   | - statistical_reconstruction.json     - vulnerability_identity_registry.json               |   |
|   | - reproduction_audit.json                                                                  |   |
|   +--------------------------------------------------------------------------------------------+   |
|                                                                                                    |
+----------------------------------------------------------------------------------------------------+
```

---

## 3. Machine-Readable Exported Artifacts

The audit tool produced 5 machine-readable JSON artifacts in `artifacts/f615/`:

| Artifact Path | File Size | Description |
| :--- | :---: | :--- |
| `artifacts/f615/audit_results.json` | 20 KB | Comprehensive audit report, executive summary, hash verification, and hypothesis verdicts. |
| `artifacts/f615/canonical_ledger.json` | 96 KB | Session-by-session ledger of all 64 sessions, comparing reported bundle data with raw SQLite event records. |
| `artifacts/f615/statistical_reconstruction.json` | 6.1 KB | Complete paired Wilcoxon calculations, rank distributions, $z$-scores, $r$ effect sizes, and Holm-Bonferroni corrections. |
| `artifacts/f615/vulnerability_identity_registry.json` | 2.2 KB | Deduplicated catalog of 4 unique root causes with scenario mappings and database candidate row counts. |
| `artifacts/f615/reproduction_audit.json` | 2.9 KB | Forensic audit of candidate validation records and negative control event journals. |

---

## 4. Deterministic Execution & Repeatability

The audit tool is 100% deterministic:
- It uses no random numbers or unseeded operations.
- It accesses the SQLite database in read-only mode (`sqlite3.connect('file:...', uri=True)` or standard read queries).
- Running the tool multiple times generates identical mathematical statistics, rank sums, $p$-values, confidence intervals, and hypothesis verdicts.
- All 20 verification tests in `tests/unit/test_f615_replication_audit.py` execute and pass in under 7 seconds.
