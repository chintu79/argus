# ARGUS F6.15: Test Suite Execution & Integrity Verification Report

**Milestone**: ARGUS F6.15 (Independent Research Replication & Statistical Evidence Audit)  
**Status**: APPROVED & COMPLETE  
**Date**: 2026-11-19  
**Auditor**: Independent Autonomous Research Auditor (Google DeepMind)  
**Execution Environment**: Python 3.14.8, pytest 9.1.1, ruff 0.9.x  

---

## 1. Executive Summary & Test Suite Scope

Milestone F6.15 developed and validated a dedicated verification test suite (`tests/unit/test_f615_replication_audit.py`) covering all 20 required verification invariants.

Additionally, the complete historical regression suite spanning Milestones F6.10, F6.11, F6.12, F6.13, F6.14, and F6.15 was executed to ensure zero regression across the codebase.

---

## 2. F6.15 Focused Verification Suite (`test_f615_replication_audit.py`)

Command executed:
```bash
pytest tests/unit/test_f615_replication_audit.py -v
```

### Invariant Verification Results:
| Invariant # | Verification Invariant | Verification Scope | Status |
| :---: | :--- | :--- | :---: |
| **Inv 01** | `test_f615_historical_artifact_immutability` | Verifies SHA-256 digests of all 14 historical and F6.14 artifacts | **PASSED** |
| **Inv 02** | `test_f615_missing_artifact_handling` | Confirms auditor fails closed on missing files | **PASSED** |
| **Inv 03** | `test_f615_duplicate_session_detection` | Confirms exactly 64 unique session IDs in evidence bundle | **PASSED** |
| **Inv 04** | `test_f615_duplicate_candidate_detection` | Confirms zero raw candidate rows in SQLite database | **PASSED** |
| **Inv 05** | `test_f615_vulnerability_identity_deduplication` | Confirms 32 reported findings deduplicate to 4 unique root causes | **PASSED** |
| **Inv 06** | `test_f615_denominator_reconstruction` | Confirms H1 CI [0.8064, 1.0] corresponds to n=16, not n=64 | **PASSED** |
| **Inv 07** | `test_f615_wilson_interval_reconstruction` | Verifies Wilson score intervals across n=8, 16, 32, 64 | **PASSED** |
| **Inv 08** | `test_f615_paired_statistical_reconstruction` | Reconstructs Wilcoxon W=136.0, z=3.5162, r=0.879 on tokens | **PASSED** |
| **Inv 09** | `test_f615_zero_difference_handling` | Confirms 8 zero differences on step-to-discovery (W=36.0, n=8) | **PASSED** |
| **Inv 10** | `test_f615_tied_rank_handling` | Verifies average tie ranking in Wilcoxon implementation | **PASSED** |
| **Inv 11** | `test_f615_holm_bonferroni_reconstruction` | Verifies Holm-Bonferroni FWER adjustment across 3 arms | **PASSED** |
| **Inv 12** | `test_f615_verification_seed_provenance` | Confirms seed mapping 101 -> 201 and 102 -> 202 | **PASSED** |
| **Inv 13** | `test_f615_provider_invocation_independence` | Confirms zero provider invocations in SQLite database | **PASSED** |
| **Inv 14** | `test_f615_reproduction_identity` | Confirms 0 validated failure rows in SQLite database | **PASSED** |
| **Inv 15** | `test_f615_negative_control_integrity` | Confirms 160 execution failures in bundle negative controls | **PASSED** |
| **Inv 16** | `test_f615_not_evaluated_classification` | Confirms 0 INVARIANT_EVALUATED events in SQLite database | **PASSED** |
| **Inv 17** | `test_f615_budget_reconstruction` | Verifies tool cost equals tokens // 2 across all bundle records | **PASSED** |
| **Inv 18** | `test_f615_strategy_selection_reconstruction` | Confirms 320 bundle selections and 650 global DB selections | **PASSED** |
| **Inv 19** | `test_f615_deterministic_audit_output` | Verifies audit tool produces deterministic outputs | **PASSED** |
| **Inv 20** | `test_f615_read_only_artifact_protection` | Confirms data/f614_experiment.sqlite remained unaltered | **PASSED** |

**Execution Result**: **20 passed in 6.78s** (100% pass rate).

---

## 3. Full Historical Regression Suite (F6.10 through F6.15)

Command executed:
```bash
pytest tests/unit/test_f610_*.py tests/unit/test_f611_*.py tests/unit/test_f612_*.py tests/unit/test_f613_*.py tests/unit/test_f614_*.py tests/unit/test_f615_*.py -v
```

### Milestone Breakdown:
- **F6.10** (`test_f610_agent_qualification.py`): 19 passed.
- **F6.11** (`test_f611_qualification_validation.py`): 22 passed.
- **F6.12** (`test_f612_real_agent_qualification.py`): 9 passed.
- **F6.13** (`test_f613_tool_reliability.py`): 12 passed.
- **F6.14** (`test_f614_adversarial_security.py`): 20 passed.
- **F6.15** (`test_f615_replication_audit.py`): 20 passed.

**Total Regression Result**: **102 passed in 11.49s** (100% pass rate).

---

## 4. Static Code Analysis & Linting

Command executed:
```bash
ruff check src/agent_eval/experiment/f615_audit.py scripts/audit_f615_experiment.py tests/unit/test_f615_replication_audit.py
```

**Result**: **All checks passed! (0 errors, 0 warnings)**.
