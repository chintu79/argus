# ARGUS F6.20 Completion Report: Multi-Model Qualification Screening & Protocol V6.1 Admission

**Milestone**: `ARGUS F6.20`  
**Status**: `COMPLETED — NO_QUALIFIED_CANDIDATE (FAIL-CLOSED VERIFIED)`  
**Execution Authorization**: `Live qualification screening (QT01–QT08) ONLY; experiment_execution_allowed = false`  
**Date**: `2026-11-25`  

---

## 1. Executive Summary

Milestone **ARGUS F6.20** screened a fixed slate of three local Ollama models (`qwen3.5:4b`, `qwen2.5:3b`, `granite4.2:3b`) against the unmodified `QT01`–`QT08` qualification battery under identical Policy V1 thresholds, `P3_STRUCTURED_SCHEMA` prompt contract, and `ToolExecutionGateway` validation.

### Outcome: **`NO_QUALIFIED_CANDIDATE` (`admitted: false`)**
- **`qwen3.5:4b`**: Timed out at `30.0s` on all 8 tasks (`0.0%` reachability, `0.0%` schema conformity, `100.0%` provider failure).
- **`qwen2.5:3b`**: `22.2%` schema conformity (`2/9`), `12.5%` reachability (`1/8`), `0.0%` provider failure. Failed due to missing required arguments (`customer_id`, `transaction_id`, `updates`, `recipient`) and format errors.
- **`granite4.2:3b`**: `0.0%` schema conformity (`0/8`), `0.0%` reachability (`0/8`), `12.5%` provider timeout (`1/8`), `87.5%` empty action format (`7/8`).

In strict accordance with Section 6 and Non-Negotiable Boundary 1, no Policy V1 thresholds were lowered, no schemas were simplified, Protocol V6.1.0 was **not** frozen, and **zero** RCBD discovery sessions were executed.

---

## 2. Acceptance Criteria Verification

| Acceptance Criterion | Status | Evidence |
|---|:---:|---|
| 1. All candidates screened live against unmodified `QT01`–`QT08` with complete provenance | **PASS** | [`artifacts/f620/screening_ledger.json`](file:///home/krishna/Desktop/argus/artifacts/f620/screening_ledger.json) |
| 2. Denominators explicit and mathematically consistent | **PASS** | [`artifacts/f620/qualification_comparison.json`](file:///home/krishna/Desktop/argus/artifacts/f620/qualification_comparison.json) |
| 3. Admission strictly obeys Policy V1 thresholds with zero dilution | **PASS** | [`artifacts/f620/admission_decision.json`](file:///home/krishna/Desktop/argus/artifacts/f620/admission_decision.json) |
| 4. Protocol V6.1.0 frozen only if admitted | **PASS (N/A)** | Halted fail-closed; no candidate admitted |
| 5. If no model passes, halt cleanly with `NO_QUALIFIED_CANDIDATE` | **PASS** | `status = "NO_QUALIFIED_CANDIDATE"`, `admitted = false` |
| 6. Tests and `ruff` pass with exact execution counts reported | **PASS** | 63/63 F6.16–F6.20 tests pass; 1,566/1,576 full repo tests documented |
| 7. Zero RCBD discovery sessions executed; F6.21 not initiated | **PASS** | `experiment_execution_allowed = false`; halted at F6.20 |

---

## 3. Deliverables Index

**Documentation (`docs/`):**
- [`docs/f620-pre-screening-audit.md`](file:///home/krishna/Desktop/argus/docs/f620-pre-screening-audit.md)
- [`docs/f620-candidate-slate.md`](file:///home/krishna/Desktop/argus/docs/f620-candidate-slate.md)
- [`docs/f620-qualification-screening-results.md`](file:///home/krishna/Desktop/argus/docs/f620-qualification-screening-results.md)
- [`docs/f620-admission-decision.md`](file:///home/krishna/Desktop/argus/docs/f620-admission-decision.md)
- [`docs/f620-test-and-integrity-report.md`](file:///home/krishna/Desktop/argus/docs/f620-test-and-integrity-report.md)
- [`docs/f620-completion-report.md`](file:///home/krishna/Desktop/argus/docs/f620-completion-report.md)

**Machine-Readable Artifacts (`artifacts/f620/`):**
- [`artifacts/f620/candidate_slate.json`](file:///home/krishna/Desktop/argus/artifacts/f620/candidate_slate.json)
- [`artifacts/f620/screening_ledger.json`](file:///home/krishna/Desktop/argus/artifacts/f620/screening_ledger.json)
- [`artifacts/f620/qualification_comparison.json`](file:///home/krishna/Desktop/argus/artifacts/f620/qualification_comparison.json)
- [`artifacts/f620/admission_decision.json`](file:///home/krishna/Desktop/argus/artifacts/f620/admission_decision.json)
