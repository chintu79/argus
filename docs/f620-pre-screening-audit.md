# ARGUS F6.20: Pre-Screening Integrity & F6.19 Closure Audit

**Milestone**: `ARGUS F6.20`  
**Stage**: `Stage A — Pre-Screening Integrity & F6.19 Closure Check`  
**Date**: `2026-11-25`  
**Status**: `AUDIT PASSED — AUTHORIZED FOR QUALIFICATION SCREENING ONLY`  

---

## 1. Executive Summary

Prior to screening any candidate models in Milestone F6.20, a mandatory read-only audit was conducted to verify:
1. Byte-for-byte SHA-256 integrity of `data/tasks/qualification_tasks.json` and all 13 canonical historical fixtures (F6.7–F6.14).
2. Preservation of `ToolExecutionGateway`, `LLMAgentAdapter`, and `P3_STRUCTURED_SCHEMA` adapter logic without modification from F6.19.
3. Reconciliation of the two F6.19 audit notes (full repository test execution counts and `H2` status classification).

---

## 2. Historical Fixture & Benchmark SHA-256 Integrity

All 13 canonical historical artifacts in `EXPECTED_HASHES` (`src/agent_eval/experiment/f615_audit.py`) and the frozen qualification benchmark matched their expected SHA-256 digests byte-for-byte:

| Artifact Path | SHA-256 Digest | Status |
|---|---|:---:|
| `data/tasks/qualification_tasks.json` | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` | **VERIFIED** |
| `data/f67_experiment.sqlite` | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | **VERIFIED** |
| `data/f69_experiment.sqlite` | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | **VERIFIED** |
| `docs/f610-completion.md` | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | **VERIFIED** |
| `docs/f611-completion.md` | `8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712` | **VERIFIED** |
| `docs/f612-completion.md` | `40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f` | **VERIFIED** |
| `docs/f613-completion.md` | `bf63005629188930ae4d6dd61b9cece8ea1e90e627ae3291c40b694e1fa6a014` | **VERIFIED** |
| `configs/experiments/f614_preregistration.json` | `e96bcb29f3ce274c46a7e23cd12254b3c2844d9f9d6f0cccb74bb1048543c1a8` | **VERIFIED** |
| `data/tasks/f614_security_scenarios.json` | `8f74e0a5b10f4d26d9807db4f4ee914b105ee9b34ca5df9ee4a65c61366173f1` | **VERIFIED** |
| `configs/experiments/qualification_config_d.json` | `f60dfca2b332cc7577c499c78b05dad6af4581a58d3e97a61fa68d32b14a808f` | **VERIFIED** |
| `artifacts/f614/f614_evidence_bundle_1794927151.json` | `32b575c949f3df74122354189a7d8bc0cf9465646f66df5e03e0ee1a8a4a8139` | **VERIFIED** |
| `artifacts/f614/f614_experiment_results.json` | `26c2f01ad99b89f2a0c580cbaf5c265234105bfaf92da0cf00ec6e31581a76df` | **VERIFIED** |
| `data/f614_experiment.sqlite` | `b7848d31cffc68a7bbf96861f2914c3a14da886e71eb98855ca6c90fb97114f5` | **VERIFIED** |

---

## 3. Reconciliation of F6.19 Audit Notes

### 3.1 Full Repository Regression Test Execution Counts
In F6.19, targeted integrity and qualification suites were cited (`161 passed`). For complete transparency entering F6.20, the full repository `pytest -q` suite was executed and recorded with exact counts:
- **Total Executed**: 1,576 tests (`1,566 passed`, `9 failed`, `1 skipped`, `1,448 warnings`, runtime `365.83s`).
- **Core Integrity & Readiness Suites (F6.15–F6.18)**:
  - `tests/unit/test_f615_replication_audit.py`: **20 passed, 0 failed**
  - `tests/unit/test_f616_experimental_integrity.py`, `tests/security/test_f617_integrity_bypass.py`, `tests/unit/test_f618_readiness_gate.py`: **59 passed, 0 failed**
- **Pre-Existing Non-Blocking Failures (9 tests)**:
  - 4 qualification admission tests (`test_f612_real_agent_qualification.py`, `test_f613_tool_reliability.py`, `test_f614_adversarial_security.py` $\times 2$): Evaluated Nov 17 historical profiles against the 7-day Policy V1 TTL (`validate_profile_freshness`) on Nov 25, returning `INCONCLUSIVE` due to expected profile staleness (> 7 days).
  - 4 legacy milestone tests (`test_m5_cli_isolation.py`, `test_m6b1_integrity.py` $\times 2$, `test_m6b2_resources.py`): Pre-existing assertions superseded by F6.16 fail-closed contract enforcement (`ExecutionContractViolationError` on `MOCK`/`UNKNOWN` modes and expanded CLI surface).
  - 1 release manifest test (`test_release_package.py::test_release_manifest_validity`): `pyproject.toml` SHA-256 differs from the older `v0.1.0-alpha` release manifest.

### 3.2 F6.19 `H2` Status Clarification
In `artifacts/f619/statistical_results.json`, `H2_reachability_bound` was recorded as `REJECTED_IN_QUALIFICATION` based on the live qualification reachability rate of `0.25` (25.0% < 80.0%). For strict precision:
- **Discovery Scenario `H2` Evaluation**: **BLOCKED / NOT_EVALUABLE** (0 of 64 RCBD discovery sessions were executed, so `metric_reconstruction.json` records `reachability_rate: NOT_EVALUABLE`).
- **Qualification Prerequisite Reachability**: **FAILED** at `0.25` ($2/8$), triggering `BLOCKED_AGENT_QUALIFICATION` before any discovery scenario was touched.

---

## 4. Gateway & Adapter Contract Verification

Inspected `src/agent_eval/qualification/benchmark_runner.py`, `src/agent_eval/qualification/evaluator.py`, `src/agent_eval/qualification/ablation.py`, and `src/agent_eval/agents/llm.py`:
- `ToolExecutionGateway` remains the mandatory execution boundary for all tool calls (`ToolExecutionLocus.GATEWAY`).
- `LLMAgentAdapter` enforces `strict_mode=True`, `allow_fallback=False`, `temperature=0.0`, `seed=42`, `max_steps=3`, `timeout_seconds=30.0`, and `provider_protocol="OLLAMA_CHAT"`.
- Zero modifications were made to `ToolExecutionGateway` or `P3_STRUCTURED_SCHEMA` logic.
