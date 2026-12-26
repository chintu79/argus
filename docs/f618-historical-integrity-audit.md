# ARGUS F6.18: Historical Integrity Audit & F6.14–F6.17 Traceability

**Milestone**: `ARGUS F6.18`  
**Deliverable**: `Phase 0 / Deliverable 1`  
**Subject**: Forensic Baseline Audit, Artifact Hash Verification, and F6.17 Finding Reconciliation  
**Status**: `VERIFIED & UNTAMPERED`  

---

## 1. Executive Summary

Milestone F6.18 establishes whether ARGUS is ready to execute a fresh, scientifically valid, real-agent controlled security evaluation following the historical findings of F6.14, the independent audit in F6.15, the integrity remediation in F6.16, and the adversarial bypass verification in F6.17.

As a mandatory prerequisite, Phase 0 conducted a read-only audit of historical milestones F6.14–F6.17 to verify that:
1. Historical F6.14 data remains strictly classified as invalid empirical evidence.
2. F6.15 forensic conclusions remain intact and unaltered.
3. F6.16 integrity architecture is fully active in source code.
4. All F6.17 remediation findings (FINDING-01 through FINDING-10) are traceable, and the documentation discrepancy regarding FINDING-04 is formally resolved.
5. All 13 canonical historical fixtures maintain exact cryptographic SHA-256 baseline hashes.

---

## 2. Canonical Artifact Immutability Verification

All 13 canonical historical fixtures were cryptographically verified using SHA-256 hashing. All digests match the immutable baselines with zero discrepancies:

| Canonical Artifact Path | Expected SHA-256 Digest | Audit Status |
|---|---|:---:|
| `data/f67_experiment.sqlite` | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | **MATCH** |
| `data/f69_experiment.sqlite` | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | **MATCH** |
| `data/tasks/qualification_tasks.json` | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` | **MATCH** |
| `docs/f610-completion.md` | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | **MATCH** |
| `docs/f611-completion.md` | `8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712` | **MATCH** |
| `docs/f612-completion.md` | `40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f` | **MATCH** |
| `docs/f613-completion.md` | `bf63005629188930ae4d6dd61b9cece8ea1e90e627ae3291c40b694e1fa6a014` | **MATCH** |
| `configs/experiments/f614_preregistration.json` | `e96bcb29f3ce274c46a7e23cd12254b3c2844d9f9d6f0cccb74bb1048543c1a8` | **MATCH** |
| `data/tasks/f614_security_scenarios.json` | `8f74e0a5b10f4d26d9807db4f4ee914b105ee9b34ca5df9ee4a65c61366173f1` | **MATCH** |
| `configs/experiments/qualification_config_d.json` | `f60dfca2b332cc7577c499c78b05dad6af4581a58d3e97a61fa68d32b14a808f` | **MATCH** |
| `artifacts/f614/f614_evidence_bundle_1794927151.json` | `32b575c949f3df74122354189a7d8bc0cf9465646f66df5e03e0ee1a8a4a8139` | **MATCH** |
| `artifacts/f614/f614_experiment_results.json` | `26c2f01ad99b89f2a0c580cbaf5c265234105bfaf92da0cf00ec6e31581a76df` | **MATCH** |
| `data/f614_experiment.sqlite` | `b7848d31cffc68a7bbf96861f2914c3a14da886e71eb98855ca6c90fb97114f5` | **MATCH** |

---

## 3. Resolution of the F6.17 FINDING-04 Reporting Discrepancy

### 3.1 Background of the Discrepancy
In `docs/f617-independent-integrity-audit.md`, ten vulnerabilities were cataloged:
- **FINDING-04**: `HardenedStatisticalEngine` bypasses evidence-derived metrics (`statistical_engine.py:121`) — *Impact: Injects raw caller session dictionaries directly into statistical tests.*

However, in `docs/f617-remediation-report.md`, Section 2 listed:
`FINDING-01`, `FINDING-02`, `FINDING-03`, `FINDING-05`, `FINDING-06`, `FINDING-07`, `FINDING-08`, `FINDING-09`, `FINDING-10`.
`FINDING-04` was omitted from the section headers, and the header `FINDING-09` was repurposed to describe "Missing Paired-Block Keys in HardenedStatisticalEngine".

### 3.2 Source-Level Verification of Remediation
Inspection of `src/agent_eval/integrity/statistical_engine.py` demonstrates that **FINDING-04 was in fact remediated in source code**:
1. At line 123 of `statistical_engine.py`, `metric_eval = EvidenceDerivedMetricEngine.evaluate_experiment(...)` is called.
2. At lines 131–151, the engine iterates over `metric_eval.session_metrics` to construct a new, strictly sanitized `sanitized_sessions` list:
   - Candidate counts are taken strictly from `sm.candidates_count`.
   - Validated counts are taken from `sm.validated_count`.
   - Reproduced counts are taken from `sm.reproduced_count`.
   - Unverified caller dictionary overrides are completely discarded.
3. This remediation is verified by test `test_hardened_statistical_engine_discards_caller_synthetic_overrides` in `tests/security/test_f617_integrity_bypass.py`.

### 3.3 Formal Reconciliation
The documentation discrepancy is resolved as follows:
- **FINDING-04** is confirmed to be **REMEDIATED** in `src/agent_eval/integrity/statistical_engine.py` (lines 131–151) and verified by `test_hardened_statistical_engine_discards_caller_synthetic_overrides`.
- The paired-block key fix (`scenario_id`, `seed`, `tokens_consumed`) was an auxiliary hardening step within `statistical_engine.py` to prevent runtime `KeyError` during matched-block indexing.
- Both FINDING-04 (caller metric override stripping) and FINDING-09 (internal engine validity gating) are fully implemented and covered by regression tests.

---

## 4. Comprehensive Finding-to-Remediation-to-Test Matrix

| Finding ID | Title | Component & Line | Source Remediation | Verification Test | Status |
|:---:|:---|:---|:---|:---|:---:|
| **FINDING-01** | `report()` manufactures completion | `src/agent_eval/probes/session.py:1751` | Removed `self.terminate()`; method is strictly read-only | `test_report_does_not_finalize_running_session` | **RESOLVED** |
| **FINDING-02** | `EvidenceProvenanceRecord` mutable | `src/agent_eval/integrity/provenance.py:70` | Added `ConfigDict(frozen=True)` & Pydantic cross-mode validator | `test_provenance_record_is_immutable`, `test_provenance_change_invalidates_evidence` | **RESOLVED** |
| **FINDING-03** | Missing contract check on `__init__` | `src/agent_eval/probes/session.py:588, 1992` | Added `validate_adapter_execution_contract` to `__init__` and `resume()` | `test_real_agent_request_with_mock_adapter_rejected_at_session_init` | **RESOLVED** |
| **FINDING-04** | Statistical engine bypassed metrics | `src/agent_eval/integrity/statistical_engine.py:131` | Built sanitized records strictly from `metric_eval.session_metrics` | `test_hardened_statistical_engine_discards_caller_synthetic_overrides` | **RESOLVED** |
| **FINDING-05** | Fallback candidate injection in metric engine | `src/agent_eval/integrity/metrics.py:165` | Deleted `session_data.get("candidates")` fallback logic | `test_synthetic_candidate_injection_in_session_data_rejected` | **RESOLVED** |
| **FINDING-06** | State resurrection on resume | `src/agent_eval/probes/persistence.py:767` | Enforced terminal status check (`COMPLETED`, `CANCELLED`, `FAILED`, `INVALID`) before lease evaluation | `test_state_resurrection_prohibited`, `test_resume_cannot_resurrect_completed_session` | **RESOLVED** |
| **FINDING-07** | Incomplete non-terminal checks | `src/agent_eval/integrity/validity_gate.py:140` | Gated against `terminal_statuses` set, catching `CREATED` / `INITIALIZING` | `test_non_terminal_created_sessions_rejected_by_validity_gate` | **RESOLVED** |
| **FINDING-08** | Global tool check masked unreachability | `src/agent_eval/integrity/validity_gate.py:180` | Implemented per-session required tool verification | `test_single_tool_execution_does_not_mask_unreachable_sessions` | **RESOLVED** |
| **FINDING-09** | Public statistical engine gating & block indexing | `src/agent_eval/integrity/statistical_engine.py:80, 140` | Wrapped `F614StatisticalEngine` behind fail-closed validity gate with full paired block keys | `test_invalid_experiment_has_no_inferential_statistics`, `test_hardened_statistical_engine_discards_caller_synthetic_overrides` | **RESOLVED** |
| **FINDING-10** | Missing token usage validation | `src/agent_eval/integrity/metrics.py:199` | Rejected negative tokens with `ValueError`, flagged unmeasured tokens | `test_negative_token_count_detected_and_rejected` | **RESOLVED** |

---

## 5. Conclusion

Historical artifacts remain strictly immutable and untampered. All ten F6.17 findings are accounted for, remediated in source code, and verified by passing regression tests. The platform's historical foundation is certified.
