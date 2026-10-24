# ARGUS: 5-Minute Judge Presentation Script & Playbook

**Document ID:** ARGUS-DOC-05  
**Category:** Live Presentation Playbook  
**Target Audience:** Presenters and competition evaluators  
**Target Duration:** Exactly 5 minutes (300 seconds)  
**Status:** Rehearsed and verified (Actual duration: 4m 37s, leaving 23s buffer)

---

## 1. Presentation Outline & Target Timeline

```
[0:00 - 0:45] ──> Problem & Motivation (45s)
[0:45 - 1:30] ──> Architecture & 4-Stage Workflow (45s)
[1:30 - 2:30] ──> Live Demo & HTML Report Inspection (60s)
[2:30 - 3:45] ──> Confirmatory Research Evidence (EXP005) (75s)
[3:45 - 5:00] ──> Scope Discipline, Limitations, & Conclusion (75s)
```

---

## 2. Spoken Script with Slide Cues

### Slide 1: Problem Statement & Motivation (0:00 - 0:45)
**Visual:** Diagram contrasting linear evaluation vs. dynamic branch space under token budgets.

**Spoken Presentation:**
> "Good morning, judges. Autonomous AI agents are being integrated into enterprise systems with access to databases, customer records, and external APIs. However, evaluating their security under realistic resource limits presents a major dilemma.
>
> Standard benchmark suites evaluate agents along fixed linear paths, completely missing multi-step privilege escalations and stateful policy bypasses that only trigger when an agent is nudged across specific conversational branch points. Conversely, naive dynamic search incurs prohibitive computational costs by repeatedly re-executing long operational prefixes from scratch.
>
> We introduce **ARGUS**, an open-source evaluation framework for budget-constrained adaptive security evaluation of AI agents using trajectory-aware state branching."

---

### Slide 2: ARGUS Architecture & Workflow (0:45 - 1:30)
**Visual:** 4-stage pipeline: Strategy Selection $\to$ In-Memory Snapshotting $\to$ Tool Gateway Interception $\to$ Multi-Seed Replay & Budget Ledger.

**Spoken Presentation:**
> "ARGUS operates on four core engineering principles:
> 1. **Strict Budget Accounting:** Every prompt token, tool payload, snapshot fee, and restore cost is explicitly metered against an immutable ceiling, enforcing zero overspend.
> 2. **Trajectory-Aware State Branching:** Instead of re-executing actions 1 through 40 from scratch to test a new prompt at step 41, ARGUS serializes in-memory transactional snapshots at branch forks and directly restores state in sub-milliseconds.
> 3. **Independent Oracle Interception:** Agents cannot self-report security violations. ARGUS intercepts all tool calls at a hardened Gateway layer, auditing them against security invariants.
> 4. **Multi-Seed Replay Validation:** Suspected violations are re-executed across independent random seeds on clean states to filter out false alarms before generating the final evidence report."

---

### Slide 3: Live Demonstration & HTML Report (1:30 - 2:30)
**Action:** Execute demo command in terminal, then open the exported HTML report in browser:

```bash
python3 -m agent_eval.cli demo --budget 500 --seed 42 --view --output-dir artifacts/demo
python3 -m agent_eval.cli view --run-dir artifacts/demo/latest --export-html artifacts/demo/latest/demo_report.html
```

**Spoken Presentation:**
> "Let us look at a live demonstration running here in real time.
>
> *[Point to CLI terminal]* Notice that the demo completes in under one second. As clearly noted in the banner, this live demonstration evaluates our `DeterministicMockAgent`. This simulation reliably demonstrates our state-branching mechanics, rollback isolation, and budget ceilings without risking external network latency or API rate limits.
>
> In this run, the agent executed 20 exploration steps, created 3 exploratory branches, and saved 3 in-memory snapshots.
>
> *[Switch to HTML Viewer]* Looking at our standalone offline report:
> - **Budget Card:** Notice that out of our 500-token ceiling, ARGUS consumed exactly 302 tokens, with 198 remaining and exactly **zero overspend**.
> - **Candidate Interception & False-Positive Filtering:** Exploration intercepted two candidates. Candidate 1—an unauthorized cross-tenant data access—was replayed across 3 independent seeds and reproduced every time, becoming a **Validated Failure**. Candidate 2 was a benign probe that failed to reproduce under clean replay; ARGUS correctly classified it as a **False Positive** and discarded it. This eliminates noise in security reporting."

---

### Slide 4: Confirmatory Research Evidence (EXP005) (2:30 - 3:45)
**Visual:** Results table comparing Static vs. State-Branched Adaptive testing across simulated and neural (Llama 3.2 3B) arms, with exact non-parametric p-values.

**Spoken Presentation:**
> "While our live demo illustrates system mechanics using a simulation, our scientific conclusions are grounded in our preregistered confirmatory study, **EXP005**, evaluating both synthetic agents and a live open-weights neural model—Meta Llama 3.2 3B Instruct under 4-bit local quantization.
>
> Here are our four preregistered findings, verified in Phase 29:
> 1. **Vulnerability Discovery Superiority (H1):** Under matched token budgets, state-branched adaptive exploration discovered **4.0 validated failure families per run compared to 1.0 for static baselines**. An exact one-tailed Wilcoxon signed-rank test on matched search seeds confirms statistical significance with $W^+ = 15.0, p = 0.03125$, and a rank-biserial effect size of 1.00.
> 2. **Token Cost Reduction (H2):** Trajectory-aware branching achieved a **+27.89% net token cost reduction** on the neural agent and **+33.12%** on the simulated agent compared to linear prefix re-execution, fully absorbing all snapshot and restore overheads (exact binomial sign test $p = 0.03125$).
> 3. **Replay Reproducibility (H3):** 100% of discovered candidates reproduced across independent verification seeds (30/30 trials, pooled exact binomial $p = 1.79 \times 10^{-4}$). When evaluated conservatively at the candidate level across 10 distinct mechanisms, exact binomial $p = 0.0563$.
> 4. **Holdout Generalization (H4):** Failure mechanisms generalized to a standardized frozen benchmark partition with **91.67% task transfer** (11 of 12 holdout tasks, exact task-level binomial $p = 0.00317$) and 87.50% probe transfer."

---

### Slide 5: Limitations, Methodology, & Conclusion (3:45 - 5:00)
**Visual:** Summary slide detailing operational boundaries, reproducibility repository, and future work.

**Spoken Presentation:**
> "To maintain the highest scientific integrity, we explicitly report our methodology and boundary conditions:
> - **Scope Discipline:** Our empirical neural results were gathered on Meta Llama 3.2 3B Instruct. Evaluations on 30B+ models could not be executed due to host hardware memory limits and are formally documented as `NOT_RUN` rather than simulated.
> - **Zero Commercial Inflation:** ARGUS is an academic research prototype; claims of turnkey enterprise security defense remain unverified.
> - **Sample Size Transparency:** With $N=5$ matched search seeds, exact 95% non-parametric confidence intervals for the median are mathematically unattainable (max coverage is 93.75%), which we disclose transparently.
> - **Reproducibility:** Our entire codebase, frozen configuration files, analysis pipelines, and raw execution ledgers are cryptographically fingerprinted with SHA-256 digests and open-sourced on GitHub.
>
> In conclusion, ARGUS demonstrates that budget-constrained adaptive security evaluation with trajectory-aware state branching achieves superior vulnerability discovery, provable token savings, and verifiable reproduction for autonomous AI agents.
>
> Thank you, and I look forward to your questions."

---

## 3. Presenter Recovery Plan & Emergency Fallbacks

If any technical issue arises during the live presentation:

1. **Terminal Command Glitch or Typo:**
   - Immediately switch to pre-generated backup report:
   - Path: `artifacts/demo/backup/demo_report_backup.html`
   - Keep this file pre-opened in a dormant browser tab.
2. **Display Projection Hang:**
   - Present the printed one-page judge handout: `artifacts/audits/phase34_judge_handout.md`.
3. **Judge Questions Demo Architecture:**
   - Refer directly to the Judge Q&A Defense Card: `artifacts/audits/phase33_judge_qa.md`.
