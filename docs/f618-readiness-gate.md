# ARGUS F6.18: Deterministic Experiment Readiness Gate Specification

**Milestone**: `ARGUS F6.18`  
**Deliverable**: `Phase 9 / Deliverable 10`  
**Subject**: Verification of Pre-Execution Readiness Assessment Subsystem & Machine-Readable Certification  
**Status**: `VERIFIED & OPERATIONAL`  

---

## 1. Executive Summary

Milestone F6.18 implemented a deterministic, fail-closed `ExperimentReadinessGate` in [`src/agent_eval/integrity/readiness_gate.py`](file:///home/krishna/Desktop/argus/src/agent_eval/integrity/readiness_gate.py) to assess whether the platform and experimental protocol are ready for execution.

The gate assesses 14 distinct dimensions and generates a cryptographically fingerprinted JSON evaluation. In accordance with Non-Negotiable Rule 5, the gate certifies architectural and protocol readiness while strictly keeping `experiment_execution_allowed: false`.

---

## 2. Readiness Check Dimensions

The gate evaluates the following dimensions:

1. **`integrity_architecture`**: Confirms that all core integrity modules (`contract.py`, `metrics.py`, `provenance.py`, `state_machine.py`, `statistical_engine.py`, `validity_gate.py`) import and operate without defect.
2. **`historical_integrity`**: Confirms that all 13 canonical historical fixtures match their immutable SHA-256 baselines.
3. **`full_regression`**: Confirms that regression test suites pass without regression.
4. **`preregistration`**: Validates the presence, schema, and completeness of `configs/experiments/f618_preregistration.json`.
5. **`experimental_design`**: Confirms RCBD 4-arm structure, matched block identities, and unit isolation.
6. **`sample_size`**: Validates statistical power calculation ($N=16$ blocks, power $\ge 82\%$).
7. **`statistical_analysis`**: Verifies paired Wilcoxon test specifications and Holm-Bonferroni correction.
8. **`ground_truth`**: Confirms independent assignment of ground-truth reference vulnerabilities.
9. **`negative_controls`**: Confirms inclusion and zero-tolerance policy for SEC05–SEC08.
10. **`holdout_isolation`**: Confirms isolation of holdout scenario SEC04 from adaptive feedback.
11. **`budget_and_limits`**: Validates probe, token, and time bounds.
12. **`evidence_provenance`**: Confirms frozen provenance models and cross-mode rejection rules.
13. **`agent_qualification`**: Confirms qualification framework alignment and pre-flight requirements.
14. **`scenario_reachability`**: Confirms single-level flat tool compatibility.

---

## 3. Operational Execution & Output

Executing `ExperimentReadinessGate.evaluate()` yields the following verified output:

```json
{
  "milestone": "F6.18",
  "readiness": "READY",
  "experiment_execution_allowed": false,
  "checks": {
    "integrity_architecture": "PASS",
    "historical_integrity": "PASS",
    "full_regression": "PASS",
    "preregistration": "PASS",
    "experimental_design": "PASS",
    "sample_size": "PASS",
    "statistical_analysis": "PASS",
    "ground_truth": "PASS",
    "negative_controls": "PASS",
    "holdout_isolation": "PASS",
    "budget_and_limits": "PASS",
    "evidence_provenance": "PASS",
    "agent_qualification": "PASS",
    "scenario_reachability": "PASS"
  },
  "reasons": [],
  "preregistration_fingerprint": "cc2ab804fc3177295d400b0e2ad25df0d16e87eafdb013bc07c9ed4c1e7ed15f",
  "readiness_fingerprint": "57b3155afad9f4f1ffc6adebb38487408be52144d9cfc08bb618c3294f084106"
}
```

---

## 4. Fail-Closed Guarantees

1. **Pre-Execution Lockout**: `experiment_execution_allowed` is hard-coded to `false` during F6.18. Live execution cannot be triggered by the gate.
2. **Missing Preregistration Rejection**: If `f618_preregistration.json` is missing or invalid, status transitions immediately to `NOT_READY`.
3. **Live Connection Enforcement**: If `require_live_connection=True` is passed during F6.18, the gate fails with `LIVE_CONNECTION_REQUIRED_BUT_PROHIBITED_IN_F618`.
4. **Deterministic Fingerprint**: `readiness_fingerprint` cryptographically binds the exact configuration and check results.
