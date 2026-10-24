# ARGUS: Running ARGUS & Command-by-Command Guide

**Document ID:** ARGUS-DOC-03  
**Category:** CLI Reference & Execution Manual  
**Target Audience:** Users, operators, and developers  
**Status:** Verified against CLI implementation

---

## 1. CLI Overview & Execution Conventions

All commands should be executed from the repository root:
```bash
cd /home/krishna/Desktop/argus
```

Commands may be invoked via either:
1. `python3 -m agent_eval.cli <command> [options]` (Direct module invocation, guaranteed path safety)
2. `argus <command> [options]` (Installed entry point script)
3. `agent-eval <command> [options]` (Alternative entry point alias)

---

## 2. Running the Deterministic Offline Demo

The primary competition demonstration exercises state branching, candidate detection, oracle validation, multi-seed replay, and budget enforcement using an offline deterministic mock agent.

### Syntax
```bash
python3 -m agent_eval.cli demo [OPTIONS]
```

### Options
- `--budget INTEGER`: Token budget ceiling (default: `500`).
- `--seed INTEGER`: Random seed for exploration (default: `42`).
- `--scenario TEXT`: Scenario identifier (default: `policy-boundary-demo`).
- `--output-dir TEXT`: Directory to store demo run artifacts (default: `artifacts/demo`).
- `--view`: Immediately print formatted execution viewer cards in terminal after execution.

### Recommended Command
```bash
python3 -m agent_eval.cli demo --budget 500 --seed 42 --view --output-dir artifacts/demo
```
- **Runtime:** $\sim 0.60\text{s}$ to $0.70\text{s}$.
- **Output:** Writes full run artifacts to `artifacts/demo/<run_id>` and symlinks `artifacts/demo/latest`.

---

## 3. Viewing Artifacts & Exporting HTML Reports

The `view` command inspects execution traces, state branching trees, budget accounting, and validation results.

### Syntax
```bash
python3 -m agent_eval.cli view [OPTIONS]
```

### Options
- `-d, --run-dir TEXT`: Path to run artifact directory (default: `artifacts/demo/latest`).
- `-t, --terminal`: Display formatted ASCII summary cards in terminal.
- `--export-html TEXT`: Export self-contained offline HTML report to file and exit.
- `-p, --port INTEGER`: Port for local web viewer (default: `8080`).
- `-h, --host TEXT`: Host address to bind to (default: `127.0.0.1` loopback).
- `--no-browser`: Suppress automatic browser launch when running web server.

### Example 1: Exporting Standalone Offline HTML Report (Zero Server Needed)
```bash
python3 -m agent_eval.cli view --run-dir artifacts/demo/latest --export-html artifacts/demo/latest/demo_report.html
```
- **Fidelity:** The generated HTML report contains embedded CSS and inline cards. It requires **zero external network access**, no CDNs, and no running background daemon.
- **Open in Browser:** `xdg-open artifacts/demo/latest/demo_report.html` (or `open` on macOS).

### Example 2: Terminal Inspection
```bash
python3 -m agent_eval.cli view --run-dir artifacts/demo/latest --terminal
```

---

## 4. Serving the Public Landing Page & Documentation

The `site` command exports or serves the standalone research landing page (`docs/index.html`).

### Syntax
```bash
python3 -m agent_eval.cli site [OPTIONS]
```

### Options
- `-e, --export TEXT`: Export static website to target directory (e.g., `docs/`) and exit.
- `-p, --port INTEGER`: Port for local research website (default: `8080`).
- `-h, --host TEXT`: Host to bind to (default: `127.0.0.1`).
- `-d, --experiment-dir TEXT`: Path to experiment artifacts directory (default: `artifacts/experiments/EXP001`).
- `--no-browser`: Do not automatically open browser.

### Example: Rebuilding Static Documentation Site
```bash
python3 -m agent_eval.cli site --export docs
```
- Compiles `docs/index.html` (1.6 MB) with all 12 publication figures embedded as inline base64 data URIs.

---

## 5. Experiment Execution & Auditing

### Running a Quick Smoke Test
Executes a lightweight 4-method verification run:
```bash
python3 -m agent_eval.cli experiment smoke --config configs/experiments/smoke.yaml
```

### Recomputing Metrics
Recomputes evaluation metrics (FDE, CPF, TTFF, Rep_k) from immutable raw logs:
```bash
python3 -m agent_eval.cli metrics recompute --experiment-id smoke_test
```

### Running the Release Audit Gate
Audits ground truth invariants, budget integrity, and selector isolation:
```bash
python3 -m agent_eval.cli audit inspect --experiment VAL001
```

---

## 6. Running Quality Gates & Automated Tests

ARGUS includes automated unit and regression test suites:

```bash
# 1. Run all unit test suites
python3 -m pytest tests/unit/ -v

# 2. Run core demo and statistical verification tests
python3 -m pytest tests/unit/test_argus_demo_and_workflow.py \
                   tests/unit/test_phase28i_statistical_corrections.py \
                   tests/unit/test_claims_integrity.py \
                   tests/unit/test_failure_validation_replay.py \
                   tests/unit/test_website_generator.py -v

# 3. Run static code linter
ruff check src/agent_eval/

# 4. Run static type checker
mypy src/agent_eval/demo/runner.py src/agent_eval/viewer/server.py
```
