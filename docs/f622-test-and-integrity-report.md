# ARGUS F6.22: Test Execution & Integrity Verification Report

**Milestone**: `ARGUS F6.22`  
**Stage**: `Section 8 — Testing & Verification Requirements`  
**Date**: `2026-11-25`  

---

## 1. Summary of Test, Lint & Security Checks

| Suite / Check | Collected / Executed | Passed | Failed | Skipped | Warnings | Runtime |
|---|---:|---:|---:|---:|---:|---:|
| **F6.10 Agent Qualification** (`test_f610_agent_qualification.py`) | 22 | **22** | 0 | 0 | 0 | — |
| **F6.16 Experimental Integrity** (`test_f616_experimental_integrity.py`) | 22 | **22** | 0 | 0 | 0 | — |
| **F6.17 Adversarial Bypass** (`test_f617_integrity_bypass.py`) | 18 | **18** | 0 | 0 | 0 | — |
| **F6.18 Readiness Gate** (`test_f618_readiness_gate.py`) | 19 | **19** | 0 | 0 | 0 | — |
| **F6.20 Multi-Model Screening** (`test_f620_multi_model_screening.py`) | 4 | **4** | 0 | 0 | 0 | — |
| **F6.21 Groq Screening** (`test_f621_groq_screening.py`) | 5 | **5** | 0 | 0 | 0 | — |
| **F6.22 Stateful Adapter & Errors** (`test_f622_stateful_adapter_and_errors.py`) | 3 | **3** | 0 | 0 | 0 | — |
| **Combined F6.10 + F6.16–F6.22 Run** | **90** | **90** | **0** | **0** | **0** | **7.67s** |
| **Ruff Check** (`evaluator.py`, `groq_adapter.py`, `test_f622_stateful_adapter_and_errors.py`) | 3 files | **All checks passed** | 0 | — | — | < 1s |
| **Secret Scan & Historical Hashes** | All `artifacts/f622/*.json`, modified `src/`, 13 `EXPECTED_HASHES` | **PASS** | 0 | — | — | < 1s |
