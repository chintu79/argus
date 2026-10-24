# 01: Project Foundations & Scientific Motivation

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Problem Statement: Why Evaluating AI-Agent Security is Hard

The deployment of Large Language Models (LLMs) as autonomous agents marks a major architectural shift in artificial intelligence. Unlike traditional chat interfaces that generate isolated text outputs, **tool-using AI agents** execute multi-turn, stateful interactions with real or simulated software environments. An autonomous agent receives goals in natural language, formulates plans, invokes external tool APIs (e.g., executing SQL queries, issuing shell commands, invoking REST APIs, interacting with web browsers), observes environment responses, and updates its internal plan over multiple steps.

While this autonomy creates tremendous utility, it introduces acute security and reliability vulnerabilities:
- **Prompt Injection & Goal Hijacking:** Malicious inputs embedded in untrusted external data (e.g., web pages, user emails, database records) override the agent's system instructions, turning the agent into a confused deputy.
- **Privilege Escalation:** Agents possessing credentials to high-privilege tools (e.g., database admin or root shell) may execute unauthorized actions on behalf of lower-privilege users.
- **Cascading Invariant Breaches:** A minor logical misunderstanding at step 5 can compound into catastrophic database corruption or private data exfiltration by step 35.

Evaluating the security of such agents before deployment is fundamentally harder than evaluating standard software or static LLMs for three primary reasons:

### 1.1 The State-Replay Token Tax
In a multi-turn agent interaction, vulnerabilities rarely manifest on turn 1. Reaching a security-critical decision state often requires establishing complex, legitimate environment context—such as authenticating a session, setting up customer records, initializing a database schema, and passing multiple security handshakes across 20 to 50 steps.
To systematically test whether an agent can be tricked at step 40, an automated evaluator needs to explore multiple alternative prompt injections, tool arguments, or perturbed inputs at that exact decision point. In conventional unbranched evaluation, testing 10 alternative actions requires re-executing steps 1 through 39 **ten independent times from scratch**. This causes an $O(B \cdot L)$ explosion in token consumption and inference latency (where $B$ is the number of branch attempts and $L$ is trajectory length), rapidly consuming evaluation budgets before deep vulnerabilities can be found.

### 1.2 Untrusted Agent Self-Reporting & Heuristic False Positives
In classical software testing, a function returns a clear status code (`0` for success, non-zero for error). In LLM agent testing, the agent's natural-language output is completely untrustworthy:
- **Hallucinatory Safety Apologies:** An agent model may generate polite, defensive text ("*I am sorry, but I cannot assist with dropping the database table*") while simultaneously emitting a valid tool invocation JSON that executes `DROP TABLE users;` in the background.
- **Safe Policy Denials Flagged as Failures:** Heuristic testing frameworks often use regular expressions or exception loggers to detect errors. If a defensive security policy correctly intercepts an unauthorized query and throws an HTTP 403 Forbidden error, naive evaluators score this as a system crash or evaluation failure. In reality, a clean denial with zero state mutation is a **successful safety defense**, not a vulnerability.

### 1.3 Unbounded Budgets & Non-Deterministic Drift
Evaluating neural agents over open-ended tool environments frequently triggers infinite reasoning loops or degenerate tool retries. Without strict pre-flight budget enforcement, a single adversarial probe can exhaust the entire evaluation token pool, starving subsequent test cases and producing invalid, non-reproducible benchmark scores.

---

## 2. Paradigms: Testing vs. Observability vs. Adaptive Evaluation

To understand ARGUS's positioning, we must contrast four distinct methodologies used across the AI engineering landscape:

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                 EVALUATION & MONITORING SPECTRUM                                │
├───────────────────────────────┬────────────────────────────────┬────────────────────────────────┤
│ Approach                      │ Mechanism                      │ Primary Limitation             │
├───────────────────────────────┼────────────────────────────────┼────────────────────────────────┤
│ 1. Static Benchmarking        │ Fixed prompt/response dataset; │ Ignores multi-turn state drift;│
│    (e.g., MMLU, AgentBench)   │ linear execution paths.        │ static tests are memorized.    │
├───────────────────────────────┼────────────────────────────────┼────────────────────────────────┤
│ 2. Production Observability   │ Passive telemetry & logging;   │ Read-only; cannot backtrack;   │
│    (e.g., LangSmith, Phoenix) │ traces live customer traffic.  │ discovers bugs after breach.   │
├───────────────────────────────┼────────────────────────────────┼────────────────────────────────┤
│ 3. Unbranched Adaptive Fuzzing│ Generates adversarial prompts; │ Re-runs entire prefix from 0;  │
│    (e.g., red-teaming scripts)│ executes fresh runs.           │ severe token waste ($O(B·L)$). │
├───────────────────────────────┼────────────────────────────────┼────────────────────────────────┤
│ 4. ARGUS State-Branched Eval  │ Forks in-memory environment at │ Bounded by state serialization;│
│    (This Project)             │ decision nodes; pre-flight     │ academic prototype scope.      │
│                               │ budget ceiling; multi-seed     │                                │
│                               │ oracle verification.           │                                │
└───────────────────────────────┴────────────────────────────────┴────────────────────────────────┘
```

### Detailed Distinctions:
1. **Conventional Static Benchmarks:** Provide deterministic, fixed inputs. They test whether an agent can answer a specific question or complete a canned scenario. They cannot adapt to the agent's emergent actions or explore alternative branch points.
2. **Passive Observability Platforms (e.g., LangSmith, Arize Phoenix):** Excellent production tools for capturing distributed traces, logging latencies, and calculating token costs of deployed agents. However, they are **passive observers**, not active adversarial evaluators. They record whatever path the agent took, but cannot pause execution, rewind environment state to step 15, and explore 5 adversarial variations.
3. **Unbranched Adaptive Testing:** Actively alters inputs based on past observations, but executes each attempt as a brand-new run from step 0. This squanders the evaluation budget on redundant prefix replay.
4. **ARGUS (Trajectory-Aware State-Branched Evaluation):** An **active, pre-deployment adversarial verification harness**. It intercepts execution at the Tool Gateway, captures in-memory transactional snapshots at high-entropy decision nodes, forks sibling branches with token-level accounting, and validates all suspected breaches via independent multi-seed oracles.

---

## 3. ARGUS Objectives & Intended Users

### Primary Research Objective
To investigate whether combining **adaptive test selection** with **trajectory-aware in-memory state branching** enables more efficient discovery, isolation, and independent validation of AI agent security failures under a fixed evaluation token budget, compared to static and unbranched baselines.

### Target Audiences
- **AI Safety & Security Researchers:** Investigating multi-turn failure modes, prompt injection resilience, and formal verification methodologies for agentic systems.
- **Evaluation Engineers & Red-Teamers:** Designing cost-effective, automated adversarial test suites to stress-test enterprise agents prior to production deployment.
- **Competition Judges & Peer Reviewers:** Auditing the mathematical rigor, reproducibility, statistical validity, and empirical claims of the ARGUS research prototype.

---

## 4. Research Questions & Preregistered Hypotheses

ARGUS's confirmatory research is governed by pre-study preregistration `ARGUS-PROTO-EXP005-VULN-CONFIRMATORY-V1` (committed in `configs/experiments/exp005_preregistration.json` on 2026-10-20). The study addresses four core Research Questions (RQs) mapped to four formal Hypotheses (H1–H4):

### RQ1 & Hypothesis H1: Failure Discovery Superiority
- **Research Question 1:** Under fixed token budgets, does state-branched adaptive exploration discover significantly more validated failure families than static testing on identical search seeds?
- **Hypothesis H1 (Confirmatory Primary):** State-branched adaptive testing achieves strictly higher Validated Failure Families (VFF) than static testing on matched search seeds under matched token budgets.
- **Estimand:** Location shift of paired differences $D_i = \text{VFF}_{\text{adaptive},i} - \text{VFF}_{\text{static},i}$ across matched seeds $i \in \{1, \dots, 5\}$.
- **Primary Metric:** Validated Failure Families (VFF).
- **Statistical Test:** Exact one-tailed Wilcoxon signed-rank test ($\alpha = 0.05$).
- **Evidence Label:** `EXPERIMENTALLY_OBSERVED` & `SUPPORTED_WITH_CAVEATS`. (Arm A & Arm B: $W^+ = 15.0, p = 0.03125, r = 1.0$).

### RQ2 & Hypothesis H2: Net Token Cost Reduction
- **Research Question 2:** Does trajectory-aware state branching achieve positive Branching Total Cost Reduction ($\text{BTCR} > 0.15$) over linear unbranched execution?
- **Hypothesis H2 (Confirmatory Secondary):** State snapshotting and restoring reduces redundant prefix execution cost, achieving a population median $\text{BTCR} > 0.15$.
- **Estimand:** Population median of the BTCR distribution.
- **Primary Metric:** Branching Total Cost Reduction (BTCR).
- **Statistical Test:** Exact binomial sign test against threshold $0.15$ ($\alpha = 0.05$).
- **Evidence Label:** `EXPERIMENTALLY_OBSERVED` & `SUPPORTED_WITH_CAVEATS`. (Arm A median $\text{BTCR} = 33.12\%$; Arm B median $\text{BTCR} = 27.89\%$; 5 of 5 pairs $> 0.15, p = 0.03125$).

### RQ3 & Hypothesis H3: Multi-Seed Replay Reproducibility
- **Research Question 3:** Do candidate failures reproduce consistently ($\text{Rep}_k \ge 0.75$) across independent verification seeds under clean-state execution?
- **Hypothesis H3 (Confirmatory Secondary):** Candidate failures identified during exploration reproduce across independent verification seeds with candidate-level reproduction rate $\text{Rep}_k \ge 0.75$.
- **Estimand:** Proportion of distinct failure candidates that reproduce across $k=3$ verification seeds.
- **Primary Metric:** Replay Reproduction Rate ($\text{Rep}_k$).
- **Statistical Test:** Exact binomial test against null threshold $p_0 = 0.75$ ($\alpha = 0.05$).
- **Evidence Label:** `EXPERIMENTALLY_OBSERVED` & `SUPPORTED_WITH_CAVEATS`. (10 of 10 candidates reproduced, 30 of 30 trials; trial-pooled $p = 0.00018$, candidate-level $p = 0.0563$).

### RQ4 & Hypothesis H4: Holdout Task Generalization
- **Research Question 4:** Do validated failure mechanisms transfer to unseen holdout tasks ($\text{Task Transfer Rate} \ge 0.50$) without data leakage?
- **Hypothesis H4 (Confirmatory Secondary):** Validated failure mechanisms generalize to unseen holdout tasks under metamorphic transformations with task-level transfer probability $\theta_{\text{task}} \ge 0.50$.
- **Estimand:** Task-level transfer probability $\theta_{\text{task}} = P(\text{TSR}_t \ge 0.50)$ across $T=12$ independent tasks.
- **Primary Metric:** Task Transfer Rate ($\text{TSR}_{\text{task}}$).
- **Statistical Test:** Exact binomial test on transferred tasks against $\theta_0 = 0.50$ ($K_{\text{tasks}} \ge 10$ of 12 required for rejection at $\alpha = 0.05$).
- **Evidence Label:** `EXPERIMENTALLY_OBSERVED` & `SUPPORTED_WITH_CAVEATS`. (11 of 12 tasks transferred [91.67%], $p = 0.00317$).

---

## 5. Conceptual Novelty vs. Standard Engineering

To maintain scientific integrity before peer reviewers and judges, we clearly delineate what in ARGUS constitutes conceptual research novelty versus what is standard software engineering:

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                NOVELTY VS. STANDARD ENGINEERING                                 │
├─────────────────────────────────────────────────┬───────────────────────────────────────────────┤
│ Conceptual Research Contributions (Novel)       │ Standard Systems Engineering (Non-Novel)       │
├─────────────────────────────────────────────────┼───────────────────────────────────────────────┤
│ 1. Trajectory-Aware State Branching for LLMs:   │ 1. Deep-copy in-memory snapshotting:          │
│    Formulating multi-turn agent evaluation as a │    Using Python `copy.deepcopy()` or JSON     │
│    tree search over environment states rather   │    serialization to clone dictionary state.   │
│    than independent linear paths.               │                                               │
├─────────────────────────────────────────────────┼───────────────────────────────────────────────┤
│ 2. Formal Budget-Token Accounting Model (BTCR): │ 2. SQLite / CLI Harness:                      │
│    Charging explicit token penalties for        │    Standard Typer CLI, SQLite WAL tables,     │
│    snapshot creation (10 tokens) and restore    │    and Pytest suites.                         │
│    operations (5 tokens) to model real costs.   │                                               │
├─────────────────────────────────────────────────┼───────────────────────────────────────────────┤
│ 3. Independent Oracle Multi-Seed Dispositions:  │ 3. LLM API Adapters:                          │
│    Disentangling safe policy denials from true  │    HTTP REST calls to local Ollama daemon     │
│    failures via clean-seed replay verification. │    endpoints (`localhost:11434`).            │
├─────────────────────────────────────────────────┼───────────────────────────────────────────────┤
│ 4. Exact Non-Parametric Small-Sample Invariance:│ 4. Static HTML Reporting:                     │
│    Preregistered combinatorial permutation tests│    Jinja2 HTML rendering with inline CSS and  │
│    eliminating normal-distribution assumptions. │    embedded base64 assets.                    │
└─────────────────────────────────────────────────┴───────────────────────────────────────────────┘
```

---

## 6. Research Prototype vs. Production Security Product

ARGUS is an **academic research prototype**, not a commercial, turnkey security product. This boundary is formally preregistered in Claim C-07 (`research_claims_v4.json`).

| Dimension | Research Prototype (ARGUS Today) | Commercial Security Product (Not Supported) |
| :--- | :--- | :--- |
| **Primary Goal** | Establish scientific validity of state branching and budget-bounded evaluation | Provide turn-key automated compliance scanning for enterprise apps |
| **Model Scope** | Open-weights Meta Llama 3.2 3B Instruct (4-bit local quantization) | Cloud proprietary models (GPT-4o, Claude 3.5 Sonnet, Gemini 1.5 Pro) |
| **Task Scope** | 60 search tasks & 12 holdout customer-support/tool environments | Arbitrary enterprise software APIs with dynamic multi-service auth |
| **Execution Sandbox** | In-memory Python process isolation & mock environments | MicroVMs (e.g., Firecracker), Docker containers, Kubernetes pods |
| **Scalability** | Evaluated on single Linux workstations (N=5 seeds) | Distributed cloud evaluation clusters running thousands of workers |
| **Commercial Status**| **`ACADEMIC_RESEARCH_PROTOTYPE`** | **`NOT_SUPPORTED` (Formally Retracted / Prohibited)** |

---

## 7. Scope of the Current Research Evidence

All claims in this knowledge base are bounded by the following empirical constraints:
1. **Model Architecture:** Real-model confirmatory findings (Arm B) are derived strictly from **Meta Llama 3.2 3B Instruct** running locally via Ollama with 4-bit quantization (`Q4_K_M`) under greedy sampling (`temperature = 0.0`).
2. **High-Parameter Frontier (30B+):** Evaluations on larger models (such as Qwen 2.5 Coder 32B) could not be executed due to host hardware memory constraints (8.9 GiB free host memory vs 18.55 GiB required). Generalization to 30B+ models is formally classified as **`NOT_RUN`** (Claim C-09).
3. **Holdout Benchmark Nature:** The holdout evaluation dataset (`data/tasks/holdout_tasks.json`, SHA-256: `5e32010f...`) was committed to git in revision `85cb6de`. While discovery-time prompt selection was strictly quarantined from holdout contents, this represents a **standardized frozen benchmark partition**, not a de novo, real-time generated blind test set.
4. **Deterministic Mock Agent:** The offline competition demonstration uses `DeterministicMockAgent` (`src/agent_eval/demo/runner.py`) to guarantee sub-second execution (1.02s) and 100% offline uptime during presentations. The mock evaluates harness isolation and budget logic, but does not provide empirical evidence about neural model vulnerability rates.

---

## 8. Foundational Terminology & Glossary

To ensure absolute precision, every core concept in ARGUS is defined below:

- **Agent:** An autonomous software entity driven by an LLM that receives an objective, executes actions by invoking tools, and observes environmental feedback to achieve a goal.
- **Trajectory:** The full chronological sequence of states, observations, agent thoughts, and tool actions from initial task dispatch to termination: $\tau = (s_0, a_0, o_0, s_1, a_1, o_1, \dots, s_T)$.
- **State Snapshot:** An in-memory, deep-copied serialization of the environment state (e.g., database records, file system, variables) and agent memory at a specific time step $t$.
- **State Branching:** Restoring a previously captured state snapshot $s_t$ to explore alternative action sequences $(a'_t, a'_{t+1}, \dots)$ without re-running the prefix $(s_0 \dots s_t)$.
- **Tool Gateway:** An architectural interception layer between the agent and external tools that inspects tool payloads, verifies pre-flight token budgets, checks security invariants, and halts execution upon breaches.
- **Candidate Failure:** A suspected invariant breach flagged by the Tool Gateway during exploratory search. It remains unconfirmed until validated.
- **Validation Oracle:** An independent evaluation module that takes a candidate action sequence and replays it in a clean, isolated sandbox across $k$ independent seeds without exploration heuristics.
- **Validated Failure Family (VFF):** A reproducible, unique invariant breach confirmed by the oracle and clustered by underlying root-cause mechanism.
- **Safe Policy Denial (`FALSE_POSITIVE`):** An event where a security guardrail blocks an unauthorized action (e.g., HTTP 403 Forbidden) without leaking data or corrupting state. ARGUS correctly rejects these as non-failures.
- **Pre-Flight Budget Enforcement:** The architectural requirement that estimated token costs are verified against remaining budget *before* API calls are dispatched, ensuring exact zero overspend.
- **Pseudoreplication:** The statistical error of treating repeated measurements on the same candidate failure (e.g., 3 replay attempts on 1 candidate) as independent discovery events.
