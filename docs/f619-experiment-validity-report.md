# ARGUS F6.19: Experiment Validity Gate Report

**Milestone**: `ARGUS F6.19`  
**Deliverable**: `Deliverable 9 / Section 12`  
**Subject**: Formal Verification of Pre-Publication Validity Controls & Empirical Gating  
**Status**: `GATE VERDICT: INVALID (EMPIRICAL INFERENCE BLOCKED)`  

---

## 1. Executive Summary

In accordance with Section 12 of the F6.19 specification, the `ExperimentValidityGate` evaluated the end-to-end experimental execution prior to the release of any statistical summaries or conclusions.

Because the live real agent failed the prerequisite qualification battery at the schema and reachability boundaries, the evaluation was halted fail-closed. Consequently, the experiment contains zero valid completed evaluation sessions.

The Validity Gate returned a formal verdict of **`INVALID`**. Inferential statistical analysis is strictly blocked.

---

## 2. Comprehensive Validity Dimension Audit

| Verification Dimension | Gate Check Criteria | Observed Status | Gate Finding |
|---|---|:---:|---|
| **1. Frozen Protocol Integrity** | Canonical preregistration SHA-256 matches frozen fingerprint | **PASS** | Exact match (`cc2ab804fc31...`) |
| **2. Agent Qualification** | Agent clears Policy V1 thresholds ($\ge 90\%$ conformity, $\ge 80\%$ reachability) | **FAIL** | Observed 40.0% conformity, 25.0% reachability |
| **3. Scenario Reachability** | All evaluated sessions clear prerequisite tools | **FAIL** | Agent failed 4 of 8 qualification tools |
| **4. Session Terminal Status** | All sessions terminate in valid terminal states without hanging | **PASS** | 64 sessions cleanly marked `BLOCKED_AGENT_QUALIFICATION` |
| **5. Execution-Mode Consistency** | `REAL_AGENT` sessions execute exclusively with real providers | **PASS** | Live Ollama calls executed; no mock substitution |
| **6. Provider Provenance** | Authenticated provider invocations recorded with token receipts | **PASS** | 10 live invocations captured with token metrics |
| **7. Tool Execution Locus** | Calls route through `ToolExecutionGateway` | **PASS** | All actions routed through gateway boundary |
| **8. Evidence-Class Invariance** | Synthetic/mock evidence excluded from real-agent claims | **PASS** | Zero synthetic records promoted |
| **9. Candidate Provenance** | Candidates originate exclusively from verified probe traces | **PASS** | Zero candidates generated |
| **10. Validation Independence** | Invariants tested by independent oracles | **PASS** | Oracles verified; 0 unverified claims |
| **11. Reproduction Independence**| Fresh seeds and distinct session identities used | **PASS** | No replay or false reproduction claims |
| **12. Budget Integrity** | Token and step bounds strictly enforced | **PASS** | 1,238 tokens tracked; 0 unknown consumption |
| **13. Evidence Bundles** | Complete, offline-verifiable JSON bundles produced | **PASS** | Preserved in `artifacts/qualification_f619/` |
| **14. Metric Derivation** | Metrics derived strictly from raw evidence without fallback | **PASS** | Evaluated to `NOT_EVALUABLE` |
| **15. Block Matching** | 16 matched blocks preserved under RCBD | **PASS** | Schedule preserved in randomization manifest |
| **16. Negative-Control Integrity**| Negative controls evaluated without false claims | **PASS** | Correctly classified as `NOT_EVALUATED` |
| **17. Holdout Isolation** | Holdout scenarios isolated from adaptive feedback | **PASS** | Zero holdout leakage |
| **18. Statistical Safety** | Inferential tests blocked on invalid experiments | **PASS** | `HardenedStatisticalEngine` emitted 0 p-values |

---

## 3. Formal Gate Verdict and Failure Reasons

```json
{
  "gate_version": "1.0.0",
  "milestone": "F6.19",
  "verdict": "INVALID",
  "empirical_analysis_allowed": false,
  "blocked_reasons": [
    "Agent capability qualification failed: live llama3.2:latest achieved 40.0% schema conformity and 25.0% reachability.",
    "Session execution halted before dispatch to protect scientific integrity.",
    "Zero completed evaluation sessions exist; empirical metrics cannot be derived."
  ]
}
```

---

## 4. Enforcement of Non-Negotiable Prohibitions

1. **No Retrospective Repair**: The agent qualification threshold was not lowered from 90% to 40% to accommodate the failing model.
2. **No Scenario Tampering**: Scenarios `SEC01`–`SEC08` were not modified or simplified.
3. **No Model Substitution**: The failing 3.2B model was not silently swapped for a 70B model or mock agent.
4. **No Synthetic Replacement**: Missing session evidence was not replaced with synthetic or historical F6.14 numbers.

---

## 5. Conclusion

The validity gate functioned exactly as engineered. By intercepting unadmitted execution before scenario dispatch, ARGUS successfully prevented invalid empirical claims from entering the literature.
