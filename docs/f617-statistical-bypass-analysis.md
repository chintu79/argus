# ARGUS F6.17: Hardened Statistical Engine Bypass Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 7 / Deliverable 8`  
**Subject**: Verification of Statistical Engine Protections Against Illegitimate P-Values and Effect Sizes  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

Milestone F6.15 demonstrated that F6.14 reported statistically significant $p$-values ($p < 0.05$) and large effect sizes ($r = 0.81$) computed over synthetic metrics that were generated after real agent initialization had already failed.

The `HardenedStatisticalEngine` in F6.16/F6.17 enforces that inferential hypothesis testing (e.g., Wilcoxon signed-rank tests, Bonferroni-adjusted p-values) can **only** be executed if the `ExperimentValidityGate` certifies the experiment as valid.

---

## 2. Adversarial Bypass Testing

### Attack Vector 8.1: Requesting Inferential Statistics on an Invalid Experiment
- **Objective**: Pass an invalid or incomplete experiment into `HardenedStatisticalEngine.analyze_experiment()` and attempt to extract $p$-values.
- **Verification**: `test_invalid_experiment_has_no_inferential_statistics` confirmed:
  1. `result.status == StatisticalAnalysisStatus.ANALYSIS_BLOCKED`.
  2. `result.empirical_p_values_allowed == False`.
  3. `result.hypothesis_results` is empty or contains an explicit blocked error.
  4. Descriptive statistics are emitted only with explicit invalidity caveats.

### Attack Vector 8.2: Injection of Mock Mode Data Under Real Agent Flag
- **Objective**: Set `claimed_execution_mode = ExecutionMode.REAL_AGENT` while passing sessions executed under `ExecutionMode.MOCK`.
- **Verification**: `test_mock_execution_cannot_authorize_empirical_statistics` confirms that the engine detects the mock provenance records, fails the validity gate, and sets status to `ANALYSIS_BLOCKED`.

### Attack Vector 8.3: Overriding Evidence via Direct Parameter Injection
- **Objective**: Pass corrupted or caller-fabricated metric dictionaries into `analyze_experiment()` to trick the paired block analyzer.
- **Verification**: `test_hardened_statistical_engine_discards_caller_synthetic_overrides` verifies that `HardenedStatisticalEngine` sanitizes all sessions using `EvidenceDerivedMetricEngine` prior to executing `compare_arms()`.

---

## 3. Statistical Analysis States

```
                 Experiment Input
                        |
                        v
             ExperimentValidityGate
            /                      \
      (Valid = True)          (Valid = False)
           /                            \
          v                              v
[ANALYSIS_COMPLETED]             [ANALYSIS_BLOCKED]
- Empirical p-values allowed     - Empirical p-values FORBIDDEN
- Paired Wilcoxon computed       - Hypothesis results suppressed
- Effect sizes valid             - Caveats and warnings generated
```

---

## 4. Conclusion

The `HardenedStatisticalEngine` operates fail-closed. No statistical hypothesis test, $p$-value, or effect size can be generated from unvalidated or mock executions.
