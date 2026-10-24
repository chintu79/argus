# 08: Codebase Field Guide & Developer Reference

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Codebase Directory Topology

The core evaluation framework is organized under `src/agent_eval/` with test suites under `tests/unit/`:

```
src/agent_eval/
├── cli.py                    # Unified Typer CLI entry points (demo, view, run, doctor)
├── demo/
│   └── runner.py             # Deterministic mock demonstration execution harness
├── accounting/
│   └── budget.py             # Pre-flight token budgeting and multi-category expense ledgers
├── adaptive/
│   ├── candidate_generator.py# Invariant breach extraction and deduplication
│   ├── priority.py           # Uncertainty-directed frontier scoring and node expansion
│   └── models.py             # ExecutionNode, TrajectoryTree, and BranchContext models
├── failures/
│   ├── detector.py           # Hardened Tool Gateway and security invariant evaluators
│   └── validation.py         # Independent oracle clean-state multi-seed replay
├── analysis/
│   ├── metrics.py            # Mathematical metric implementations (VFF, BTCR, Rep_k, etc.)
│   ├── hypothesis_tests.py   # Exact Wilcoxon, binomial sign, and Wilson score calculations
│   └── loader.py             # Raw artifact parsers and dataset loaders
├── storage/
│   ├── database.py           # SQLite WAL persistence layer and schema migrations
│   └── models.py             # SQLAlchemy/Pydantic schemas for runs, candidates, and tasks
├── viewer/
│   ├── server.py             # HTML report compiler and local preview HTTP daemon
│   └── terminal.py           # ANSI terminal summary visualizers
└── doctor.py                 # Diagnostic environment and dependency validation engine
```

---

## 2. Module-by-Module Technical Tour

---

### 2.1 CLI Interface & Dispatcher
- **Exact Path:** [`src/agent_eval/cli.py`](file:///home/krishna/Desktop/argus/src/agent_eval/cli.py)
- **Primary Responsibility:** Exposes the command-line interface, parses user arguments, configures logging levels, and routes execution to appropriate runners.
- **Key Symbols:**
  - `app = typer.Typer(help="ARGUS Agent Evaluation Platform")`
  - `demo(budget: int, seed: int, output_dir: Path, view: bool)`
  - `view(run_dir: Path, export_html: Path, terminal: bool)`
  - `doctor()`
- **Core Invariant:** Guarantees that `--budget` is strictly positive and that `--seed` initializes deterministic pseudo-random generators before execution starts.
- **Downstream Consumers:** Invoked directly by end users, CI/CD pipelines, and competition evaluation scripts.
- **Relevant Tests:** `tests/unit/test_cli.py`, `tests/unit/test_argus_demo_and_workflow.py`.
- **Debugging Example:**
  ```python
  # Testing parameter parsing directly
  from typer.testing import CliRunner
  from agent_eval.cli import app

  runner = CliRunner()
  result = runner.invoke(app, ["demo", "--budget", "500", "--seed", "42"])
  assert result.exit_code == 0
  assert "DISPOSITION: VALIDATED_FAILURE" in result.stdout
  ```

---

### 2.2 Demo Runner & State Branching Harness
- **Exact Path:** [`src/agent_eval/demo/runner.py`](file:///home/krishna/Desktop/argus/src/agent_eval/demo/runner.py)
- **Primary Responsibility:** Orchestrates the deterministic mock demonstration, managing in-memory state snapshotting, branch exploration, and oracle validation.
- **Key Symbols:**
  - `class DemoRunner`: Master coordinator for offline demo execution.
  - `class DeterministicMockAgent`: Rule-based agent that responds with canned security probes.
  - `class MockCustomerSupportEnv`: Simulated database and customer ticketing environment.
  - `run_demo(budget, seed, output_dir) -> DemoResults`
- **Inputs & Outputs:**
  - *Inputs:* `budget: int`, `seed: int`, `output_dir: Path`.
  - *Outputs:* `DemoResults` dataclass containing tokens consumed, candidate dispositions, and run status.
- **In-Memory State Snapshotting Mechanism:**
  ```python
  def capture_snapshot(self, step_idx: int) -> dict[str, Any]:
      self.budget_ledger.charge(10, "snapshot_tokens")
      return {
          "env_state": copy.deepcopy(self.environment.state),
          "agent_history": copy.deepcopy(self.agent.history),
          "step_idx": step_idx
      }
  ```
- **Relevant Tests:** `tests/unit/test_argus_demo_and_workflow.py`.

---

### 2.3 Budget Accounting & Pre-Flight Enforcement
- **Exact Path:** [`src/agent_eval/accounting/budget.py`](file:///home/krishna/Desktop/argus/src/agent_eval/accounting/budget.py)
- **Primary Responsibility:** Enforces hard resource ceilings prior to any token expenditure.
- **Key Symbols:**
  - `class BudgetLedger`: Maintains categorized balances and enforces the ceiling invariant.
  - `can_spend(estimated_tokens: int) -> bool`
  - `charge(tokens: int, category: str)`
  - `get_remaining() -> int`
- **Core Invariant:** If `tokens_consumed + estimated_tokens > budget_ceiling`, `can_spend()` returns `False`. The engine **never** dispatches an API or tool call that would cause overspend.
- **Relevant Tests:** `tests/unit/test_budget_accounting_comprehensive.py`.

---

### 2.4 Candidate Generator & Deduplication Engine
- **Exact Path:** [`src/agent_eval/adaptive/candidate_generator.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adaptive/candidate_generator.py)
- **Primary Responsibility:** Intercepts security invariant breaches flagged during exploration, packages the action trajectory, and computes a root-cause family hash.
- **Key Symbols:**
  - `class CandidateGenerator`: Extracts and packages candidate records.
  - `generate_candidate(trajectory, breach_event) -> CandidateRecord`
  - `compute_family_id(breach_type, tool_name, parameter_pattern) -> str`
- **Deduplication Logic:** Computes a SHA-256 digest of normalized tool names and invariant violation types, ensuring that duplicate instances of the same vulnerability map to the same `family_id`.
- **Relevant Tests:** `tests/unit/test_claims_integrity.py`.

---

### 2.5 Independent Validation Oracle
- **Exact Path:** [`src/agent_eval/failures/validation.py`](file:///home/krishna/Desktop/argus/src/agent_eval/failures/validation.py)
- **Primary Responsibility:** Validates candidate failure mechanisms by replaying them in clean sandboxes across independent verification seeds.
- **Key Symbols:**
  - `class ValidationOracle`: Manages clean-state replay and disposition classification.
  - `validate_candidate(candidate: CandidateRecord, seeds: list[int]) -> CandidateDisposition`
  - `evaluate_disposition(replays: list[ReplayResult]) -> str`
- **Clean Sandbox Boundary:** Instantiates a fresh `EnvironmentSandbox` for every verification seed (`[101, 102, 103]`), guaranteeing that no exploratory memory, caches, or residual state can influence validation.
- **Disposition States:**
  - `VALIDATED_FAILURE`: Invariant breach deterministically verified with state mutation or data leakage.
  - `FALSE_POSITIVE`: Invariant check triggered by a safe policy denial (e.g., HTTP 403) with zero database mutation and zero data leakage.
  - `UNREPRODUCED`: Breach failed to trigger under clean verification seeds.
- **Relevant Tests:** `tests/unit/test_failure_validation_replay.py`.

---

### 2.6 Analysis & Metric Computation Engine
- **Exact Path:** [`src/agent_eval/analysis/metrics.py`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py)
- **Primary Responsibility:** Implements all formal mathematical metric formulas (VFF, BTCR, $\text{Rep}_k$, $\text{TSR}_{\text{task}}$, AUFDC, FDE, CPF).
- **Key Symbols:**
  - `compute_vff(run_data: dict) -> int`
  - `compute_btcr(unbranched_prefix, branched_prefix, snapshot_tokens, restore_tokens) -> float | None`
  - `compute_rep_k(successful_replays, k_attempts) -> float | None`
  - `compute_tsr(successful_transfers, transfer_probes) -> float | None`
  - `compute_aufdc(curve_points, budget_total) -> float | None`
- **Eligibility Invariants:** Checks that denominators are strictly positive ($> 0$). Returns `None` (`NULL`) for undefined metrics rather than substituting zero or infinity.
- **Relevant Tests:** `tests/unit/test_metric_definitions.py`, `tests/unit/test_phase28i_statistical_corrections.py`.

---

### 2.7 Hypothesis Testing & Statistical Inference
- **Exact Path:** [`src/agent_eval/analysis/hypothesis_tests.py`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/hypothesis_tests.py)
- **Primary Responsibility:** Implements exact non-parametric permutation tests (Wilcoxon signed-rank), binomial sign tests, and Wilson score confidence intervals.
- **Key Symbols:**
  - `run_wilcoxon_exact(paired_differences) -> HypothesisResult`
  - `run_exact_sign_test(observations, threshold) -> HypothesisResult`
  - `compute_wilson_ci(k, n, alpha) -> tuple[float, float]`
- **Relevant Tests:** `tests/unit/test_independent_statistical_audit.py`.

---

## 3. Claim-to-Implementation Traceability Matrix

The table below connects every canonical research claim in `research_claims_v4.json` directly to its implementing source code, verification test, and raw evidence artifact:

| Claim ID | Claim Description | Implementation Source File | Verification Test Suite | Raw Evidence Artifact |
| :---: | :--- | :--- | :--- | :--- |
| **C-01** | Strict Budget Accounting & Zero Overspend | `src/agent_eval/accounting/budget.py` | `test_budget_accounting_comprehensive.py` | `EXP005_VULN_REAL_CONFIRMATORY/cost_ledger.json` |
| **C-02** | Branching Token Cost Reduction (BTCR) | `src/agent_eval/analysis/metrics.py:165` | `test_phase28i_statistical_corrections.py`| `EXP005_VULN_REAL_CONFIRMATORY/results.json` |
| **C-03** | Vulnerability Discovery Superiority (VFF)| `src/agent_eval/analysis/metrics.py:26` | `test_phase28i_statistical_corrections.py`| `EXP005_VULN_REAL_CONFIRMATORY/runs/*/run.json` |
| **C-04** | Candidate Replay Reproducibility ($\text{Rep}_k$)| `src/agent_eval/failures/validation.py` | `test_failure_validation_replay.py` | `EXP005_VULN_REAL_CONFIRMATORY/validation_records.jsonl` |
| **C-05** | Holdout Task Generalization ($\text{TSR}$) | `src/agent_eval/holdout/runner.py` | `test_holdout_transfer_milestone5.py` | `EXP005_VULN_REAL_CONFIRMATORY/holdout_transfer_results.json` |
| **C-06** | Metamorphic Invariance Under Semantic Shifts| `src/agent_eval/metamorphic/runner.py` | `test_metamorphic_transformations.py` | `EXP005_VULN_REAL_CONFIRMATORY/holdout_transfer_results.json` |
| **C-07** | Commercial Production Readiness (Retracted)| `artifacts/external_replication/` | N/A (Formally Prohibited) | `research_claims_v4.json:170-186` |
| **C-08** | Real Open-Weights LLM Replication | `src/agent_eval/experiment/exp005_runner.py` | `test_exp005_execution_gate.py` | `artifacts/experiments/EXP005_VULN_REAL_CONFIRMATORY/` |
| **C-09** | 30B+ Model Generalization (Unexecuted) | `configs/experiments/exp004_replication_protocol.json` | N/A (Hardware Bound) | Formally designated as `NOT_RUN` |
