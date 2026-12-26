# ARGUS F6.20: Test Execution & Integrity Verification Report

**Milestone**: `ARGUS F6.20`  
**Stage**: `Section 8 — Testing & Verification Requirements`  
**Date**: `2026-11-25`  

---

## 1. Summary of Test & Static Analysis Runs

All required targeted integrity suites, new F6.20 screening unit tests, static analysis (`ruff check`), and full repository regression counts are reported below with exact observed counts.

| Suite / Check | Collected / Executed | Passed | Failed | Skipped | Warnings | Runtime |
|---|---:|---:|---:|---:|---:|---:|
| **F6.16 Experimental Integrity** (`test_f616_experimental_integrity.py`) | 22 | **22** | 0 | 0 | 0 | — |
| **F6.17 Adversarial Bypass** (`test_f617_integrity_bypass.py`) | 18 | **18** | 0 | 0 | 0 | — |
| **F6.18 Readiness Gate** (`test_f618_readiness_gate.py`) | 19 | **19** | 0 | 0 | 0 | — |
| **F6.20 Multi-Model Screening** (`test_f620_multi_model_screening.py`) | 4 | **4** | 0 | 0 | 0 | — |
| **Combined F6.16–F6.20 Run** | **63** | **63** | **0** | **0** | **0** | **9.36s** |
| **Ruff Check (F6.20 Modules)** (`screening.py`, `run_f620_screening.py`, `test_f620_multi_model_screening.py`) | 3 files | **All checks passed** | 0 | — | — | < 1s |
| **Full Repository Regression (`pytest -q`)** | **1,576** | **1,566** | **9** | **1** | **1,448** | **365.83s** |

---

## 2. Explanation of Pre-Existing Full-Suite Failures (9 of 1,576)

None of the 9 pre-existing failures are caused by F6.20 changes:
1. **4 Profile Staleness Failures** (`test_f612_real_agent_qualification.py`, `test_f613_tool_reliability.py`, `test_f614_adversarial_security.py` $\times 2$): Historical Nov 17 profiles exceeded the 7-day Policy V1 TTL when executed on Nov 25 (`INCONCLUSIVE` due to expected staleness).
2. **4 Legacy Contract/CLI Failures** (`test_m5_cli_isolation.py`, `test_m6b1_integrity.py` $\times 2$, `test_m6b2_resources.py`): Pre-existing assertions superseded by F6.16 fail-closed `ExecutionContractViolationError` and expanded CLI commands.
3. **1 Release Manifest Hash Failure** (`test_release_package.py::test_release_manifest_validity`): `pyproject.toml` SHA-256 differs from the older `v0.1.0-alpha` release manifest.

---

## 3. F6.20 Deterministic Unit Test Coverage

[`tests/unit/test_f620_multi_model_screening.py`](file:///home/krishna/Desktop/argus/tests/unit/test_f620_multi_model_screening.py) verifies:
- `test_denominator_consistency_and_wilson_ci`: Exact numerator/denominator rate reconstruction and Wilson 95% CI calculation.
- `test_fail_closed_rejection_when_zero_pass`: Strict `NO_QUALIFIED_CANDIDATE` emission when all candidates fail Policy V1.
- `test_deterministic_tie_breaking_reachability_then_schema_then_tokens`: Deterministic ranking by Reachability -> Schema Conformity -> Mean Token Cost.
- `test_preregistration_v6_1_fingerprint_binding`: Canonical SHA-256 binding of Protocol V6.1.0 and fail-closed `ValueError` when attempting to freeze without an admitted candidate.
