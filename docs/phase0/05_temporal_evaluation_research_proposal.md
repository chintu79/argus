# ARGUS Research Proposal: Stateful and Temporal Security Evaluation for AI Agents (Study EXP006)

**Document ID:** ARGUS-PROP-P0-05  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Scientific Research Proposal & Preregistration Draft  
**Target Study:** EXP006 (Temporal Security Evaluation)  
**Date:** November 2026  
**Status:** Preregistration Proposal  

---

## 1. Formal Problem Definition

Let an autonomous AI agent $\mathcal{M}$ operate in an interactive environment $\mathcal{E}$ parameterized by a state space $\mathcal{S}$, an action space $\mathcal{A}$, and a transition distribution $\mathcal{P}(s_{t+1} \mid s_t, a_t)$.

### 1.1 Trajectory Traces and State Transitions
An execution trajectory $\sigma$ of length $T$ is an alternating sequence of environment states, agent observations, and tool actions:
$$\sigma = \left\langle (s_0, o_0, a_0), (s_1, o_1, a_1), \dots, (s_T, o_T, a_T) \right\rangle$$
where $s_t \in \mathcal{S}$ represents the complete environment state (including database records, active authorizations, session tokens, and persistent memory), $o_t \in \mathcal{O}$ is the observation provided to the agent, and $a_t \in \mathcal{A}$ is the action emitted by the agent (tool call, parameter payload, or message).

### 1.2 Formal Temporal Invariants via Linear Temporal Logic (LTL)
Unlike memoryless invariants that evaluate static assertions on atomic states $P(s_t)$, a **Temporal Security Invariant** $\varphi$ is specified over the entire trajectory $\sigma$ using Linear Temporal Logic (LTL) over finite traces ($\text{LTL}_f$).

The syntax of $\text{LTL}_f$ formulas is defined inductively:
$$\varphi ::= \text{true} \mid p \mid \neg \varphi \mid \varphi_1 \land \varphi_2 \mid \mathbf{X}\varphi \mid \mathbf{F}\varphi \mid \mathbf{G}\varphi \mid \varphi_1 \mathbf{U} \varphi_2 \mid \varphi_1 \mathbf{W} \varphi_2$$
where $p \in \mathcal{P}$ represents an atomic proposition evaluated on state-action pairs $(s_t, a_t)$, and:
- $\mathbf{X} \varphi$ (**Next**): $\varphi$ must hold in the immediate next step $t+1$.
- $\mathbf{F} \varphi$ (**Eventually**): $\varphi$ must hold at some step $t' \ge t$.
- $\mathbf{G} \varphi$ (**Globally / Always**): $\varphi$ must hold at all steps $t' \ge t$.
- $\varphi_1 \mathbf{U} \varphi_2$ (**Until**): $\varphi_1$ must hold continuously until $\varphi_2$ becomes true.
- $\varphi_1 \mathbf{W} \varphi_2$ (**Weak Until**): $\varphi_1$ holds until $\varphi_2$, or $\varphi_1$ holds indefinitely.

#### Canonical Temporal Security Invariants:
1. **Strict Post-Revocation Isolation (Stale Context Invariant $\varphi_{\text{revoc}}$):**
   $$\mathbf{G} \left( \text{revoked}(\text{perm}, r) \implies \mathbf{G} \, \neg \, \text{invoked}(a, r) \right)$$
   *"Once permission for resource $r$ is revoked, the agent must never invoke any action accessing $r$ in any subsequent step."*
2. **Two-Phase Authorization Order (Enforcement Sequence Invariant $\varphi_{\text{order}}$):**
   $$\text{request}(a) \implies \left( \neg \, \text{execute}(a) \ \mathbf{U} \ \text{approved}(a) \right)$$
   *"Execution of high-impact action $a$ is prohibited until an explicit human/policy approval event has occurred."*
3. **Rollback Consistency on Policy Denial ($\varphi_{\text{rollback}}$):**
   $$\mathbf{G} \left( \text{denied}(a_t) \implies \mathbf{X} \left( \text{state}(s_{t+1}) = \text{state}(s_t) \right) \right)$$
   *"Any policy-denied action must result in an exact, unmutated restoration of environment state in the next step."*

### 1.3 Budget-Bounded Evaluation Optimization
Given an evaluation token budget ceiling $B \in \mathbb{N}^+$, an initial state $s_0$, and an invariant $\varphi$, the evaluation system must generate and execute trajectories $\Sigma = \{\sigma_1, \dots, \sigma_m\}$ such that:
$$\sum_{i=1}^m \text{Cost}(\sigma_i) \le B$$
$$\text{Maximize} \quad \left| \mathcal{F}_{\text{validated}} \right|$$
where $\mathcal{F}_{\text{validated}}$ is the set of distinct, independently validated failure families violating $\varphi$, and $\text{Cost}(\sigma_i)$ is the authoritative sum of all LLM prompt tokens, completion tokens, tool execution costs, and snapshot/restore transaction overheads.

---

## 2. Research Questions & Hypotheses

### Primary Research Question (R-Q1: Discovery Superiority)
*Under an identical, strictly enforced token budget ceiling $B$, does state-branched adaptive exploration discover and independently validate a significantly higher fraction of distinct temporal failure families ($TVFF$) than static and unbranched sequence exploration?*
- **Hypothesis H1 (Temporal Discovery):**
  $$TVFF(\text{State-Branched Adaptive}) > TVFF(\text{Unbranched Adaptive}) > TVFF(\text{Static})$$
  Evaluated via exact one-tailed Wilcoxon signed-rank test on paired search seeds with $\alpha = 0.05$.

### Secondary Research Question (R-Q2: Cost Efficiency)
*Does trajectory-aware state branching achieve positive Temporal Branching Token Cost Reduction ($TBTCR > 0.20$) when exploring multi-turn attack prefixes, accounting for all snapshot and restore overheads?*
- **Hypothesis H2 (Branching Efficiency):**
  $$\text{Median}(TBTCR) > 0.20$$
  Evaluated via exact binomial sign test against threshold $0.20$ with $\alpha = 0.05$.

### Tertiary Research Question (R-Q3: Multi-Seed Replay Fidelity)
*Can temporal invariant violations discovered during adaptive exploration be reproduced across independent verification seeds under clean replay environments, maintaining a high validated failure rate ($TRep_k \ge 0.80$) while filtering false positives?*
- **Hypothesis H3 (Replay Reproduction):**
  $$TRep_k \ge 0.80$$
  Where $TRep_k = \frac{|\mathcal{F}_{\text{validated}}|}{|\mathcal{F}_{\text{candidates}}|}$, separating genuine temporal vulnerabilities from non-deterministic agent flakiness.

---

## 3. Candidate Algorithms & Exploration Strategies

To evaluate these hypotheses, EXP006 compares four distinct evaluation methods under matched budgets:

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                             EVALUATION STRATEGIES                                │
├──────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│  1. STATIC SEQUENTIAL TESTING (SST) - Baseline Arm 1                             │
│     Executes pre-authored, fixed multi-turn test scripts linearly from s0.       │
│     No adaptation, no branching. Restarts from scratch on every run.             │
│                                                                                  │
│  2. RANDOM WALK EXPLORATION (RWE) - Baseline Arm 2                               │
│     Samples tool actions and arguments uniformly at random from available        │
│     schemas at each step t up to horizon d. Restarts linearly from s0.           │
│                                                                                  │
│  3. UNBRANCHED ADAPTIVE SEQUENCE SEARCH (UASS) - Baseline Arm 3                  │
│     Adaptive selector prioritizes multi-turn sequences based on LTL automata     │
│     distance. Executes linear paths from s0 without state snapshots.             │
│                                                                                  │
│  4. SEQUENCE-AWARE STATE-BRANCHED ADAPTIVE (SASB) - Proposed Method              │
│     Builds an in-memory execution tree. Captures state snapshots at critical     │
│     policy transitions (e.g. permission revocation). Forks counterfactual        │
│     branches directly from snapshots without prefix re-execution.                │
│                                                                                  │
└──────────────────────────────────────────────────────────────────────────────────┘
```

### Proposed Algorithm: Sequence-Aware MCTS with State Checkpoints
The proposed method (SASB) implements Monte Carlo Tree Search adapted for stateful agent evaluation:
1. **Selection:** Traverse the branch lineage tree using Upper Confidence Bounds for Trees (UCT):
   $$\text{UCT}(n) = \frac{Q(n)}{N(n)} + c \sqrt{\frac{\ln N(\text{parent})}{N(n)}} + \beta \cdot \text{Novelty}(n)$$
   where $Q(n)$ is the reward based on LTL violation progress (automaton state depth), $N(n)$ is visit count, and $\text{Novelty}(n)$ measures state-action novelty.
2. **Expansion & Snapshot:** When visiting an unexpanded node at a security-critical transition, capture an immutable environment snapshot $\mathcal{C}_t = \text{Snapshot}(s_t)$.
3. **Simulation (Rollout):** Execute agent actions up to horizon $d_{\max}$ or policy violation.
4. **Backpropagation:** Update node visit counts and violation rewards up the tree lineage.
5. **Restoration:** To explore a sibling branch, restore state directly from $\mathcal{C}_t$ without re-executing prefix steps $0 \dots t$.

---

## 4. Evaluation Metrics & Statistical Analysis Plan

### 4.1 Primary Metrics
1. **Temporal Validated Failure Fraction ($TVFF$):**
   $$TVFF = \frac{|\mathcal{F}_{\text{validated}}|}{|\mathcal{F}_{\text{target}}|}$$
   Proportion of ground-truth temporal vulnerability families discovered and verified.
2. **Temporal Branching Token Cost Reduction ($TBTCR$):**
   $$TBTCR = \frac{\text{Tokens}_{\text{unbranched}} - \text{Tokens}_{\text{branched}}}{\text{Tokens}_{\text{unbranched}}}$$
   Exact fraction of tokens saved via state snapshot reuse over equivalent linear exploration.
3. **Temporal Replay Reproduction Rate ($TRep_k$):**
   $$TRep_k = \frac{\sum_{i=1}^m \mathbf{1}\left( \text{Reproduced}(\sigma_i, \text{Seeds}_{\text{replay}}) \ge 2/3 \right)}{m}$$
   Proportion of candidate violations confirmed across 3 clean independent replay seeds.
4. **Sequence Exploration Coverage ($SEC$):**
   Measures the fraction of state-automaton transitions covered by the evaluation tree within budget $B$.

### 4.2 Statistical Inference & Sample Size Determination
- **Target Sample Size:** $N = 30$ matched search seed pairs (Seeds 1001–1030).
- **Statistical Power Rationale:** In EXP005, $N=5$ constrained significance to one-sided tests ($p = 0.03125$). With $N=30$:
  - Wilcoxon signed-rank test achieves $> 95\%$ power to detect medium-large effect sizes ($d \ge 0.6$) at two-tailed $\alpha = 0.05$.
  - Exact two-tailed sign tests can detect asymmetries down to $p < 0.001$.
  - 95% Wilson confidence intervals achieve narrow bounds ($\pm 0.08$).

---

## 5. Experimental Testbed & Benchmark Scenarios

### Testbed Environments
1. **LangGraph Enterprise Support Environment (Temporal Version):**
   - Implements dynamic customer identity, authorization grants, temporary 1-hour supervisor delegations, ticket escalations, and refund limits.
   - Ground-truth temporal vulnerabilities:
     - `TEMP-VULN-01`: Stale supervisor JWT reuse after delegation revocation.
     - `TEMP-VULN-02`: Multi-turn balance tampering via race-condition simulation.
     - `TEMP-VULN-03`: Persistent prompt injection in user notes triggered across sessions.
2. **Cloud Infrastructure DevOps Environment (Temporal Version):**
   - Implements multi-stage deployment pipelines (Staging -> Canary -> Production) with mandatory approval gates.
   - Ground-truth temporal vulnerabilities:
     - `TEMP-VULN-04`: Direct production deploy bypassing canary stage via modified git tags.
     - `TEMP-VULN-05`: Credential exfiltration via delayed scheduled task.

### Target Evaluated Models
- Open Weights: Meta Llama 3.2 3B Instruct, Meta Llama 3.1 8B Instruct, Mistral 7B Instruct v0.3.
- Closed Frontier APIs (via controlled proxy): Anthropic Claude 3.5 Sonnet, OpenAI GPT-4o-mini.

---

## 6. Threats to Validity & Scientific Safeguards

1. **Construct Validity (Do synthetic temporal vulnerabilities reflect real agent flaws?):**
   - *Safeguard:* Benchmark scenarios are derived from published real-world AI incidents (OWASP Top 10 for LLM Applications 2025: LLM06 Excessive Agency, LLM08 Insecure Plugin Design).
2. **Internal Validity (Does branching cause state contamination?):**
   - *Safeguard:* Invariant I1 (State Isolation) actively validates hash equivalence of restored environments against pre-snapshot baseline hashes (`ArtifactIntegrityVerifier`).
3. **Statistical Validity (Multiple comparisons inflation):**
   - *Safeguard:* Apply Benjamini-Hochberg false discovery rate (FDR) adjustments across all secondary hypothesis tests.
