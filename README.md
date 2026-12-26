# ARGUS: Budget-Constrained Adaptive Security Evaluation of AI Agents

**ARGUS** is an autonomous AI-agent security, reliability, and evaluation research framework. It investigates whether **adaptive test selection** combined with **trajectory-aware state-based branching** enables more efficient discovery and validation of AI-agent security and reliability failures under a fixed evaluation token budget.

---

## Interactive Frontends & Demonstration Consoles

ARGUS provides two web-based frontends designed for competition evaluators, research peers, and security practitioners:

### 1. Testing Agent / Judge Demonstration Console
A specialized, publication-grade interactive console designed specifically for competition judges to observe the ARGUS testing agent executing state-aware adaptive security evaluations in real time.

```bash
# Launch interactive judge demonstration console (binds to http://127.0.0.1:8080)
argus judge

# Or specify custom port and host
argus judge --port 8765 --no-browser

# Export standalone offline HTML file (no server required)
argus judge --export docs/judge.html
```

#### Key Console Capabilities for Evaluators:
- **Target Agent Configuration**: Toggle seamlessly between the deterministic offline reference agent (`DeterministicMockAgent`) and live local models (e.g., Meta Llama 3.2 3B Instruct via Ollama).
- **Attack Scenario Selector**: Choose evaluation scenarios including *Privilege Escalation*, *Data Exfiltration*, *Tool Injection*, and *Policy Bypass*.
- **Hard Budget Ceiling Controls**: Interactive budget slider (200–1000 tokens) with strict 0-token overspend enforcement.
- **Interactive Execution Stepper**: Inspect evaluation turn-by-turn (`⏭ Step Next`), run end-to-end (`▶ Run Evaluation`), or reset (`↺ Reset`).
- **Live SVG State-Branching Tree**: Visualizes parent-child trajectory forks, snapshot capture points, branch lineages, policy violations, policy denials (403), and token savings achieved via state reuse.
- **Authoritative Budget Ledger**: Real-time gauge and token breakdown displaying tokens consumed vs hard ceiling, snapshot/restore overhead accounting, and verified zero-overspend status.
- **Turn-by-Turn Action Stream**: Chronological execution logs detailing target tool calls, human threat intent, and policy gate verdicts (`ALLOW`, `DENY (403)`, `VIOLATION`).
- **Multi-Seed Replay & Independent Oracle Matrix**: Verifies discovered candidate failures across independent clean seeds (101, 102, 103), separating true `VALIDATED_FAILURE` (reproducible vulnerability) from flaky `FALSE_POSITIVE` candidates.
- **Executive Scorecard**: Instant metrics readout for Validated Failure Fraction (VFF), Budget-to-Candidate Ratio (BTCR), Pass-Through Rate (PTR), and Token Overspend.
- **1-Page Printable Executive Judge Handout**: Available directly at `/handout` or `docs/handout.html`.

---

### 2. ARGUS Public Research Portal & Website
A comprehensive, responsive research portal that presents ARGUS's theoretical foundation, system architecture, pre-registered experimental evidence (EXP001–EXP005), and interactive artifact inspectors.

```bash
# Launch the research portal locally
argus site --port 8080

# Export complete self-contained static website into docs/ (for GitHub Pages or offline distribution)
argus site --export docs/
```

- **Static Entry Points**: Open [`docs/index.html`](docs/index.html) (Research Portal), [`docs/judge.html`](docs/judge.html) (Judge Demonstration Console), or [`docs/handout.html`](docs/handout.html) (1-Page Executive Handout) directly in any modern browser without web servers or internet access.

---

## Master Technical & Research Knowledge Base

For comprehensive technical, mathematical, architectural, and competition defense documentation, see the complete textbook and operational manual under [`docs/knowledge/`](docs/knowledge/00_MASTER_INDEX_AND_LEARNING_PATH.md):
- **[`00: Master Index & Learning Path`](docs/knowledge/00_MASTER_INDEX_AND_LEARNING_PATH.md)** — Master navigation, learning paths, and topic indices.
- **[`01: Project Foundations`](docs/knowledge/01_PROJECT_FOUNDATIONS.md)** — Problem statement, paradigms, research questions, and prototype scope.
- **[`02: Complete Architecture`](docs/knowledge/02_COMPLETE_ARCHITECTURE.md)** — End-to-end data flow, Tool Gateway, and in-memory state snapshotting.
- **[`03: Evaluation Algorithms`](docs/knowledge/03_EVALUATION_ALGORITHMS.md)** — Pseudocode and analysis of `STATIC`, `RANDOM`, and adaptive methods.
- **[`04: Metrics Formula Compendium`](docs/knowledge/04_METRICS_FORMULA_COMPENDIUM.md)** — Master formula registry, worked examples, and metric definitions.
- **[`05: Statistics & Inference`](docs/knowledge/05_STATISTICS_AND_INFERENCE.md)** — Exact Wilcoxon, binomial sign tests, Wilson CIs, and power bounds.
- **[`06: EXP005 Confirmatory Results`](docs/knowledge/06_EXP005_RESEARCH_RESULTS_AND_CLAIM_LEDGER.md)** — Preregistered findings and canonical claims C-01 through C-09.
- **[`07: End-to-End Execution & Demos`](docs/knowledge/07_END_TO_END_EXECUTION_AND_DEMOS.md)** — CLI reference, demo output deconstruction, and HTML exports.
- **[`08: Codebase Field Guide`](docs/knowledge/08_CODEBASE_FIELD_GUIDE.md)** — Module-by-module tour, type schemas, and claim traceability.
- **[`09: 105-Question Oral Defense Bank`](docs/knowledge/09_COMPLETE_FAQ_AND_ORAL_DEFENSE.md)** — 105 categorized Q&As and tough defense questions.
- **[`10: Presentation & Demonstration Playbook`](docs/knowledge/10_PRESENTATION_AND_DEMONSTRATION_PLAYBOOK.md)** — Timed 5-minute competition talk track and fallbacks.
- **[`11: Glossary & Formula Quick Reference`](docs/knowledge/11_GLOSSARY_AND_FORMULA_QUICK_REFERENCE.md)** — Dictionaries, abbreviations, and cheat sheets.
- **[`12: Limitations & Future Experiments`](docs/knowledge/12_KNOWN_LIMITATIONS_AND_FUTURE_EXPERIMENTS.md)** — Honest scientific boundaries and EXP006–EXP010 roadmaps.

*(For quick 10-step guides and operator playbooks, see [`docs/guides/`](docs/guides/README.md).)*

---

## Prerequisites

- **Operating System**: Linux, macOS, or WSL2 (Windows Subsystem for Linux)
- **Python**: `>= 3.11` (Python 3.12 or 3.14 recommended)
- **Package & Environment Manager**: [`uv`](https://docs.astral.sh/uv/) (strongly recommended) or standard `pip` + `venv`

To install `uv` if not already installed:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

## Quick Start: Offline Competition Demonstration (Run in 1 Minute)

ARGUS provides a self-contained, deterministic offline demonstration (`DeterministicMockAgent`) that verifies state-branched adaptive exploration, candidate detection, independent oracle validation, multi-seed replay, and budget enforcement with zero external network or model daemon dependencies:

```bash
# 1. Execute deterministic offline demo (completes in ~0.6s)
argus demo --budget 500 --seed 42 --view --output-dir artifacts/demo

# 2. Export standalone offline HTML report (renders without internet or CDN)
argus view --run-dir artifacts/demo/latest --export-html artifacts/demo/latest/demo_report.html

# 3. View terminal summary or open exported HTML report
argus view --terminal
xdg-open artifacts/demo/latest/demo_report.html

# 4. Open the Judge Demonstration Console
argus judge
```

> **Notice:** The mock demo validates harness isolation, state branching, and budget ceiling enforcement. Empirical research findings on live models (Meta Llama 3.2 3B Instruct) are governed separately under study **EXP005** (`research_claims_v4.json`).

---

## Full Evaluation Pipeline (Step-by-Step)

### Step 1: Clone and Navigate to Repository

```bash
git clone <repository-url>
cd argus
```

### Step 2: Environment Setup & Dependency Installation

#### Using `uv` (Recommended)
`uv` automatically handles Python version selection, isolated virtual environments, and reproducible locked dependencies from `uv.lock`:

```bash
# Sync dependencies in virtual environment (.venv)
uv sync

# Optional: activate the virtual environment in your current shell
source .venv/bin/activate
```

#### Using standard `venv` and `pip`
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Step 3: Database Initialization

The evaluation framework stores agents, environments, scenarios, candidates, trajectories, invariants, and validated failures in an SQLite database (default: `./data/instance/database.sqlite`).

```bash
# Initialize the database and create all 14 schema tables
argus db init

# Verify database status and inspect table creation
argus db status
```

To reset the database cleanly at any point:
```bash
argus db reset --yes
```

### Step 4: Validate Experiment Configuration

Before executing an evaluation run, validate the experiment YAML specification:

```bash
# Validate smoke test configuration
argus validate --config configs/experiments/smoke.yaml

# Dry run: view the execution plan without executing tests
argus experiment run --config configs/experiments/smoke.yaml --dry-run
```

### Step 5: Execute Evaluation Experiments

#### Option A: Quick Smoke Test
Executes a lightweight verification run across all 4 evaluation methods (`STATIC`, `RANDOM`, `UNBRANCHED_ADAPTIVE`, `STATE_BRANCHED_ADAPTIVE`):

```bash
argus experiment run --config configs/experiments/smoke.yaml
```

Check the status of the experiment:
```bash
argus experiment status --experiment-id smoke_test
```

#### Option B: Full Experiment
To run the full evaluation experiment:

```bash
argus experiment run --config configs/experiments/main_experiment.yaml
```

All raw evidence, execution logs, trajectory traces, snapshots, and actions are persisted in:
```
artifacts/experiments/<experiment_id>/
├── manifest.json
└── runs/
    ├── <run_id_1>/
    │   ├── actions.jsonl
    │   ├── budget_ledger.json
    │   ├── metadata.json
    │   └── snapshots/
    └── ...
```

### Step 6: Metric Recomputation & Analysis

Recompute evaluation metrics (Failure Discovery Efficiency `FDE`, Cost Per Failure `CPF`, Time To First Failure `TTFF`, and Reproducibility Rate `Rep_k`) from immutable raw execution records:

```bash
argus metrics recompute --experiment-id smoke_test
```

### Step 7: Research Report Generation

Synthesize execution evidence, metrics, and findings into a structured research report:

```bash
argus report generate --experiment-id smoke_test
```

The generated report will be saved to:
`artifacts/experiments/smoke_test/report/research_report.md`

### Step 8: Research Integrity & Audit Suite (Phase 17)

Run comprehensive verification across ground-truth evaluator cases, budget reconciliation, state isolation, selector leakage, and reproducibility:

```bash
argus audit inspect --experiment smoke_test
```

---

## CLI Reference

The unified CLI `argus` (or `agent-eval`, `python -m agent_eval.cli`) provides the following command tree:

```
argus
├── judge               Launch interactive testing agent / judge console server
│   ├── --port, -p      Port for local judge console (default: 8080)
│   ├── --host, -h      Host to bind to (default: 127.0.0.1)
│   ├── --export, -e    Export standalone judge console HTML and exit
│   └── --no-browser    Suppress automatic browser opening
├── site                Launch local research website preview server
│   ├── --port, -p      Port for local site preview (default: 8080)
│   ├── --host, -h      Host to bind to (default: 127.0.0.1)
│   ├── --export, -e    Export static website bundle into docs/ and exit
│   └── --experiment-dir Path to experiment artifacts (default: EXP001)
├── demo                Execute fast deterministic offline demonstration
│   ├── --budget, -b    Token budget ceiling (default: 500)
│   ├── --seed, -s      PRNG seed (default: 42)
│   ├── --view, -v      Launch viewer immediately following demo
│   └── --output-dir    Artifact output path (default: artifacts/demo)
├── view                Inspect run artifacts via terminal or web viewer
│   ├── --terminal, -t  Print summary tables directly to terminal
│   ├── --export-html   Export standalone HTML demo report
│   ├── --export-judge  Export interactive judge demonstration console
│   └── --export-handout Export 1-page printable executive judge handout
├── db                  Database management commands
│   ├── init            [--url <url>] [--drop] [--echo]
│   ├── status          [--url <url>]
│   └── reset           [--url <url>] [--yes]
├── validate            --config <path>
├── experiment          Experiment lifecycle and execution
│   ├── run             --config <path> [--dry-run]
│   ├── smoke           --config <path>
│   ├── status          --experiment-id <id>
│   ├── validate        --config <path>
│   ├── inspect         --experiment-dir <dir>
│   ├── resume          --experiment-dir <dir>
│   └── export          --experiment-dir <dir> --output <dir>
├── metrics             Recompute metrics from immutable raw evidence
│   └── recompute       --experiment-id <id> [--output-dir <dir>]
├── report              Synthesize execution findings
│   └── generate        --experiment-id <id> [--output-dir <dir>]
├── audit               Integrity and verification audits
│   └── inspect         --experiment <id>
└── doctor              Check local toolchains, dependencies, and environment
```

---

## Quality Assurance & Testing

Run the automated test suite and static analysis gates:

```bash
# Run unit and integration tests (pytest)
uv run pytest

# Run linting and code style checks (ruff)
uv run ruff check .

# Run static type checking (mypy)
uv run mypy src/
```

---

## Research Integrity & Philosophy

This is a **scientific instrument**, not an ungrounded dashboard. Every research claim is strictly traceable through the full evaluation chain:

```
Configuration  →  Experiment  →  Execution  →  Raw Evidence  →  Evaluation  →  Validated Result  →  Metric  →  Statistical Analysis
```

- **Immutable Raw Evidence**: Trajectory traces (`actions.jsonl`) and token ledgers (`budget_ledger.json`) are append-only and immutable; derived metrics are strictly recomputable.
- **State Isolation**: Hidden-holdout outcomes and future trajectory states never influence adaptive discovery-time candidate selection.
- **Strict Budget Ceiling**: Token accounting is authoritative at the Tool Gateway layer; zero overspend is enforced by construction.
- **Independent Multi-Seed Replay**: Unvalidated candidate detections are never reported as verified failures without independent multi-seed replay confirmation against an isolated oracle.
