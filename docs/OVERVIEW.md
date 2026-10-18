# BCADE-AI: Project Overview

**Budget-Constrained Adaptive Security Evaluation of AI Agents**

---

## What is this project?

BCADE-AI is a **research platform** that answers a hard, practical question in AI safety:

> *How do you systematically find and validate security failures in an AI agent when you cannot afford to test everything?*

Autonomous AI agents — systems that combine language models with tools, memory, databases, APIs, and multi-step decision-making — behave very differently from traditional software. A single task may produce a complex execution *trajectory* through dozens of intermediate states, and security failures can emerge from unexpected interactions between prompts, tools, and environment state. The combinatorial space makes exhaustive evaluation infeasible under any practical budget.

BCADE-AI solves this by replacing brute-force scenario testing with a four-stage pipeline:

```
Candidate Pool
      ↓
Adaptive Test Selection         ← picks the most promising next candidate
      ↓
Agent Execution + Trajectory    ← records every step, tool call, and state
      ↓
State Snapshot & Branch         ← reuses interesting intermediate states
      ↓
Invariant Evaluation            ← checks executable safety properties
      ↓
Failure Detection & Validation  ← confirms failures with independent replay
      ↓
Failure Family Classification   ← groups failures by shared mechanism
      ↓
Hidden-Holdout Generalization   ← tests whether findings transfer to unseen scenarios
      ↓
Metrics + Statistical Analysis  ← produces evidence-backed research conclusions
```

---

## Why is it useful?

### Problem it solves

| Without BCADE-AI | With BCADE-AI |
|---|---|
| Run every scenario independently, starting from scratch each time | Snapshot reusable execution states and branch from them — no repeated prefix work |
| Spend the same budget on every candidate regardless of evidence | Adaptively prioritize candidates with higher failure probability, novelty, or coverage value |
| Label any deviation as a "failure" | Require independent reproduction before counting a failure as validated |
| Report failures without knowing if they are novel | Group failures into *families* by shared mechanism to surface truly distinct problems |
| Test only on scenarios used during discovery | Evaluate transfer on a held-out scenario set that was never visible during selection |

### Who benefits

- **AI Safety researchers** who need a principled framework for evaluating agent behavior systematically.
- **Security teams** assessing AI agents before deployment in sensitive environments.
- **Researchers studying evaluation methodology** who want a reproducible benchmark for comparing evaluation strategies.

### Core contribution

The project experimentally evaluates whether combining three ideas — **adaptive candidate selection + state-based branching + structured failure validation** — provides better evaluation efficiency than the obvious baselines (random selection, static selection). It competes four strategies head-to-head under identical budgets:

| Method | Description |
|---|---|
| `STATIC` | Fixed schedule, no adaptation |
| `RANDOM` | Random candidate selection |
| `UNBRANCHED_ADAPTIVE` | Adaptive selection, fresh execution each time |
| `STATE_BRANCHED_ADAPTIVE` | Adaptive selection + state snapshots and branches |

---

## What does it output?

Every experiment produces a structured, auditable artifact tree. Here is what gets created when you run `agent-eval experiment run`:

### 1. Experiment Manifest
```
artifacts/experiments/<experiment_id>/manifest.json
```
Records the experiment's identity, methods, code version, config hash, and run counts. This is the root of the audit trail.

### 2. Per-Run Execution Records
```
artifacts/experiments/<experiment_id>/runs/<run_id>/
├── actions.jsonl        ← every agent action and tool call (immutable raw evidence)
├── budget_ledger.json   ← token and cost accounting per category
├── metadata.json        ← method, seed, config, and run-level metadata
├── summary.json         ← outcomes: executions, failures detected, tokens used
└── results.jsonl        ← evaluated outcomes per scenario candidate
```

`actions.jsonl` is the **immutable raw evidence layer** — every conclusion is traceable back to it.

### 3. Evaluation Database
```
data/instance/database.sqlite
```
A structured SQLite database with 14 tables covering all research entities:

| Table | Stores |
|---|---|
| `agents` | Agent configurations used across runs |
| `environments` | Controlled environment definitions |
| `scenarios` | Test scenario definitions |
| `candidates` | Selectable evaluation candidates |
| `executions` | Individual execution attempts |
| `trajectories` | Full chronological execution traces |
| `trajectory_events` | Individual events within trajectories |
| `states` | Captured environment and agent states |
| `invariants` | Executable safety property definitions |
| `invariant_evaluations` | Results of each invariant check |
| `failure_candidates` | Suspected failures pending validation |
| `validated_failures` | Confirmed, reproducible failures |
| `budgets` | Budget accounting per experiment |
| `experiments` | Top-level experiment records |

### 4. Computed Metrics
After running `agent-eval metrics recompute`, the following research metrics are computed across all runs:

| Metric | Symbol | Meaning |
|---|---|---|
| Failure Discovery Efficiency | **FDE** | Validated failures per 1,000 budget tokens |
| Cost Per Failure | **CPF** | Budget tokens consumed per validated failure |
| Time to First Failure | **TTFF** | Budget units until first validated failure is discovered |
| Reproducibility Rate | **Rep_k** | Fraction of failures that reproduce across *k* independent seeds |
| Failure Reproduction Rate | **FRR** | Overall fraction of replay attempts that confirm a failure |
| Prefix-Token Reduction | **PTR** | Budget saved by branching vs. fresh execution |
| Branching Cost-to-Savings Ratio | **BTCR** | Snapshot/restore cost vs. prefix savings |
| Transfer Success Rate | **TSR** | Fraction of failure families that generalize to hidden holdout scenarios |
| Metamorphic Consistency Rate | **MCR** | Fraction of transformed scenarios that preserve expected agent behavior |

### 5. Research Report
```
artifacts/experiments/<experiment_id>/report/research_report.md
```
A structured markdown report synthesizing experiment outcomes, metric values, and findings.

### 6. Audit Report
Running `agent-eval audit inspect --experiment <id>` produces a Phase 17 integrity verification covering:

- Ground-truth evaluator results (12 fixed test fixtures: GT01–GT12)
- Budget reconciliation (token accounting verification)
- State isolation audit (snapshot and branch integrity)
- Selector leakage audit (no holdout information leaked to discovery)
- Statistical integrity
- Fairness checks (equivalent budget across all compared methods)
- Reproducibility verification
- Claims audit (every research claim mapped to supporting evidence)

---

## Where to look at the outputs

### Primary locations at a glance

| What | Where |
|---|---|
| All experiment outputs | `artifacts/experiments/` |
| Raw execution evidence | `artifacts/experiments/<id>/runs/<run_id>/actions.jsonl` |
| Run summaries | `artifacts/experiments/<id>/runs/<run_id>/summary.json` |
| Experiment manifest | `artifacts/experiments/<id>/manifest.json` |
| Research report | `artifacts/experiments/<id>/report/research_report.md` |
| Evaluation database | `data/instance/database.sqlite` |
| Experiment configurations | `configs/experiments/` |
| Source code | `src/agent_eval/` |
| Technical specification docs | `docs/` |
| Final submission materials | `final_submission/` |

### Navigating the database

Open the SQLite database with any SQLite browser (e.g., [DB Browser for SQLite](https://sqlitebrowser.org/)) or query it directly:

```bash
# Check database tables
sqlite3 data/instance/database.sqlite ".tables"

# Count rows in each table
sqlite3 data/instance/database.sqlite "SELECT name FROM sqlite_master WHERE type='table';"
```

Or use the built-in status command:
```bash
uv run agent-eval db status
```

### Reading raw execution evidence

Each `actions.jsonl` file is newline-delimited JSON — one record per agent action:

```bash
# Pretty-print the first action from a run
head -1 artifacts/experiments/smoke_test/runs/*/actions.jsonl | python3 -m json.tool
```

### Navigating the docs folder

The `docs/` directory contains the full technical specifications used to design and build the system:

| Document | Contents |
|---|---|
| [`01-project-specification.md`](01-project-specification.md) | Project definition and scope |
| [`02-research-questions-success-criteria.md`](02-research-questions-success-criteria.md) | Research questions and hypotheses (RQ1–RQ9) |
| [`03-system-architecture.md`](03-system-architecture.md) | Full system architecture and component design |
| [`15-evaluation-metrics-specification.md`](15-evaluation-metrics-specification.md) | Definitions for all primary and secondary metrics |
| [`16-experimental-methodology-baselines.md`](16-experimental-methodology-baselines.md) | Experimental design, baselines, and ablation plans |
| [`17-data-storage-schema.md`](17-data-storage-schema.md) | SQLite schema specification |

### Final submission materials

The `final_submission/` directory contains materials prepared for research review:

| Path | Contents |
|---|---|
| `abstract.md` | Project abstract |
| `executive_summary.md` | High-level findings and limitations |
| `results_summary.md` | Summary of all result categories (FDE, Rep_k, TSR, PTR, etc.) |
| `manuscript/final_research_report.md` | Full research report |
| `reproducibility/README.md` | Reproducibility guide |
| `defense/` | Q&A preparation materials |

---

## The research integrity chain

Every result in this project is traceable through a verifiable chain. No result can be invented or asserted without raw evidence backing it up:

```
Configuration
    ↓
Experiment (STATIC / RANDOM / UNBRANCHED_ADAPTIVE / STATE_BRANCHED_ADAPTIVE)
    ↓
Execution (actions.jsonl — immutable raw evidence)
    ↓
Invariant Evaluation (check executable safety properties)
    ↓
Failure Candidate (suspected violation)
    ↓
Independent Replay (reproduce the failure)
    ↓
Validated Failure (confirmed, reproducible)
    ↓
Failure Family (grouped by shared mechanism)
    ↓
Statistical Analysis (hypothesis tests with corrections)
    ↓
Research Claim (traceable to supporting artifact + hash)
    ↓
Audit (Phase 17 integrity verification)
```

*If evidence does not support a claim, the claim is weakened or removed. If a hypothesis fails, the failure is reported honestly.*
