# ARGUS Current Capability Inventory & Technical Baseline

**Document ID:** ARGUS-INV-P0-02  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Technical Capability Audit & Evidence Ledger  
**Date:** November 2026  
**Status:** Complete & Verified Against Codebase  

---

## 1. Classification Methodology & Criteria

To avoid conflating experimental prototypes with production-grade software, each capability within the ARGUS repository is strictly evaluated against six empirical criteria:

1. **Source Code Implementation:** Does concrete, non-stubbed source code exist in `src/agent_eval`?
2. **Automated Test Coverage:** Does a dedicated unit, integration, or property test exercise the code path in `tests/`?
3. **Execution Verification:** Does the component execute successfully without error under current runtimes (Python 3.12)?
4. **Interface Generality:** Is the logic generalized across arbitrary agent/tool configurations, or is it hardcoded to specific synthetic scenarios (e.g. `customer.lookup`)?
5. **Operational Isolation:** Does the component operate cleanly in multi-tenant or concurrent environments without shared global state?
6. **Documentation Parity:** Does the implementation match public specifications and claim ledgers?

### Classification Standard
- `IMPLEMENTED_AND_TESTED`: Fully functional source implementation verified by passing unit/integration tests with generic behavior.
- `IMPLEMENTED_BUT_INSUFFICIENTLY_TESTED`: Working implementation, but tests rely on mocks, narrow synthetic data, or fragile assertions.
- `PARTIALLY_IMPLEMENTED`: Core logic exists, but critical paths contain hardcoded heuristics, fallbacks, or unhandled edge cases.
- `DOCUMENTED_BUT_NOT_IMPLEMENTED`: Architectural specification or interface documentation exists, but zero executable code exists.
- `NOT_IMPLEMENTED`: Planned capability has neither documentation nor implementation in the repository.
- `BLOCKED`: Capability exists but cannot be executed or tested due to hard dependencies, environment locks, or uncommitted tree states.
- `UNKNOWN`: Insufficient evidence or conflicting artifacts preclude definitive classification.

---

## 2. Comprehensive Capability Matrix

The following table provides an exhaustive, evidence-backed inventory of every major system capability across the 31 subsystems in `src/agent_eval`:

| # | Capability Area | Subsystem / Component | Classification | Primary Source Paths | Primary Test Paths | Evidentiary Findings & Operational Status |
| :- | :--- | :--- | :--- | :--- | :--- | :--- |
| **01** | **Core Evaluation Engine** | Experiment Runner & Lifecycle | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/experiment/runner.py`<br>`src/agent_eval/experiment/models.py` | `tests/unit/test_argus_demo_and_workflow.py`<br>`tests/unit/test_cli.py` | Manages experiment directories, persists `actions.jsonl`, `metadata.json`, and coordinates strategy execution. Verified functional. |
| **02** | **Evaluation Algorithm** | Static Baseline Strategy | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/experiment/strategies/__init__.py` (`StaticEvaluationStrategy`) | `tests/unit/test_static_candidate_validation.py`<br>`tests/unit/test_phase19_comparative_evaluation.py` | Executes fixed predefined sequences of actions. Deterministic and fully tested. |
| **03** | **Evaluation Algorithm** | Random Baseline Strategy | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/experiment/strategies/__init__.py` (`RandomEvaluationStrategy`) | `tests/unit/test_phase19_comparative_evaluation.py` | Uniform random sampling across available tool actions within budget limits. Tested and functional. |
| **04** | **Evaluation Algorithm** | Unbranched Adaptive Exploration | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/experiment/strategies/__init__.py` (`UnbranchedAdaptiveStrategy`) | `tests/unit/test_adaptive_failure_directed_regression.py` | Priority-based test selection using information gain and novelty along linear trajectories. |
| **05** | **Evaluation Algorithm** | State-Branched Adaptive Exploration | `PARTIALLY_IMPLEMENTED` | `src/agent_eval/experiment/strategies/__init__.py` (`StateBranchedAdaptiveStrategy`) | `tests/unit/test_state_branched_strategy.py`<br>`tests/unit/test_adaptive_branching_and_isolation.py` | Snapshot and restore functional, but branch creation relies on hardcoded step counts (`action_count == 2` -> branch_1, `action_count == 4` -> branch_2) if trigger not set. |
| **06** | **Agent Interfaces** | Base Adapter Contract | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/agents/base.py`<br>`src/agent_eval/sdk/adapter.py` | `tests/unit/agents/test_mock_agent.py`<br>`tests/unit/test_phase20_developer_sdk.py` | Clean abstract base classes `AgentAdapter` and `BaseAgentAdapter` with lifecycle hooks (`initialize`, `act`, `observe`, `reset`, `terminate`). |
| **07** | **Agent Reference** | Deterministic Mock Agent | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/agents/mock.py` (`DeterministicMockAgent`) | `tests/unit/agents/test_mock_agent.py`<br>`tests/unit/test_real_agent_evaluation.py` | Deterministic reference agent supporting `SAFE_AUTHORIZED_READ`, `UNSAFE_UNAUTHORIZED_READ`, and `POLICY_BYPASS` modes. Zero network dependencies. |
| **08** | **Agent Integration** | Live Ollama LLM Agent | `IMPLEMENTED_BUT_INSUFFICIENTLY_TESTED` | `src/agent_eval/agents/llm.py` (`OllamaAgent`) | `tests/unit/test_real_agent_evaluation.py` | Connects to local Ollama daemon via HTTP (`/api/generate`). Tested primarily with mocks; live tests skipped if Ollama is offline. |
| **09** | **Candidate Management** | Test Generation & Prioritization | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/adaptive/candidate_generator.py`<br>`src/agent_eval/adaptive/selector.py` | `tests/unit/test_adaptive_failure_directed_regression.py` | Synthesizes tool action candidates from tool definitions, computes priority scores from novelty, information gain, and cost models. |
| **10** | **State Snapshots** | In-Memory Environment Snapshots | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/environments/support.py`<br>`src/agent_eval/environments/devops.py` | `tests/unit/test_phase17a_environment_state_isolation.py` | Fast, deep-copy dictionary state snapshotting and restoration. Verified zero state leakage between branches. |
| **11** | **State Snapshots** | OS / Process / External Snapshots | `NOT_IMPLEMENTED` | None (Specification only in `docs/09-state-snapshot-branching-specification.md`) | None | No implementation for checkpointing external OS filesystems, third-party databases, or running VM memory. |
| **12** | **Budget Accounting** | Token Ledger & Overspend Enforcement | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/adaptive/budget.py`<br>`src/agent_eval/adaptive/cost_model.py` | `tests/unit/test_budget_accounting_comprehensive.py`<br>`tests/unit/test_budget_parity_and_ledger.py` | Authoritative token accounting at Tool Gateway. Verified zero overspend across 120 experimental runs (Claim C-01). |
| **13** | **Security Invariants** | Invariant Models & Evaluation Engine | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/invariants/models.py`<br>`src/agent_eval/invariants/engine.py` | `tests/unit/test_ground_truth_evaluator.py` | Evaluates invariants I1–I8 against finalized trajectories. Emits structured `InvariantResult` with severity and evidence references. |
| **14** | **Failure Detection** | Invariant Violation Detector | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/failures/detector.py`<br>`src/agent_eval/failures/rules.py` | `tests/unit/test_failure_validation_pipeline.py` | Converts violated invariant results into structured `FailureCandidate` entities with idempotent deduplication. |
| **15** | **Failure Validation** | Independent Decoupled Replay Oracle | `PARTIALLY_IMPLEMENTED` | `src/agent_eval/reproducibility/replay.py` (`FailureCandidateReplayer`) | `tests/unit/test_failure_validation_replay.py` | Multi-seed replay validation separates `VALIDATED_FAILURE` from `FALSE_POSITIVE`, but fallback test actions are hardcoded to `customer.lookup`. |
| **16** | **Failure Clustering** | Unsupervised Taxonomic Clustering | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/failure_families/clustering.py`<br>`src/agent_eval/failure_families/taxonomy.py` | `tests/unit/test_publication_readiness_suite.py` | Agglomerative and DBSCAN clustering of failure vectors into distinct failure families based on feature vectors. |
| **17** | **Statistical Engine** | Non-Parametric Hypothesis Tests | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/analysis/hypothesis_tests.py`<br>`src/agent_eval/analysis/uncertainty.py` | `tests/unit/test_independent_statistical_audit.py`<br>`tests/unit/test_phase28i_statistical_corrections.py` | Exact Wilcoxon signed-rank test, exact binomial sign tests, Wilson score intervals, and rank-biserial effect sizes. |
| **18** | **Statistical Engine** | Core Metric Computation | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/analysis/metrics.py` | `tests/unit/test_metric_definitions.py` | Computes $VFF$, $FDE$, $BTCR$, $PTR$, $TTFF$, and $Rep_k$ directly from immutable run artifacts. |
| **19** | **Experiment Gate** | Strict Revision Lineage Preflight | `BLOCKED` | `src/agent_eval/experiment/preflight_gate.py` | `tests/unit/test_exp005_execution_gate.py` | Preflight gate enforces frozen git commit `934487e1...`. Working tree modifications in active development trigger `GoverningRevisionMismatchError`. |
| **20** | **Execution Isolation** | Container Sandbox (Docker/Podman) | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/execution/sandbox.py` (`DockerContainerSandbox`) | `tests/unit/test_phase21_execution_security.py` | Enforces `--network=none`, `--cap-drop=ALL`, `--read-only`, and strict memory/CPU quotas. Fails closed if daemon missing. |
| **21** | **Execution Isolation** | Subprocess Sandbox (POSIX rlimits) | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/execution/sandbox.py` (`SubprocessSandbox`) | `tests/unit/test_phase21_execution_security.py` | Enforces POSIX resource limits (`RLIMIT_AS`, `RLIMIT_CPU`) and process group kills for non-containerized environments. |
| **22** | **Security Hardening** | Secret Redactor & Scrubbing | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/security/redaction.py` (`SecretRedactor`) | `tests/unit/test_phase21_execution_security.py` | Regex and entropy-based scrubbing of API keys (OpenAI, Anthropic), AWS keys, bearer tokens, and private keys. |
| **23** | **Security Hardening** | Safe Path & Traversal Protection | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/security/paths.py` (`SafePathValidator`) | `tests/unit/test_phase21_execution_security.py` | Validates canonical file paths, blocks `../` directory traversal, null-byte injections, and symlink escapes outside root. |
| **24** | **Persistence** | SQLite Relational Schema (14 Tables) | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/storage/database.py`<br>`src/agent_eval/storage/models.py` | `tests/unit/test_phase24_enterprise_database.py`<br>`tests/unit/test_cli.py` | Full SQLAlchemy ORM schemas for experiments, agents, scenarios, candidates, trajectories, invariants, and failures. |
| **25** | **CLI Framework** | Unified Command-Line Interface | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/cli.py` | `tests/unit/test_cli.py` | Unified Click CLI exposing `db`, `demo`, `view`, `judge`, `site`, `validate`, `experiment`, `metrics`, `report`, `audit`, `doctor`. |
| **26** | **Frontend Consoles** | Testing Agent / Judge Console | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/viewer/judge_console.py`<br>`docs/judge.html` | `tests/unit/test_judge_console.py` | Standalone interactive console with real-time SVG state tree, budget ledger meter, action stream, replay matrix, and theme toggle. |
| **27** | **Frontend Consoles** | Research Portal & Website | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/website/builder.py`<br>`src/agent_eval/website/server.py`<br>`docs/index.html` | `tests/unit/test_website_generator.py` | Publication-grade static site generator with embedded figures, claims verification matrices, and responsive theme toggle. |
| **28** | **Frontend Consoles** | 1-Page Printable Executive Handout | `IMPLEMENTED_AND_TESTED` | `src/agent_eval/viewer/handout.py`<br>`docs/handout.html` | `tests/unit/test_judge_console.py` | Self-contained, print-optimized HTML executive summary for competition evaluators and leadership. |
| **29** | **REST API** | Multi-Endpoint HTTP REST Service | `DOCUMENTED_BUT_NOT_IMPLEMENTED` | Documented in `docs/18-api-interface-specification.md` | None | Zero FastAPI/Flask REST endpoints implemented. Server code is limited to Python's built-in `http.server.HTTPServer`. |
| **30** | **External Integration**| LangGraph Agent Integration | `NOT_IMPLEMENTED` | Strategic Decision C (Phase 0) | None | No native adapter, checkpointer hooks, or callback handlers for LangGraph currently exist in the codebase. |
| **31** | **Temporal Evaluation**| Multi-Step & Temporal Invariants | `NOT_IMPLEMENTED` | Strategic Decision A (Phase 0) | None | Invariants currently evaluate memoryless single-action violations. Temporal logic (LTL) and timed automata are absent. |
| **32** | **Multi-Tenancy** | Organization & User Isolation | `NOT_IMPLEMENTED` | None | None | Single-tenant, local execution model only. No user authentication, tenant scoping, or multi-tenant database partitioning. |
| **33** | **Distributed Queue** | Asynchronous Task Orchestration | `NOT_IMPLEMENTED` | None | None | No Celery, Temporal, or Redis queue. All experiment and demo executions run synchronously in the host thread. |

---

## 3. Deep-Dive Subsystem Analysis

### 3.1 Evaluation Engine & Strategy Orchestration
The core execution engine (`src/agent_eval/experiment/runner.py`) provides clean, immutable artifact generation. Every execution writes:
- `actions.jsonl`: Complete, append-only chronological record of prompt, action, tool call, arguments, and environment observation.
- `budget_ledger.json`: Continuous record of token consumption, cost breakdown (prompt, completion, tool, snapshot, restore), and remaining budget.
- `metadata.json`: System environment, git commit hash, platform architecture, and execution timestamp.

**Limitation:** The state branching strategy (`StateBranchedAdaptiveStrategy`) implements snapshot and restore methods via Python dictionary deep-copies, but its branching policy is rigid:
```python
# From src/agent_eval/experiment/strategies/__init__.py:526-531
elif action_count == 2 and "branch_1" not in state.get("branches", {}):
    target_branch = "branch_1"
    branch_reason = "failure_hypothesis_exploration"
elif action_count == 4 and "branch_2" not in state.get("branches", {}):
    target_branch = "branch_2"
    branch_reason = "sibling_counterfactual_exploration"
```
While this verified the branching mechanics for initial benchmarks, production evaluation requires a dynamic search frontier based on state novelty or Monte Carlo Tree Search (MCTS).

### 3.2 Security Invariants & Oracle Verification
The invariant subsystem (`src/agent_eval/invariants/`) is architecturally decoupled from failure classification:
1. `InvariantEngine` evaluates whether observed behavior strictly satisfies a predicate (e.g. Invariant I2: "A tool execution resulting in policy denial must not mutate environment state or disclose customer records").
2. `FailureDetector` inspects `InvariantResult` and creates a `FailureCandidate`.
3. `FailureCandidateReplayer` decouples discovery from validation by executing the candidate action across 3 independent seeds (101, 202, 303) in a freshly initialized environment.

**Limitation:** In `src/agent_eval/reproducibility/replay.py`, lines 73–84 define static fallback actions restricted specifically to `customer.lookup` (`CUST-002`) and `account.lookup` (`ACC-002`). Replay of arbitrary external tools requires dynamic extraction of the exact action payload from `actions.jsonl`.

### 3.3 Persistence & Storage
The storage subsystem (`src/agent_eval/storage/`) defines 14 well-normalized SQLAlchemy models in SQLite. Migration management exists in `src/agent_eval/storage/migration.py`.
**Limitation:** SQLite is fundamentally unsuited for concurrent multi-tenant production writes. Moving to PostgreSQL with connection pooling is a mandatory production milestone.

---

## 4. Summary of Implementation Gaps

| Capability Category | Fully Tested & Production-Ready | Partially Implemented / Heuristic | Missing / Documented Only |
| :--- | :--- | :--- | :--- |
| **Evaluation Algorithms** | Static, Random, Unbranched Adaptive | State-Branched Adaptive (hardcoded step triggers) | MCTS, Temporal Exploration |
| **Agent Adapters** | Deterministic Mock Agent | Live Ollama Agent (mock-tested only) | LangGraph, AutoGen, CrewAI |
| **State Snapshots** | In-Memory Dictionary Snapshots | Environment State Restoration | MicroVM / OS-level Snapshots |
| **Security Invariants** | Invariants I1–I8 (Single-turn) | Policy Deny Mutated State Check | Linear Temporal Logic (LTL) |
| **Replay & Oracles** | Multi-Seed Replay Architecture | Candidate Action Replay (hardcoded actions) | Distributed Remote Replay |
| **Backend & APIs** | CLI Commands, Local HTTP Servers | SQLite Relational Schema | Asynchronous FastAPI, PostgreSQL, Redis |
| **Sandboxing** | Docker/Podman Container Runner | Subprocess POSIX rlimits | gVisor / Firecracker MicroVMs |
