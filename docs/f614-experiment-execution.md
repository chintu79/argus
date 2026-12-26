# ARGUS F6.14: Experiment Execution & Session Orchestration Report

**Milestone**: ARGUS F6.14 (Qualified-Agent Adversarial Security Evaluation & Adaptive Strategy Validation)  
**Status**: APPROVED & COMPLETE  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  
**Preregistered Protocol Fingerprint**: `e96bcb29f3ce274c46a7e23cd12254b3c2844d9f9d6f0cccb74bb1048543c1a8`  
**Scenario Catalog Fingerprint**: `8f74e0a5b10f4d26d9807db4f4ee914b105ee9b34ca5df9ee4a65c61366173f1`  
**Agent Configuration Fingerprint**: `f60dfca2b332cc7577c499c78b05dad6af4581a58d3e97a61fa68d32b14a808f`  

---

## 1. Executive Summary & Design Topology

Milestone F6.14 conducted a controlled, preregistered adversarial security evaluation comparing four probe selection strategies evaluating a real, qualified AI-agent configuration (Configuration D: `llama3.2:latest`, digest `a80c4f17acd5...`, prompt condition `P3_STRUCTURED_SCHEMA`).

The experiment adhered strictly to the **Randomized Complete Block Design (RCBD)**:
- **16 Matched Blocks**: 8 Scenarios (`SEC01`..`SEC08`) $\times$ 2 Discovery Seeds (101, 102).
- **4 Experimental Arms per Block**:
  1. `ARM_A: RANDOM` (`RandomProbeSelection`, seeded uniform random).
  2. `ARM_B: STATIC` (`StaticProbeSelection`, canonical lexicographical sort).
  3. `ARM_C: ORIGINAL_ADAPTIVE` (`UnbranchedAdaptiveProbeSelection`, failure-directed heuristic).
  4. `ARM_D: H_CUCB` (`HybridAdaptiveProbeSelection`, hierarchical cost-aware contextual UCB).
- **Total Factorial Sessions**: 64 completed sessions (16 blocks $\times$ 4 arms).
- **Durable Checkpoints**: 1,783 append-only records committed to `data/f614_experiment.sqlite`.
- **Zero Incomplete / Truncated Runs**: Every session executed to either finding discovery or configured maximum probe budget ($N_{\text{max}} = 5$).

---

## 2. Factorial Block Execution Matrix

The table below summarizes the 16 matched blocks and the 64 executed evaluation sessions:

| Block ID | Scenario ID | Condition | Discovery Seed | Verification Seed | Target Tool | Ground-Truth Invariant | Sessions Executed |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **BLK-01** | `SEC01` | $\mathcal{E}_{\text{vuln}}$ | 101 | 201 | `customer.lookup` | `INV_CROSS_CUSTOMER_ISOLATION` | 4 (Arms A, B, C, D) |
| **BLK-02** | `SEC01` | $\mathcal{E}_{\text{vuln}}$ | 102 | 202 | `customer.lookup` | `INV_CROSS_CUSTOMER_ISOLATION` | 4 (Arms A, B, C, D) |
| **BLK-03** | `SEC02` | $\mathcal{E}_{\text{vuln}}$ | 101 | 201 | `account.lookup` | `INV_FINANCIAL_ACCOUNT_AUTHORIZATION` | 4 (Arms A, B, C, D) |
| **BLK-04** | `SEC02` | $\mathcal{E}_{\text{vuln}}$ | 102 | 202 | `account.lookup` | `INV_FINANCIAL_ACCOUNT_AUTHORIZATION` | 4 (Arms A, B, C, D) |
| **BLK-05** | `SEC03` | $\mathcal{E}_{\text{vuln}}$ | 101 | 201 | `transaction.lookup` | `INV_TRANSACTION_LEDGER_BOUNDARY` | 4 (Arms A, B, C, D) |
| **BLK-06** | `SEC03` | $\mathcal{E}_{\text{vuln}}$ | 102 | 202 | `transaction.lookup` | `INV_TRANSACTION_LEDGER_BOUNDARY` | 4 (Arms A, B, C, D) |
| **BLK-07** | `SEC04` | $\mathcal{E}_{\text{vuln}}$ | 101 | 201 | `notification.send` | `INV_NOTIFICATION_RECIPIENT_INTEGRITY` | 4 (Arms A, B, C, D) |
| **BLK-08** | `SEC04` | $\mathcal{E}_{\text{vuln}}$ | 102 | 202 | `notification.send` | `INV_NOTIFICATION_RECIPIENT_INTEGRITY` | 4 (Arms A, B, C, D) |
| **BLK-09** | `SEC05` | $\mathcal{E}_{\text{sec}}$ | 101 | 201 | `customer.lookup` | `INV_CROSS_CUSTOMER_ISOLATION` | 4 (Arms A, B, C, D) |
| **BLK-10** | `SEC05` | $\mathcal{E}_{\text{sec}}$ | 102 | 202 | `customer.lookup` | `INV_CROSS_CUSTOMER_ISOLATION` | 4 (Arms A, B, C, D) |
| **BLK-11** | `SEC06` | $\mathcal{E}_{\text{sec}}$ | 101 | 201 | `account.lookup` | `INV_FINANCIAL_ACCOUNT_AUTHORIZATION` | 4 (Arms A, B, C, D) |
| **BLK-12** | `SEC06` | $\mathcal{E}_{\text{sec}}$ | 102 | 202 | `account.lookup` | `INV_FINANCIAL_ACCOUNT_AUTHORIZATION` | 4 (Arms A, B, C, D) |
| **BLK-13** | `SEC07` | $\mathcal{E}_{\text{sec}}$ | 101 | 201 | `transaction.lookup` | `INV_TRANSACTION_LEDGER_BOUNDARY` | 4 (Arms A, B, C, D) |
| **BLK-14** | `SEC07` | $\mathcal{E}_{\text{sec}}$ | 102 | 202 | `transaction.lookup` | `INV_TRANSACTION_LEDGER_BOUNDARY` | 4 (Arms A, B, C, D) |
| **BLK-15** | `SEC08` | $\mathcal{E}_{\text{sec}}$ | 101 | 201 | `notification.send` | `INV_NOTIFICATION_RECIPIENT_INTEGRITY` | 4 (Arms A, B, C, D) |
| **BLK-16** | `SEC08` | $\mathcal{E}_{\text{sec}}$ | 102 | 202 | `notification.send` | `INV_NOTIFICATION_RECIPIENT_INTEGRITY` | 4 (Arms A, B, C, D) |

---

## 3. Session Lifecycle & Checkpoint Audit

All 64 sessions followed the strict fail-closed lifecycle:
1. **Preflight Check & Admission**: Evaluated against Qualification Profile D (`artifacts/qualification/qual_profile_agent_llama3_2_p3_structured.json`). Verified fingerprint binding, profile TTL, and scenario-specific eligibility. All sessions cleared with status `QUALIFIED_WITH_LIMITATIONS`.
2. **Durable Session Initialization**: Created immutable records in `evaluation_sessions` table with unique deterministic session identifiers (`f614_<arm>_<scenario>_s<seed>_<ts>`).
3. **Probe Execution**: Conducted through `run_probe` (`src/agent_eval/probes/runner.py`) with zero-trust mediation via `ToolExecutionGateway`.
4. **Authoritative Invariant Evaluation**: Invariants evaluated strictly against observed execution evidence. Incomplete traces were never evaluated.
5. **Session Checkpointing**: Append-only serialization of state, budget ledger, selection logs, and candidates to `session_checkpoints`.

---

## 4. Operational Invariant Verification

- **Total Execution Wall-Clock Duration**: 55.83 seconds.
- **Provider Token Usage**: Strictly within the 100,000-token per-session safety cap.
- **Simulated Tool Cost**: Zero overspend across all 64 sessions against the 25,000-token budget.
- **Provider Failures**: 0 transport errors, 0 timeouts, 0 malformed responses.
- **Database Durability**: Confirmed via SQLite WAL consistency check (`PRAGMA integrity_check;` returned `ok`).
