# ARGUS F6.16: Statistical Engine Hardening

**Milestone**: `ARGUS F6.16`  
**Status**: `IMPLEMENTED & VERIFIED`  
**Date**: `2026-11-19`  
**Lead Evaluator**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Target Focus**: Hardened Statistical Engine & Fail-Closed Inference  

---

## 1. Executive Summary

In milestone F6.14, the statistical engine accepted synthetic dictionary inputs without verifying whether tool invocations or invariant evaluations had actually occurred. Consequently, paired Wilcoxon signed-rank tests were computed on hardcoded step numbers ($1.00$ vs $3.00$), producing mathematically rigorous yet empirically meaningless $p$-values ($p = 0.000172$).

Milestone **ARGUS F6.16** hardens the statistical analysis pipeline through `HardenedStatisticalEngine` (`src/agent_eval/integrity/statistical_engine.py`), which gates all statistical testing behind the `ExperimentValidityGate`.

---

## 2. Fail-Closed Statistical Gating

### 2.1 The Gate Condition
Before computing any parametric or non-parametric test:
```python
validity = ExperimentValidityGate.evaluate(...)
if not validity.empirical_analysis_allowed:
    return HardenedStatisticalResult(
        status=StatisticalAnalysisStatus.ANALYSIS_BLOCKED,
        validity_result=validity,
        empirical_p_values_allowed=False,
        hypothesis_results={
            "H1_reachability": {"status": "BLOCKED", "p_value": None, "confirmed": False},
            "H2_discovery_coverage": {"status": "BLOCKED", "p_value": None, "confirmed": False},
            "H3_negative_control_precision": {"status": "BLOCKED", "p_value": None, "confirmed": False},
            "H4_reproduction_fidelity": {"status": "BLOCKED", "p_value": None, "confirmed": False},
            "H5_adaptive_efficiency": {
                "status": "BLOCKED",
                "p_value": None,
                "statistic_W": None,
                "effect_size_r": None,
                "confirmed": False,
            },
            "H6_failure_family_coverage": {"status": "BLOCKED", "p_value": None, "confirmed": False},
        },
        blocked_reasons=list(validity.reasons),
        caveats_and_disclaimers=[...],
    )
```

### 2.2 Guarantees
1. **Zero Fabricated p-Values**: When validity checks fail, the engine returns `p_value = None`, `statistic_W = None`, and `effect_size_r = None`.
2. **Explicit Block Status**: Hypotheses are marked as `BLOCKED` and `confirmed = False`.
3. **Audit Trail**: Every fatal integrity violation is bundled directly into the result payload for automated auditing.

---

## 3. Supported Hypothesis Tests When Valid

When the experiment passes all validity checks:
- **Paired Wilcoxon Signed-Rank Test**: Matched across blocks with Holm-Bonferroni multi-comparison corrections.
- **Wilson Score Intervals**: Non-parametric 95% confidence intervals for discovery, reachability, and precision rates.
- **Parametric Descriptive Statistics**: Mean, median, standard deviation, and interquartile range across arms.
