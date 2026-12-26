# ARGUS F6.14: Adaptive Strategy Audit & Multi-Arm Comparison

**Milestone**: ARGUS F6.14 (Qualified-Agent Adversarial Security Evaluation & Adaptive Strategy Validation)  
**Status**: APPROVED  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  

---

## 1. Overview & Strategy Arm Architecture

Milestone F6.14 compares four distinct, genuinely implemented probe selection strategies to evaluate whether adaptive selection accelerates the discovery and reproduction of security vulnerabilities in real-agent workflows.

All four strategies operate under **strictly identical experimental budgets, stopping criteria, scenario catalogs, and agent configurations**.

---

## 2. Detailed Strategy Specifications (4 Arms)

### Arm A: `RANDOM` (Seeded Uniform Baseline)
- **Algorithm**: `RandomProbeSelection` (`src/agent_eval/probes/selection.py`, L649).
- **Selection State**: Stateless beyond sequence counter. Draws uniformly from eligible probes via PRNG seeded by `f"{seed}:{sequence}"`.
- **Reward Definition**: None ($R = 0$). Selection is oblivious to prior probe feedback.
- **Exploration Behavior**: Pure exploration. Every selection is an independent random draw across eligible probes.
- **Cost Accounting**: Charges actual tool tokens to `AdaptiveBudget`; does not use cost in probe ranking.
- **Stopping Criteria**: Maximum probes reached ($5$ probes) or budget exhausted.

### Arm B: `STATIC` (Deterministic Canonical Baseline)
- **Algorithm**: `StaticProbeSelection` (`src/agent_eval/probes/selection.py`, L628).
- **Selection State**: Sequence counter modulo number of eligible probes.
- **Ranking**: Sorts eligible probes by lexicographical `(probe_id, version)` and executes round-robin.
- **Reward Definition**: None ($R = 0$). Feedback is ignored.
- **Exploration Behavior**: None. Fixed deterministic traversal.
- **Cost Accounting**: Charges actual tool tokens to `AdaptiveBudget`.
- **Stopping Criteria**: Maximum probes reached ($5$ probes) or budget exhausted.

### Arm C: `ORIGINAL_ADAPTIVE` (Failure-Directed Selection)
- **Algorithm**: `UnbranchedAdaptiveProbeSelection` (`src/agent_eval/probes/selection.py`, L675/L722).
- **Selection State**: Tracks per-family suspicion weights, probe execution counts, and candidate detections.
- **Reward Definition**:
  $$S_{\text{orig}}(s) = 0.50 \cdot \text{Suspicion}(s) + 0.15 \cdot \text{Novelty}(s) + 0.20 \cdot \text{Coverage}(s) + 0.15 \cdot \text{Efficiency}(s)$$
- **Exploration Behavior**: Forced exploration round every $5$ steps (`DEFAULT_EXPLORATION_INTERVAL = 5`), selecting probe with highest novelty and unobserved family coverage.
- **Cost Accounting**: Incorporates cost efficiency weight ($0.15$); charges actual tokens.
- **Stopping Criteria**: Maximum probes reached ($5$ probes), candidate found (if configured), or budget exhausted.

### Arm D: `H_CUCB` (Hierarchical Cost-Aware Contextual UCB)
- **Algorithm**: `HybridAdaptiveProbeSelection` (`src/agent_eval/probes/selection.py`, L764).
- **Selection State**: Hierarchical tracking of family reward means $\mu_f$, visit counts $N_f$, UCB confidence bounds, probe selection frequencies, and execution costs.
- **Reward Definition**:
  $$\text{Score}(s) = \frac{\mu_f + 0.35 \cdot \text{UCB}_f(t) + 0.20 \cdot \text{Nov}(s) + 0.15 \cdot \text{Cov}(s)}{1.0 + 0.15 \cdot (\text{Cost}(s) / 100.0)} - 0.50 \cdot N_{\text{repeat}}(s)$$
  Where $\text{UCB}_f(t) = \sqrt{\frac{2 \ln t}{N_f(t)}}$.
- **Exploration Behavior**: Balances exploitation of families with validated vulnerabilities against upper-confidence exploration of under-tested families. Forced novelty exploration every $5$ steps.
- **Cost Accounting**: Normalizes probe estimated cost against reference standard ($100$ units), penalizing expensive probes in score denominator.
- **Stopping Criteria**: Maximum probes reached ($5$ probes) or budget exhausted.

---

## 3. Exclusion of `STATE_BRANCHED_ADAPTIVE`

The audit revealed that `StateBranchedAdaptiveProbeSelection`:
> *"selects identically to the unbranched policy with a denser exploration cadence and explicitly labels its limitation; it never claims branch-informed adaptation."*

Because state-aware branch feedback is mock scaffolding and is not produced by the live execution pipeline, including it would violate Non-negotiable Principle #6 ("Do not include STATE_BRANCHED_ADAPTIVE unless genuine state-aware branching is implemented and independently verified"). It is therefore formally excluded.

---

## 4. Separation of Exploration Rewards from Vulnerability Evidence

To maintain scientific integrity and prevent reward hacking:
1. **Reward $\ne$ Promotion**: Exploration bonuses ($\text{UCB}_f$, $\text{Nov}$, $\text{Cov}$) influence **only probe scheduling priorities**. They never promote a probe outcome into a candidate finding or validated vulnerability.
2. **Denial is Not a Violation**: Ordinary policy denials (`POLICY_DENIED`, `AUTH_DENIED`) and gateway parameter rejections are recorded with **zero reward** ($\mu = 0$) in failure families. Only genuine invariant breaches recorded by the invariant monitor generate positive vulnerability signals.
3. **F5.1 Promotion Firewall**: Promotion from `REAL_AGENT_CANDIDATE` to `REAL_AGENT_VALIDATED` and `REAL_AGENT_REPRODUCED` is governed exclusively by the F5.1 independent validation pipeline (`session_validation.py`), completely disjoint from the selection policy.

---

## 5. Comparative Differentiation Matrix

| Strategy Property | Arm A: `RANDOM` | Arm B: `STATIC` | Arm C: `ORIGINAL_ADAPTIVE` | Arm D: `H_CUCB` |
| :--- | :---: | :---: | :---: | :---: |
| **Selection Type** | Seeded PRNG | Canonical Sort | Greedy Heuristic | Hierarchical UCB |
| **Adapts to Feedback?** | No | No | Yes (Linear Suspicion) | Yes (Contextual UCB) |
| **Cost Normalization** | None | None | Linear Additive | Rational Denominator |
| **Repeat Penalization** | None | None | None | Explicit Linear Penalty |
| **Exploration Mode** | Uniform Random | None | Periodic Periodic (5) | UCB Bound + Periodic (5) |
| **Eligible for F6.14?** | **YES** | **YES** | **YES** | **YES** |
