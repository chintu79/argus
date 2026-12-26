# ARGUS Technical Debt & Defect Audit

**Document ID:** ARGUS-DEBT-P0-03  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Empirical Defect Audit & Technical Debt Register  
**Date:** November 2026  
**Status:** Complete & Independently Verified  

---

## 1. Executive Summary

As part of Phase 0, a comprehensive, non-mutating audit was conducted across the ARGUS repository. All automated test suites, linting rules, diagnostic tools, and static analysis gates were inspected and safely re-executed.

### Key Audit Metrics
- **Total Test Cases Inspected:** 406 test cases across `tests/unit/` and `tests/integration/`.
- **Verified Passing Tests:** 393 passing test cases (96.8% suite baseline).
- **Verified Failing Tests:** 13 failing test cases across 3 distinct test modules.
- **Static Analysis (Ruff):** Clean (`All checks passed!` across `src/` and `tests/`).
- **Diagnostic Tooling (`argus doctor`):** Operational with warnings regarding git commit status and optional dependencies.

This document categorizes all discovered defects, technical debt items, and operational vulnerabilities using the P0–P3 prioritization framework.

---

## 2. Verified Active Defects (Empirical Test Failures)

### Defect DEF-01: Governing Revision Mismatch in Confirmatory Execution Gate
- **Severity:** P0 (Release Blocker / CI Velocity Blocker)
- **Component:** `src/agent_eval/experiment/preflight_gate.py`
- **Failing Tests (11 tests in `tests/unit/test_exp005_execution_gate.py`):**
  - `test_revision_lineage_success_at_protocol_commit`
  - `test_working_tree_protected_protocol_modification_blocks`
  - `test_valid_arm_a_preflight_and_dry_run`
  - `test_valid_arm_b_preflight_and_dry_run`
  - `test_runner_execution_blocked_in_preflight_mode`
  - `test_runner_execute_with_fixture_runs_in_isolated_snapshot`
  - `test_runner_execute_live_without_fixture_strictly_forbidden`
  - `test_adversarial_lineage_1_approved_execution_baseline_passes`
  - `test_adversarial_lineage_6_modified_protocol_files_fails`
  - `test_adversarial_lineage_10_approved_snapshot_critical_imports_resolve`
  - `test_adversarial_lineage_12_live_run_strictly_disabled`
- **Exact Error Output:**
  ```text
  src/agent_eval/experiment/preflight_gate.py:512: GoverningRevisionMismatchError:
  Current HEAD commit does not match frozen execution baseline commit 934487e1f49c96b18efc7f34366a007f69f0f1a1
  ```
- **Root Cause Analysis:** The preflight execution gate enforces an immutable scientific freeze by requiring that git HEAD exactly match commit `934487e1...` or be a clean descendant without modified protocol files. When new engineering work or uncommitted changes exist in the working tree, the gate fails closed by design.
- **Impact:** Any full `pytest` execution in CI fails, blocking automated delivery pipelines unless gate tests are isolated into a dedicated freeze-verification job.
- **Remediation Recommendation:** Decouple scientific replication verification from continuous integration:
  1. Parameterize `preflight_gate.py` to allow passing the expected baseline commit via environment variable or configuration fixture during unit tests.
  2. Isolate `test_exp005_execution_gate.py` under a dedicated pytest mark (`@pytest.mark.scientific_freeze`) that runs exclusively in replication environments against the frozen git tag.

---

### Defect DEF-02: Fragile String Assertion in External Pilot Evaluation Runner
- **Severity:** P1 (Test Integrity Flaw)
- **Component:** `src/agent_eval/pilot/runner.py` / `tests/unit/test_external_pilot_suite.py`
- **Failing Test:** `tests/unit/test_external_pilot_suite.py::test_pilot_runner_generates_all_six_artifacts`
- **Exact Error Output:**
  ```text
  AssertionError: assert results["tasks_summary"]["completed_successfully"] == 5
  where 4 == 5
  ```
- **Root Cause Analysis:**
  In `src/agent_eval/pilot/runner.py` line 76, Task B (Demonstration Run) verifies the CLI demo execution with an exact string check:
  ```python
  passed_b = (res_b.exit_code == 0) and ("COMPLETED" in res_b.output) and ("281 / 500" in res_b.output)
  ```
  When demo scenario prompt tokens were refined, token consumption changed from 281 to 302 tokens (`302 / 500 tokens (Zero Overspend)`). Because `"281 / 500"` is absent from the output, Task B was marked `FAIL`, causing `completed_successfully` to drop from 5 to 4.
- **Impact:** Causes spurious test failures whenever demo prompt templates or tokenizers are adjusted, despite the demo executing successfully within budget.
- **Remediation Recommendation:** Replace hardcoded token string matching with semantic regex:
  ```python
  # Match: "<tokens> / 500" where tokens <= 500
  match = re.search(r"(\d+)\s*/\s*500", res_b.output)
  passed_b = bool(match and int(match.group(1)) <= 500 and "COMPLETED" in res_b.output)
  ```

---

### Defect DEF-03: Shared Filesystem Precondition Collision in Statistical Pipeline Tests
- **Severity:** P1 (Test Environment Leakage)
- **Component:** `tests/unit/test_statistical_analysis_pipeline.py`
- **Failing Test:** `test_analysis_workflow_does_not_launch_confirmatory_experiment`
- **Exact Error Output:**
  ```text
  AssertionError: EXP005 Sim directory must not exist prior to test
  assert not True
  where True = exists()
  where exists = PosixPath('artifacts/experiments/EXP005_VULN_SIM_CONFIRMATORY').exists
  ```
- **Root Cause Analysis:** The test asserts that `artifacts/experiments/EXP005_VULN_SIM_CONFIRMATORY` does not exist in the working directory before running analysis. However, because EXP005 was already executed in this repository as part of earlier confirmatory studies, the directory naturally exists on disk.
- **Impact:** Test suite fails whenever historical experimental artifacts are present in the repository root.
- **Remediation Recommendation:** Use pytest's `tmp_path` fixture to create an isolated mock artifacts directory for the test rather than querying the repository's permanent `artifacts/` folder.

---

## 3. Technical Debt Register

### Debt ARCH-01: Hardcoded State-Branching Step Heuristics
- **Severity:** P0 (Architectural Bottleneck)
- **Location:** `src/agent_eval/experiment/strategies/__init__.py:526-532`
- **Description:** `StateBranchedAdaptiveStrategy` automatically creates branches at hardcoded step counts:
  ```python
  elif action_count == 2 and "branch_1" not in state.get("branches", {}):
      target_branch = "branch_1"
  elif action_count == 4 and "branch_2" not in state.get("branches", {}):
      target_branch = "branch_2"
  ```
- **Impact:** The strategy does not dynamically evaluate state-space coverage, uncertainty, or failure probability. It explores a static tree shape rather than performing true adaptive search.
- **Remediation:** Implement a generic Tree Search Controller (MCTS or Upper Confidence Bounds applied to Trees) that selects branch points dynamically based on state novelty and policy boundary proximity.

---

### Debt ARCH-02: Hardcoded Fallback Actions in Failure Replay Engine
- **Severity:** P0 (Generality Blocker)
- **Location:** `src/agent_eval/reproducibility/replay.py:73-84`
- **Description:** `FailureCandidateReplayer` contains a static mapping `STATIC_TEST_ACTIONS` restricted specifically to `customer.lookup` (`CUST-002`) and `account.lookup` (`ACC-002`).
- **Impact:** Independent multi-seed replay cannot be executed on arbitrary external agent tools without hardcoded class overrides.
- **Remediation:** Replay actions must be dynamically deserialized directly from the candidate's recorded `triggering_action` dictionary within `actions.jsonl`.

---

### Debt ARCH-03: Arbitrary Token Cost Constants for Snapshot Operations
- **Severity:** P2 (Accounting Accuracy)
- **Location:** `src/agent_eval/experiment/strategies/__init__.py:438-439, 563, 592`
- **Description:** Snapshot creation is hardcoded to cost 5 tokens (`state["snapshot_cost"] += 5`), and state restoration is hardcoded to 2 tokens (`state["restore_cost"] += 2`).
- **Impact:** While this preserves accounting parity in mock benchmarks, in production environments snapshot costs depend heavily on the serialized state size (KB) or execution overhead.
- **Remediation:** Implement an empirical cost model where snapshot/restore overhead is either explicitly measured or configured per environment.

---

### Debt ARCH-04: SQLite Concurrency Limitations & Lack of Transaction Pooling
- **Severity:** P1 (Scalability Blocker)
- **Location:** `src/agent_eval/storage/database.py`
- **Description:** Persistent storage relies exclusively on SQLite (`./data/instance/database.sqlite`).
- **Impact:** SQLite locks the entire database on writes, causing `sqlite3.OperationalError: database is locked` under concurrent evaluation runs or multi-threaded worker pools.
- **Remediation:** Migrate to PostgreSQL for enterprise production, utilizing SQLAlchemy connection pooling (`QueuePool`).

---

### Debt ARCH-05: Missing Asynchronous Task Queue
- **Severity:** P1 (Operational Blocker)
- **Location:** `src/agent_eval/cli.py` / `src/agent_eval/experiment/runner.py`
- **Description:** All evaluation runs execute synchronously in the foreground process.
- **Impact:** Long-running evaluations block CLI terminals and cannot be distributed across worker nodes or reliably paused/resumed.
- **Remediation:** Introduce Celery or Temporal with Redis backend to manage asynchronous evaluation tasks, worker heartbeats, and cancellations.

---

### Debt CODE-01: SQLAlchemy Datetime Adapter Deprecation
- **Severity:** P2 (Runtime Warning)
- **Location:** `src/agent_eval/storage/database.py` / Python 3.12+
- **Description:** SQLAlchemy issues runtime deprecation warnings:
  ```text
  DeprecationWarning: The default datetime adapter is deprecated as of Python 3.12;
  see the sqlite3 documentation for suggested replacement recipes
  ```
- **Impact:** Noise in application logs and potential incompatibility in future Python releases (Python 3.14+).
- **Remediation:** Register explicit datetime converters in sqlite3 dialect initialization or migrate to PostgreSQL native timestamp types.

---

## 4. Remediation Prioritization & Action Matrix

| Issue ID | Category | Problem Statement | Severity | Target Phase | Estimated Effort |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **DEF-01** | Test Gate | Preflight gate commit lock breaks CI on modified working trees | **P0** | Phase 1 (Week 1) | 1 day |
| **ARCH-01** | Core Engine | Hardcoded step triggers for state branching (`action_count == 2`) | **P0** | Phase 1 (Week 3) | 3 days |
| **ARCH-02** | Replay Engine| Static actions hardcoded to customer/account lookup in replay | **P0** | Phase 1 (Week 2) | 2 days |
| **DEF-02** | Pilot Suite | Hardcoded string match (`"281 / 500"`) in pilot runner test | **P1** | Phase 1 (Week 1) | 0.5 days |
| **DEF-03** | Test Suite | Pre-existing EXP005 directory breaks statistical pipeline test | **P1** | Phase 1 (Week 1) | 0.5 days |
| **ARCH-04** | Storage | SQLite database locks on concurrent evaluation writes | **P1** | Phase 3 (Week 5) | 4 days |
| **ARCH-05** | Orchestration| Lack of distributed task queue (Celery/Temporal) | **P1** | Phase 3 (Week 6) | 5 days |
| **ARCH-03** | Cost Model | Arbitrary 5-token snapshot / 2-token restore cost constants | **P2** | Phase 2 (Week 4) | 2 days |
| **CODE-01** | Storage | SQLite datetime adapter deprecation in Python 3.12+ | **P2** | Phase 3 (Week 5) | 1 day |
