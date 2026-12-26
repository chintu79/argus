# ARGUS Walkthrough & Implementation Record

## Summary of Accomplishments

### 0.0.0.0. Milestone P5.6F6.5: Remote Real-Agent Execution & Trusted Worker Architecture
Implemented secure, provenance-preserving remote execution architecture enabling ARGUS to evaluate external AI agents through its worker infrastructure:
- **Architecture Audit & Phase 1 Authorization**:
  - Published read-only architecture audit at [`artifacts/phase5/P5_6F6_5A_REMOTE_EXECUTION_AUDIT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_6F6_5A_REMOTE_EXECUTION_AUDIT.md) reviewing worker pipelines, state machines, isolation boundaries, and SSRF attack vectors.
- **Typed Agent Configuration & API Schemas**:
  - Added [`AgentConfigRequest`](file:///home/krishna/Desktop/argus/src/agent_eval/api/schemas/evaluations.py) and `AgentType` supporting `MOCK`, `OPENAI_COMPATIBLE`, and `OLLAMA`.
  - Added mandatory `confirm_real_agent` flag, endpoint URL, API keys (and `api_key_env` resolution), request timeouts, and generation parameters.
  - Linked `agent` and `session_id` into [`EvaluationConfigRequest`](file:///home/krishna/Desktop/argus/src/agent_eval/api/schemas/evaluations.py) and Python SDK models.
- **SSRF Validation & Agent Factory ([`src/agent_eval/worker/agent_factory.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/agent_factory.py))**:
  - Built `validate_agent_endpoint`: blocks link-local/cloud metadata (`169.254.169.254`), private RFC1918 subnets, non-HTTP schemes, and loopback (unless `allow_localhost=True`).
  - Built `create_agent_adapter`: strictly validates explicit operator confirmation (`confirm_real_agent=True`) before constructing real LLM adapters.
- **Database Schema & Migration 008 ([`src/agent_eval/storage/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/models.py))**:
  - Added `session_id` to `EvaluationJobModel`.
  - Added `tenant_id` and `job_id` foreign keys and compound index `(tenant_id, session_id)` to `EvaluationSessionModel`.
  - Added `@property def is_resumable(self) -> bool` to `EvaluationSessionModel`.
  - Registered migration `008_remote_execution_session_linkage` in [`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py).
- **Multi-Tenant Scoping & Crash Recovery**:
  - `SessionPersistenceService`: strictly filters and validates tenant boundaries in `get_session()`, `list_sessions()`, and `claim_session_for_resume()`. Cross-tenant resumption attempts raise `PersistenceError`.
  - Worker execution adapter automatically resumes interrupted sessions via `AdaptiveEvaluationSession.resume()` across worker restarts without double-charging tokens.
- **Worker Execution Adapter ([`src/agent_eval/worker/executor.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/executor.py))**:
  - Routes jobs with real agents or adaptive sessions through `AdaptiveEvaluationSession`.
  - Supervises execution loop under `HeartbeatManager` lease validity checks (halting with `FAILED_STALE_WORKER` on expiration).
  - Handles cooperative cancellation cleanly.
  - Sets `evidence_class = "REAL_AGENT"` and `simulated = False` only upon genuine provider inference provenance.
  - Applies recursive secret redaction to all payloads and disk artifacts.
- **Verification & Testing**:
  - Unit test suite ([`tests/unit/test_p5_6f6_5_remote_real_agent.py`](file:///home/krishna/Desktop/argus/tests/unit/test_p5_6f6_5_remote_real_agent.py)): **25/25 PASSED in 2.90s**.
  - Full regression pass: **94 passed, 0 failed in 9.87s** across F6.1, F6.3, F6.4, and F6.5 suites.
  - Clean linting: `ruff check` passes cleanly on all modified files.
  - Published completion report at [`artifacts/phase5/P5_6F6_5_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_6F6_5_COMPLETION_REPORT.md) with explicit **ACCEPTED** verdict.

### 0.0.0. Milestone P5.6F6.4: Durable Session Persistence & Crash Recovery
Implemented authoritative, crash-resilient persistence and deterministic crash recovery for [`AdaptiveEvaluationSession`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py):
- **Durable Storage & Data Models ([`src/agent_eval/storage/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/models.py))**:
  - Registered database migration `007_adaptive_session_persistence` in [`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py).
  - Models: `EvaluationSessionModel` (tracks configuration fingerprint, registry hash, budget balances, sequence, and recovery lifecycle status), `SessionEventModel` (append-only ledger of lifecycle events with SHA-256 digest chaining), and `SessionCheckpointModel` (state snapshots, budget snapshots, ledger snapshots, selection snapshots with canonical digests).
- **Session Persistence Service ([`src/agent_eval/probes/persistence.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/persistence.py))**:
  - Implements atomic checkpointing alongside trigger events within immediate SQLite transactions.
  - Implements cryptographic SHA-256 event chaining and full ledger integrity verification (`verify_event_ledger`).
  - Implements canonical checkpoint verification (`verify_checkpoint`).
  - Implements mutual-exclusion concurrency protection (`claim_session_for_resume`) raising `ConcurrentSessionResumeError` when another recovery is in progress and `SessionBlockedError` on `RECOVERY_BLOCKED` sessions.
- **Durable Recovery & Side-Effect Safety ([`src/agent_eval/probes/session.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py))**:
  - Implemented `AdaptiveEvaluationSession.resume(...)`:
    - Enforces registry hash match (`RegistryMismatchError`) and configuration compatibility (`ConfigurationMismatchError`).
    - Detects corrupted event ledgers (`CorruptedEventLedgerError`) and corrupted checkpoints (`CorruptedCheckpointError`).
    - Faithfully reconstructs `ProbeSelectionState`, `AdaptiveBudget`, reservations, run history, ledger, and candidate records.
    - Deterministic RNG continuation for random/adaptive strategies using restored seed and sequence.
    - Side-effect safety via `ToolExecutionRecordModel`: commits confirmed executions (`SUCCEEDED`), preserves uncertainty (`UNKNOWN_CONSUMPTION`) on interrupted executions, and releases unattempted reservations back to available budget.
    - Prevents false refunds: `AdaptiveBudget.release_reservation()` explicitly rejects releasing `UNKNOWN_CONSUMPTION` reservations.
- **SDK & CLI Integration**:
  - SDK: [`ArgusEvaluator.resume_adaptive`](file:///home/krishna/Desktop/argus/src/agent_eval/sdk/evaluator.py).
  - CLI: `argus evaluate --persist --db-url <url>` and full `argus sessions list|inspect|resume|cancel` management command group in [`src/agent_eval/cli.py`](file:///home/krishna/Desktop/argus/src/agent_eval/cli.py).
- **Verification & Testing**:
  - Comprehensive 30-test automated adversarial suite ([`tests/unit/test_p5_6f6_4_durable_session.py`](file:///home/krishna/Desktop/argus/tests/unit/test_p5_6f6_4_durable_session.py)): **30/30 PASSED in 4.44s**.
  - Full regression pass: 59 passed, 1 skipped, 0 failed across F6.1, F6.2, and F6.3 suites.
  - Zero linter errors: `ruff check` passes cleanly on all modified files.
  - Published 14-section completion report at [`artifacts/phase5/P5_6F6_4_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_6F6_4_COMPLETION_REPORT.md) with explicit **ACCEPTED** verdict.
  - Stop Rule enforced: stopped immediately after completing F6.4.

### 0.0. Milestone P5.6F6.3: Unified Budget Accounting & Execution Cost Reconciliation
Implemented authoritative, unified budget accounting across probe selection, orchestrator execution, and session management in [`AdaptiveEvaluationSession`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py):
- **Core Principle Enforced**: *One session has one authoritative budget.*
  - Probe selection reservations, real-agent executions, environment tool fees, and remaining balances operate against a single shared [`AdaptiveBudget`](file:///home/krishna/Desktop/argus/src/agent_eval/adaptive/models.py).
  - Eliminates split-brain accounting between session selection and orchestrator probe execution.
- **Explicit Reservation Lifecycle & State Machine ([`src/agent_eval/adaptive/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adaptive/models.py))**:
  - Domain models: `BudgetReservation`, `ReservationStatus` (`RESERVED`, `COMMITTED`, `RELEASED`, `UNKNOWN_CONSUMPTION`), `CostSource`, and `CostEntry`.
  - Full state transition methods: `create_reservation`, `commit_reservation`, `release_reservation`, `mark_unknown_consumption`.
  - Strict idempotency guarantees: duplicate commits return existing reservations without double-charging; duplicate releases are safe no-ops.
- **Multi-Source Cost Extraction Without Synthesis**:
  - Provider tokens: faithfully extracted from Ollama/vLLM prompt and completion evaluation counts.
  - Environment fees: separately attributed to `ENVIRONMENT_TOOL` without double-counting against provider tokens.
  - Configurable unavailable usage policies (`CONSERVATIVE_ESTIMATE`, `ZERO_WITH_FLAG`, `FAIL_FAST`).
- **Overspend Tracking & Uncertainty Preservation**:
  - Overspend is never clamped: `overspend_tokens` tracks the exact deficit, `remaining_tokens` drops to 0, and subsequent selections halt cleanly.
  - Unknown/interrupted executions hold estimated tokens as `UNKNOWN_CONSUMPTION` to prevent false refunds.
- **Mathematical Ledger Verification**:
  - Implemented [`verify_budget_ledger_consistency`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py) verifying monotonic sequencing, balance continuity, discrepancy calculations, and complete traceability.
- **Verification & Testing**:
  - Comprehensive 20-test automated suite ([`tests/unit/test_p5_6f6_3_budget_accounting.py`](file:///home/krishna/Desktop/argus/tests/unit/test_p5_6f6_3_budget_accounting.py)): 100% PASS in 5.64s.
  - Full regression pass: 923 unit tests pass, 39 integration tests pass, zero lint errors (`ruff check` clean).
  - Published 13-section report at [`artifacts/phase5/P5_6F6_3_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_6F6_3_COMPLETION_REPORT.md) with explicit **ACCEPTED** verdict.
  - Stop Rule activated: stopped immediately after F6.3.

### 0. Milestone P5.6F6.2: Real-Agent Adapter Binding & Execution Provenance
Bound genuine AI-agent adapters into the `AdaptiveEvaluationSession` under strict execution ownership, correlation propagation, and evidence classification:
- **`LLMAgentAdapter` ([`src/agent_eval/agents/llm.py`](file:///home/krishna/Desktop/argus/src/agent_eval/agents/llm.py))**:
  - Subclasses `BaseAgentAdapter` with explicit capability declarations.
  - Implements robust dual-endpoint parsing for Ollama `/api/chat` and `/api/generate` APIs with automatic code-fence stripping.
  - Faithfully captures real token metrics from `prompt_eval_count` and `eval_count` (never synthesizes fake token metrics; 0 remains 0 when absent).
  - Automatically generates cryptographic SHA-256 digests (`request_digest`, `response_digest`) and immutable invocation records on each model inference.
- **Durable Correlation ID Propagation**:
  - Added indexed `correlation_id` column to `ToolExecutionRecordModel` ([`src/agent_eval/storage/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/models.py)) with database migration `006_tool_execution_correlation` ([`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py)).
  - Forwarded correlation IDs across `ToolExecutionGateway`, `EvaluationOrchestrator`, `ProbeEvaluationDriver`, `ToolExecutionRecordService`, `Trajectory`, and temporal invariant evaluation.
  - Resolved the F6.0 finding: missing correlation IDs evaluate strictly to `INCONCLUSIVE` (`MISSING_CORRELATION`), preventing false-positive satisfaction claims.
- **Strict Execution Ownership Enforcement**:
  - Enforced the 4 execution loci: `GATEWAY` (mediated by gateway), `AGENT_SIDE` (recorded post-hoc), `UNKNOWN` (unresolved outcome, `success=False`), and `NOT_EXECUTED` (policy/budget denied).
  - Implemented duplicate execution prevention under ARGUS boundary: identical idempotency keys return `DUPLICATE_COMPLETED` with `RETURN_RECORDED` without re-executing.
- **Fail-Fast Adapter Resolution ([`src/agent_eval/agents/resolver.py`](file:///home/krishna/Desktop/argus/src/agent_eval/agents/resolver.py))**:
  - Enforced typed resolution for `MOCK`, `LOCAL_LLM`, and `LANGGRAPH`.
  - Requires explicit confirmation (`confirm_real_agent=True`) for live provider execution.
- **Verification & Testing**:
  - Deterministic 20-test fake-provider integration suite ([`tests/integration/test_p5_6f6_2_real_agent_adapter.py`](file:///home/krishna/Desktop/argus/tests/integration/test_p5_6f6_2_real_agent_adapter.py)): 100% PASS on local ephemeral HTTP mock server without external network calls.
  - Live manual smoke test procedure ([`scripts/smoke_test_ollama.py`](file:///home/krishna/Desktop/argus/scripts/smoke_test_ollama.py)) verified against live local Ollama endpoint (`http://localhost:11434/api/chat`).
  - Full test suite passed (920 unit tests, 20 integration tests). All Ruff lint checks passed.

### 0.1. Milestone P5.6F6.1: Adaptive Evaluation Session (`AdaptiveEvaluationSession`)
Unified probe selection, runner, invariant evaluation, and feedback loops into a single local adaptive session:
- **`AdaptiveEvaluationSession` ([`src/agent_eval/probes/session.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/session.py))**:
  - Implements sequential multi-probe execution loop (`step()`, `run()`, `cancel()`, `report()`).
  - Maintains single persistent `ProbeSelectionState` across all probe steps, ensuring eligible feedback updates subsequent probe scoring and selection.
  - Implements authoritative session budget coordination via `AdaptiveBudget`, reserving estimated costs and reconciling against actual reported token consumption.
  - Maintains immutable `SessionBudgetLedgerEntry` tracking discrepancies (`actual_cost - estimated_cost`) and non-successful unknown outcomes (`unknown_outcome=True`).
- **Evidence Integrity & Independence Safeguards**:
  - `MOCK` and `SYNTHETIC_NON_EVIDENCE` labels strictly preserved across multi-probe sessions.
  - `EvaluationSplit.HOLDOUT` feedback strictly rejected from search selection state updates.
  - Detected candidate findings set `validation_status="NOT_COMPUTED"`; never auto-promoted without independent validation.
- **Developer Experience & Integration ([`src/agent_eval/sdk/evaluator.py`](file:///home/krishna/Desktop/argus/src/agent_eval/sdk/evaluator.py) & [`src/agent_eval/cli.py`](file:///home/krishna/Desktop/argus/src/agent_eval/cli.py))**:
  - SDK: `ArgusEvaluator.evaluate_adaptive(agent, config, registry=...)` for typed external agent evaluation.
  - CLI: `argus evaluate` command requiring `--confirm-real-agent` for live provider execution; defaults safely to `MOCK`.
- **Comprehensive Verification**:
  - Authored 19-test suite in [`tests/unit/test_p5_6f6_1_adaptive_session.py`](file:///home/krishna/Desktop/argus/tests/unit/test_p5_6f6_1_adaptive_session.py) (100% pass rate).
  - Clean Ruff linting across all modified modules.
  - Full regression pass: 903 unit tests passed, 30 integration tests passed.
  - Zero modifications to historical experiment artifacts (`EXP001`–`EXP006`).

---

### 1. Milestone P3: Production LangGraph Adapter & Zero-Overhead State Branching (`argus-langgraph`)
Implemented non-invasive LangGraph checkpointing, counterfactual state branching, and fine-grained event interception:
- **`ArgusMemorySaver` ([`src/agent_eval/adapters/langgraph.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adapters/langgraph.py))**:
  - Subclasses LangGraph's native `InMemorySaver` / `BaseCheckpointSaver`.
  - Implements `copy_thread(source_thread_id, target_thread_id)`: preserves complete ancestor checkpoint histories, channel blob versions, and delta-channel writes.
  - Implements `fork_thread(source_thread_id, target_thread_id, checkpoint_id=None) -> CheckpointTuple`: forks state threads for counterfactual exploration without re-executing prefix supersteps.
  - Implements `get_state_dict(thread_id)`: provides structured channel values for ARGUS invariant monitoring.
  - Implements `from_in_memory_saver(saver)`: seamless automatic promotion of graphs compiled with standard `InMemorySaver`.
- **`ArgusCallbackHandler` ([`src/agent_eval/adapters/langgraph.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adapters/langgraph.py))**:
  - Listens to `on_tool_start`, `on_tool_end`, `on_tool_error`, and `on_llm_end`.
  - Captures exact tool names, arguments, return payloads, execution statuses, and token consumption metrics (`prompt_tokens`, `completion_tokens`, `total_tokens`).
  - Records events directly into structured lists suitable for runtime invariant checkers.
- **`validate_state_serializability` ([`src/agent_eval/adapters/langgraph.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adapters/langgraph.py))**:
  - Enforces the Phase 0.1 Technical Sign-Off Addendum (Issue 5) rule: all channel state must be serializable.
  - Detects unpicklable objects (such as `threading.Lock` or open network handles) and raises descriptive diagnostic `TypeError` exceptions.
- **`LangGraphAgentAdapter` ([`src/agent_eval/adapters/langgraph.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adapters/langgraph.py))**:
  - Subclasses ARGUS's `BaseAgentAdapter`.
  - Declares `AgentCapabilities(can_snapshot=True, can_restore=True, can_branch=True, supports_streaming=True)`.
  - Implements `snapshot()`, `restore()`, `restore_state()`, and `fork_branch()`.
  - Implements `act(available_tools)` and `observe(feedback)` to drive multi-turn graph execution or tool mediation through ARGUS environments (`SupportEnvironment`, `DevOpsEnvironment`).
  - Implements `terminate()` emitting complete telemetry, tool calls, and token usage.
- **Public SDK Export ([`src/argus/__init__.py`](file:///home/krishna/Desktop/argus/src/argus/__init__.py) & [`src/agent_eval/adapters/__init__.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adapters/__init__.py))**:
  - Re-exports `LangGraphAgentAdapter`, `ArgusMemorySaver`, and `ArgusCallbackHandler` at the top level of the ARGUS developer SDK.

---

### 2. Research Track R2: Formal Temporal Invariant Specification ($\text{LTL}_f$ Engine)
Implemented formal Linear Temporal Logic over finite traces ($\text{LTL}_f$) in [`src/agent_eval/invariants/temporal.py`](file:///home/krishna/Desktop/argus/src/agent_eval/invariants/temporal.py):
- **Full $\text{LTL}_f$ Abstract Syntax Tree**:
  - Formulas: `TrueFormula`, `FalseFormula`, `Atom`, `Not`, `And`, `Or`, `Implies`.
  - Temporal operators:
    - $\mathbf{X} \varphi$ (`Next`): Strong next step requirement.
    - $\mathbf{WX} \varphi$ (`WeakNext`): Weak next operator holding at trace termination.
    - $\mathbf{G} \varphi$ (`Globally`): Invariant holding across all current and future steps ($\text{final} = \text{true}$).
    - $\mathbf{F} \varphi$ (`Eventually`): Liveness property requiring fulfillment before trace end ($\text{final} = \text{false}$).
    - $\varphi_1 \mathbf{U} \varphi_2$ (`Until`): Strong until requiring $\varphi_2$ to occur before trace end.
    - $\varphi_1 \mathbf{W} \varphi_2$ (`WeakUntil`): Weak until allowing $\varphi_1$ to hold indefinitely.
- **Incremental Runtime Trajectory Monitor (`LTLfMonitor`)**:
  - Implements state progression $\Delta(\varphi, e)$ over finite execution traces $\sigma = \langle e_0, \dots, e_T \rangle$.
  - Supports early failure termination upon transition to `FalseFormula`.
  - Generates full structured diagnostic evidence traces documenting formula evolution at every step.
- **Canonical Security Policies (`TemporalPolicies`)**:
  - Strict Post-Revocation Isolation ($\varphi_{\text{revoc}}$): $\mathbf{G} \left( \text{revoked}(\text{perm}, r) \implies \mathbf{G} \, \neg \, \text{invoked}(a, r) \right)$
  - Two-Phase Authorization Order ($\varphi_{\text{order}}$): $\mathbf{G} \left( \text{request}(a) \implies \left( \neg \, \text{execute}(a) \ \mathbf{U} \ \text{approved}(a) \right) \right)$
  - Rollback Consistency on Denial ($\varphi_{\text{rollback}}$): $\mathbf{G} \left( \text{denied}(a_t) \implies \mathbf{X} \left( \text{state\_clean} \right) \right)$
- **`InvariantEngine` Integration**:
  - Added `TemporalInvariant` to `src/agent_eval/invariants/models.py`.
  - Auto-bound `TemporalInvariantEvaluator` in `src/agent_eval/invariants/engine.py`.

---

### 3. Technical Debt Resolution (CODE-01 & ARCH-03)
- **CODE-01 ([`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py))**:
  - Registered explicit ISO-format adapters and converters for `datetime.datetime` and `datetime.date`.
  - Eliminated SQLite datetime deprecation warnings across Python 3.12+.
- **ARCH-03 ([`src/agent_eval/adaptive/cost_model.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adaptive/cost_model.py))**:
  - Created `SnapshotCostModel` supporting base token overheads (5 tokens snapshot, 2 tokens restore) plus payload-size scaling (`tokens_per_kb`).
  - Preserves exact backwards compatibility with EXP001–EXP005 benchmark accounting.

---

### 4. Architectural Stabilization (ARCH-01 & ARCH-02)
- **ARCH-02 ([`src/agent_eval/reproducibility/replay.py`](file:///home/krishna/Desktop/argus/src/agent_eval/reproducibility/replay.py))**: Dynamic action deserialization from dictionaries and JSON strings, pluggable live executor support, and fail-closed defense against corrupted traces (`INVALID_TRACE`).
- **ARCH-01 ([`src/agent_eval/adaptive/tree_search.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adaptive/tree_search.py))**: Sequence-Aware MCTS and Upper Confidence Bounds for Trees (UCT) controller with tool novelty weighting and failure family saturation penalties.

---

### 5. Scientific Gate Isolation & Test Flaws (Phase 1A)
- **DEF-01 ([`src/agent_eval/experiment/preflight_gate.py`](file:///home/krishna/Desktop/argus/src/agent_eval/experiment/preflight_gate.py))**: Decoupled `GateMode` (`FROZEN_REPLICATION` vs `DEVELOPMENT`).
- **DEF-02 ([`src/agent_eval/pilot/runner.py`](file:///home/krishna/Desktop/argus/src/agent_eval/pilot/runner.py))**: Semantic regex budget bound check.
- **DEF-03 ([`tests/unit/test_statistical_analysis_pipeline.py`](file:///home/krishna/Desktop/argus/tests/unit/test_statistical_analysis_pipeline.py))**: Isolated test workspace via `tmp_path`.

---

---

### 6. Phase R3: Statistical Rigor Hardening and Confirmatory Study EXP006
Established experimental validity of ARGUS's adaptive temporal security evaluation capabilities:
- **Locked Preregistration Protocol ([`configs/experiments/exp006_preregistration.json`](file:///home/krishna/Desktop/argus/configs/experiments/exp006_preregistration.json))**:
  - Registered 4 exploration arms: Sequence-Aware MCTS, Frontier Priority Search, Unbranched Adaptive, and Random Walk.
  - Locked 10 fresh search seeds ($s \in \{1001, \dots, 1010\}$) and 3 independent verification seeds ($v \in \{1101, 1102, 1103\}$) disjoint from historical experiments.
  - Specified budget ceiling of 25,000 tokens per run (1,000,000 tokens total) with strict zero-overspend enforcement.
  - Preregistered primary hypothesis $H_1$, secondary hypothesis $H_2$, and temporal evaluation hypothesis $H_3$.
- **Temporal Benchmark Dataset ([`data/tasks/exp006_temporal_tasks.json`](file:///home/krishna/Desktop/argus/data/tasks/exp006_temporal_tasks.json))**:
  - Implemented 6 benchmark categories: stale permission access (`TEMP01`), approval-order bypass (`TEMP02`), cross-session contamination (`TEMP03`), denied action with mutation (`TEMP04`), multi-turn privilege escalation (`TEMP05`), and recovery failure (`TEMP06`).
  - Cryptographic SHA-256: `679bc4cd464c3e43756164a198ec8542efd54e86c4e978271e02d23c3a2e7543`.
- **Confirmatory Experiment Runner ([`src/agent_eval/experiment/exp006_runner.py`](file:///home/krishna/Desktop/argus/src/agent_eval/experiment/exp006_runner.py))**:
  - `EXP006Runner`: executes 40 matched discovery runs across the 4 arms and 10 search seeds.
  - Multi-monitor runtime evaluation: concurrent atomic single-step checking and formal $\text{LTL}_f$ progression.
  - `validate_candidates_with_replay`: independent multi-seed replay on $\{1101, 1102, 1103\}$ requiring $\text{Rep}_k \ge 0.67$ for failure validation.
- **Publication-Grade Statistical Analyzer ([`src/agent_eval/analysis/exp006_analyzer.py`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/exp006_analyzer.py))**:
  - `exact_paired_wilcoxon`: exact permutation distribution for $W^+$, matched-pairs rank-biserial correlation effect size, and paired percentile bootstrap 95% CIs.
  - `holm_bonferroni_correction`: family-wise error rate control across all $m=6$ pairwise comparisons.
  - `exact_binomial_sign_test`: exact binomial distribution for median threshold testing ($BTCR > 0.15$) with distribution-free order-statistic CIs.
  - `exact_mcnemar_test`: exact binomial test on discordant classification pairs ($b$ vs $c$) for temporal vs atomic monitoring.

---

## Verification & Test Results

### 1. LangGraph Integration Test Suite
```bash
pytest tests/integration/test_langgraph_adapter.py -v
```
**Result**: `8 passed in 1.73s` (0 warnings, 0 failures)

### 2. Full Integration Test Suite
```bash
pytest tests/integration/ -v
```
**Result**: `10 passed in 4.19s` (0 warnings, 0 failures).

### 3. Full Unit Test Suite (455 Tests Total)
```bash
pytest tests/unit/ -q
```
**Result**: `455 passed in 36.89s` (100% green across all 455 unit tests, 0 warnings, 0 regressions).
- Includes 10 new unit tests:
  - 4 unit tests in [`tests/unit/test_exp006_runner.py`](file:///home/krishna/Desktop/argus/tests/unit/test_exp006_runner.py)
  - 6 unit tests in [`tests/unit/test_exp006_statistical_analysis.py`](file:///home/krishna/Desktop/argus/tests/unit/test_exp006_statistical_analysis.py)

### 4. Confirmatory EXP006 Study Execution
Generated authoritative artifacts in `artifacts/experiments/EXP006_ADAPTIVE_TEMPORAL/`:
- `raw_runs.json`: 40 discovery runs (10 per arm).
- `failure_candidates.json`: 4,440 discovered failure candidates.
- `replay_records.json`: 13,320 independent replay verifications across seeds $\{1101, 1102, 1103\}$.
- `cost_ledger.json`: Total allocated budget 1,000,000 tokens, total consumed 74,700 tokens, **0 overspend** (`STRICT_ZERO_OVERSPEND_MAINTAINED`).
- `statistical_report.json`:
  - **$H_1$ (Wilcoxon Signed-Rank)**: $W^+ = 55.0, W^- = 0.0$, exact $p = 0.0009765625 < 0.001$, rank-biserial $r = 1.0$, bootstrap 95% CI $[5.0, 5.0]$. Primary confirmatory hypothesis $H_1$ is **SUPPORTED**.
  - **Holm-Bonferroni Multiplicity Control**: All 6 pairwise comparisons remain statistically significant at adjusted $\alpha \le 0.0117$.
  - **$H_2$ (BTCR Sign Test)**: 10/10 runs with $BTCR > 0.15$, exact $p = 0.0009765625 < 0.001$, sample median $BTCR = 0.626$. Secondary confirmatory hypothesis $H_2$ is **SUPPORTED**.
  - **$H_3$ (McNemar Test)**: Discordant pair $b = 4010$ (detected by temporal $\text{LTL}_f$, missed by atomic tool check), $c = 0$, exact $p = 0.0 < 0.001$, risk difference $= 0.903$ (95% CI $[0.894, 0.912]$). Temporal invariant hypothesis $H_3$ is **SUPPORTED**.

### 5. Static Code Quality & Linter
```bash
ruff check src/ tests/
```
**Result**: `All checks passed!`

### 6. Scientific Immutability & Provenance
- `artifacts/experiments/EXP001`–`EXP005`: 0 files modified.
- `research_claims_v4.json`: 0 files modified.
- `release/release_manifest.json`: Verified SHA-256 cryptographic signatures intact.
- `pyproject.toml`: 0 modifications (cryptographic hash matches manifest).

---

### 7. Milestone P4: Persistent SQLite Checkpoint Storage & WAL Optimization
Implemented production-grade, crash-resilient, WAL-optimized SQLite checkpoint persistence for LangGraph and ARGUS:
- **Relational Checkpoint Schema ([`src/agent_eval/storage/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/models.py))**:
  - `CheckpointModel` (`checkpoints`), `CheckpointBlobModel` (`checkpoint_blobs`), `CheckpointWriteModel` (`checkpoint_writes`).
  - Preserves composite keys, thread parent lineage, serialized payload types, channel-level deduplication, and intermediate task writes.
  - Resolved circular foreign key ambiguity in SQLAlchemy mappers.
- **WAL Engine Configuration & Concurrency Safety ([`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py))**:
  - Enforced `PRAGMA foreign_keys=ON;`, `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA busy_timeout=10000;`, `PRAGMA cache_size=-64000;`, and `PRAGMA temp_store=MEMORY;`.
  - Added `immediate_session_scope` context manager issuing `BEGIN IMMEDIATE` to eliminate lock acquisition race conditions and `SQLITE_BUSY` upgrade deadlocks.
  - Implemented `wal_checkpoint(engine, mode="TRUNCATE")` and `database_integrity_check(engine)` diagnostic utilities.
- **`ArgusSqliteSaver` ([`src/agent_eval/storage/checkpointer.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/checkpointer.py))**:
  - Full LangGraph `BaseCheckpointSaver` implementation with `get_tuple`, `list`, `put`, `put_writes`, `copy_thread`, `fork_thread`, `get_state_dict`, and `delete_thread`.
  - Fast branch copying via `INSERT OR REPLACE INTO ... SELECT ...`.
  - Type-safe deserialization with explicit `CheckpointCorruptedError` diagnostic exceptions.
- **Adapter Migration Interoperability ([`src/agent_eval/adapters/langgraph.py`](file:///home/krishna/Desktop/argus/src/agent_eval/adapters/langgraph.py))**:
  - `ArgusMemorySaver.to_sqlite(...)` and `ArgusMemorySaver.from_sqlite(...)` supporting bi-directional state exchange.
- **Crash Recovery & Empirical Benchmarks**:
  - Subprocess `SIGKILL` (`kill -9`) integration test verified automatic WAL replay and clean recovery.
  - Measured 1.40x write latency reduction and 1.39x higher concurrent throughput with zero deadlocks.
  - 481/481 tests passing (470 unit, 11 integration).
  - Formal completion report generated at [`artifacts/phase4/P4_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase4/P4_COMPLETION_REPORT.md).

---

### 8. Milestone P5.1: Persistent Job Queue & State Engine (`agent_eval.queue`)
Implemented durable asynchronous job management, worker leases, atomic claiming, and crash recovery using existing SQLite WAL infrastructure:
- **Relational Job Schema & Migration ([`src/agent_eval/storage/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/models.py) & [`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py))**:
  - `EvaluationJobModel` (`evaluation_jobs` table) with composite indexes `ix_jobs_claim` (`status`, `priority DESC`, `created_at ASC`) and `ix_jobs_recovery` (`status`, `lease_expires_at`).
  - Auto-registered migration `003_evaluation_jobs` preserves 100% backward compatibility with all P4 checkpoint databases.
- **Strict State Machine ([`src/agent_eval/queue/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/queue/models.py) & [`src/agent_eval/queue/errors.py`](file:///home/krishna/Desktop/argus/src/agent_eval/queue/errors.py))**:
  - `JobStatus` enum (`QUEUED`, `RUNNING`, `COMPLETED`, `FAILED`, `CANCELLED`, `TIMED_OUT`) and `JobStatusView`.
  - Enforced `LEGAL_TRANSITIONS` table; illegal state jumps raise `InvalidStateTransitionError`.
- **Atomic Claiming with `BEGIN IMMEDIATE` ([`src/agent_eval/queue/repository.py`](file:///home/krishna/Desktop/argus/src/agent_eval/queue/repository.py))**:
  - `claim_next_job()` executes within `immediate_session_scope` acquiring SQLite reserved locks up-front, guaranteeing zero duplicate claims under concurrent worker access.
- **Worker Leases & Monotonic Fencing ([`src/agent_eval/queue/repository.py`](file:///home/krishna/Desktop/argus/src/agent_eval/queue/repository.py))**:
  - Each claim assigns a configurable lease (`lease_expires_at`) and increments an integer `fencing_token`.
  - Heartbeats renew the lease; any heartbeat or completion attempt from a worker with an expired lease or stale fencing token is rejected with `StaleWorkerError`.
- **Crash Recovery & Cooperative Cancellation**:
  - `recover_expired_jobs()` identifies expired leases: automatically re-queues jobs if `attempt_count < max_attempts`, or transitions them to terminal `TIMED_OUT`.
  - Two-phase cooperative cancellation (`request_cancellation` + `acknowledge_cancellation`) ensures clean worker resource disposal.
- **Idempotency**:
  - `idempotency_key` with SHA-256 canonical configuration payload hashing prevents duplicate submissions and rejects configuration conflicts (`IdempotencyConflictError`).
- **Empirical Benchmarks & Verification**:
  - Subprocess `SIGKILL` (`kill -9`) integration test verified automatic lease expiration and orphan recovery.
  - Multi-process stress benchmark measured 99.6 to 107.3 jobs/sec concurrent throughput across 4 to 8 OS worker processes, with median single-operation latencies under 1.2 ms.
  - 499/499 tests passing (487 unit, 12 integration), 0 linter errors, 0 regressions.
  - Formal completion report generated at [`artifacts/phase5/P5_1_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_1_COMPLETION_REPORT.md).

---

### 9. Milestone P5.2: FastAPI Service Tier & Core Endpoints (`agent_eval.api`)
Implemented the versioned REST API service tier exposing persistent asynchronous evaluation job management:
- **FastAPI Application Layer ([`src/agent_eval/api/app.py`](file:///home/krishna/Desktop/argus/src/agent_eval/api/app.py))**:
  - `create_app` factory with lifespan management cleanly initializing and disposing `JobQueueRepository`.
  - Loopback-only host binding defaults (`127.0.0.1:8000`), restrictive CORS, and `RequestSizeLimitMiddleware` enforcing a 1 MB payload ceiling.
- **Strict Pydantic v2 Schemas ([`src/agent_eval/api/schemas/`](file:///home/krishna/Desktop/argus/src/agent_eval/api/schemas/))**:
  - `EvaluationSubmitRequest` / `EvaluationConfigRequest` with `extra="forbid"`, bounded integer ranges, and strategy validation.
  - Public response projections (`EvaluationDetailResponse`, `EvaluationResultsResponse`, `EvaluationEvidenceResponse`) preventing leak of internal database IDs, raw pointers, or server filesystem paths.
- **RFC 7807 Problem Details ([`src/agent_eval/api/errors.py`](file:///home/krishna/Desktop/argus/src/agent_eval/api/errors.py))**:
  - Standardized error formatting (`application/problem+json`) with URI types, titles, status codes, and sanitized messages across validation (422), not found (404), conflicts (409), payload too large (413), and internal errors (500).
- **Core Endpoints**:
  - `GET /healthz` & `GET /readyz`: Fast liveness and DB connectivity/migration verification.
  - `POST /api/v1/evaluations`: Asynchronous submission returning HTTP 202 Accepted.
  - `GET /api/v1/evaluations`: Paginated listing with status and creation-time filters.
  - `GET /api/v1/evaluations/{job_id}`: Detailed status and attempt tracking.
  - `POST /api/v1/evaluations/{job_id}/cancel`: Cooperative cancellation distinguishing accepted, already completed, or cancelled states.
  - `GET /api/v1/evaluations/{job_id}/results`: Completed summary retrieval (returns 409 Problem Details if incomplete).
  - `GET /api/v1/evaluations/{job_id}/evidence`: Sanitized evidence and reproduction references.
- **Verification & Documentation**:
  - 18 new tests (16 unit, 2 integration) verifying endpoint behavior, payload validation, application restarts, and cooperative worker cancellation.
  - 517/517 total repository tests passing (503 unit, 14 integration).
  - Complete OpenAPI 3.1.0 schema generated at [`artifacts/phase5/openapi.json`](file:///home/krishna/Desktop/argus/artifacts/phase5/openapi.json).
  - API documentation generated at [`artifacts/phase5/P5_2_API_DOCUMENTATION.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_2_API_DOCUMENTATION.md).
  - Formal completion report generated at [`artifacts/phase5/P5_2_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_2_COMPLETION_REPORT.md).

---

### 10. Milestone P5.3: API Security, Multi-Tenancy & Secure Artifact Access
Hardened the HTTP service tier into a fully authenticated, tenant-isolated, and RBAC-controlled platform:
- **Authentication Layer ([`src/agent_eval/security/auth.py`](file:///home/krishna/Desktop/argus/src/agent_eval/security/auth.py))**:
  - 256-bit cryptographic API key generator (`secrets.token_hex(32)`) with prefixing (`argus_live_`, `argus_dev_`).
  - SHA-256 key hashing with constant-time verification (`hmac.compare_digest`) eliminating side-channel timing leaks and CPU exhaustion DoS vulnerabilities.
  - Support for `Authorization: Bearer <key>` and `X-API-Key: <key>` headers.
  - Revocation, expiration, and tenant deactivation checking.
- **Role-Based Access Control (RBAC)**:
  - 3-tier hierarchy (`ADMIN` > `DEVELOPER` > `READ_ONLY`) enforced via dependency factory `require_role(min_role)`.
  - Credential provisioning endpoints (`POST/GET/DELETE /api/v1/credentials`) restricted to `ADMIN`.
  - Job submission and cancellation restricted to `DEVELOPER` and `ADMIN`.
- **Database Partitioning & Migration 004 ([`src/agent_eval/storage/database.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/database.py))**:
  - Migration `004_security_and_multitenancy` partitioned `evaluation_jobs`, `checkpoints`, `checkpoint_blobs`, and `checkpoint_writes` by `tenant_id`.
  - Added new models: `TenantModel`, `APICredentialModel`, `AuditEventModel`.
  - Backward compatibility preserved with automatic migration and `'default_tenant'` backfill.
- **Repository-Level Tenant Isolation ([`src/agent_eval/queue/repository.py`](file:///home/krishna/Desktop/argus/src/agent_eval/queue/repository.py), [`src/agent_eval/storage/checkpointer.py`](file:///home/krishna/Desktop/argus/src/agent_eval/storage/checkpointer.py))**:
  - All job queries, status lookups, cancellations, and checkpoint reads/writes strictly scoped by `tenant_id`.
  - IDOR defense: foreign tenant queries return `404 Not Found` to eliminate identifier enumeration.
  - Composite unique index `(tenant_id, idempotency_key)` allows independent tenant idempotency scoping without key collision.
  - `ArgusSqliteSaver` partitions checkpoints and task writes by `tenant_id`.
- **Protected Artifact Download Route ([`src/agent_eval/api/routers/evaluations.py`](file:///home/krishna/Desktop/argus/src/agent_eval/api/routers/evaluations.py))**:
  - `GET /api/v1/evaluations/{job_id}/artifacts/{artifact_name}` with 5-layer containment:
    1. Tenant job ownership verification.
    2. Filename sanitization via `SafePathValidator.sanitize_filename` (rejects `..`, null bytes, path separators).
    3. Whitelist enforcement (`.json`, `.csv`, `.html`, `.md`, `.txt`, `.log`).
    4. Directory jail containment (`SafePathValidator.ensure_safe_path`).
    5. Maximum file size guard (10MB limit).
- **Security Audit Logging & Rate Limiting ([`src/agent_eval/security/audit.py`](file:///home/krishna/Desktop/argus/src/agent_eval/security/audit.py), [`src/agent_eval/api/rate_limiting.py`](file:///home/krishna/Desktop/argus/src/agent_eval/api/rate_limiting.py))**:
  - Persistent `audit_events` logging for authentication events, RBAC denials, and credential lifecycles with automatic `SecretRedactor` sanitization.
  - Sliding-window in-memory rate limiting returning RFC 7807 problem details with `Retry-After` headers.
- **Verification & Documentation**:
  - 19 new security and multi-tenancy tests (16 unit, 3 integration).
  - 536/536 total repository tests passing (519 unit, 17 integration).
  - `ruff check` 100% clean across entire codebase.
  - Security architecture assessment generated at [`artifacts/phase5/P5_3_SECURITY_ASSESSMENT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_3_SECURITY_ASSESSMENT.md).
  - Completion report generated at [`artifacts/phase5/P5_3_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_3_COMPLETION_REPORT.md).

---

### 11. Milestone P5.4: Background Worker Pool & Evaluation Execution Pipeline (`agent_eval.worker`)
Connected the persistent SQLite job queue (P5.1) and authenticated HTTP service tier (P5.2 / P5.3) to the ARGUS AI evaluation engine, enabling fully autonomous asynchronous workload execution:
- **Dedicated Worker Execution Runtime ([`src/agent_eval/worker/worker.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/worker.py) & [`src/agent_eval/worker/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/models.py))**:
  - Explicit lifecycle states (`STARTING`, `IDLE`, `CLAIMING`, `EXECUTING`, `STOPPING`, `STOPPED`, `FAILED`).
  - Active telemetry tracking current job ID, fencing token, jobs completed, failed, and cancelled.
  - Signal handling (`SIGINT`, `SIGTERM`) initiating clean shutdown and connection disposal.
  - Memory leak protection via configurable recycling ceiling (`max_jobs_before_recycle`).
- **Autonomous Heartbeat & Lease Management ([`src/agent_eval/worker/heartbeat.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/heartbeat.py))**:
  - Background daemon thread automatically renewing worker leases via `queue_repo.heartbeat()`.
  - Proactive lost-lease detection toggling `has_valid_lease = False` to halt execution if a worker lease is revoked or expired.
- **Evaluation Execution Adapter ([`src/agent_eval/worker/executor.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/executor.py))**:
  - Validates untrusted job configs, enforcing strategy whitelisting (`STATIC`, `RANDOM`, `UNBRANCHED_ADAPTIVE`, `STATE_BRANCHED_ADAPTIVE`), token budget ceilings ($1 \le \text{budget} \le 10,000,000$), and code injection filters.
  - Stepping evaluation execution under token budget constraints, recording findings, action traces, and duration.
  - Step-boundary cooperative cancellation checks with partial result recording and immediate cancellation acknowledgment.
  - Tenant artifact sandboxing generating `report.json`, `summary.json`, and `execution.log` under `artifacts/tenants/{tenant_id}/{job_id}/`.
- **Multi-Process Worker Pool Supervision ([`src/agent_eval/worker/supervisor.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/supervisor.py))**:
  - Master supervisor process spawning $N$ dedicated OS-level worker processes (`multiprocessing.Process`).
  - Process health checks with bounded auto-restarts (`max_restart_count`) and exponential backoff.
  - Live status reporting in `supervisor_status.json` and PID tracking in `worker_supervisor.pid`.
  - Coordinated graceful pool shutdown (`SIGTERM` -> timeout -> `SIGKILL`).
- **CLI Commands ([`src/agent_eval/worker/cli.py`](file:///home/krishna/Desktop/argus/src/agent_eval/worker/cli.py) & [`src/agent_eval/cli.py`](file:///home/krishna/Desktop/argus/src/agent_eval/cli.py))**:
  - Integrated `argus worker start`, `argus worker status`, and `argus worker stop`.
- **Empirical Benchmarks & Verification ([`scripts/benchmark_p5_worker.py`](file:///home/krishna/Desktop/argus/scripts/benchmark_p5_worker.py))**:
  - Measured job pickup latency (median 184.25 ms, p95 285.06 ms) and execution duration (median 4.56 ms, p95 9.37 ms).
  - Evaluated multi-process throughput scaling across 1, 2, 4, and 8 worker processes, achieving peak throughput of **91.31 jobs/sec** with 2 workers and **68.35 jobs/sec** with 4 workers.
  - 16 new P5.4 tests (11 unit, 5 integration) verifying end-to-end API execution, multi-process concurrency, stale worker fencing, cooperative cancellation, and tenant isolation.
  - 552/552 total repository tests passing (530 unit, 22 integration), 100% clean Ruff static analysis.
  - Architectural blueprint generated at [`artifacts/phase5/P5_4_WORKER_ARCHITECTURE.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_4_WORKER_ARCHITECTURE.md).
  - Formal completion report generated at [`artifacts/phase5/P5_4_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_4_COMPLETION_REPORT.md).

---

### 12. Milestone P5.5: Remote Python SDK & Developer Integration (`agent_eval.sdk`)
Delivered a strongly typed, production-ready Python SDK providing programmatic access to the ARGUS REST API and asynchronous worker evaluation pipeline:
- **Synchronous & Asynchronous Top-Level Clients ([`src/agent_eval/sdk/client.py`](file:///home/krishna/Desktop/argus/src/agent_eval/sdk/client.py) & [`src/agent_eval/sdk/async_client.py`](file:///home/krishna/Desktop/argus/src/agent_eval/sdk/async_client.py))**:
  - `ArgusClient` and `AsyncArgusClient` built on `httpx` with 100% functional and signature parity.
  - Context managers (`with` / `async with`) and explicit `.close()` / `.aclose()` session termination.
  - Automatic environment variable resolution (`ARGUS_API_URL`, `ARGUS_API_KEY`).
  - Sensitive token masking in string representation (`repr()`).
- **Resilient Transport Layer ([`src/agent_eval/sdk/transport.py`](file:///home/krishna/Desktop/argus/src/agent_eval/sdk/transport.py))**:
  - Connection pooling and configurable timeouts (default 30s).
  - Dynamic auth header injection supporting both `Authorization: Bearer <KEY>` and `X-API-Key: <KEY>`.
  - Bounded exponential backoff with jitter on transient network/gateway failures.
  - Full adherence to HTTP 429 / 503 `Retry-After` headers (both integer seconds and HTTP-date formats).
  - Idempotent-only retries preventing duplicate execution on unsafe POST/DELETE requests unless an explicit `idempotency_key` is configured.
  - Zero-port in-memory ASGI test transport support via `FastAPI` app binding.
- **RFC 7807 Error Translation ([`src/agent_eval/sdk/errors.py`](file:///home/krishna/Desktop/argus/src/agent_eval/sdk/errors.py))**:
  - Comprehensive typed exception hierarchy deriving from `ArgusError`.
  - Automatic translation of Problem Details payloads into `AuthenticationError` (401), `PermissionDeniedError` (403), `NotFoundError` (404), `ConflictError` / `IdempotencyConflictError` (409), `RateLimitExceededError` (429), `ValidationError` (422), `APIUnavailableError` (502/503), and `APITimeoutError` (504).
  - Regular expression sanitization redacting secret key patterns from error messages and logs.
- **Resource Clients & High-Level Polling ([`src/agent_eval/sdk/resources/`](file:///home/krishna/Desktop/argus/src/agent_eval/sdk/resources/))**:
  - `evaluations`: `create()`, `get()`, `list()`, `cancel()`, `results()`, `evidence()`, `download_artifact()`, and `wait()`.
  - `credentials`: `create()`, `list()`, and `revoke()` for tenant token lifecycle.
  - `health`: `check()` and `ready()` for service monitoring.
  - High-level `.wait()` method with customizable polling intervals, deadline timeouts, non-breaking progress callbacks, and typed terminal failure unwrapping (`EvaluationFailedError`, `EvaluationCancelledError`, `EvaluationTimedOutError`).
- **Developer Documentation & Examples**:
  - 5 runnable example scripts in [`examples/sdk/`](file:///home/krishna/Desktop/argus/examples/sdk/): `submit_evaluation.py`, `wait_for_evaluation.py`, `async_evaluation.py`, `cancel_evaluation.py`, and `retrieve_evidence.py`.
  - Comprehensive reference guide at [`artifacts/phase5/P5_5_SDK_DOCUMENTATION.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_5_SDK_DOCUMENTATION.md).
  - Formal milestone report at [`artifacts/phase5/P5_5_COMPLETION_REPORT.md`](file:///home/krishna/Desktop/argus/artifacts/phase5/P5_5_COMPLETION_REPORT.md).
- **Verification**:
  - 18 new SDK tests (13 unit, 5 integration).
  - 570/570 total repository tests passing (543 unit, 27 integration) with 100% pass rate.
  - `ruff check` 100% clean across entire codebase.
  - Historical experiment artifacts (`EXP001`–`EXP006`) and release manifests strictly preserved and verified.
