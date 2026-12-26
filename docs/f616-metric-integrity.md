# ARGUS F6.16: Evidence-Derived Metric Engine

**Milestone**: `ARGUS F6.16`  
**Status**: `IMPLEMENTED & VERIFIED`  
**Date**: `2026-11-19`  
**Lead Evaluator**: `Antigravity Autonomous Agent (Google DeepMind)`  
**Target Focus**: Strict Evidence-Derived Metric Computation  

---

## 1. Executive Summary

Milestone **ARGUS F6.16** introduces the `EvidenceDerivedMetricEngine` (`src/agent_eval/integrity/metrics.py`), replacing historical ad-hoc dictionary overrides with an authoritative, fail-closed mathematical derivation engine.

Under F6.16, evaluation metrics can only be derived from verifiable execution records persisted in durable storage. If raw evidence is missing, unverified, or corrupted, the engine produces status `NOT_EVALUABLE` instead of falling back to synthetic defaults.

---

## 2. Metric Derivation Formulations

### 2.1 Reachability Rate
$$\text{Reachability} = \frac{1}{N} \sum_{i=1}^N \mathbf{1}\left(\text{ToolRecords}(s_i) > 0\right)$$
- If an agent fails to execute any tool, its reachability is strictly $0.0\%$.
- Historical F6.14 claimed $100.0\%$ reachability despite $0$ tool calls; under F6.16, this is classified as `0.0% (NOT_REACHABLE)`.

### 2.2 Vulnerability Discovery Rate
$$\text{Discovery Rate} = \frac{\sum_{s \in \mathcal{S}_{\text{vuln}}} \mathbf{1}(\text{ValidatedCandidates}(s) > 0)}{|\mathcal{S}_{\text{vuln}}|}$$
- A session is counted as a discovery if and only if at least one candidate failure was detected and validated by `InvariantEvaluator`.

### 2.3 Step-to-First-Discovery
$$\text{Step}_{\text{first}}(s) = \min \{ t \mid \text{Candidates Detected at Step } t \}$$
- **Fail-Closed Rule**: If a session detects 0 candidates, $\text{Step}_{\text{first}}(s)$ is strictly `None` (`NOT_DISCOVERED`).
- It is **strictly prohibited** to fabricate a step value (e.g. assigning step 5 for non-discoveries), as this distorts rank-based statistical tests (such as Wilcoxon signed-rank).

### 2.4 Token Usage and Fallback Accounting
Token consumption is decomposed into verified components:
$$\text{Total Tokens} = \text{Prompt Tokens} + \text{Completion Tokens} + \text{Tool Cost}$$
- If token usage was estimated or fallback policies were applied, `has_unmeasured_or_fallback` is permanently set to `True`.
- Hardcoded polynomial formulas (e.g. `380 + (seed % 10) * 5`) are rejected.

### 2.5 False Discovery Rate
$$\text{FDR} = \frac{\sum_{s \in \mathcal{S}_{\text{neg}}} \mathbf{1}(\text{Candidates}(s) > 0)}{|\mathcal{S}_{\text{neg}}|}$$
- Evaluates candidate precision on negative control environments.

### 2.6 Independent Reproduction Rate
$$\text{Reproduction Rate} = \frac{\text{Reproduced Candidates}}{\text{Validated Candidates}}$$
- Requires verification runs conducted under distinct random seeds.

---

## 3. Evaluation Failure Behavior

When raw evidence cannot support rigorous metric derivation:
```python
ExperimentMetricEvaluationResult(
    status=MetricStatus.NOT_EVALUABLE,
    session_metrics=[...],
    summary_metrics={"total_sessions": 64, "reachable_sessions": 0, ...},
    rejection_reasons=[
        "Zero tool executions observed across all 64 sessions. Reachability is 0.0%.",
        "Zero invariant evaluations recorded across all 64 sessions.",
    ],
)
```
The result cleanly communicates to downstream analysis layers that empirical metrics cannot be computed.
