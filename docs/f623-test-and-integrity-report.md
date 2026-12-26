# ARGUS F6.23: Test Execution & Integrity Verification Report

**Milestone**: `ARGUS F6.23`  
**Stage**: `Section 8 — Testing & Verification Requirements`  
**Date**: `2026-11-25`  

---

## 1. Summary of Test, Lint & Security Checks

All counts below are exact and arithmetically consistent ($19 + 22 + 18 + 19 + 4 + 5 + 3 + 5 = 95$):

| Suite / Check | Collected | Executed | Passed | Failed | Skipped | Errors | Warnings | Runtime |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `tests/unit/test_f610_agent_qualification.py` | 19 | 19 | **19** | 0 | 0 | 0 | 0 | — |
| `tests/unit/test_f616_experimental_integrity.py` | 22 | 22 | **22** | 0 | 0 | 0 | 0 | — |
| `tests/security/test_f617_integrity_bypass.py` | 18 | 18 | **18** | 0 | 0 | 0 | 0 | — |
| `tests/unit/test_f618_readiness_gate.py` | 19 | 19 | **19** | 0 | 0 | 0 | 0 | — |
| `tests/unit/test_f620_multi_model_screening.py` | 4 | 4 | **4** | 0 | 0 | 0 | 0 | — |
| `tests/unit/test_f621_groq_screening.py` | 5 | 5 | **5** | 0 | 0 | 0 | 0 | — |
| `tests/unit/test_f622_stateful_adapter_and_errors.py` | 3 | 3 | **3** | 0 | 0 | 0 | 0 | — |
| `tests/unit/test_f623_termination_contract.py` | 5 | 5 | **5** | 0 | 0 | 0 | 0 | — |
| **Combined F6.10 + F6.16–F6.23 Run** | **95** | **95** | **95** | **0** | **0** | **0** | **0** | **7.60s** |
| **Ruff Check** (`ablation.py`, `evaluator.py`, `groq_adapter.py`, `test_f623_termination_contract.py`) | 4 files | 4 files | **All checks passed** | 0 | — | — | — | < 1s |
| **Secret Scan & Historical Hashes** | All `artifacts/f623/*.json`, modified `src/`, 13 `EXPECTED_HASHES` | — | **PASS** | 0 | — | — | — | < 1s |
