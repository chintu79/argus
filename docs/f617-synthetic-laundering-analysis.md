# ARGUS F6.17: Synthetic Evidence Laundering and Isolation Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 4 / Deliverable 5`  
**Subject**: Analysis of Prevention Controls for Synthetic Evidence Promotion, Laundering, and Benchmark Leakage  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

A critical finding of the F6.15 audit was that historical F6.14 experiments contained zero real tool executions, yet reported 100% detection coverage and reachability by computing synthetic benchmark formulas and embedding them directly into session summaries.

Milestone F6.16 introduced synthetic isolation and evidence-derived metric computation. F6.17 conducted adversarial testing to verify whether synthetic data, simulated findings, or unverified session candidates could bypass isolation controls and re-enter empirical statistical pipelines.

---

## 2. Attack Vectors and Remediation

### Attack Vector 5.1: Unverified Candidate Ingestion via Session Data Fallback (FINDING-05)
- **Attack Path**: In F6.16, `EvidenceDerivedMetricEngine.evaluate_session()` checked `probe_runs` first, but contained a fallback:
  ```python
  if not candidates and session_data.get("candidates"):
      candidates = session_data.get("candidates")
  ```
  An adversary or legacy caller could pass an empty `probe_runs` list while populating `session_data["candidates"]` with fabricated vulnerability findings. The metric engine would count them as validated findings.
- **Remediation**: The fallback was completely eliminated in F6.17. Candidates are strictly extracted from verified, completed `probe_runs`. If no probes executed or yielded findings, `candidates_count` is 0.
- **Verification**: `test_synthetic_candidate_injection_in_session_data_rejected` confirmed that injecting 5 fabricated candidates into `session_data` yields exactly `candidates_count == 0` when `probe_runs` is empty.

### Attack Vector 5.2: Direct Synthetic Promotion to Real-Agent Evidence
- **Attack Path**: Directly creating an `EvidenceBundle` containing synthetic records but labeling the bundle metadata as `OBSERVED_REAL`.
- **Verification**: `test_synthetic_evidence_cannot_be_promoted_to_real_agent` tests that calling `assert_real_agent_provenance()` on synthetic records raises `ExecutionContractViolationError`.

### Attack Vector 5.3: Caller-Supplied Summary Overrides in Statistical Engine
- **Attack Path**: Passing a dictionary into `HardenedStatisticalEngine.analyze_experiment()` containing caller-overridden fields (e.g., `candidates_count: 32`, `reproduced_count: 32`) alongside unexecuted sessions.
- **Remediation**: `HardenedStatisticalEngine` derives all analysis records through `EvidenceDerivedMetricEngine.evaluate_experiment()`, completely discarding unverified summary metrics supplied by the caller.
- **Verification**: `test_hardened_statistical_engine_discards_caller_synthetic_overrides` verifies that caller overrides are ignored and derive to zero findings.

---

## 3. Synthetic Isolation Architecture

```
+-------------------------------------------------------------+
|                     Raw Execution Store                     |
|  - probe_runs (executed probes with cryptographic hashes)  |
|  - tool_executions (gateway logs with tool outputs)         |
|  - invariant_results (evaluations with concrete traces)     |
+-------------------------------------------------------------+
                              |
                              v (Strict Evidence Derivation)
+-------------------------------------------------------------+
|                EvidenceDerivedMetricEngine                  |
|  - Discards session_data["candidates"] fallback             |
|  - Computes counts strictly from probe_runs                 |
|  - Validates reachability against required tools            |
|  - Flags unmeasured tokens                                  |
+-------------------------------------------------------------+
                              |
                              v (Gated Admission)
+-------------------------------------------------------------+
|                    ExperimentValidityGate                   |
|  - Rejects synthetic execution modes for empirical analysis |
|  - Rejects incomplete / non-terminal sessions               |
|  - Rejects unreachable sessions                             |
+-------------------------------------------------------------+
                              |
                              v (Hardened Statistical Analysis)
+-------------------------------------------------------------+
|                  HardenedStatisticalEngine                  |
|  - Computes inferential p-values ONLY on valid real evidence|
|  - Emits ANALYSIS_BLOCKED on missing / invalid data         |
+-------------------------------------------------------------+
```

---

## 4. Conclusion

Synthetic evidence laundering is structurally impossible. All empirical metrics are strictly derived from verified probe traces; caller overrides and session fallback dictionaries are wholly rejected.
