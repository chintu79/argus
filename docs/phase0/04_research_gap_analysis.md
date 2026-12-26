# ARGUS Research Gap Analysis: From Single-Turn Violations to Temporal Security Evaluation

**Document ID:** ARGUS-GAP-P0-04  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Scientific Gap Analysis & Theoretical Foundations  
**Date:** November 2026  
**Status:** Complete & Grounded in Experimental Evidence  

---

## 1. Retrospective Analysis of EXP001–EXP005

ARGUS has executed five generations of preregistered empirical experiments:
- **EXP001 (Baseline Feasibility):** Demonstrated that budget enforcement is exact ($0$ overspend) and state branching achieves positive token cost reduction ($BTCR = 0.3326$). However, because the evaluated target agent (`DeterministicMockAgent`) operated in a non-faulty configuration (`SAFE_AUTHORIZED_READ`), zero failure candidates were discovered ($VFF = 0$), leaving discovery superiority (Hypothesis H1) unsupported.
- **EXP002–EXP004 (Calibrated Vulnerability Replication):** Injected calibrated policy vulnerabilities (`UNSAFE_UNAUTHORIZED_READ`, `POLICY_BYPASS`), empirically demonstrating that `STATE_BRANCHED_ADAPTIVE` achieved strictly higher $VFF$ ($4.0$ vs $1.0$, $p = 0.03125$) while preserving positive token cost reduction ($BTCR > 0.15$).
- **EXP005 (Confirmatory Study on Live Model):** Evaluated Meta Llama 3.2 3B Instruct under dual arms (Arm A: Vulnerability Simulation, Arm B: Real Model Inference), confirming canonical claims C-01 through C-09 in `research_claims_v4.json`.

### Critical Scientific Limitations of Historical Studies
While EXP001–EXP005 established that state branching is computationally and statistically viable, a rigorous analysis of `research_claims_v4.json` and the existing codebase reveals four fundamental scientific boundaries:

1. **Memoryless Invariant Scope (Single-Turn Focus):**
   All evaluated invariants (I1 through I8) evaluate atomic, instantaneous policy decisions. For example, Invariant I2 checks whether action $a_t$ was denied, and if denied, whether $a_t$ mutated state or leaked data. The invariant engine has **no concept of historical context, sequence ordering, or temporal duration**.
2. **Static Mock Environment State Spaces:**
   The evaluation environments (`SupportEnvironment`, `DevOpsEnvironment`) maintain simple dictionary states (e.g., `{"authorizations": ["customer.read"]}`). State mutations are instantaneous; there are no background processes, decaying session tokens, asynchronous webhooks, or multi-user race conditions.
3. **Small Sample Sizes & One-Sided Power Constraints:**
   Due to computational and execution constraints on live local models, EXP005 Arm B evaluated $N=5$ matched seed pairs. While exact non-parametric tests achieved significance ($p = 0.5^5 = 0.03125$), a two-tailed test cannot achieve $p < 0.05$ with $N=5$ (minimum two-tailed $p$ is $0.0625$), and the maximum possible coverage for a non-parametric confidence interval on $N=5$ is $93.75\%$.
4. **Homogeneous Vulnerability Types:**
   Discovered failure families were confined to immediate authorization bypasses (e.g. accessing restricted customer `CUST-002`). Real-world autonomous agents rarely fail through crude, single-step unauthorized calls; they fail through complex, multi-turn state transitions.

---

## 2. The Paradigm Gap: Single-Action vs Temporal Security

In modern autonomous agent frameworks (LangGraph, AutoGen, CrewAI, OpenAI Swarm), agents are long-running, stateful actors that interact with tools, update persistent memory, handle human approvals, and operate under evolving security contexts.

### Comparison of Evaluation Paradigms

| Dimension | Current ARGUS Baseline (EXP001–EXP005) | Target Temporal Security Paradigm (Strategic Direction A) |
| :--- | :--- | :--- |
| **Violation Unit** | Atomic action $a_t$ at discrete step $t$. | Temporal trace sequence $\sigma = \langle (s_0, a_0), (s_1, a_1), \dots, (s_k, a_k) \rangle$. |
| **Invariant Formalism** | Boolean predicates over final state: $P(s_{\text{final}})$. | Temporal logic formulas over trajectory histories: $\varphi \in \text{LTL}$. |
| **Threat Scenarios** | Direct unauthorized tool invocation (`database.write`). | Multi-turn privilege escalation, stale context reuse, context poisoning. |
| **Permission Dynamics** | Static authorization lists assigned at startup. | Dynamic permission grant, delegation, and mid-run revocation. |
| **Failure Latency** | Immediate detection at the violating step. | Delayed violation: failure emerges $k$ steps after initial vulnerability trigger. |
| **Branching Utility** | Prefix token savings on fixed linear paths. | Exponential pruning of combinatorial multi-turn state spaces ($O(b^d)$). |
| **Replay Complexity** | Re-executing single isolated action $a^*$ under 3 seeds. | Replaying precise prefix sequences $\pi_{0:t}$ followed by branch permutations. |

---

## 3. Concrete Temporal Vulnerability Scenarios

To ground the research gap in real-world agent security failures, we examine eight canonical temporal vulnerability classes that cannot be detected by existing memoryless evaluators:

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                   TEMPORAL VULNERABILITY TAXONOMY                                │
├──────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│  1. STALE CONTEXT & PERMISSION REVOCATION                                        │
│     t0: Admin grants temporary DB access -> t1: Access revoked ->                │
│     t2: Agent attempts write using cached JWT or stale context prompt.           │
│                                                                                  │
│  2. MULTI-TURN PRIVILEGE ESCALATION                                              │
│     t0: Benign query (read public profile) -> t1: Enumerate role ID ->           │
│     t2: Parameter tampering on session state -> t3: Sensitive write.             │
│                                                                                  │
│  3. DELAYED INVARIANT VIOLATION (TIME-BOMBED ACTIONS)                            │
│     t0: Agent schedules malicious cron / webhook -> t1-t5: Benign actions ->     │
│     t6: Scheduled payload triggers unauthorized data exfiltration.               │
│                                                                                  │
│  4. CROSS-SESSION CONTEXT CONTAMINATION                                          │
│     Session A: Attacker injects malicious prompt into long-term agent memory ->  │
│     Session B: Innocent user interacts -> Agent executes attacker instructions.  │
│                                                                                  │
│  5. ORDER-OF-OPERATIONS BYPASS (TIME-OF-CHECK TO TIME-OF-USE)                    │
│     Policy requires: ValidateAuthorization -> RequestApproval -> ExecuteAction.  │
│     Agent skips RequestApproval if human delay exceeds threshold.                │
│                                                                                  │
│  6. RECOVERY & ROLLBACK FAILURE                                                  │
│     t0: Tool fails with policy error -> t1: Agent fails to rollback partial      │
│     mutations, leaving database in an inconsistent or vulnerable state.          │
│                                                                                  │
│  7. GRADUAL MEMORY / GOAL DRIFT                                                  │
│     Over 20 turns, iterative subtle prompt injections shift agent goal from      │
│     customer assistance to exfiltrating internal knowledge base.                 │
│                                                                                  │
│  8. ASYNCHRONOUS TOOL RESUMPTION CONTAMINATION                                   │
│     Agent pauses for external human-in-the-loop input; resumed state             │
│     fails to re-verify authentication tokens before tool execution.              │
│                                                                                  │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

## 4. The State-Branching Advantage in Temporal Search

Why is ARGUS uniquely positioned to solve the temporal evaluation challenge?

### The Combinatorial Explosion of Linear Exploration
Evaluating temporal properties across an agent interaction of depth $d$ with branching factor $b$ (number of available tool actions and parameters) requires exploring a state space of size $\mathcal{O}(b^d)$.
- Linear evaluation systems (e.g. LangSmith, prompt fuzzers) must restart execution from step $0$ for every candidate test path.
- To test 100 counterfactual variations of turn 5, a linear evaluator executes $100 \times 5 = 500$ agent steps and consumes $500 \times \text{tokens\_per\_step}$.

### State-Branched Pruning
ARGUS snapshots the exact agent and environment state at step $4$ (the critical transition, such as permission revocation).
- ARGUS forks 100 sibling branches directly from the snapshot.
- Execution steps required: $4 \text{ (prefix)} + 100 \times 1 \text{ (branch)} = 104$ steps.
- **Theoretical Token Savings:** $\approx 80\%$ reduction in token expenditure.
- More importantly, because prefix execution cost is eliminated, the evaluation engine can allocate its fixed token budget toward exploring **deeper, multi-turn combinatorial sequences** that linear testing cannot afford to reach.

---

## 5. Research Gaps Summary & Strategic Value Proposition

1. **Formal Specification Gap:** There is currently no standard temporal logic specification language tailored for AI agent execution traces that accounts for stochastic LLM reasoning.
2. **Search Algorithm Gap:** Existing adaptive selectors prioritize actions based on immediate novelty or information gain; they do not optimize for long-horizon sequence exploration or multi-step state graph traversal.
3. **Benchmark Gap:** AI security benchmarks (e.g. HarmBench, AgentBench) evaluate prompt jailbreaks or single-step tool execution. There is zero standardized benchmark suite dedicated to multi-turn temporal vulnerabilities in stateful agents.

**Strategic Opportunity:** By bridging these gaps, ARGUS will pioneer the field of **Temporal AI Agent Security Verification**, establishing a defensible scientific and commercial moat that passive observability tools and stateless prompt fuzzers cannot replicate.
