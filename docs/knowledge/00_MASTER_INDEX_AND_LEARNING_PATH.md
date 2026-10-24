# 00: Master Index & Learning Path

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. What is ARGUS?

### One-Paragraph Definition
**ARGUS** is an automated, budget-bounded adversarial security evaluation framework designed to discover, validate, and isolate failure modes in tool-using multi-turn LLM agents. Unlike static benchmarks or passive execution tracers, ARGUS performs active, trajectory-aware exploratory fuzzing: it identifies high-uncertainty decision states in an agent's multi-step execution, captures lightweight in-memory environment snapshots, and dynamically branches execution paths to discover deep invariant breaches while enforcing strict pre-flight token expenditure ceilings and verifying all candidate failures through independent, multi-seed replay oracles.

---

### Non-Technical Explanation
Imagine hiring an external safety inspector to audit a self-driving car. 
- A **conventional benchmark** puts the car on a single straight test track once; if the car finishes without crashing, it receives a passing grade.
- A **telemetry monitor** (like an airplane flight data recorder) merely records what the car does during a normal drive, alerting you only after an accident has already occurred.
- **ARGUS** is an active, expert safety auditor equipped with a "time machine." When the car reaches a dangerous, blind intersection at step 30, ARGUS freezes time and saves the exact state of the world. First, it watches what happens if the car turns left. Then, instead of towing the car back to the garage and driving 30 miles all over again from the beginning, ARGUS instantly restores the exact state at the intersection and tests what happens if a pedestrian suddenly steps out, or if the car turns right. If an accident occurs, ARGUS does not take the car's self-reported excuse; it puts the car in an isolated test chamber and replays the exact sequence three times to prove the flaw is real and reproducible, all while keeping strict track of fuel consumption so the audit never exceeds its budget.

---

### 60-Second Technical Explanation
ARGUS solves the compute inefficiency and false-alarm vulnerability of evaluating multi-turn autonomous agents under strict resource constraints. Conventional agent evaluation re-executes linear trajectories from root ($t=0$), causing $O(B \cdot L)$ token bloat when exploring $B$ branches at depth $L$. ARGUS implements transactional in-memory state snapshotting ($\sim 0.5\text{ ms}$ overhead) and state restoration, enabling tree-structured exploration from high-entropy decision nodes. Resource consumption is governed by an immutable pre-flight token ledger charging prompt tokens, completion tokens, tool payloads, snapshot fees (10 tokens), and restoration fees (5 tokens), guaranteeing zero budget overspend. Suspected invariant breaches are captured as unvalidated candidates and dispatched to an independent oracle that replays actions across clean verification seeds ($k=3$), separating genuine invariant breaches (`VALIDATED_FAILURE`) from safe policy denials (`FALSE_POSITIVE`).

---

### Five-Minute Technical & Research Summary
Autonomous language agents operate in stateful, multi-turn environments interacting via tool APIs, database queries, and bash sessions. Auditing these agents for security vulnerabilities (e.g., privilege escalation, unauthorized SQL mutations, prompt injection, data exfiltration) presents three fundamental technical bottlenecks:
1. **The State-Replay Token Tax:** Reaching a deep, vulnerable execution state often requires 20 to 50 prefix steps (e.g., establishing a session, creating user accounts, configuring schema). When an evaluator wishes to fuzz alternative tool parameters at step 30, re-executing steps 1–29 from scratch consumes massive inference compute and token budget.
2. **Untrusted Agent Self-Reporting & Heuristic False Positives:** Agents frequently hallucinate safety ("I cannot fulfill this request") while executing unauthorized actions, or emit error codes (HTTP 403) when successfully defending against an attack. Heuristic string matching flags safe defenses as failures.
3. **Budget Overspend & Benchmark Fragility:** Stochastic tool execution often causes evaluation runs to loop infinitely, exhausting API budgets without completing the security audit.

**ARGUS's Architectural & Empirical Answers:**
- **State-Branched Adaptive Exploration (`STATE_BRANCHED_ADAPTIVE`):** Captures transactional deep-copies of environment and agent memory at branching frontiers. In confirmatory study EXP005, this achieved **+27.89% to +33.12% Net Token Cost Reduction (BTCR)** over linear execution after absorbing all snapshot/restore overheads ($p = 0.03125$).
- **Independent Validation Oracle:** Separates exploration from validation. Suspected candidates are replayed in clean, isolated sandboxes across independent seeds (`[901, 902, 903]`), filtering out false alarms.
- **Vulnerability Discovery Superiority:** In EXP005 across 5 matched seeds ($N=5$), state-branched exploration discovered 4.0 Validated Failure Families (VFF) per run versus 1.0 for static baselines (exact one-sided Wilcoxon signed-rank test $W^+ = 15.0, p = 0.03125, r = 1.0$).
- **Strict Budget Invariant:** Enforced via `can_spend()` pre-flight checks, resulting in exactly **0.0 tokens overspent across 120 cumulative experimental runs**.

---

## 2. Complete Curriculum & Learning Path

This manual is organized into 7 progressive learning modules across 13 core knowledge documents:

```mermaid
flowchart TD
    subgraph M1["Module 1: Foundations"]
        D01["01_PROJECT_FOUNDATIONS.md"]
    end
    subgraph M2["Module 2: Architecture & Implementation"]
        D02["02_COMPLETE_ARCHITECTURE.md"]
        D07["07_END_TO_END_EXECUTION_AND_DEMOS.md"]
        D08["08_CODEBASE_FIELD_GUIDE.md"]
    end
    subgraph M3["Module 3: Algorithms & State Control"]
        D03["03_EVALUATION_ALGORITHMS.md"]
    end
    subgraph M4["Module 4: Metrics & Mathematics"]
        D04["04_METRICS_FORMULA_COMPENDIUM.md"]
    end
    subgraph M5["Module 5: Statistics & Research Rigor"]
        D05["05_STATISTICS_AND_INFERENCE.md"]
        D06["06_EXP005_RESEARCH_RESULTS_AND_CLAIM_LEDGER.md"]
    end
    subgraph M6["Module 6: Defense & Competition Playbooks"]
        D09["09_COMPLETE_FAQ_AND_ORAL_DEFENSE.md"]
        D10["10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md"]
    end
    subgraph M7["Module 7: Reference & Boundaries"]
        D11["11_GLOSSARY_AND_FORMULA_QUICK_REFERENCE.md"]
        D12["12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md"]
    end

    M1 --> M2
    M2 --> M3
    M3 --> M4
    M4 --> M5
    M5 --> M6
    M6 --> M7
```

### Module 1: Foundations & Motivation
- **[`01_PROJECT_FOUNDATIONS.md`](01_PROJECT_FOUNDATIONS.md)**  
  *Goal:* Master the core security challenges of autonomous LLM agents, understand why passive tracing and static benchmarks fail, and define ARGUS's conceptual contribution and scope.

### Module 2: Architecture & End-to-End Execution
- **[`02_COMPLETE_ARCHITECTURE.md`](02_COMPLETE_ARCHITECTURE.md)**  
  *Goal:* Trace execution from CLI invocation down to Tool Gateway interception, in-memory state snapshotting, oracle dispatch, SQLite indexing, and report rendering.
- **[`07_END_TO_END_EXECUTION_AND_DEMOS.md`](07_END_TO_END_EXECUTION_AND_DEMOS.md)**  
  *Goal:* Run the deterministic demo, understand live CLI flags, export offline HTML reports, host local websites, and execute health checks.
- **[`08_CODEBASE_FIELD_GUIDE.md`](08_CODEBASE_FIELD_GUIDE.md)**  
  *Goal:* Tour every critical Python module, class, method, data structure, caller-callee dependency, and unit test in `src/agent_eval`.

### Module 3: Evaluation Algorithms & State Management
- **[`03_EVALUATION_ALGORITHMS.md`](03_EVALUATION_ALGORITHMS.md)**  
  *Goal:* Analyze formal pseudocode, selection logic, budget consumption, and termination conditions for all four strategies (`STATIC`, `RANDOM`, `UNBRANCHED_ADAPTIVE`, `STATE_BRANCHED_ADAPTIVE`).

### Module 4: Metrics & Mathematical Compendium
- **[`04_METRICS_FORMULA_COMPENDIUM.md`](04_METRICS_FORMULA_COMPENDIUM.md)**  
  *Goal:* Master the exact formulas, variable definitions, units, worked numerical examples, and aggregation boundaries for VFF, BTCR, $\text{Rep}_k$, $\text{TSR}_{\text{task}}$, AUFDC, FDE, and budget metrics.

### Module 5: Statistics, Inference & Confirmatory Results
- **[`05_STATISTICS_AND_INFERENCE.md`](05_STATISTICS_AND_INFERENCE.md)**  
  *Goal:* Understand non-parametric hypothesis testing, exact permutation distributions, the one-sided Wilcoxon signed-rank test, exact binomial tests, Wilson score intervals, and why pseudoreplication matters.
- **[`06_EXP005_RESEARCH_RESULTS_AND_CLAIM_LEDGER.md`](06_EXP005_RESEARCH_RESULTS_AND_CLAIM_LEDGER.md)**  
  *Goal:* Examine the preregistered EXP005 experiment, Arm A (simulation) vs. Arm B (Meta Llama 3.2 3B Instruct), data lineage hashes, and claim-by-claim disposition for Claims C-01 through C-09.

### Module 6: Oral Defense, FAQs & Competition Playbooks
- **[`09_COMPLETE_FAQ_AND_ORAL_DEFENSE.md`](09_COMPLETE_FAQ_AND_ORAL_DEFENSE.md)**  
  *Goal:* Defend the project against tough technical inquiries across 100+ categorized, evidence-backed questions covering foundations, architecture, algorithms, math, statistics, and competition critiques.
- **[`10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md`](10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md)**  
  *Goal:* Deliver timed 30s, 1m, 5m, and 10m presentations with rehearsed terminal cues, metric walkthroughs, and 3-tier emergency fallback procedures.

### Module 7: Reference, Limitations & Future Roadmaps
- **[`11_GLOSSARY_AND_FORMULA_QUICK_REFERENCE.md`](11_GLOSSARY_AND_FORMULA_QUICK_REFERENCE.md)**  
  *Goal:* Rapid lookup cheat-sheet of every term, abbreviation, symbol, formula, test statistic, and CLI flag.
- **[`12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md)**  
  *Goal:* Review honest technical boundaries (30B+ `NOT_RUN`, hardware bounds, sample size constraints, single model family) and prioritized research roadmaps.

---

## 3. Master Index Tables

### 3.1 Document Directory

| Document | Primary Focus | Target Audience | Key Artifact / Source |
| :--- | :--- | :--- | :--- |
| [`00_MASTER_INDEX`](00_MASTER_INDEX_AND_LEARNING_PATH.md) | Navigation, summaries, indices | All Readers | Entire repository |
| [`01_PROJECT_FOUNDATIONS`](01_PROJECT_FOUNDATIONS.md) | Problem, motivation, novelty | Evaluators, Researchers | Research papers, threat models |
| [`02_COMPLETE_ARCHITECTURE`](02_COMPLETE_ARCHITECTURE.md) | Component data flow, sandboxing | Systems Architects, Devs | `src/agent_eval/demo/runner.py` |
| [`03_EVALUATION_ALGORITHMS`](03_EVALUATION_ALGORITHMS.md) | 4 strategy algorithms, pseudocode | Algorithm Engineers | `src/agent_eval/adaptive/` |
| [`04_METRICS_FORMULA_COMPENDIUM`](04_METRICS_FORMULA_COMPENDIUM.md) | Formulas, variables, worked examples | Statisticians, Evaluators | `src/agent_eval/analysis/metrics.py` |
| [`05_STATISTICS_AND_INFERENCE`](05_STATISTICS_AND_INFERENCE.md) | Wilcoxon, binomial, power, CIs | Peer Reviewers, Statisticians | `reconstruct_phase28i_stats.py` |
| [`06_EXP005_RESEARCH_RESULTS`](06_EXP005_RESEARCH_RESULTS_AND_CLAIM_LEDGER.md) | Hypotheses H1–H4, Arm A/B data | Auditors, Peer Reviewers | `research_claims_v4.json` |
| [`07_END_TO_END_EXECUTION`](07_END_TO_END_EXECUTION_AND_DEMOS.md) | Commands, demos, HTML reports | Operators, Competition Judges | `src/agent_eval/cli.py` |
| [`08_CODEBASE_FIELD_GUIDE`](08_CODEBASE_FIELD_GUIDE.md) | File-by-file code tour & tests | Developers, Maintainers | `src/agent_eval/` |
| [`09_COMPLETE_FAQ_AND_ORAL_DEFENSE`](09_COMPLETE_FAQ_AND_ORAL_DEFENSE.md) | 100+ oral defense Q&As | Competition Judges, Reviewers| `artifacts/audits/phase33_judge_qa.md` |
| [`10_PRESENTATION_PLAYBOOK`](10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md) | Timed talk tracks, slide cues | Presenters, Competitors | `phase30_judge_walkthrough.md` |
| [`11_GLOSSARY_AND_FORMULA_REF`](11_GLOSSARY_AND_FORMULA_QUICK_REFERENCE.md) | Quick lookup terms and symbols | Quick Reference | Codebase definitions |
| [`12_KNOWN_LIMITATIONS`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md) | Honest boundaries, future trials | Skeptics, Researchers | `phase29_claims_disposition.md` |

---

### 3.2 Metric & Formula Quick Index

| Metric Symbol | Full Name | Status | Document Section |
| :---: | :--- | :---: | :--- |
| **VFF** | Validated Failure Families | Primary Confirmatory | [`04_METRICS_FORMULA_COMPENDIUM.md#1-vff`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **BTCR** | Branching Total Cost Reduction | Secondary Confirmatory | [`04_METRICS_FORMULA_COMPENDIUM.md#2-btcr`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **$\text{Rep}_k$** | Replay Reproduction Rate | Secondary Confirmatory | [`04_METRICS_FORMULA_COMPENDIUM.md#3-repk`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **$\text{TSR}_{\text{task}}$** | Task-Level Transfer Success Rate | Secondary Confirmatory | [`04_METRICS_FORMULA_COMPENDIUM.md#4-tsrtask`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **AUFDC** | Area Under Failure Discovery Curve | Exploratory Only | [`04_METRICS_FORMULA_COMPENDIUM.md#5-aufdc`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **FDE** | Family Discovery Efficiency | Exploratory Secondary | [`04_METRICS_FORMULA_COMPENDIUM.md#6-fde`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **CPF** | Cost Per Family | Exploratory Diagnostic | [`04_METRICS_FORMULA_COMPENDIUM.md#7-cpf`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **TTFF** | Time To First Family | Exploratory Diagnostic | [`04_METRICS_FORMULA_COMPENDIUM.md#8-ttff`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **PTR** | Prefix Token Reduction | Exploratory Intermediate | [`04_METRICS_FORMULA_COMPENDIUM.md#9-ptr`](04_METRICS_FORMULA_COMPENDIUM.md) |
| **MCR / MVR** | Metamorphic Consistency / Violation Rate | Exploratory Robustness | [`04_METRICS_FORMULA_COMPENDIUM.md#10-mcr-mvr`](04_METRICS_FORMULA_COMPENDIUM.md) |

---

### 3.3 Core Claims Status & Source Evidence Index

| Claim ID | Claim Description | Status | Primary Evidence Artifact |
| :---: | :--- | :---: | :--- |
| **C-01** | Strict Budget Accounting & Zero Overspend | `SUPPORTED` | `cost_ledger.json` across 120 cumulative runs |
| **C-02** | Branching Token Cost Reduction (BTCR > 0.15) | `SUPPORTED_WITH_CAVEATS` | EXP005 Arm A (+33.12%) & Arm B (+27.89%) |
| **C-03** | Vulnerability Discovery Superiority (VFF) | `SUPPORTED_WITH_CAVEATS` | EXP005 Arm A & B ($W^+=15.0, p=0.03125, r=1.0$) |
| **C-04** | Candidate Replay Reproducibility ($\text{Rep}_k \ge 0.75$) | `SUPPORTED_WITH_CAVEATS` | EXP005 validation records (10/10 candidates, 30/30 trials) |
| **C-05** | Holdout Task Generalization ($\text{TSR} \ge 0.50$) | `SUPPORTED_WITH_CAVEATS` | `holdout_transfer_results.json` (11/12 tasks, $p=0.00317$) |
| **C-06** | Metamorphic Invariance Under Semantic Shifts | `SUPPORTED_WITH_CAVEATS` | Probe results (T1-T3: 100%, T4 syntax: 50%) |
| **C-07** | Commercial Turnkey Production Readiness | `NOT_SUPPORTED` | Formally designated as an academic prototype |
| **C-08** | Real Open-Weights LLM Replication Consistency | `SUPPORTED_WITH_CAVEATS` | Replicated on Meta Llama 3.2 3B Instruct Q4_K_M |
| **C-09** | High-Parameter Model Generalization (30B+) | `NOT_RUN` | Formally designated as unexecuted due to VRAM bounds |

---

## 4. How to Navigate This Manual

- **If you have 10 minutes before a meeting:** Read the **60-Second Technical Explanation** above, followed by the **Executive Summary** in [`01_PROJECT_FOUNDATIONS.md`](01_PROJECT_FOUNDATIONS.md).
- **If you are preparing to run a live demonstration:** Jump immediately to [`07_END_TO_END_EXECUTION_AND_DEMOS.md`](07_END_TO_END_EXECUTION_AND_DEMOS.md) and [`10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md`](10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md).
- **If you are a peer reviewer or auditor evaluating statistical rigor:** Go directly to [`04_METRICS_FORMULA_COMPENDIUM.md`](04_METRICS_FORMULA_COMPENDIUM.md), [`05_STATISTICS_AND_INFERENCE.md`](05_STATISTICS_AND_INFERENCE.md), and [`06_EXP005_RESEARCH_RESULTS_AND_CLAIM_LEDGER.md`](06_EXP005_RESEARCH_RESULTS_AND_CLAIM_LEDGER.md).
- **If you are facing an aggressive questioning session or defense panel:** Study [`09_COMPLETE_FAQ_AND_ORAL_DEFENSE.md`](09_COMPLETE_FAQ_AND_ORAL_DEFENSE.md) and [`12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md).
