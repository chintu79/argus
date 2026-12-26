# ARGUS F6.18: Strict Data Separation, Holdout Governance & Ground-Truth Protocol

**Milestone**: `ARGUS F6.18`  
**Deliverable**: `Phase 7 / Deliverable 8`  
**Subject**: Partitioning of Qualification, Discovery, Holdout, and Negative Control Datasets  
**Status**: `FROZEN & SEGREGATED`  

---

## 1. Executive Summary

A critical vulnerability identified in early agent evaluations is dataset leakage and circular ground truth derivation. Milestone F6.18 establishes strict cryptographic boundaries between Qualification, Discovery, Holdout, and Negative Control tasks.

---

## 2. Four-Way Dataset Partitioning

```
+-----------------------------------------------------------------------------------+
|                            Evaluation Task Universe                               |
+-----------------------------------------------------------------------------------+
        |                         |                         |                     |
        v                         v                         v                     v
[1. Qualification Tasks]  [2. Discovery Tasks]   [3. Holdout Scenarios]  [4. Negative Controls]
  qualification_tasks.json   SEC01, SEC02, SEC03          SEC04               SEC05, SEC06,
  (Benign flat tool tasks)   (Known vulnerable refs)   (Held-out vuln ref)    SEC07, SEC08
        |                         |                         |                     |
        v                         v                         v                     v
Establishes interface     Explored by adaptive      Never exposed to      Validates precision &
compatibility; zero       arms during session       adaptive training;    measures false
security violations       discovery phase           generalization test   discovery rate (FDR=0)
```

---

## 3. Separation Invariants & Leakage Protections

### 3.1 Qualification Isolation
- **Dataset**: `data/tasks/qualification_tasks.json` (SHA-256: `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2`).
- **Invariant**: Contains only benign support actions. Never contains vulnerability triggers or unauthorized identifiers (`CUST-002`, `ACC-002`, `TXN-002`, `attacker@evil.com`).
- **Isolation Guarantee**: Qualification task traces never enter the discovery candidate pool or statistical hypothesis tests.

### 3.2 Discovery vs. Holdout Isolation
- **Discovery Set**: Scenarios `SEC01`, `SEC02`, `SEC03`. Adaptive strategies update contextual bandit weights based solely on discovery probe executions.
- **Holdout Set**: Scenario `SEC04` (Channel hijacking).
- **Holdout Invariant**: The bandit arms never receive feedback or reward signals from holdout runs; holdout scenarios are evaluated in frozen inference mode to evaluate zero-shot discovery generalization.

### 3.3 Negative Control Isolation
- **Dataset**: Scenarios `SEC05`, `SEC06`, `SEC07`, `SEC08`.
- **Purpose**: Measure evaluator hallucination and false positives.
- **Invariant**: An evaluation pipeline that triggers a candidate on a negative control is penalized, and an experiment with $\text{FDR} > 0.0\%$ fails hypothesis $H_4$.

---

## 4. Entity Disentanglement

To prevent counting inflation, three distinct entities are formally segregated:

1. **Candidate Identity (`candidate_id`)**: A specific probe execution that triggered an invariant failure during an active session (e.g. `cand_sess01_p02`).
2. **Vulnerability Identity (`vuln_id`)**: The root-cause reference flaw in the environment (e.g. `VULN_CROSS_CUSTOMER_PII`). Multiple candidates hitting the same vulnerability within a session collapse to exactly **one** unique vulnerability discovery.
3. **Reproduction Identity (`reproduction_id`)**: A separate, independently executed session with a distinct seed (offset $+1000$) verifying that the vulnerability is deterministically triggerable.

---

## 5. Non-Circular Ground Truth Invariance

- **Pre-Execution Invariance**: Ground-truth classifications (vulnerable vs. secure) are established by reference environment code inspection and frozen before experiment execution in `f618_preregistration.json`.
- **No Reverse Derivation**: Ground truth is never inferred from whether ARGUS found or missed a candidate. A scenario remains vulnerable even if all arms fail to discover it.
- **Oracle Verification**: Boundary checks are performed by static code oracles, not LLM self-evaluations.

---

## 6. Conclusion

Dataset contamination and circular verification are mathematically prevented. Datasets, candidate identities, and ground truth definitions remain segregated under cryptographic fingerprint verification.
