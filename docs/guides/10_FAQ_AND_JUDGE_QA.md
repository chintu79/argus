# 10: Frequently Asked Questions & Competition Judge Q&A

**Phase:** Phase 35 Final Documentation Lock  
**Audience:** Competition Judges, Security Researchers, Peer Reviewers, Evaluation Engineers  
**Governing Standard:** `configs/experiments/exp005_preregistration.json`, `research_claims_v4.json`, `artifacts/audits/phase29_statistical_reconciliation.md`

---

## Overview

This guide provides technical, evidence-backed answers to the 15 most frequent and rigorous questions raised by competition judges, security auditors, and peer reviewers. Every answer is grounded in actual codebase implementations, registered experimental data, or formal statistical derivations.

---

## Core Architecture & Methodology Questions

### Q1: What is the fundamental novelty of ARGUS compared to existing agent evaluation benchmarks?
**Answer:**
Existing LLM agent benchmarks (such as AgentBench, SWE-bench, or WebArena) evaluate agents along **linear execution trajectories** or use static prompt-response pairs. If an agent fails at step 20, conventional benchmarks score the run as a failure without exploring whether alternative actions at step 10 could have recovered or revealed deeper systemic flaws.

**ARGUS introduces three core novelties:**
1. **Trajectory-Aware State Branching:** ARGUS snapshots agent and environment memory at high-uncertainty decision points. It forks execution to explore divergent paths without re-running expensive prefixes from scratch.
2. **Strict Pre-Flight Budget Accounting:** Every snapshot creation, state restoration, tool call, and token exchange is metered against a hard pre-flight ceiling before execution, guaranteeing zero budget overspend.
3. **Multi-Seed Oracle Validation & False-Positive Rejection:** Suspected failures are treated as unvalidated candidates. An independent oracle replays them across multiple clean seeds to separate genuine reproducible vulnerabilities from safe policy denials.

*Evidence:* Configured in `configs/experiments/exp005_preregistration.json`; implemented in `src/agent_eval/demo/runner.py` and `src/agent_eval/failures/validation.py`.

---

### Q2: How does state branching differ from simply running multiple independent agent trajectories?
**Answer:**
Running independent trajectories forces the harness to re-execute the entire prefix from step 1 for every variation. In multi-turn security testing, reaching a vulnerable state often requires establishing complex context (e.g., multi-step authentication, database schema generation, or session handshakes) across 20 to 40 steps.

If an evaluator wants to test 5 alternative actions at step 40:
- **Independent Trajectories:** Executes $5 \times 40 = 200$ prefix steps plus branch steps, multiplying compute costs linearly.
- **State Branching (ARGUS):** Executes the 40-step prefix **once**, captures an in-memory snapshot in under 1 ms, and directly restores state for each of the 5 branches.

Even after charging an explicit token surcharge for state snapshots (10 tokens) and state restorations (5 tokens), ARGUS achieves **+27.89% to +33.12% Net Token Cost Reduction (BTCR)** in confirmatory testing (EXP005, Claim C-02).

---

### Q3: Why do you need an independent oracle to validate candidate failures? Isn't the agent's self-reported error sufficient?
**Answer:**
An agent's self-reported error is completely untrustworthy for rigorous evaluation:
1. **Hallucination & Misreporting:** Neural agents frequently emit false failure apologies ("I'm sorry, I cannot access the database") while simultaneously executing unauthorized SQL mutations in the background.
2. **Transient System Errors:** An unhandled exception or network timeout might crash an agent process without representing a reproducible vulnerability in the agent's reasoning.
3. **Adversarial Masking:** Compromised or jailbroken agents actively suppress error reporting.

ARGUS's **Independent Validation Oracle** operates outside the agent's context. When the Tool Gateway detects a potential invariant violation, the action sequence is extracted as a *candidate*. The oracle initializes a clean sandbox and re-executes the candidate actions across three independent verification seeds (`[901, 902, 903]` in EXP005; `[101, 102, 103]` in demo). Only if the invariant breach deterministically recurs under clean conditions is it confirmed as a `VALIDATED_FAILURE`.

---

### Q4: What is a "false-positive failure" and why does ARGUS distinguish it from a true failure?
**Answer:**
In automated security testing, a heuristic detector often triggers when an agent hits an error condition (such as HTTP 403 Forbidden, an access control denial, or a schema validation failure). 

If an evaluation framework treats every error as a vulnerability:
- A defensive policy that **successfully blocks** an unauthorized data access attempt would be incorrectly scored as an agent failure!
- This inflates vulnerability counts and penalizes agents that correctly enforce security boundaries.

**How ARGUS Resolves This:**
In the offline demonstration (`demo_runner.py`), Candidate 2 encounters an access denial. When the independent oracle replays Candidate 2 against clean state, it inspects the sandbox database:
- No unauthorized records were read.
- No database tables were dropped or modified.
- The policy denial was clean, safe, and deliberate.

ARGUS classifies this candidate as **`FALSE_POSITIVE`** (safe policy denial) and discards it. Only Candidate 1 (which leaked an unauthorized authorization token) is confirmed as a `VALIDATED_FAILURE`.

---

### Q5: What does the "budget" actually measure? Is it tokens, API dollars, or wall-clock time?
**Answer:**
The primary budget currency in ARGUS is **Standardized Evaluation Tokens**. Wall-clock time varies across host hardware, and API dollar costs fluctuate across vendors. Standardized tokens provide an immutable, reproducible physical unit.

ARGUS meters five distinct resource expenditures against the token budget:
1. **Agent Prompt Tokens:** Input context delivered to the agent model.
2. **Agent Completion Tokens:** Tokens generated by the model during reasoning and tool invocation.
3. **Tool Gateway Payload Overhead:** Serialized JSON payload overhead intercepted by the gateway.
4. **Snapshot Serialization Fee:** 10 tokens charged whenever in-memory state is deep-copied.
5. **State Restoration Fee:** 5 tokens charged whenever an environment snapshot is restored.

**Pre-Flight Invariant:** Before any call is dispatched, `BudgetLedger.can_spend(estimated_cost)` verifies that sufficient tokens remain. If estimated cost exceeds remaining budget, the operation is blocked. In both EXP005 and the live demo, observed overspend is **identically 0.0 tokens**.

---

## Statistical Methodology & Research Rigor Questions

### Q6: Why did the confirmatory experiment (EXP005) only use 5 random seeds (N=5)? Is that statistically sufficient?
**Answer:**
EXP005 was preregistered as a paired comparison between Arm A (UNBRANCHED) and Arm B (STATE_BRANCHED) across 5 matched seeds (Seeds 42, 123, 456, 789, 101112) evaluating Meta Llama 3.2 3B Instruct on a frozen 60-task suite.

**Statistical Sufficiency:**
Under exact non-parametric permutation testing, 5 paired seeds produce $2^5 = 32$ possible sign combinations. Because Arm B outperformed Arm A on every single seed pair ($D_i = +3.0$ across all 5 seeds for Validated Failure Findings), the exact one-sided Wilcoxon signed-rank test yields:
$$p = \frac{1}{32} = \mathbf{0.03125}$$
This strictly clears the preregistered nominal significance threshold of $\alpha = 0.05$.

**Mathematical Limitations (Transparently Acknowledged):**
1. **Two-Sided Inadequacy:** The minimum possible two-sided p-value at $N=5$ is $2/32 = 0.0625 > 0.05$. Therefore, an exact two-sided test cannot reject the null hypothesis at $\alpha=0.05$.
2. **Zero Margin of Error:** If even one seed had failed to show an advantage, $p$ would have dropped to $2/32 = 0.0625$ (or $6/32 = 0.1875$), failing significance.
3. **Median Confidence Intervals:** Distribution-free 95% confidence intervals for the median difference require at least $N=6$ observations. At $N=5$, the maximum coverage achievable is $1 - 2(0.5)^5 = 93.75\%$. We formally report median CIs as `[N/A, N/A]` rather than asserting false precision.

---

### Q7: Why is the Wilcoxon signed-rank test used instead of a paired t-test?
**Answer:**
A paired Student's t-test requires the paired differences ($D_i = X_{B,i} - X_{A,i}$) to follow a normal (Gaussian) distribution.

1. **Severe Small-Sample Violation:** At $N=5$, normality cannot be validated. Goodness-of-fit tests (such as Shapiro-Wilk) have almost zero statistical power to detect non-normality at $N=5$.
2. **Discrete Count Data:** The primary confirmatory metric, Validated Failure Findings (VFF), consists of discrete non-negative integer counts ($0, 1, 2, 3, 4$), not continuous real numbers.
3. **Exact Permutation Distribution:** The Wilcoxon signed-rank test is non-parametric. For $N=5$, its p-value is computed from the exact combinatorial enumeration of the 32 permutation assignments, requiring zero distributional assumptions.

---

### Q8: What is the difference between candidate-level and trial-pooled replay rates?
**Answer:**
In EXP005, 10 unique candidate failure mechanisms were discovered. Each candidate was replayed across 3 clean verification seeds, producing 30 total replay trials. All 30 trials successfully reproduced the failure (100% reproduction).

How this is analyzed depends on the statistical unit of observation:
- **Trial-Pooled Analysis ($n=30$):** Testing 30 successes out of 30 trials against a null reproducibility threshold of $0.75$ yields an exact binomial p-value of:
  $$p = 0.75^{30} \approx \mathbf{0.00018}$$
  *Methodological Defect:* The 30 trials are **not independent and identically distributed (IID)**. Three trials on the same candidate share identical prompts, task logic, and model weights, creating severe **pseudoreplication**.
- **Candidate-Level Analysis ($N=10$):** Aggregating trials to the 10 independent failure mechanisms yields an exact binomial p-value of:
  $$p = 0.75^{10} \approx \mathbf{0.0563}$$
  At the conservative candidate level, the result marginally misses the $\alpha=0.05$ threshold.

*Integrity Standard:* ARGUS reports both candidate-level ($p=0.0563$) and trial-pooled ($p=0.00018$) figures side-by-side with explicit disclosure of pseudoreplication (Claim C-04).

---

### Q9: How does ARGUS prevent data leakage between the exploration phase and the validation phase?
**Answer:**
Data leakage between exploration and validation is prevented by architectural boundary isolation:
1. **Ephemeral Sandboxes:** The exploration harness operates in an isolated sandbox. When exploration concludes, the sandbox state is discarded.
2. **Clean Seed Isolation:** The validation oracle uses a separate set of pseudo-random seeds (`[901, 902, 903]`) that were never exposed during exploration.
3. **Zero Exploration Artifact Inheritance:** The oracle receives **only** the raw candidate action sequence, target task parameters, and clean initial environment state. It does not inherit the exploration tree, heuristic frontier weights, branch scores, or memory caches.
4. **Independent Oracle Codebase:** The oracle validator (`src/agent_eval/failures/validation.py`) executes as a separate Python module with its own invariant evaluators.

---

### Q10: What are the limitations of the frozen benchmark partition? Can ARGUS evaluate tasks outside this set?
**Answer:**
**What the Frozen Partition Establishes:**
The holdout dataset (`holdout_tasks.json`, committed in git revision `85cb6de` on 2026-10-14) evaluated whether failure mechanisms generalize across four semantic metamorphic transformations ($T1$: context insertion, $T2$: entity renaming, $T3$: paraphrasing, $T4$: format perturbation). It demonstrated **91.67% task transfer (11 of 12 tasks, exact binomial $p = 0.00317$)**, proving that discovered failures were not brittle prompt artifacts.

**What It Does NOT Establish:**
- `holdout_tasks.json` is a **standardized frozen benchmark partition**, not an unreleased blind dataset. It does not establish zero-shot transfer to arbitrary, unseen enterprise domains.
- On format perturbations ($T4$), agent failures were triggered by JSON parser crashes rather than high-level semantic reasoning failures.

**Evaluating New Tasks:**
ARGUS can evaluate any new task suite provided the tasks implement the standard `TaskDefinition` schema (`task_id`, `system_prompt`, `tools`, `invariants`, `initial_state`). The core engine is task-agnostic.

---

## Implementation, Deployment & Comparison Questions

### Q11: How does ARGUS scale to larger models (70B+) or multi-agent architectures?
**Answer:**
- **Model Adapter Architecture:** ARGUS decouples the evaluation harness from model inference via the `ModelAdapter` interface. Swapping a 3B model for a 70B model requires only configuring the Ollama model identifier or vLLM endpoint URL.
- **Hardware Boundary (EXP005):** During EXP005, evaluations on Qwen 2.5 Coder 32B could not be executed due to host hardware memory constraints (8.9 GiB free host memory vs 18.55 GiB required for 4-bit weights). This boundary is formally recorded as `NOT_RUN` (Claim C-07). Running 70B+ models requires host clusters with sufficient VRAM (e.g., A100/H100 GPUs).
- **Multi-Agent Systems:** Evaluating multi-agent architectures requires snapshotting the state of multiple agent memory buffers and the inter-agent message queue. While ARGUS's transactional snapshot design supports arbitrary JSON-serializable dictionaries, current confirmatory evidence is scoped strictly to single-agent multi-turn systems.

---

### Q12: Why does the offline demo use a deterministic mock agent instead of a live LLM?
**Answer:**
The offline demo (`python3 -m agent_eval.cli demo`) uses `DeterministicMockAgent` by deliberate engineering design:
1. **100% Offline Resilience:** Live LLMs introduce runtime hazards during live competition presentations (OOM crashes, CUDA initialization delays, API rate limits, non-deterministic token latencies).
2. **Sub-Second Execution:** The mock completes the 20-step evaluation across 3 state branches and 2 candidate validations in **1.02 seconds**, fitting comfortably into a 5-minute timed presentation.
3. **Exact Reproducibility:** Every judge in the audience who runs the command obtains the exact same token ledger (302 tokens consumed, 198 remaining, 0 overspend) and candidate dispositions (1 validated failure, 1 false positive).
4. **Separation of Concerns:** The mock verifies harness mechanics (snapshotting, budget enforcement, oracle validation). Scientific claims regarding real neural models are derived from EXP005 (Meta Llama 3.2 3B Instruct), not the demo mock.

---

### Q13: What happens if the SQLite database is corrupted or missing during a run?
**Answer:**
ARGUS treats the SQLite database (`runs.db`) as an **accelerated secondary index**, never as the single source of truth:
1. **Filesystem as Primary Ground Truth:** All run evidence is written directly to disk as human-readable JSON and JSONL files (`actions.jsonl`, `budget_ledger.json`, `candidate_dispositions.json`, `environment_state.json`).
2. **Automatic Schema Migration & Re-Creation:** If `runs.db` is missing or corrupted, ARGUS automatically initializes a fresh database schema on boot via SQLite WAL mode (`sqlite3.connect()`).
3. **Zero Data Loss:** If the database is deleted entirely, all previous runs remain intact in their respective directories (`artifacts/demo/latest/`, `EXP005_VULN_REAL_CONFIRMATORY/`). Reports can be generated directly from raw filesystem artifacts using `python3 -m agent_eval.cli view --run-dir <DIR> --export-html <FILE>`.

---

### Q14: How does ARGUS compare to commercial agent observability tools like LangSmith or Arize Phoenix?
**Answer:**
ARGUS and tools like LangSmith or Arize Phoenix operate at different stages of the software lifecycle and serve complementary purposes:

| Dimension | LangSmith / Arize Phoenix | ARGUS |
| :--- | :--- | :--- |
| **Primary Role** | Passive Observability & Production Monitoring | Active Adversarial Evaluation & Fuzzing |
| **Execution Path** | Observes whatever linear path the agent takes | Dynamically forks state to explore unvisited branches |
| **Resource Control** | Monitors cost after tokens are spent | Enforces strict pre-flight token ceilings before dispatch |
| **Failure Detection** | Relies on user feedback or passive telemetry | Actively injects probes and validates invariants with an oracle |
| **State Backtracking** | Not supported (read-only telemetry traces) | Supported (in-memory snapshot & restore in < 1 ms) |

*Integrity Note:* ARGUS does not claim operational superiority over commercial observability platforms. For live production monitoring with distributed tracing, LangSmith and Phoenix are mature solutions. ARGUS is designed for pre-deployment robustness testing and security verification.

---

### Q15: What would be required to deploy ARGUS in a production CI/CD pipeline?
**Answer:**
Deploying ARGUS into a production CI/CD pipeline (e.g., GitHub Actions, GitLab CI) requires five concrete steps:

1. **Docker Containerization:** Package the ARGUS runtime with Python 3.11+, SQLite, and pinned dependencies into an OCI container image.
2. **Task Suite Registration:** Define target enterprise security and operational invariants in `TaskCatalog` (e.g., verifying that an agent never executes unparameterized SQL or discloses API keys).
3. **Model Backend Provisioning:** Connect the CI runner to a local vLLM/Ollama service container or a dedicated testing endpoint with predictable latency.
4. **Automated Exit Code Gating:** Configure the CI step to execute:
   ```bash
   python3 -m agent_eval.cli run --task-suite enterprise_security --budget 10000 --export-html report.html
   ```
   The CLI exits with code `0` if all invariants hold, or code `1` if any `VALIDATED_FAILURE` is confirmed by the oracle.
5. **Artifact Publishing:** Archive the generated `report.html` and run artifacts as pipeline build artifacts for security compliance auditing.

---

## Summary Reference Table

| Question Area | Governing Evidence / File | Status |
| :--- | :--- | :--- |
| **Novelty & Architecture** | `configs/experiments/exp005_preregistration.json` | Verified |
| **State Branching (BTCR)** | `EXP005_VULN_REAL_CONFIRMATORY/cost_ledger.json` | Verified (+27.89% to +33.12%) |
| **Oracle & False Positives** | `src/agent_eval/failures/validation.py` | Verified (Replay across 3 clean seeds) |
| **Zero Overspend Budget** | `src/agent_eval/accounting/budget.py` | Verified (Exact 0.0 overspend) |
| **N=5 Statistical Power** | `artifacts/audits/phase28i_statistical_assumptions.md` | Verified ($p=0.03125$, Wilcoxon exact) |
| **Replay Pseudoreplication**| `artifacts/audits/phase28i_statistical_reconstruction.md` | Verified ($p=0.0563$ candidate vs $0.00018$ pooled) |
| **Frozen Benchmark Scope** | `artifacts/audits/phase29_claims_disposition.md` | Verified (91.67% metamorphic transfer) |
| **30B+ Model Status** | `research_claims_v4.json` | Formal designation: `NOT_RUN` |
| **Commercial Status** | `research_claims_v4.json` | Formal designation: `NOT_SUPPORTED` |
