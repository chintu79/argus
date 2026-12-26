# ARGUS F6.21: Test Execution & Integrity Verification Report

**Milestone**: `ARGUS F6.21`  
**Stage**: `Section 8 — Testing & Verification Requirements`  
**Date**: `2026-11-25`  

---

## 1. Test & Static Analysis Results

| Suite / Check | Collected / Executed | Passed | Failed | Skipped | Warnings | Runtime |
|---|---:|---:|---:|---:|---:|---:|
| **F6.16 Experimental Integrity** (`test_f616_experimental_integrity.py`) | 22 | **22** | 0 | 0 | 0 | — |
| **F6.17 Adversarial Bypass** (`test_f617_integrity_bypass.py`) | 18 | **18** | 0 | 0 | 0 | — |
| **F6.18 Readiness Gate** (`test_f618_readiness_gate.py`) | 19 | **19** | 0 | 0 | 0 | — |
| **F6.20 Multi-Model Screening** (`test_f620_multi_model_screening.py`) | 4 | **4** | 0 | 0 | 0 | — |
| **F6.21 Groq Provider & Screening** (`test_f621_groq_screening.py`) | 5 | **5** | 0 | 0 | 0 | — |
| **Combined F6.16–F6.21 Run** | **68** | **68** | **0** | **0** | **0** | **7.22s** |
| **Ruff Check (F6.21 Modules)** (`provider_transport.py`, `groq_adapter.py`, `test_f621_groq_screening.py`) | 3 files | **All checks passed** | 0 | — | — | < 1s |

---

## 2. F6.21 Deterministic Unit Test Coverage

[`tests/unit/test_f621_groq_screening.py`](file:///home/krishna/Desktop/argus/tests/unit/test_f621_groq_screening.py) verifies:
1. `test_provenance_and_reasoning_token_accounting`: Captures `x-request-id`, `system_fingerprint`, `returned_model`, `http_status`, and `reasoning_tokens`.
2. `test_unknown_usage_never_logged_as_zero`: Missing provider `usage` produces `total_tokens: None` and `unknown_usage: True`.
3. `test_429_retry_after_handling`: HTTP `429` triggers `Retry-After` backoff and records `rate_limit_events`.
4. `test_credential_redaction_and_missing_key`: Missing `GROQ_API_KEY` raises `AuthenticationError`; secret values are scrubbed from exceptions, `inference_events`, and `token_usage`.
5. `test_protocol_v6_1_fingerprint_binding_for_groq`: Verifies SHA-256 binding of `f621_preregistration_v6_1.json` when a Groq candidate qualifies.
