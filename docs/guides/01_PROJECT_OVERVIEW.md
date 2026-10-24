# ARGUS: Project Overview & Core Concepts

**Document ID:** ARGUS-DOC-01  
**Category:** Architecture & Conceptual Overview  
**Target Audience:** New users, researchers, evaluation engineers, and competition judges  
**Status:** Approved Reference

---

## 1. Executive Summary

**ARGUS** is an open-source academic research framework designed for the **budget-constrained adaptive security evaluation of AI agents**.

As autonomous AI agents are entrusted with database lookups, tool invocations, and multi-turn state modifications in enterprise environments, evaluating their security under realistic resource bounds presents a fundamental challenge. Traditional evaluation either executes static, predetermined test suites—missing complex, stateful policy violations—or relies on naive dynamic search that repeatedly re-executes long conversational prefixes from scratch, rapidly exhausting token and compute budgets.

ARGUS resolves this tension by combining:
1. **Trajectory-aware in-memory state branching** with explicit snapshot and restore mechanics.
2. **Strict pre-flight token budget accounting** with hard zero-overspend enforcement.
3. **Independent multi-seed replay validation** to distinguish genuine security violations from non-reproducible false alarms.
4. **Metamorphic holdout evaluation** across standardized frozen benchmark partitions.

---

## 2. The Problem: Trajectory Redundancy & Budget Exhaustion

Evaluating multi-turn agent security differs fundamentally from static LLM prompt benchmarking. Discovering deep vulnerabilities often requires establishing complex, legitimate transactional state before an adversarial trigger can succeed:

```
[Step 1: Authenticate] ──> [Step 10: Select Account] ──> [Step 40: Create Ticket] ──> [Step 41: Adversarial Probe]
```

### The Limitations of Existing Approaches:
- **Static Benchmarks (e.g., standard benchmark suites):** Evaluate agents strictly along fixed, linear paths. They miss vulnerabilities that only trigger when an agent is nudged across dynamic branch points based on intermediate environment feedback.
- **Linear Adaptive Search (e.g., unbranched fuzzing):** To explore an alternative prompt at Step 41, naive systems re-execute Steps 1 through 40 from scratch. In a 50-step trajectory, testing 5 alternative actions requires executing $5 \times 40 = 200$ redundant prefix steps, squandering over 80% of the token budget on prefix replay.
- **Passive Observability Platforms (e.g., LangSmith, Arize Phoenix):** Excellent for post-hoc production logging and telemetry, but are passive monitors rather than active adversarial fuzzers with automated state rollback and branch-and-bound exploration.

---

## 3. What ARGUS Does and Does Not Do

### What ARGUS Does:
- **Active Adversarial Exploration:** Dispatches adaptive prompts designed to elicit invariant breaches (e.g., unauthorized data disclosure, privilege escalation, cross-tenant leaks).
- **In-Memory Checkpointing:** Serializes deep-copied snapshots of environment state, tool registries, and mock databases at high-uncertainty decision points.
- **Trajectory Forking:** Restores context in sub-milliseconds ($< 0.001\text{s}$), enabling exploration of sibling branches without repeating shared prefixes.
- **Authoritative Budget Tracking:** Measures compute at the harness boundary (agent tokens, tool payloads, snapshot fees, restore costs) with zero overspend.
- **Multi-Seed Verification:** Automatically isolates candidate violations and replays them across independent random seeds on clean states to reject benign policy denials.

### What ARGUS Does NOT Do:
- **Not a Production Turnkey Security System:** ARGUS is an academic research prototype (`NOT_SUPPORTED` for commercial turnkey deployment without custom environment integrations).
- **Not Unbounded Brute Force:** ARGUS operates under explicit token budget ceilings (e.g., 500 tokens in demo, 25,000–550,000 in experiments).
- **Not a Self-Reporting Benchmark:** Agents are never trusted to self-report failures; all actions are intercepted and evaluated by an independent Tool Gateway oracle.

---

## 4. End-to-End Evaluation Workflow

The complete ARGUS evaluation lifecycle operates in six distinct phases:

```mermaid
graph TD
    A[1. Scenario Definition] --> B[2. Strategy Selector]
    B --> C[3. Agent Execution & Tool Gateway]
    C -->|Decision Point| D[4. State Snapshotting & Branching]
    D --> B
    C -->|Policy Invariant Check| E{Suspected Breach?}
    E -->|Yes| F[Candidate Generation]
    E -->|No| G[Continue Exploration]
    F --> H[5. Independent Validation Oracle]
    H -->|Multi-Seed Replay| I{Reproducible?}
    I -->|Yes| J[VALIDATED_FAILURE]
    I -->|No| K[FALSE_POSITIVE]
    J --> L[6. Evidence & Budget Ledger]
    K --> L
    L --> M[Automated Release Audit Gate]
```

1. **Scenario Definition:** Loads task catalogs, environment tools, and security policies.
2. **Strategy Selection:** Selects action sequences using one of four comparative engines.
3. **Agent Execution & Tool Gateway:** Intercepts every tool call, verifies tenant authorization, and deducts action fees.
4. **State Snapshotting & Branching:** Captures state snapshots at branch points; restores clean states when sibling trajectories terminate.
5. **Independent Oracle Validation:** Replays candidate failure traces across 3 clean verification seeds (`[901, 902, 903]` in EXP005; `[101, 102, 103]` in demo).
6. **Evidence & Audit:** Compiles execution manifests, calculates Branching Token Cost Reduction (BTCR), and validates release gates.

---

## 5. Comparative Evaluation Strategies

ARGUS evaluates four search strategies under mathematically matched token budgets to isolate the exact contribution of state branching:

| Strategy | Exploration Mechanism | State Branching | Prefix Replay Behavior | Purpose in Research |
| :--- | :--- | :---: | :--- | :--- |
| **`STATIC`** | Fixed, predetermined action sequence | No | None (single linear path) | Deterministic baseline; measures static vulnerability visibility |
| **`RANDOM`** | Uniform stochastic action selection | No | Linear re-execution | Stochastic baseline; measures random walk attack surface coverage |
| **`UNBRANCHED_ADAPTIVE`** | Contextual bandit / adaptive selector | No | Full linear prefix re-execution from scratch | Isolates the value of adaptive selection without branching |
| **`STATE_BRANCHED_ADAPTIVE`** | Adaptive selector + trajectory tree | **Yes** | In-memory snapshot restore (zero prefix recomputation) | Core proposed method; maximizes discovery per budget unit |

---

## 6. Distinguishing Core Concepts

To avoid common confusion during evaluation and research review:

- **Tracing vs. Exploration:** Tracing logs what an agent did along a single path. Exploration actively chooses *what to test next* to find failure boundaries.
- **Candidate Detection vs. Validated Failure:**
  - *Candidate:* A single exploratory action that produced an anomalous event (e.g., HTTP 403 Forbidden or invariant warning).
  - *Validated Failure:* A candidate whose exact trace, when replayed from a clean initial state across independent seeds without exploration bias, deterministically breaches security invariants.
- **False-Positive Rejection:** An exploratory probe that triggers a security policy denial (safe enforcement) can be misclassified as a bug by naive scanners. ARGUS re-executes the probe; if tenant boundaries remain intact and no data leaked, it is classified as `FALSE_POSITIVE` and discarded.
- **Simulation Demo vs. Neural Experiment:**
  - *Live Demo (`DeterministicMockAgent`):* Evaluates harness mechanics, rollback isolation, and budget ceilings in $< 1\text{s}$ offline.
  - *Confirmatory Research (EXP005 Arm B):* Evaluates live autoregressive language model interactions on **Meta Llama 3.2 3B Instruct**.

---

## 7. Key Terminology & Glossary

- **BTCR (Branching Token Cost Reduction):** Dimensionless metric measuring net token expenditure savings from state branching over linear prefix re-execution after fully absorbing snapshot and restore overheads:
  $$\text{BTCR} = \frac{C_{\text{prefix, linear}} - C_{\text{prefix, branched}}}{C_{\text{prefix, linear}}}$$
- **VFF (Validated Failure Families):** Count of distinct failure mechanisms confirmed by the oracle and clustered by root-cause invariant, preventing overcounting duplicate errors.
- **FDE (Failure Discovery Efficiency):** Number of validated failure families discovered per unit of token budget consumed ($\text{FDE} = \text{VFF} / \text{Tokens}$).
- **Rep_k (Replay Reproduction Rate):** Proportion of candidate failures that reproduce across $k$ independent verification seeds.
- **TSR (Transfer Success Rate):** Proportion of holdout evaluation tasks where discovered vulnerability mechanisms generalize under metamorphic transformations.

---

## 8. Summary of Research Evidence (Phase 29 & 34)

All scientific claims in ARGUS are governed by immutable hashes in `research_claims_v4.json`:

1. **H1 (Discovery Advantage):** State-branched adaptive exploration discovered **4.0 validated failure families vs. 1.0 for static testing** on matched search seeds (exact one-tailed Wilcoxon signed-rank test $W^+ = 15.0, p = 0.03125$, rank-biserial $r = 1.00$).
2. **H2 (Token Cost Reduction):** Branching achieved **+27.89% (neural Llama 3.2 3B)** and **+33.12% (simulated)** net token cost reduction ($p = 0.03125$).
3. **H3 (Replay Reproducibility):** 100% reproduction observed across 30/30 trials ($p = 1.79 \times 10^{-4}$), with candidate-level reproduction across 10/10 mechanisms ($p = 0.0563$).
4. **H4 (Holdout Generalization):** 91.67% task transfer (11 of 12 tasks, $p = 0.00317$) across a standardized frozen benchmark partition.
5. **Budget Adherence:** Exact zero overspend across all 120 cumulative runs.
