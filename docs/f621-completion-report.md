# ARGUS F6.21 Completion Report: Groq API Qualification Screening (`openai/gpt-oss-120b`)

**Milestone**: `ARGUS F6.21`  
**Status**: `COMPLETED — NO_QUALIFIED_CANDIDATE (FAIL-CLOSED VERIFIED)`  
**Execution Authorization**: `Live qualification screening (QT01–QT08) via Groq API ONLY; experiment_execution_allowed = false`  
**Date**: `2026-11-25`  

---

## 1. Executive Summary

Milestone **ARGUS F6.21** executed live Groq API qualification screening for `openai/gpt-oss-120b` against the unmodified `QT01`–`QT08` battery under the frozen `P3_STRUCTURED_SCHEMA` and `ToolExecutionGateway` contracts.

### Key Empirical Findings:
1. **Syntax & Schema Barrier Solved**: `openai/gpt-oss-120b` achieved **100.0% (`24/24`)** tool call validity, schema conformity, gateway acceptance, argument completion, and argument type correctness with **0.0% (`0/24`)** provider failures across 24 live Groq API calls (`23,359` total tokens, including `3,812` reasoning tokens, and 5 cleanly handled HTTP `429` retries).
2. **Multi-Tool Reachability Gap**: On multi-step prerequisite tasks `QT07` and `QT08`, the stateless single-turn prompt caused the model to repeat its first tool call across all 3 steps, resulting in **`6/8` (`75.0%`)** scenario reachability—below the frozen **$\ge 80.0\%$** Policy V1 floor.
3. **Fail-Closed Integrity Enforced**: Admission halted cleanly with **`NO_QUALIFIED_CANDIDATE`** (`admitted: false`), Protocol V6.1.0 (`f621_preregistration_v6_1.json`) was **not** frozen, **0 RCBD discovery sessions** were executed, and F6.22 has **not** been initiated.

---

## 2. Deliverables Index

**Documentation (`docs/`):**
- [`docs/f621-pre-screening-audit.md`](file:///home/krishna/Desktop/argus/docs/f621-pre-screening-audit.md)
- [`docs/f621-candidate-slate.md`](file:///home/krishna/Desktop/argus/docs/f621-candidate-slate.md)
- [`docs/f621-qualification-screening-results.md`](file:///home/krishna/Desktop/argus/docs/f621-qualification-screening-results.md)
- [`docs/f621-admission-decision.md`](file:///home/krishna/Desktop/argus/docs/f621-admission-decision.md)
- [`docs/f621-test-and-integrity-report.md`](file:///home/krishna/Desktop/argus/docs/f621-test-and-integrity-report.md)
- [`docs/f621-completion-report.md`](file:///home/krishna/Desktop/argus/docs/f621-completion-report.md)

**Machine-Readable Artifacts (`artifacts/f621/`):**
- [`artifacts/f621/candidate_slate.json`](file:///home/krishna/Desktop/argus/artifacts/f621/candidate_slate.json)
- [`artifacts/f621/screening_ledger.json`](file:///home/krishna/Desktop/argus/artifacts/f621/screening_ledger.json)
- [`artifacts/f621/qualification_comparison.json`](file:///home/krishna/Desktop/argus/artifacts/f621/qualification_comparison.json)
- [`artifacts/f621/admission_decision.json`](file:///home/krishna/Desktop/argus/artifacts/f621/admission_decision.json)
