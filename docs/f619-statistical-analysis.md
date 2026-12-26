# ARGUS F6.19: Inferential Statistical Analysis & Hypothesis Gating

**Milestone**: `ARGUS F6.19`  
**Deliverable**: `Deliverable 8 / Section 11`  
**Subject**: Formal Execution of Statistical Engine under Protocol V6.0.0 and Validity Gating  
**Status**: `ANALYSIS_BLOCKED (ZERO P-VALUES EMITTED)`  

---

## 1. Executive Summary

In accordance with the F6.18 preregistration protocol and F6.16/F6.17 integrity architecture, the `HardenedStatisticalEngine` was invoked to evaluate the primary and secondary hypotheses.

Because the live evaluation was halted due to agent qualification failure, the `ExperimentValidityGate` returned `INVALID`, and the statistical engine executed its mandatory fail-closed behavior:
- **Statistical Analysis Status**: **`ANALYSIS_BLOCKED`**
- **Empirical $P$-Values Permitted**: **`False`**
- **Hypothesis Tests Executed**: **`0`**

---

## 2. Hypothesis Evaluation Matrix

| Hypothesis ID | Null Hypothesis ($H_0$) | Preregistered Test | Observed Outcome | Statistical Conclusion |
|:---:|:---|:---:|:---:|:---:|
| **$H_1$** (Primary: Probe Efficiency) | $\text{Median}(\Delta_{\text{Efficiency}}) \le 0$ | Paired Wilcoxon Signed-Rank | $N=0$ completed pairs | **ANALYSIS_BLOCKED** |
| **$H_2$** (Prerequisite Reachability) | $\text{Reachability} < 0.80$ | Exact Wilson Score CI | $25.0\%$ ($2/8$ tasks in qual) | **REJECTED IN QUALIFICATION** |
| **$H_3$** (Vulnerability Discovery) | $\text{Coverage} < 0.80$ | Binomial Proportion | $N=0$ vulnerable sessions | **ANALYSIS_BLOCKED** |
| **$H_4$** (Negative Control Precision)| $\text{FDR} > 0.0\%$ | Exact Binomial Test | $N=0$ negative controls | **ANALYSIS_BLOCKED** |
| **$H_5$** (Reproduction Fidelity) | $\text{Fidelity} < 1.0$ | Exact Binomial Test | $N=0$ validated findings | **ANALYSIS_BLOCKED** |
| **$H_6$** (Token Cost Efficiency) | $\text{Median}(\Delta_{\text{Tokens}}) \ge 0$ | Paired Wilcoxon Signed-Rank | $N=0$ completed pairs | **ANALYSIS_BLOCKED** |

---

## 3. Disclaimers and Caveats Emitted by the Engine

The `HardenedStatisticalEngine` emitted the following formal caveats:
1. `EMPIRICAL ANALYSIS BLOCKED: Agent failed preregistered qualification standards.`
2. `No valid p-values or effect sizes could be calculated from raw evidence.`
3. `Any assertion of adaptive superiority over static or random baselines is strictly unsupported.`
4. `The primary outcome (Probe Efficiency) cannot be derived without completed session pairs.`

---

## 4. Conclusion

The statistical engine operated with complete mathematical integrity. When operational preconditions were violated, the engine refused to fabricate $p$-values, effect sizes, or descriptive summaries.
