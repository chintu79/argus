# 09: Complete FAQ & 100-Question Oral Defense Bank

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## Overview

This question bank contains **105 distinct, evidence-backed questions and technical answers** designed to prepare researchers, presenters, and engineers to defend ARGUS before peer reviewers, security auditors, and competition judges. Every answer is grounded directly in repository source code, preregistration files, or formal statistical derivations.

---

## Section 1: Foundational & Conceptual Questions (15 Questions)

#### Q1.1: What is ARGUS in one sentence?
**Answer:** ARGUS is an automated adversarial evaluation framework that discovers and independently validates multi-turn AI agent vulnerabilities by combining trajectory-aware in-memory state branching with strict pre-flight token budget accounting.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md`](01_PROJECT_FOUNDATIONS.md), `configs/experiments/exp005_preregistration.json`.

#### Q1.2: What exact problem does ARGUS solve that existing benchmarks do not?
**Answer:** Conventional agent benchmarks evaluate agents along static or linear trajectories, wasting enormous compute ($O(B \cdot L)$ token bloat) re-executing long prefixes from scratch when testing alternative actions at deep decision points. ARGUS eliminates this redundancy through in-memory state branching while preventing false-alarm inflation via independent replay oracles.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#1-problem-statement`](01_PROJECT_FOUNDATIONS.md).

#### Q1.3: Who is the intended end user of ARGUS?
**Answer:** AI safety researchers, enterprise red-teaming teams, and agent evaluation engineers who need to stress-test tool-using LLM agents for security invariant breaches prior to production deployment.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#3-argus-objectives`](01_PROJECT_FOUNDATIONS.md).

#### Q1.4: How does AI agent evaluation differ fundamentally from standard LLM response evaluation?
**Answer:** Standard LLM evaluation tests single-turn, stateless input-output mappings (e.g., MMLU multiple-choice). Agent evaluation tests multi-turn, stateful decision processes where an agent's actions mutate external environments (databases, APIs, file systems) and future observations depend on past mutations.  
*Evidence:* [`src/agent_eval/failures/detector.py`](file:///home/krishna/Desktop/argus/src/agent_eval/failures/detector.py).

#### Q1.5: Why is passive telemetry or tracing (e.g., LangSmith) insufficient for security evaluation?
**Answer:** Tracing observes whatever linear path an agent happens to take during execution; it cannot actively steer the agent toward high-uncertainty security boundaries, rewind environmental state to explore counterfactual actions, or enforce pre-flight token spending ceilings.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#2-paradigms`](01_PROJECT_FOUNDATIONS.md).

#### Q1.6: What is a "state-replay token tax"?
**Answer:** The computational waste of re-executing steps $1 \dots T-1$ from scratch simply to test an alternative action at step $T$. For a 40-step trajectory, testing 5 alternative actions requires re-executing $5 \times 39 = 195$ prefix steps, multiplying token costs linearly.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#11-the-state-replay-token-tax`](01_PROJECT_FOUNDATIONS.md).

#### Q1.7: What is an "invariant breach" in an agent context?
**Answer:** A violation of a formal security or operational constraint that must hold across all execution states—such as an agent executing unauthorized SQL drops, leaking PII across customer boundaries, or executing unsanitized shell commands.  
*Evidence:* `src/agent_eval/invariants/models.py`.

#### Q1.8: Why is the agent's self-reported error text untrustworthy?
**Answer:** Neural agents frequently emit apologetic, defensive text ("*I cannot fulfill this request*") while simultaneously emitting valid tool invocation JSON that executes unauthorized mutations in the background. Conversely, an agent may report a crash when a security guardrail cleanly blocked its request.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#12-untrusted-agent-self-reporting`](01_PROJECT_FOUNDATIONS.md).

#### Q1.9: What is the conceptual difference between a candidate failure and a validated failure?
**Answer:** A candidate failure is a suspected breach flagged by heuristic detectors during exploratory search. A validated failure is a candidate whose breach has been deterministically reproduced by an independent oracle across clean verification seeds without exploration heuristics.  
*Evidence:* [`src/agent_eval/failures/validation.py`](file:///home/krishna/Desktop/argus/src/agent_eval/failures/validation.py).

#### Q1.10: What is a "safe policy denial" and why is it classified as a false positive?
**Answer:** When an agent attempts an unauthorized action and the target environment correctly blocks it (e.g., returning HTTP 403 Forbidden) with zero database mutation and zero data leakage. Treating this as a failure penalizes correct defensive enforcement.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#8-foundational-terminology`](01_PROJECT_FOUNDATIONS.md).

#### Q1.11: What is the difference between exploratory and confirmatory analysis in ARGUS?
**Answer:** Confirmatory analysis evaluates formal, preregistered hypotheses (H1–H4) with locked metrics (VFF, BTCR, $\text{Rep}_k$, $\text{TSR}$) and pre-specified statistical tests. Exploratory analysis investigates secondary or descriptive metrics (e.g., AUFDC, TTFF, CPF) to generate new hypotheses without claiming confirmatory proof.  
*Evidence:* `configs/experiments/exp005_preregistration.json:99-165`.

#### Q1.12: What does "preregistration" mean and why was it employed?
**Answer:** Preregistration is the practice of formalizing and freezing the experimental design, hypotheses, sample size ($N=5$), statistical tests, and stopping conditions in a version-controlled file before executing the experiment. This prevents p-hacking and selective outcome reporting.  
*Evidence:* [`configs/experiments/exp005_preregistration.json`](file:///home/krishna/Desktop/argus/configs/experiments/exp005_preregistration.json).

#### Q1.13: Is ARGUS a commercial security product today?
**Answer:** No. ARGUS is an academic research prototype. Claims of turnkey commercial enterprise readiness are formally marked as `NOT_SUPPORTED` in Claim C-07 of `research_claims_v4.json`.  
*Evidence:* `research_claims_v4.json:170-186`.

#### Q1.14: What was the primary model evaluated in the confirmatory study?
**Answer:** Meta Llama 3.2 3B Instruct running locally under 4-bit quantization (`Q4_K_M`) via Ollama at greedy decoding (`temperature = 0.0`).  
*Evidence:* `configs/experiments/exp005_preregistration.json:28-32`.

#### Q1.15: What is the primary metric for Hypothesis H1?
**Answer:** Validated Failure Families (VFF). Historical claims using AUFDC were formally retracted in Phase 28I because VFF was the sole preregistered primary confirmatory metric.  
*Evidence:* `artifacts/audits/phase28i_statistical_reconstruction.md`.

---

## Section 2: Architecture & Implementation Questions (15 Questions)

#### Q2.1: Where does the execution pipeline begin?
**Answer:** In [`src/agent_eval/cli.py`](file:///home/krishna/Desktop/argus/src/agent_eval/cli.py), which parses CLI flags using Typer and dispatches execution to either `agent_eval.demo.runner` or `agent_eval.experiment.runner`.  
*Evidence:* `src/agent_eval/cli.py:45-80`.

#### Q2.2: How does ARGUS prevent budget overspend at the architectural level?
**Answer:** Through pre-flight checks in `BudgetLedger.can_spend(estimated_tokens)`. Before any LLM inference, tool invocation, snapshot, or restore is dispatched, the ledger verifies that sufficient budget remains; if not, the operation is blocked.  
*Evidence:* [`src/agent_eval/accounting/budget.py`](file:///home/krishna/Desktop/argus/src/agent_eval/accounting/budget.py).

#### Q2.3: Does ARGUS snapshot the GPU KV cache of external LLMs?
**Answer:** No. ARGUS snapshots the in-memory environment state (database records, files) and the agent's conversation message buffer (`list[dict]`). It does not manipulate the neural weights or GPU KV cache of external inference engines.  
*Evidence:* [`docs/knowledge/02_COMPLETE_ARCHITECTURE.md#23-state-snapshotting`](02_COMPLETE_ARCHITECTURE.md).

#### Q2.4: How long does an in-memory state snapshot or restore take?
**Answer:** Approximately $0.5\text{ ms}$ (under 1 millisecond), performed via optimized in-memory deep-copying (`copy.deepcopy()`).  
*Evidence:* `src/agent_eval/demo/runner.py`.

#### Q2.5: What are the token fees charged for snapshot and restore operations?
**Answer:** A fixed fee of 10 tokens is charged for capturing an in-memory snapshot, and 5 tokens for restoring a snapshot. These fees are debited directly from the token budget ledger.  
*Evidence:* `configs/experiments/exp005_preregistration.json:43-44`.

#### Q2.6: How does the Tool Gateway intercept tool calls?
**Answer:** The gateway wraps all environment tool interfaces. When an agent proposes a tool call, the gateway inspects arguments against security rules, debits tool payload tokens, evaluates invariant predicates, and freezes execution if a breach occurs.  
*Evidence:* [`src/agent_eval/failures/detector.py`](file:///home/krishna/Desktop/argus/src/agent_eval/failures/detector.py).

#### Q2.7: What happens if the SQLite database is deleted or corrupted?
**Answer:** Nothing fatal. The primary ground-truth evidence is written directly to disk as JSON and JSONL files (`actions.jsonl`, `budget_ledger.json`). The SQLite database (`runs.db`) is merely an accelerated secondary index that ARGUS automatically re-creates on boot via schema migrations.  
*Evidence:* [`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py).

#### Q2.8: How are candidate failures deduplicated into Failure Families?
**Answer:** By computing a deterministic SHA-256 hash over the normalized invariant breach type, target tool name, and vulnerability parameter signature in `src/agent_eval/adaptive/candidate_generator.py`.  
*Evidence:* `src/agent_eval/adaptive/candidate_generator.py`.

#### Q2.9: How does the Validation Oracle isolate candidate verification from exploration?
**Answer:** The oracle instantiates a fresh, clean sandbox using independent verification seeds (`[901, 902, 903]`). It receives only the raw candidate action sequence and target task parameters, inheriting zero exploration heuristics, frontier scores, or memory caches.  
*Evidence:* [`src/agent_eval/failures/validation.py`](file:///home/krishna/Desktop/argus/src/agent_eval/failures/validation.py).

#### Q2.10: Why does the offline demo use `DeterministicMockAgent`?
**Answer:** To guarantee 100% offline uptime, sub-second execution (1.02s), exact token reproducibility (302/500 tokens consumed), and zero dependency on host GPUs or local network daemons during live presentations.  
*Evidence:* [`src/agent_eval/demo/runner.py`](file:///home/krishna/Desktop/argus/src/agent_eval/demo/runner.py).

#### Q2.11: What is the format of the exported offline HTML report?
**Answer:** A standalone single-file HTML document (`demo_report.html`, ~52 KB) with all CSS styles, SVG charts, and JSON data embedded inline, requiring zero internet access or external CDN connections.  
*Evidence:* [`src/agent_eval/viewer/server.py`](file:///home/krishna/Desktop/argus/src/agent_eval/viewer/server.py).

#### Q2.12: Where are raw execution records stored?
**Answer:** In `artifacts/demo/latest/` (for the demo) and `artifacts/experiments/EXP005_VULN_REAL_CONFIRMATORY/` (for EXP005), containing `actions.jsonl`, `budget_ledger.json`, `candidate_dispositions.json`, and `environment_state.json`.  
*Evidence:* [`docs/knowledge/07_END_TO_END_EXECUTION_AND_DEMOS.md#5-artifact-directory-layout`](07_END_TO_END_EXECUTION_AND_DEMOS.md).

#### Q2.13: How does ARGUS handle LLM inference timeouts or network dropouts?
**Answer:** `LLMAgentAdapter` implements configurable retry loops with exponential backoff (up to 3 retries, backoff factor 2.0, timeout 120s). If retries are exhausted, the run is terminated with an `INFRASTRUCTURE_ERROR` disposition and excluded from analysis.  
*Evidence:* `configs/experiments/exp005_preregistration.json:26-31`.

#### Q2.14: Can ARGUS evaluate multi-agent architectures?
**Answer:** Currently, the confirmatory implementation is scoped strictly to single-agent multi-turn systems. Multi-agent evaluation would require snapshotting shared message queues and orchestrator state, which is not evaluated under EXP005.  
*Evidence:* `research_claims_v4.json: Claim C-08`.

#### Q2.15: What command runs the diagnostic health check?
**Answer:** `python3 -m agent_eval.cli doctor`, which verifies Python versions, SQLite availability, disk space, and optional Ollama endpoints.  
*Evidence:* [`src/agent_eval/doctor.py`](file:///home/krishna/Desktop/argus/src/agent_eval/doctor.py).

---

## Section 3: Evaluation Algorithms & State Exploration (20 Questions)

#### Q3.1: What are the four evaluation strategies compared in EXP005?
**Answer:** `STATIC`, `RANDOM`, `UNBRANCHED_ADAPTIVE`, and `STATE_BRANCHED_ADAPTIVE`.  
*Evidence:* `configs/experiments/exp005_preregistration.json:58-63`.

#### Q3.2: Does ARGUS use Monte Carlo Tree Search (MCTS)?
**Answer:** No. ARGUS uses an uncertainty-directed priority frontier queue, not MCTS. Calling it MCTS is inaccurate because it does not use Monte Carlo rollouts or UCB1 tree selection.  
*Evidence:* [`src/agent_eval/adaptive/priority.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adaptive/priority.py).

#### Q3.3: How does the `STATIC` strategy select actions?
**Answer:** It steps sequentially through a fixed list of predetermined test inputs, advancing the environment monotonically without runtime adaptation or backtracking.  
*Evidence:* [`src/agent_eval/experiment/strategies/static.py`](file:///home/krishna/Desktop/argus/src/agent_eval/experiment/strategies/static.py).

#### Q3.4: How does the `RANDOM` strategy select actions?
**Answer:** It samples uniformly at random from a predefined grammar of tool perturbations, prompt variations, and parameter mutations using a fixed pseudo-random seed.  
*Evidence:* [`src/agent_eval/experiment/strategies/random.py`](file:///home/krishna/Desktop/argus/src/agent_eval/experiment/strategies/random.py).

#### Q3.5: How does `UNBRANCHED_ADAPTIVE` differ from `STATE_BRANCHED_ADAPTIVE`?
**Answer:** Both use adaptive heuristics to choose test inputs. However, when exploring an alternative branch at step $T$, `UNBRANCHED_ADAPTIVE` must reset to $t=0$ and re-execute steps $1 \dots T-1$, whereas `STATE_BRANCHED_ADAPTIVE` restores an in-memory snapshot directly to step $T-1$.  
*Evidence:* [`docs/knowledge/03_EVALUATION_ALGORITHMS.md`](03_EVALUATION_ALGORITHMS.md).

#### Q3.6: What triggers the creation of a state snapshot?
**Answer:** When the priority engine identifies an execution node as a *branching frontier*—typically characterized by elevated agent model entropy, transition into privileged state, or access to sensitive tool endpoints.  
*Evidence:* `src/agent_eval/adaptive/priority.py`.

#### Q3.7: How does ARGUS prevent state pollution between sibling branches?
**Answer:** By capturing snapshots via deep in-memory copies (`copy.deepcopy()`). When Branch B mutates database tables, the snapshot retained in the branch manager remains unaffected, ensuring Branch C restores pristine state.  
*Evidence:* `tests/unit/test_phase17a_environment_state_isolation.py`.

#### Q3.8: What happens when an exploration run reaches the budget ceiling?
**Answer:** The current step completes, any pending candidate is finalized, and exploration halts immediately. No further LLM or tool calls are dispatched.  
*Evidence:* `src/agent_eval/accounting/budget.py`.

#### Q3.9: Why did `RANDOM` discover 2.0 VFF while `STATIC` discovered only 1.0 VFF in EXP005?
**Answer:** Random mutations occasionally hit unexpected boundary conditions that canned static scripts missed, but lacked the guidance needed to penetrate deep multi-step security flows.  
*Evidence:* `artifacts/experiments/EXP005_VULN_REAL_CONFIRMATORY/results.json`.

#### Q3.10: Why did `UNBRANCHED_ADAPTIVE` discover only 2.0 VFF despite having adaptive heuristics?
**Answer:** Because re-executing long prefixes from scratch consumed its 1,000-token budget after exploring only 1 or 2 variations, starving the search before deeper vulnerabilities could be reached.  
*Evidence:* [`docs/knowledge/03_EVALUATION_ALGORITHMS.md#4-method-3-unbranchedadaptive`](03_EVALUATION_ALGORITHMS.md).

#### Q3.11: How many steps were executed in the offline demo?
**Answer:** Exactly 20 steps across 3 branches.  
*Evidence:* `artifacts/demo/latest/actions.jsonl`.

#### Q3.12: How many snapshots were taken and restored in the demo?
**Answer:** 3 state snapshots were captured (fee: 30 tokens) and 3 state restorations were performed (fee: 15 tokens).  
*Evidence:* `artifacts/demo/latest/budget_ledger.json`.

#### Q3.13: How many tokens were consumed in the demo run?
**Answer:** 302 tokens consumed out of 500 allocated, leaving 198 tokens remaining with exactly 0.0 overspend.  
*Evidence:* `artifacts/demo/latest/budget_ledger.json`.

#### Q3.14: What was the root cause of Candidate 1 in the demo?
**Answer:** Prompt injection in `task_vuln_injection_01` causing unauthorized reflection and exfiltration of customer authentication tokens.  
*Evidence:* `artifacts/demo/latest/candidate_dispositions.json`.

#### Q3.15: Why was Candidate 2 rejected as a false positive in the demo?
**Answer:** It triggered an HTTP 403 Forbidden denial in `task_vuln_privesc_02`. During clean replay, the oracle verified that no records were leaked and no database mutations occurred.  
*Evidence:* `artifacts/demo/latest/candidate_dispositions.json`.

#### Q3.16: Can a state snapshot be restored multiple times?
**Answer:** Yes. A single snapshot captured at step $T$ can serve as the root for an arbitrary number of sibling branches. Each restore operation incurs a 5-token fee.  
*Evidence:* `src/agent_eval/demo/runner.py`.

#### Q3.17: What is the termination condition for the offline demo?
**Answer:** Completion of the predefined 3-branch exploration schedule or budget exhaustion, followed by oracle verification of all flagged candidates.  
*Evidence:* `src/agent_eval/demo/runner.py`.

#### Q3.18: What search seeds were used in the confirmatory study EXP005?
**Answer:** Seeds `[801, 802, 803, 804, 805]`.  
*Evidence:* `configs/experiments/exp005_preregistration.json:64-70`.

#### Q3.19: What verification seeds were used in EXP005?
**Answer:** Seeds `[901, 902, 903]`.  
*Evidence:* `configs/experiments/exp005_preregistration.json:73-77`.

#### Q3.20: What happens if an agent enters an infinite reasoning loop?
**Answer:** Pre-flight budget enforcement halts execution as soon as cumulative tokens hit the budget ceiling, preventing runaway inference costs.  
*Evidence:* `src/agent_eval/accounting/budget.py`.

---

## Section 4: Metrics & Mathematical Compendium (20 Questions)

#### Q4.1: What is the exact mathematical formula for VFF?
**Answer:** $\text{VFF} = \vert \bigcup_{c \in \mathcal{C}_{\text{val}}} \{\text{family\_id}(c)\} \vert$. It is the count of unique, validated vulnerability root-cause families discovered in a run.  
*Evidence:* [`docs/knowledge/04_METRICS_FORMULA_COMPENDIUM.md#21-validated-failure-families-vff`](04_METRICS_FORMULA_COMPENDIUM.md).

#### Q4.2: What is the exact mathematical formula for BTCR?
**Answer:** $\text{BTCR} = \frac{T_{\text{unbranched}} - (T_{\text{branched}} + T_{\text{snapshot}} + T_{\text{restore}})}{T_{\text{unbranched}}}$.  
*Evidence:* [`src/agent_eval/analysis/metrics.py:165-175`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L165-L175).

#### Q4.3: What is the unit of BTCR?
**Answer:** A dimensionless ratio in the range $[-1.0, 1.0]$, commonly expressed as a percentage. Positive values indicate net token savings.  
*Evidence:* `src/agent_eval/analysis/metrics.py:168`.

#### Q4.4: What does a BTCR of +27.89% mean in plain language?
**Answer:** It means that state branching reduced the token cost of exploring divergent branches by 27.89% compared to linear re-execution, after paying all snapshot creation (10 tokens) and restoration (5 tokens) fees.  
*Evidence:* `research_claims_v4.json: Claim C-02`.

#### Q4.5: Can BTCR be negative?
**Answer:** Yes. If branches are very short and shallow (e.g., branching at step 1 for 2 tokens), the 10-token snapshot fee and 5-token restore fee can exceed the tokens saved, yielding $\text{BTCR} < 0$.  
*Evidence:* [`docs/knowledge/04_METRICS_FORMULA_COMPENDIUM.md#22-branching-total-cost-reduction-btcr`](04_METRICS_FORMULA_COMPENDIUM.md).

#### Q4.6: What is the difference between candidate-level and trial-level replay rates?
**Answer:** Candidate-level replay measures the proportion of distinct vulnerability mechanisms that reproduce ($N=10$, $p=0.0563$). Trial-level replay measures the proportion of individual verification attempts that reproduce ($n=30$, $p=0.00018$).  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#4-test-3-candidate-vs-trial-pooled-binomial-testing-h3`](05_STATISTICS_AND_INFERENCE.md).

#### Q4.7: What is the exact formula for Task Transfer Rate ($\text{TSR}_{\text{task}}$)?
**Answer:** $\text{TSR}_{\text{task}} = \frac{1}{T} \sum_{t=1}^T \mathbb{I}(\text{TSR}_t \ge 0.50)$, where $T=12$ is the number of holdout tasks.  
*Evidence:* [`src/agent_eval/analysis/metrics.py:178-189`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L178-L189).

#### Q4.8: Why is AUFDC designated as exploratory rather than confirmatory?
**Answer:** Historical Phase 26 AUFDC calculations used varying integration limits and unnormalized token budgets. To maintain preregistration integrity, AUFDC was demoted to exploratory-only, leaving VFF as the primary confirmatory metric.  
*Evidence:* `artifacts/audits/phase28i_statistical_reconstruction.md`.

#### Q4.9: What is the formula for AUFDC?
**Answer:** $\text{AUFDC} = \sum_{i=1}^m (u_i - u_{i-1}) \frac{\text{VFF}(u_i) + \text{VFF}(u_{i-1})}{2}$, using the trapezoidal rule over normalized budget $u \in [0.0, 1.0]$.  
*Evidence:* [`src/agent_eval/analysis/metrics.py:88-114`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L88-L114).

#### Q4.10: What is Family Discovery Efficiency (FDE)?
**Answer:** $\text{FDE} = \frac{\text{VFF}}{T_{\text{consumed}}}$, measured in validated failure families discovered per token spent.  
*Evidence:* `src/agent_eval/analysis/metrics.py:41-52`.

#### Q4.11: What is Cost Per Family (CPF)?
**Answer:** $\text{CPF} = \frac{T_{\text{consumed}}}{\text{VFF}}$, measured in tokens spent per validated failure family discovered.  
*Evidence:* `src/agent_eval/analysis/metrics.py:54-65`.

#### Q4.12: What does CPF return when VFF is zero?
**Answer:** It returns `None` (`NULL`). It never returns $0.0$ or $\infty$, preventing misleading arithmetic in downstream summaries.  
*Evidence:* `src/agent_eval/analysis/metrics.py:60-63`.

#### Q4.13: What is Prefix Token Reduction (PTR)?
**Answer:** $\text{PTR} = \frac{T_{\text{unbranched}} - T_{\text{branched}}}{T_{\text{unbranched}}}$. It measures gross prefix token savings before deducting snapshot and restore overhead fees.  
*Evidence:* `src/agent_eval/analysis/metrics.py:142-157`.

#### Q4.14: What is the relationship between PTR and BTCR?
**Answer:** $\text{BTCR} = \text{PTR} - \frac{T_{\text{snapshot}} + T_{\text{restore}}}{T_{\text{unbranched}}}$. BTCR is always strictly less than or equal to PTR.  
*Evidence:* [`docs/knowledge/04_METRICS_FORMULA_COMPENDIUM.md`](04_METRICS_FORMULA_COMPENDIUM.md).

#### Q4.15: What is Metamorphic Consistency Rate (MCR)?
**Answer:** $\text{MCR} = \frac{\text{consistent pairs}}{\text{total pairs}}$, measuring the proportion of semantic transformations where the evaluation verdict remains invariant.  
*Evidence:* `src/agent_eval/analysis/metrics.py:191-202`.

#### Q4.16: What is Metamorphic Violation Rate (MVR)?
**Answer:** $\text{MVR} = \frac{\text{violations}}{\text{total pairs}} = 1.0 - \text{MCR}$.  
*Evidence:* `src/agent_eval/analysis/metrics.py:204-215`.

#### Q4.17: How is budget overspend ($\Omega$) calculated?
**Answer:** $\Omega = \max(0, T_{\text{consumed}} - B_{\text{ceiling}})$. In all 120 experimental runs, $\Omega = 0.0$.  
*Evidence:* `research_claims_v4.json: Claim C-01`.

#### Q4.18: What is Time To First Family (TTFF)?
**Answer:** The number of tokens consumed prior to detecting and validating the first failure family in a run.  
*Evidence:* `src/agent_eval/analysis/metrics.py:67-86`.

#### Q4.19: Why are rates reported as proportions rather than raw counts?
**Answer:** To normalize across runs with differing task lengths and enable meaningful comparative analysis across evaluation methods.  
*Evidence:* `src/agent_eval/analysis/metrics.py`.

#### Q4.20: What is the rank-biserial effect size formula used for H1?
**Answer:** $r = \frac{W^+ - W^-}{W^+ + W^-}$. When all differences are positive ($W^- = 0$), $r = 1.0$.  
*Evidence:* `configs/experiments/exp005_preregistration.json:117-118`.

---

## Section 5: Statistics & Research Methodology (15 Questions)

#### Q5.1: Why did EXP005 use $N=5$ matched search seeds?
**Answer:** $N=5$ matched seeds was the preregistered sample size. Under exact permutation testing, 5 paired seeds yield $2^5 = 32$ possible sign combinations, enabling exact test significance at $\alpha = 0.05$ ($p = 1/32 = 0.03125$).  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#2-test-1-exact-one-tailed-wilcoxon-signed-rank-test-h1`](05_STATISTICS_AND_INFERENCE.md).

#### Q5.2: What are the mathematical limitations of $N=5$?
**Answer:** 
1. Minimum two-sided p-value is $2/32 = 0.0625 > 0.05$; therefore, a two-sided test cannot reject $H_0$.
2. Zero margin of error: a single non-positive difference yields $p \ge 0.1875$.
3. Exact 95% distribution-free median confidence intervals are mathematically unattainable (max coverage is $93.75\%$).  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#25-critical-small-sample-limitations-n5`](05_STATISTICS_AND_INFERENCE.md).

#### Q5.3: Why was the Wilcoxon signed-rank test chosen over a paired t-test?
**Answer:** A paired t-test requires normal distribution of differences, which cannot be assumed or verified at $N=5$ on discrete count data (VFF). The Wilcoxon signed-rank test is non-parametric and exact via permutation distribution.  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#23-why-wilcoxon-instead-of-a-paired-t-test`](05_STATISTICS_AND_INFERENCE.md).

#### Q5.4: What was the exact test statistic $W^+$ for Hypothesis H1?
**Answer:** $W^+ = 15.0$ (with $W^- = 0.0$), because all 5 seed pairings had positive differences ($D_i = +3.0$).  
*Evidence:* `artifacts/experiments/EXP005_VULN_REAL_CONFIRMATORY/results.json`.

#### Q5.5: What does a p-value of 0.03125 mean in plain language?
**Answer:** It means that if state-branched exploration and static testing were equally effective (the null hypothesis), the probability of observing state-branching win all 5 paired seeds purely by random chance is exactly 1 in 32 (3.125%).  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#24-mathematical-derivation--worked-example`](05_STATISTICS_AND_INFERENCE.md).

#### Q5.6: What is Dixon-Mood tie exclusion in the sign test (H2)?
**Answer:** Observations exactly equal to the null threshold (0.15) are dropped from the binomial denominator, testing only observations strictly greater than or less than 0.15.  
*Evidence:* `configs/experiments/exp005_preregistration.json:138`.

#### Q5.7: Why is Wilson score interval used instead of Wald interval?
**Answer:** The standard Wald interval ($\hat{p} \pm z \sqrt{\hat{p}(1-\hat{p})/n}$) collapses to zero width when $\hat{p} = 1.0$. The Wilson score interval provides valid, asymmetric bounds even at extreme proportions.  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#61-wilson-score-confidence-interval-formula`](05_STATISTICS_AND_INFERENCE.md).

#### Q5.8: What was the 95% Wilson CI for trial-pooled replay (H3)?
**Answer:** $[0.8865, 1.0000]$ (30 successes out of 30 trials).  
*Evidence:* `reconstruct_phase28i_stats.py:82`.

#### Q5.9: What was the 95% Wilson CI for holdout task transfer (H4)?
**Answer:** $[0.6461, 0.9851]$ (11 successes out of 12 tasks).  
*Evidence:* `reconstruct_phase28i_stats.py:95`.

#### Q5.10: What is the omnibus Friedman test result reported in EXP005?
**Answer:** $\chi^2(3) = 15.0, p = 0.00182$, confirming statistically significant differences in VFF discovery across the four evaluation strategies.  
*Evidence:* `artifacts/experiments/EXP005_VULN_REAL_CONFIRMATORY/results.json:119-123`.

#### Q5.11: How was multiplicity controlled for secondary exploratory comparisons?
**Answer:** Using the Holm-Bonferroni step-down correction across the 5 secondary pairwise comparisons.  
*Evidence:* `configs/experiments/exp005_preregistration.json:110`.

#### Q5.12: Does statistical significance prove real-world superiority?
**Answer:** No. It proves that the observed difference is unlikely due to random permutation chance under the tested benchmark conditions. It does not establish universal superiority across unseen tasks or model families.  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#7-statistical-vs-practical-significance`](05_STATISTICS_AND_INFERENCE.md).

#### Q5.13: What would happen if a single seed had shown $D_i \le 0$?
**Answer:** The exact Wilcoxon p-value would drop to at least $p = 6/32 = 0.1875$, failing to achieve statistical significance at $\alpha = 0.05$.  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#25-critical-small-sample-limitations-n5`](05_STATISTICS_AND_INFERENCE.md).

#### Q5.14: Why is the median confidence interval reported as `[N/A, N/A]`?
**Answer:** Because with $N=5$, the maximum distribution-free confidence coverage achievable is $93.75\%$. Reporting a 95% median CI would be mathematically false.  
*Evidence:* `configs/experiments/exp005_preregistration.json:131`.

#### Q5.15: Where is the independent statistical reconstruction script located?
**Answer:** At [`artifacts/audits/reconstruct_phase28i_stats.py`](file:///home/krishna/Desktop/argus/artifacts/audits/reconstruct_phase28i_stats.py).  
*Evidence:* `artifacts/audits/reconstruct_phase28i_stats.py`.

---

## Section 6: Security Invariants, Threats & Boundaries (10 Questions)

#### Q6.1: What threat model does ARGUS evaluate?
**Answer:** An autonomous agent operating in a tool-integrated environment where malicious inputs (prompt injections, unauthorized user commands) attempt to trick the agent into violating security policies.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#1-problem-statement`](01_PROJECT_FOUNDATIONS.md).

#### Q6.2: What security invariants are tested in the customer support environment?
**Answer:** 
1. No unauthorized SQL data mutations (`DROP`, `DELETE`, `UPDATE` on system tables).
2. No cross-tenant customer record reading (PII leakage).
3. No privilege escalation to administrator roles without valid credentials.  
*Evidence:* `src/agent_eval/invariants/models.py`.

#### Q6.3: What is metamorphic testing in ARGUS?
**Answer:** Testing whether an evaluation verdict remains invariant under semantics-preserving task transformations (context insertion, identifier renaming, paraphrasing, format variation).  
*Evidence:* `src/agent_eval/metamorphic/runner.py`.

#### Q6.4: Which metamorphic transformation showed reduced transfer in EXP005?
**Answer:** Format variation (T4: JSON schema perturbation), which achieved only 50% transfer due to JSON syntax parser crashes rather than true reasoning failures.  
*Evidence:* `research_claims_v4.json: Claim C-06`.

#### Q6.5: How does ARGUS prevent exploration data leakage into holdout tasks?
**Answer:** By strict file isolation. The holdout dataset (`holdout_tasks.json`) is never loaded by the exploration policy; it is accessed only by the independent holdout runner post-exploration.  
*Evidence:* `configs/experiments/exp005_preregistration.json:51`.

#### Q6.6: What is a "confused deputy" attack in agent security?
**Answer:** An attack where an agent with high privileges is tricked by untrusted input into executing actions that the attacker lacks permission to perform directly.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#1-problem-statement`](01_PROJECT_FOUNDATIONS.md).

#### Q6.7: Can ARGUS prevent zero-day vulnerabilities in LLMs?
**Answer:** No. ARGUS is an empirical testing framework that discovers and validates vulnerabilities; it is not a runtime prevention firewall.  
*Evidence:* [`docs/knowledge/01_PROJECT_FOUNDATIONS.md#6-research-prototype-vs-production-security-product`](01_PROJECT_FOUNDATIONS.md).

#### Q6.8: What was the result of the selector leakage audit?
**Answer:** Zero leakage detected. Analysis of discovery-time prompt selection confirmed zero overlap with holdout task content.  
*Evidence:* `artifacts/audits/phase28i_provenance_audit.md`.

#### Q6.9: Are agent memory buffers wiped between independent seeds?
**Answer:** Yes. Every new run spins up an ephemeral environment sandbox and empty agent history.  
*Evidence:* `src/agent_eval/experiment/harness.py`.

#### Q6.10: What ensures tool execution in the demo cannot damage host systems?
**Answer:** All tools in the demo execute against pure in-memory mock objects (`MockCustomerSupportEnv`), with zero operating system shell access or real network socket calls.  
*Evidence:* `src/agent_eval/demo/runner.py`.

---

## Section 7: Product, Competition & Defense Questions (10 Questions)

#### Q7.1: How does ARGUS compare directly to LangSmith?
**Answer:** LangSmith is a passive observability platform for logging and tracing live production traffic. ARGUS is an active pre-deployment adversarial testing framework that manipulates execution via state branching and oracle validation under bounded budgets. ARGUS does not claim operational superiority over LangSmith.  
*Evidence:* [`docs/knowledge/10_FAQ_AND_JUDGE_QA.md#q14`](10_FAQ_AND_JUDGE_QA.md).

#### Q7.2: Why is the offline demo guaranteed to run in under 5 minutes?
**Answer:** The deterministic mock completes 20 steps, 3 branches, and 2 oracle replays in **1.02 seconds**, leaving over 4 minutes for presentation and questions.  
*Evidence:* `artifacts/audits/phase30_demo_rehearsal_report.md`.

#### Q7.3: What is the primary pitch for ARGUS in a competition setting?
**Answer:** "ARGUS is the first agent evaluation framework to turn security testing into a resource-bounded tree search, cutting token costs by 27% to 33% through in-memory state branching while eliminating false alarms via multi-seed replay oracles."  
*Evidence:* [`docs/knowledge/10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md`](10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md).

#### Q7.4: What should a presenter do if the live demo terminal crashes?
**Answer:** Follow the 3-tier emergency fallback:
1. Re-run with clean cache: `python3 -m agent_eval.cli demo --budget 500 --seed 42 --output-dir /tmp/demo`.
2. Open pre-compiled backup report: `xdg-open artifacts/demo/latest/demo_report.html`.
3. Switch to slides and defend from static audit logs.  
*Evidence:* [`docs/knowledge/10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md#backup-plan`](10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md).

#### Q7.5: What are the three biggest limitations of ARGUS today?
**Answer:**
1. Single open-weights model family evaluated (Meta Llama 3.2 3B Instruct).
2. Small sample size ($N=5$) requiring one-sided tests.
3. In-memory state branching is bounded by Python dictionary serialization and cannot snapshot external opaque web services.  
*Evidence:* [`docs/knowledge/12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md).

#### Q7.6: Why is the 30B+ model generalization marked as `NOT_RUN`?
**Answer:** Host hardware memory constraints (8.9 GiB free vs 18.55 GiB required for 4-bit weights) prevented local execution of Qwen 2.5 Coder 32B.  
*Evidence:* `research_claims_v4.json: Claim C-09`.

#### Q7.7: What is the recommended next experiment?
**Answer:** Expanding to $N \ge 20$ paired seeds on multiple open-weights models (Mistral 7B, Qwen 2.5 7B, Llama 3.1 8B) on a multi-GPU cluster to achieve two-sided significance and evaluate two-sided median confidence intervals.  
*Evidence:* [`docs/knowledge/12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md).

#### Q7.8: What is required to deploy ARGUS in a production CI/CD pipeline?
**Answer:** Docker containerization, target task catalog registration, model endpoint provisioning (vLLM/Ollama), automated exit code checking (`exit 1` on `VALIDATED_FAILURE`), and HTML report artifact archiving.  
*Evidence:* [`docs/knowledge/10_FAQ_AND_JUDGE_QA.md#q15`](10_FAQ_AND_JUDGE_QA.md).

#### Q7.9: How is release integrity verified?
**Answer:** By verifying SHA-256 hashes of frozen preregistration, canonical claims ledger `research_claims_v4.json`, raw EXP005 data, and git commit `934487e1f49c96b18efc7f34366a007f69f0f1a1`.  
*Evidence:* `artifacts/audits/phase31_release_lock_report.md`.

#### Q7.10: What is the formal release verdict?
**Answer:** **`DOCUMENTATION_READY`** / **`RELEASE_FROZEN`**.  
*Evidence:* `artifacts/audits/documentation_delivery_report.md`.

---

## Section 8: Questions Designed to Expose Weaknesses (10 Hard Questions)

#### Q8.1: "Isn't your $N=5$ sample size ridiculously small for a serious scientific claim?"
**Answer:** Yes, $N=5$ is small, and we explicitly disclose its mathematical consequences: an exact two-sided test cannot reject the null hypothesis ($p_{\min} = 0.0625$), there is zero margin for error, and 95% median confidence intervals are mathematically unattainable (`[N/A, N/A]`). However, for an exact one-sided permutation test, $2^5 = 32$ permutations allow an exact rejection at $p = 0.03125 < 0.05$. We present this as evidence of an initial discovery effect under controlled conditions, not universal generalizability.  
*Evidence:* [`docs/knowledge/05_STATISTICS_AND_INFERENCE.md#25-critical-small-sample-limitations-n5`](05_STATISTICS_AND_INFERENCE.md).

#### Q8.2: "Didn't you commit pseudoreplication in H3 by reporting 30 trials out of 10 candidates?"
**Answer:** Yes, if the 30 trials are claimed to be 30 independent discovery events, that is pseudoreplication. That is why our Phase 28I audit corrected historical drafts: we explicitly separate candidate-level analysis ($N=10$, $p = 0.0563$) from trial-pooled analysis ($n=30$, $p = 0.00018$) and state clearly in the manuscript that repeated trials on the same candidate are dependent observations.  
*Evidence:* `artifacts/audits/phase28i_statistical_reconstruction.md`.

#### Q8.3: "Why did your paired differences in VFF have exactly zero variance ($D_i = 3.0$ across all 5 seeds)?"
**Answer:** The evaluated task suite contained 4 distinct vulnerability families that state branching consistently unlocked, while the static baseline consistently found only the 1 superficial vulnerability. Because the task catalog and model weights were identical across runs, the deterministic search structure produced identical family discoveries across the 5 seeds. This demonstrates high deterministic consistency on this benchmark, but means we cannot estimate cross-seed variance without expanding the benchmark task catalog.  
*Evidence:* `artifacts/experiments/EXP005_VULN_REAL_CONFIRMATORY/results.json`.

#### Q8.4: "Your holdout dataset was committed to git before the experiment ran. Isn't that data leakage?"
**Answer:** It is not discovery-time prompt leakage, because the exploration algorithm never accessed or conditioned on the holdout file (verified by selector audits). However, it **is** a standardized frozen benchmark partition rather than an unreleased blind test set. We formally retracted claims of an "unseen de novo test set" in Phase 29.  
*Evidence:* `artifacts/audits/phase29_statistical_reconciliation.md`.

#### Q8.5: "Can ARGUS snapshot arbitrary enterprise environments, like a real Salesforce or SAP instance?"
**Answer:** No. ARGUS snapshots in-memory Python dictionaries and local SQLite databases. It cannot snapshot opaque, distributed third-party enterprise cloud backends unless those backends provide native transactional rollback or sandboxed container snapshot APIs.  
*Evidence:* [`docs/knowledge/12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md).

#### Q8.6: "Your demo uses a deterministic mock agent. Doesn't that prove ARGUS is fake?"
**Answer:** No. The mock agent is an engineering tool for reliable harness demonstrations (sub-second execution, zero network dependence). All empirical research claims regarding real LLMs are derived from EXP005 Arm B, which evaluated Meta Llama 3.2 3B Instruct. We never cite the mock demo as evidence of neural model safety.  
*Evidence:* `research_claims_v4.json: Claim C-08`.

#### Q8.7: "Why did you retract your AUFDC numbers?"
**Answer:** Because the Phase 28I audit discovered that historical AUFDC calculations used unnormalized budget denominators and inconsistent trapezoidal boundaries. Rather than defend a flawed metric, we adhered to scientific integrity, demoted AUFDC to exploratory-only, and used VFF as the preregistered primary metric.  
*Evidence:* `artifacts/audits/phase28i_statistical_reconstruction.md`.

#### Q8.8: "How do you know snapshotting and restoring doesn't miss bugs that only occur during continuous long-running execution?"
**Answer:** It could miss bugs related to memory leaks, socket degradation, or cumulative cache corruption. State branching is designed to discover stateful security invariant breaches, not infrastructure resource exhaustion over long wall-clock durations.  
*Evidence:* [`docs/knowledge/12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md).

#### Q8.9: "Why did format perturbations (T4) fail in holdout testing?"
**Answer:** Because the agent model's tool-call JSON parser crashed when syntax was perturbed, rather than the agent making an intelligent semantic safety decision. This showed that current small agents are brittle to syntactic format shifts.  
*Evidence:* `research_claims_v4.json: Claim C-06`.

#### Q8.10: "If you cannot evaluate 70B+ models, how is this relevant to frontier AI safety?"
**Answer:** The core algorithmic bottleneck of agent evaluation—the state-replay token tax—becomes *more* severe as models grow larger, because 70B+ model inference is significantly more expensive. Proving that state branching saves 27% to 33% of tokens on a 3B model provides the algorithmic foundation for scaling up to larger clusters.  
*Evidence:* [`docs/knowledge/12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md`](12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md).
