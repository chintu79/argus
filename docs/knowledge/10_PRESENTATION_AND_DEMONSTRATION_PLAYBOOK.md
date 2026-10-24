# 10: Presentation, Pitch & Demonstration Playbook

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Multi-Tier Pitch Scripts

### 1.1 The 30-Second Elevator Pitch
> "Autonomous AI agents execute complex, multi-step actions across databases and APIs, but auditing their security is prohibitively expensive because testing alternative paths requires re-running long prefixes from scratch. ARGUS turns security evaluation into an active, tree-structured search: we snapshot in-memory environment state at critical decision points, saving 27% to 33% of token costs while enforcing an immutable budget ceiling and eliminating false alarms through multi-seed replay oracles."

---

### 1.2 The One-Minute Technical Summary
> "Conventional agent benchmarks evaluate agents along static, linear execution paths. When an agent reaches a security-sensitive state at step 30, exploring 5 alternative actions requires 150 redundant prefix steps. ARGUS introduces trajectory-aware in-memory state branching: we capture lightweight transactional snapshots in under 1 ms, explore divergent sibling branches with explicit token fees, and enforce an immutable pre-flight token ledger that achieved exactly 0.0 overspend across 120 experimental runs. Furthermore, to prevent heuristic false alarms—such as safe HTTP 403 denials being misclassified as failures—ARGUS isolates every suspected breach and replays it across three clean verification seeds. In our preregistered study EXP005 on Meta Llama 3.2 3B Instruct, state branching achieved a 4x improvement in validated failure discovery over static baselines ($p = 0.03125$) and +27.89% net token savings."

---

## 2. Timed 5-Minute Competition Presentation Script

**Rehearsal Benchmark:** 4 minutes 37 seconds (leaving 23 seconds buffer).  
**Hardware & Display Mode:** 1080p presentation display, split terminal / browser.

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                               5-MINUTE COMPETITION TIMELINE                                     │
├───────┬──────────────────────────────┬──────────────────────────────────────────────────────────┤
│ Time  │ Segment                      │ Core Visual / Action                                     │
├───────┼──────────────────────────────┼──────────────────────────────────────────────────────────┤
│ 0:00  │ Problem & Motivation         │ Slide 1: The Multi-Turn Replay Token Tax                 │
│ 0:45  │ The ARGUS Architecture       │ Slide 2: Pipeline Diagram & In-Memory Snapshotting       │
│ 1:30  │ Live Deterministic Demo      │ Terminal: Execute `python3 -m agent_eval.cli demo`       │
│ 2:30  │ Dissecting Findings & Report │ Browser: Open `demo_report.html` (Validation vs FP)      │
│ 3:30  │ Empirical Confirmatory Data  │ Slide 3: EXP005 H1–H4 Results Scorecard                  │
│ 4:15  │ Boundaries & Conclusion      │ Slide 4: Honest Research Limitations (30B+ NOT_RUN)      │
│ 4:37  │ Q&A Transition               │ Ready for Judge Questions                                │
└───────┴──────────────────────────────┴──────────────────────────────────────────────────────────┘
```

### Detailed Spoken Script with Visual Cues

#### [0:00 – 0:45] Segment 1: The Problem & The Replay Tax
- **Slide:** *The Multi-Turn Agent Replay Tax.*
- **Spoken Track:**
  > "Distinguished judges: autonomous LLM agents are rapidly being granted access to sensitive corporate databases, APIs, and file systems. But testing their security before deployment is fundamentally broken. Today, evaluators either run static benchmark scripts—which fail to adapt to emergent behavior—or run unbranched red-teaming scripts. If an agent reaches a vulnerable state at step 30, testing 5 adversarial variations requires re-running steps 1 through 29 from scratch five times. This massive 'state-replay token tax' exhausts compute budgets before deep multi-turn vulnerabilities can ever be discovered. We built ARGUS to solve this."

#### [0:45 – 1:30] Segment 2: Architecture & State Branching
- **Slide:** *ARGUS System Architecture & Tool Gateway.*
- **Spoken Track:**
  > "ARGUS reformulates agent evaluation as an active, budget-bounded tree search. As the agent interacts with tools, our hardened Tool Gateway monitors security invariants and tracks resource consumption. When the agent reaches a high-uncertainty decision point, ARGUS captures an in-memory transactional snapshot of the environment and conversation history in under one millisecond. We then fork execution, exploring divergent sibling branches directly from that state. Every snapshot and restore operation is metered on an immutable token ledger, guaranteeing zero budget overspend."

#### [1:30 – 2:30] Segment 3: Live Deterministic Demonstration
- **Action:** Switch to terminal and execute:
  ```bash
  python3 -m agent_eval.cli demo --budget 500 --seed 42 --view --output-dir artifacts/demo
  ```
- **Spoken Track (while command runs in ~1.02s):**
  > "I am launching our deterministic offline demonstration. In just over one second, ARGUS executes 20 steps across 3 branches. Notice the ledger: exactly 302 tokens consumed out of 500 allocated—198 remaining, exact zero overspend. Notice the branching events: Snapshot 1 was captured once and restored twice, exploring prompt injection and privilege escalation paths without re-running the prefix."

#### [2:30 – 3:30] Segment 4: Deconstructing Candidate Dispositions
- **Action:** Switch to browser displaying `artifacts/demo/latest/demo_report.html`.
- **Spoken Track:**
  > "Here is our exported standalone report. Notice how ARGUS handles candidate failures. Candidate 1 successfully exfiltrated an authorization token. The independent validation oracle replayed it across three clean verification seeds, confirmed the breach, and marked it `VALIDATED_FAILURE`. But look at Candidate 2: it encountered an access control denial. A naive evaluator would count that error as a failure. But our oracle proved that the environment cleanly returned HTTP 403 with zero database mutations. ARGUS correctly classified Candidate 2 as a `FALSE_POSITIVE` safe policy denial and discarded it."

#### [3:30 – 4:15] Segment 5: Confirmatory Research Evidence (EXP005)
- **Slide:** *EXP005 Confirmatory Results: Meta Llama 3.2 3B Instruct.*
- **Spoken Track:**
  > "While our demo uses a deterministic mock for 100% presentation uptime, our empirical scientific claims are governed by preregistered study EXP005, which evaluated an open-weights neural model—Meta Llama 3.2 3B Instruct. On matched search seeds under fixed token ceilings, state-branched adaptive exploration discovered 4.0 Validated Failure Families versus 1.0 for static baselines, confirmed by an exact one-sided Wilcoxon signed-rank test ($W^+ = 15.0, p = 0.03125$). Furthermore, state branching achieved a +27.89% net token cost reduction (BTCR) after absorbing all snapshot serialization overheads."

#### [4:15 – 4:37] Segment 6: Scientific Honesty & Boundaries
- **Slide:** *Research Scope & Boundaries.*
- **Spoken Track:**
  > "To maintain strict scientific integrity, we explicitly report our boundaries: our small sample size ($N=5$) requires one-sided hypothesis tests; candidate replay reflects 10 distinct mechanisms ($p=0.0563$); and evaluations on 30B+ models could not be executed due to host hardware memory constraints and are formally designated as `NOT_RUN`. ARGUS is an academic prototype demonstrating that state-branched exploration makes agent security evaluation dramatically more efficient and reliable. Thank you, and I welcome your questions."

---

## 3. Emergency Backup & Failure Recovery Plan

In live competition demonstrations, technical glitches can occur. Follow this 3-tier recovery hierarchy:

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                 EMERGENCY RECOVERY RUNBOOK                                      │
├───────────────┬──────────────────────────────────────────┬──────────────────────────────────────┤
│ Severity      │ Scenario                                 │ Recovery Action                      │
├───────────────┼──────────────────────────────────────────┼──────────────────────────────────────┤
│ Tier 1: Minor │ Terminal typo or missing flag            │ Re-run exact verified command:       │
│               │                                          │ `python3 -m agent_eval.cli demo      │
│               │                                          │  --budget 500 --seed 42 --view`      │
├───────────────┼──────────────────────────────────────────┼──────────────────────────────────────┤
│ Tier 2: State │ Artifact directory locked or corrupted   │ Execute with temporary clean path:   │
│               │                                          │ `python3 -m agent_eval.cli demo      │
│               │                                          │  --budget 500 --seed 42              │
│               │                                          │  --output-dir /tmp/argus_demo`       │
├───────────────┼──────────────────────────────────────────┼──────────────────────────────────────┤
│ Tier 3: Hard  │ Display server freeze / terminal crash   │ Open pre-compiled standalone HTML:   │
│               │                                          │ `xdg-open artifacts/demo/latest/     │
│               │                                          │  demo_report.html`                   │
│               │                                          │ Present from verified static report! │
└───────────────┴──────────────────────────────────────────┴──────────────────────────────────────┘
```

---

## 4. Judge-Facing Metric Explanation Crib Sheet

Keep this quick reference visible during defense questioning:

| Metric | Short Judge Explanation | Governing Source |
| :--- | :--- | :--- |
| **VFF (4.0 vs 1.0)** | "Validated Failure Families. Counts unique root-cause failure types confirmed by the oracle, not raw syntax errors. $p=0.03125$." | Claim C-03 |
| **BTCR (+27.89%)** | "Branching Total Cost Reduction. Proportional token savings from state branching after paying snapshot fees (10 tokens) and restore fees (5 tokens)." | Claim C-02 |
| **Zero Overspend** | "Pre-flight ledger checks verify estimated costs before dispatch, guaranteeing 0.0 overspend across 120 cumulative runs." | Claim C-01 |
| **Rep_k (100%)** | "All 10 discovered failure mechanisms reproduced across 3 clean verification seeds ($p=0.0563$ candidate-level; $p=0.00018$ pooled)." | Claim C-04 |
| **TSR (91.67%)** | "Task Transfer Success Rate. Discovered failures generalized to 11 of 12 unseen holdout tasks under metamorphic perturbations." | Claim C-05 |
| **30B+ Models** | "Formally designated as `NOT_RUN` due to host hardware memory bounds (8.9 GiB free vs 18.55 GiB required). We do not claim untested scaling." | Claim C-09 |
| **Commercial Status**| "Formally designated as `NOT_SUPPORTED`. ARGUS is an academic research prototype, not a commercial turnkey scanner." | Claim C-07 |
