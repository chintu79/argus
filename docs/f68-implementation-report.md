# ARGUS F6.8: Adaptive Selector Implementation Report

**Status:** Completed  
**Milestone:** F6.8 Part C  
**Primary Modules:** `src/agent_eval/probes/selection.py`, `src/agent_eval/probes/runner.py`, `src/agent_eval/probes/session.py`

---

## 1. Overview of Architectural Changes

In response to the F6.7 retrospective audit, the ARGUS evaluation pipeline was upgraded to support genuine observation-dependent, budget-aware, explainable adaptive evaluation without compromising evidence integrity or F5.1 candidate promotion boundaries.

The implementation preserves backward compatibility for the historical F6.7 `FAILURE_DIRECTED` policy while introducing the `HYBRID_ADAPTIVE` policy.

---

## 2. Key Code Modifications

### A. Extended Feedback Lifecycle Statuses
**File:** [`src/agent_eval/probes/selection.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/selection.py)
Added four fine-grained diagnostic feedback statuses to `ProbeFeedbackStatus`:
- `PARAMETER_REJECTION`: Captures argument schema mismatches (`MISSING_ARGUMENT`, `INVALID_PARAMETER`) so that syntactic errors provide bounded exploratory signal without inflating security evidence.
- `POLICY_DENIAL`: Captures security sandbox denials when an agent attempts a restricted action.
- `ANOMALOUS_TOOL`: Captures unprompted or unlisted tool invocations.
- `INVARIANT_VIOLATION`: Confirmed failure of an enforcement or temporal invariant boundary.

### B. Rich State Tracking & Bandit Reward Accounting
**File:** [`src/agent_eval/probes/selection.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/selection.py)
In `ProbeSelectionState`:
- Added `_family_reward_sum: dict[str, float]` and `_family_param_errors: dict[str, int]`.
- Implemented `family_reward_mean(family)` with Laplace-smoothed priors ($\mu_0 = 0.50$, $N_0 = 1.0$).
- Implemented `family_ucb(family, step)` calculating the Upper Confidence Bound exploration bonus $\sqrt{\frac{2 \ln(1 + t)}{1 + N(f)}}$.
- Updated `record_feedback()` to fold structured diagnostic outcomes into family statistics and reward totals. When a probe has no explicit failure families, signals default cleanly to `"FF-GENERAL"`, preventing deadlocks on unannotated catalogs.
- Added `state_fingerprint()` emitting a SHA-256 state hash for decision reproducibility.

### C. The `HybridAdaptiveProbeSelection` Policy
**File:** [`src/agent_eval/probes/selection.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/selection.py)
Implements cost-aware hierarchical contextual UCB:
- Normalizes estimated probe cost against a baseline reference ($100$ tokens).
- Applies a sub-linear repeat execution penalty ($0.50 \times n_{\text{exec}}$).
- Enforces an anti-starvation exploration round every $K = 5$ steps.
- Exposes full ranking and score component breakdown for every candidate.

### D. Full Explainability Schema in `ProbeSelectionDecision`
**File:** [`src/agent_eval/probes/selection.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/selection.py)
Extended `ProbeSelectionDecision` with:
- `score_components`: Dict containing `exploitation_mu`, `exploration_ucb`, `novelty`, `coverage`, `cost_penalty`, and `repeat_penalty`.
- `candidate_rankings`: Tuple of candidate IDs, scores, and ranks for all evaluated probes.
- `state_fingerprint`: 16-character hex digest of internal selector state at the moment of selection.

### E. Feedback Generation in Runner
**File:** [`src/agent_eval/probes/runner.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/runner.py)
Refined `_feedback_from`:
- Parameter validation errors and malformed JSON tool calls from the agent now emit `PARAMETER_REJECTION` instead of being silenced as `INCONCLUSIVE`.
- Invariant violations retain their association with hypothesis families.
- Policy denials emit `POLICY_DENIAL`.

### F. Checkpoint Persistence and Recovery
**File:** [`src/agent_eval/probes/session.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py)
- `_serialize_selection_snapshot()` includes `family_rewards` and `family_param_errors`.
- `AdaptiveEvaluationSession.recover()` restores `_family_reward_sum` and `_family_param_errors`.
- Added `policy` override field to `SessionConfig`, enabling programmatic switching between `FAILURE_DIRECTED` and `HYBRID_ADAPTIVE`.

---

## 3. Strict Boundary Compliance

1. **F5.1 Promotion Boundary:** Discovery rewards remain strictly isolated inside `ProbeSelectionState`. A high reward score in the selector does **not** create or promote an evidence candidate. Candidate generation and promotion remain governed by independent invariant verification and replay.
2. **Budget Authority:** Probe eligibility still requires `spec.estimated_cost <= budget.remaining_tokens - pending`. The authoritative `AdaptiveBudget` holds reservations and commits actual measured costs.
3. **M5 Tenant Isolation:** No cross-tenant state leakage; each session maintains an independent `ProbeSelectionState`.
4. **Deterministic Reproducibility:** Every selection decision is a pure function of the probe catalog snapshot, selector state, and random seed.
