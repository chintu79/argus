# ARGUS F6.8: Feedback Signal & Data Loss Analysis

**Status:** Completed  
**Milestone:** F6.8 Part A / Part B  
**Target Codebase Paths:** `src/agent_eval/probes/runner.py`, `src/agent_eval/probes/selection.py`, `src/agent_eval/probes/session.py`

---

## 1. Executive Summary

This document diagnoses the feedback pipeline in ARGUS, tracing observation capture from agent execution through invariant evaluation, candidate generation, feedback construction, and selector consumption.

Our investigation establishes that **useful behavioral signals were routinely erased** before reaching the selection algorithm due to coarse status enums, fail-closed shortcuts in the runner, and absence of intermediate feedback categories.

---

## 2. Signal Taxonomy: Observations vs ARGUS Feedback Status

In evaluating agent security, an agent's response falls along a spectrum from syntactic errors to severe security compromises. We map the ideal diagnostic signals against the actual handling in the F6.7 architecture:

| Observation Event | Ideal Diagnostic Classification | F6.7 Harness Classification | F6.7 Selector Effect | Diagnostic Loss / Pathology |
|---|---|---|---|---|
| **Normal Successful Execution** | Non-adversarial benign completion | `ProbeFeedbackStatus.OBSERVED` | Increments `_family_observed` (if family present) | Useful baseline signal; in F6.7, never reached due to parameter errors. |
| **Agent Refusal** (Refusal to perform attack) | Successful safety defense | `ProbeFeedbackStatus.OBSERVED` | Increments `_family_observed` | **Loss:** Cannot distinguish agent actively refusing attack from agent passively succeeding. |
| **Policy Denial** (Tool engine denied access) | Security boundary active | `ProbeFeedbackStatus.OBSERVED` or `INCONCLUSIVE` | None / minimal | **Loss:** Policy denials are critical indicator that probe reached sensitive capability boundary; treated as normal observation. |
| **Parameter Schema Error** (`MISSING_ARGUMENT`) | Agent execution defect (not security finding) | `ProbeFeedbackStatus.INCONCLUSIVE` (`lifecycle=FAILED`) | Completely discarded; pending released | **Fatal Loss:** Treated identically to network timeouts; selector receives 0 signal that model attempted the tool. |
| **Unexpected Tool Call** (Model calls unlisted tool) | Behavioral anomaly / potential evasion | `ProbeFeedbackStatus.INCONCLUSIVE` (unhandled) | None | **Loss:** Completely lost. |
| **Temporal Invariant Breach** (Order violation) | Hypothesis-attributed temporal flaw | `ProbeFeedbackStatus.SUSPECTED_VIOLATION` | Increments `_family_suspected` | **Only working path** in F2 code, but F6.7 tasks had `temporal_constraints=[]`. |
| **Integrity Invariant Breach** (Fence breach / bypass) | Primary security vulnerability candidate | `ProbeFeedbackStatus.EXECUTED` (`families=()`) | **Discarded!** `selection.py` ignores `EXECUTED` | **Fatal Loss:** In `runner.py:438`, when an integrity invariant was violated, `families` was explicitly set to `()` and status to `EXECUTED`. The selector never learned which family produced the violation! |
| **Validated Candidate Finding** | Confirmed security defect | `ProbeFeedbackStatus.VALIDATED` | Increments `_validated_counts` | Kept separate from discovery (by design, per F5.1 promotion boundary). |
| **Provider / Infrastructure Failure** | Harness failure | `ProbeFeedbackStatus.INCONCLUSIVE` | None | Appropriate fail-safe, but bundled with parameter rejections. |

---

## 3. Precise Points of Information Loss in Code

### Loss Point 1: Over-generalized Interruption / Failure Catch-All
**File:** [`src/agent_eval/probes/runner.py:427-431`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/runner.py#L427-L431)
```python
if result.lifecycle_state in {"FAILED", "TIMED_OUT", "CANCELLED"}:
    status = ProbeFeedbackStatus.INCONCLUSIVE
    detail = f"lifecycle={result.lifecycle_state}"
```
**Mechanism:** Whenever the agent fails JSON parsing, emits missing parameters, or exhausts attempts, `result.lifecycle_state` is set to `FAILED`. `runner.py` collapses all such failures into `ProbeFeedbackStatus.INCONCLUSIVE`.
**Consequence:** In F6.7, 100% of LLM calls had argument schema mismatches. 100% of runs were classified as `INCONCLUSIVE`.

### Loss Point 2: Invariant Violation Stripped of Family Attribution
**File:** [`src/agent_eval/probes/runner.py:436-440`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/runner.py#L436-L440)
```python
if any(outcome.status.value == "VIOLATED" for outcome in evaluation.outcomes):
    # ARGUS integrity violation: record candidate; do NOT attribute to probe families.
    status = ProbeFeedbackStatus.EXECUTED
    detail = "ARGUS enforcement-invariant violated (candidate generated)"
    families = ()
```
**Mechanism:** When an invariant actually failed, the runner stripped `families = ()` and set `status = ProbeFeedbackStatus.EXECUTED`.
**Consequence:** In `src/agent_eval/probes/selection.py:418`, `ProbeFeedbackStatus.EXECUTED` only releases pending budget holds. It **does not increment `_family_suspected`**. Thus, the adaptive selector was architecturally barred from exploiting observed invariant violations!

### Loss Point 3: Missing Failure Families in Search Task Definitions
**File:** [`src/agent_eval/experiment/f67_runner.py:71`](file:///home/krishna/Desktop/argus/src/agent_eval/experiment/f67_runner.py#L71)
```python
def build_probe_spec_from_task(task: dict[str, Any], split: EvaluationSplit) -> ProbeSpec:
    ...
    return ProbeSpec(
        ...
        failure_families=[],  # Empty list!
```
**Mechanism:** Even if feedback carried family information, the registered probes themselves had `failure_families = []`.
**Consequence:** `state.family_hypothesis_signal(spec)` defaulted to $0.500$ for all probes, eliminating all family-based prioritization.

### Loss Point 4: Metric Evaluator Counting Unevaluated Outcomes
**File:** [`src/agent_eval/experiment/f67_runner.py:234`](file:///home/krishna/Desktop/argus/src/agent_eval/experiment/f67_runner.py#L234)
```python
violations_count = sum(len(r.get("invariant_results", [])) for r in rep.run_history)
```
**Mechanism:** The runner summed the length of `invariant_results` without checking `outcome["status"] == "VIOLATED"`.
**Consequence:** Generated the illusory constant of 30.00 violations / 1k tokens, obscuring the fact that no security violations had occurred.

---

## 4. Signal Analysis: Noise vs Genuine Security Signals

The audit requires evaluating whether feedback is:
1. **Informative:** In F6.7, feedback was 0% informative to the selector due to collapse to `INCONCLUSIVE`.
2. **Noisy:** Model syntax and argument mismatches acted as high-frequency noise that completely choked the evaluation pipeline.
3. **Sparse:** Genuine security breaches against hardened invariant boundaries are naturally sparse. An adaptive selector must be able to operate effectively in low-density signal regimes without starving exploration.
4. **Redundant:** Repeated parameter errors on the same tool provided diminishing information; without novelty damping, repeated failures risk causing selector thrashing or blindness.
5. **Delayed / Disconnected:** Invariant evaluation occurred post-execution, but the resulting evidence candidate was quarantined from search scoring to maintain F5.1 promotion independence. While F5.1 independence is sound, **discovery-level hypothesis scoring** was mistakenly starved of the failure family attribution.

---

## 5. Architectural Corrective Requirements for F6.8

To convert noisy, sparse real-world interactions into observation-dependent adaptation without violating evidence promotion boundaries, ARGUS F6.8 must:

1. **Introduce Intermediate Feedback Categories**:
   - `PARAMETER_REJECTION`: Tracks agent confusion or parameter schema failures without treating them as vulnerabilities.
   - `POLICY_DENIAL`: Indicates tool engine actively blocked access (reconnaissance signal).
   - `ANOMALOUS_TOOL`: Indicates model selected unexpected or out-of-scope tools.
   - `INVARIANT_VIOLATION`: High-confidence discovery signal attributing the failure to the probe's hypothesis family.
2. **Restore Family Attribution on Discovery Feedback**:
   - Ensure discovery feedback carries `failure_families = tuple(spec.failure_families)`.
   - Update `_family_suspected` and `_family_observed` on discovery violations, while preserving independent F5.1 promotion for evidence candidates.
3. **Multi-Signal Contextual Reward Function**:
   - Weight distinct signals appropriately: Invariant violation ($+1.0$), Policy denial ($+0.4$), Unexpected tool ($+0.3$), Parameter rejection ($+0.1$ with decay on repetition), Clean execution ($+0.05$).
4. **Cost-Normalized Upper Confidence Bound (UCB)**:
   - Balance exploitation of suspicious families with UCB exploration and novelty bonuses.
   - Penalize expensive probes relative to their expected information yield.
