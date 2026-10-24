# ARGUS Documentation & Execution Playbooks

**Repository:** `/home/krishna/Desktop/argus`  
**Governing Release Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1`  
**Competition Milestone:** 28 October 2026 | Stable Build Freeze: 25 October 2026  
**Governing Research Evidence:** `research_claims_v4.json` & `artifacts/audits/phase29_statistical_reconciliation.md`

---

## Welcome to ARGUS

**ARGUS** is an automated adversarial testing and failure validation framework for multi-turn LLM agents. It discovers deep failure modes in tool-using agents by combining **trajectory-aware in-memory state branching** with **strict pre-flight budget accounting** and **multi-seed oracle validation**.

All documentation in this suite is strictly aligned with the frozen preregistration (`configs/experiments/exp005_preregistration.json`), approved statistical reconciliations (Phase 28I/29/30/34), and actual codebase implementations.

---

## Guide Index by Audience

### 🚀 For New Users & Quick Evaluation
If you are running ARGUS for the first time:
1. **[01: Project Overview](01_PROJECT_OVERVIEW.md)** — Problem statement, core concept of state branching, workflow phases, glossary, and comparison of exploration strategies.
2. **[02: Installation & Environment Setup](02_INSTALLATION_AND_SETUP.md)** — Hardware/software prerequisites, fast setup via `uv` or `venv`, database initialization, post-install verification, and troubleshooting.
3. **[03: Running ARGUS & CLI Reference](03_RUNNING_ARGUS.md)** — Complete command reference for offline demo execution, artifact viewing, HTML report export, website generation, and health checks.

### 🏆 For Competition Judges & Reviewers
If you are evaluating ARGUS for technical rigor, claims fidelity, and presentation reliability:
1. **[04: Offline Demo Walkthrough](04_DEMO_WALKTHROUGH.md)** — Line-by-line explanation of the deterministic offline demo, including captured terminal output, state branching events, and candidate disposition files.
2. **[05: Competition Presentation Script](05_DEMO_PRESENTATION_SCRIPT.md)** — Timed 5-minute competition presentation playbook with slide cues, live demo commands, script timings (rehearsed at 4m 37s), and fallback recovery plans.
3. **[10: Frequently Asked Questions & Judge Q&A](10_FAQ_AND_JUDGE_QA.md)** — 15 comprehensive technical Q&As addressing novelty, false positives, budget definitions, $N=5$ statistical power, replay pseudoreplication, LangSmith comparison, and production deployment.

### 🔬 For Researchers & Statisticians
If you are reproducing the empirical findings or validating statistical claims:
1. **[06: Research Reproduction Guide](06_RESEARCH_REPRODUCTION.md)** — Preregistered confirmatory study EXP005 protocol, exact Wilcoxon signed-rank tests ($p=0.03125$), Net Token Cost Reduction (+27.89% to +33.12%), holdout transfer (91.67%), and standalone statistical reproduction scripts.
2. **[08: Outputs & Metrics Reference](08_OUTPUTS_AND_METRICS_REFERENCE.md)** — Directory structure, raw evidence schema (`actions.jsonl`, `budget_ledger.json`, `candidate_dispositions.json`), formal mathematical metric definitions (VFF, BTCR, $\text{Rep}_k$, $\text{TSR}_{\text{task}}$, FDE), and evidence vs. derived distinction.

### 🛠️ For Developers & Systems Engineers
If you are extending the codebase, writing new tasks, or integrating into CI/CD:
1. **[07: System Architecture & Data Flow](07_ARCHITECTURE_AND_DATA_FLOW.md)** — High-level component architecture, end-to-end Mermaid data flow, deep-copy state snapshotting mechanisms, Tool Gateway invariants, and sandbox isolation boundaries.
2. **[09: Troubleshooting Guide](09_TROUBLESHOOTING.md)** — Diagnostic procedures and verified fixes for SQLite locks, port conflicts, execution hangs, task catalog hash mismatches, memory boundaries, and competition presentation fallbacks.

---

## Complete Guide Catalog

| # | Guide Document | Focus Area | Primary Audience |
| :--- | :--- | :--- | :--- |
| **01** | [`01_PROJECT_OVERVIEW.md`](01_PROJECT_OVERVIEW.md) | Problem, Core Principles, Glossary, Strategies | All |
| **02** | [`02_INSTALLATION_AND_SETUP.md`](02_INSTALLATION_AND_SETUP.md) | System Req, UV/Pip Install, Doctor, DB Init | New Users, DevOps |
| **03** | [`03_RUNNING_ARGUS.md`](03_RUNNING_ARGUS.md) | CLI Commands, Flags, Report Export, Test Suites | Operators, Developers |
| **04** | [`04_DEMO_WALKTHROUGH.md`](04_DEMO_WALKTHROUGH.md) | Deterministic Demo, Output Deconstruction, Traces | Judges, Evaluators |
| **05** | [`05_DEMO_PRESENTATION_SCRIPT.md`](05_DEMO_PRESENTATION_SCRIPT.md) | Timed 5-Min Pitch, Slide Cues, Emergency Backup | Presenters, Judges |
| **06** | [`06_RESEARCH_REPRODUCTION.md`](06_RESEARCH_REPRODUCTION.md) | EXP005 Preregistration, H1-H4 Claims, Scripts | Researchers, Auditors |
| **07** | [`07_ARCHITECTURE_AND_DATA_FLOW.md`](07_ARCHITECTURE_AND_DATA_FLOW.md) | Pipeline Components, Gateway, Memory Snapshots | Architects, Developers |
| **08** | [`08_OUTPUTS_AND_METRICS_REFERENCE.md`](08_OUTPUTS_AND_METRICS_REFERENCE.md) | Artifact Layout, JSON Schema, Metric Formulas | Researchers, Engineers |
| **09** | [`09_TROUBLESHOOTING.md`](09_TROUBLESHOOTING.md) | Error Resolution, Diagnostic Steps, Recovery | Operators, Support |
| **10** | [`10_FAQ_AND_JUDGE_QA.md`](10_FAQ_AND_JUDGE_QA.md) | 15 Technical Q&As, Statistical Defense | Judges, Peer Reviewers |

---

## ⚡ 60-Second Quick Start

From a clean shell inside the repository root (`/home/krishna/Desktop/argus`):

```bash
# 1. Run the deterministic offline demonstration
python3 -m agent_eval.cli demo --budget 500 --seed 42 --view --output-dir artifacts/demo

# 2. Export the interactive offline HTML report
python3 -m agent_eval.cli view --run-dir artifacts/demo/latest --export-html artifacts/demo/latest/demo_report.html

# 3. View the report in your browser
xdg-open artifacts/demo/latest/demo_report.html

# 4. Verify research claim calculations against EXP005 raw data
python3 artifacts/audits/reconstruct_phase28i_stats.py
```

---

## Evidence Governance & Release Integrity

All statements, numbers, and claims in this documentation suite strictly conform to:
- **`research_claims_v4.json`**: Frozen canonical claims ledger.
- **`configs/experiments/exp005_preregistration.json`**: Pre-study protocol lock.
- **`artifacts/audits/phase29_statistical_reconciliation.md`**: Approved statistical corrections.
- **`artifacts/audits/phase34_judge_handout.md`**: Single-page competition handout.

No historical claims have been silently overwritten. Discredited legacy metrics (e.g., legacy AUFDC, unnormalized token costs) have been formally retracted and replaced with mathematically exact non-parametric derivations.
