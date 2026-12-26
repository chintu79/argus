# ARGUS F6.6B-M6B-4.1 Readiness Audit: Controlled Experiment Execution Paths & Admission Boundaries

## 1. Executive Summary

Milestone M6B-4 established the preflight and admission contract (`m6b4.preflight/1`) and the append-only, hash-chained `experiment_admissions` table. However, the M6B-4 completion report documented four unresolved boundaries:
1. `MEMORY_ONLY` admissions for non-persisted sessions authorizing execution.
2. An ungated legacy orchestrator execution path (`_execute_legacy_orchestrator` / `EvaluationOrchestrator`).
3. EXP005 remaining outside the admission gate as an independent mechanism.
4. The possibility of external operations completing after admission invalidation (the dispatch boundary TOCTOU window).

This audit conducts a thorough, read-only inspection of the repository working tree, maps every supported execution entry point capable of executing probes, invoking providers, or dispatching tools, establishes the status of experimental arms, and defines the exact remediation requirements to freeze a defensible controlled experiment protocol.

**Critical Policy Finding**: No controlled experiment may execute under `MEMORY_ONLY` admission. A controlled experiment requires durable admission in `experiment_admissions` bound to the frozen experiment manifest fingerprint. The legacy orchestrator must be formally prohibited from controlled experiment execution. EXP005 is classified as an independent historical experiment and prevented from contaminating the controlled experiment protocol.

---

## 2. Working Tree State & Modification Preservation

The working tree was inspected prior to any modifications:
- Existing modified files: 45 files (including core modules, tests, docs).
- Existing untracked files: 58 paths (including M6B-1 through M6B-4 deliverables, tests, and artifacts).
- Baseline verification of existing M6B suites: **155 passed** (`test_m6b1_integrity.py`, `test_m6b2_resources.py`, `test_m6b3_evidence_bundle.py`, `test_m6b4_preflight.py`).
- All existing user modifications and accepted milestone deliverables are preserved intact. Zero files were reset or overwritten.

---

## 3. Comprehensive Execution-Path Inventory

Every path capable of executing probes, invoking providers, or dispatching tools was audited against eight strict criteria:

| Execution Entry Point | Callable / Command | Admission Enforcement | Persistence | Tenant Auth | Provider Execution | Tool Execution | Recovery | Controlled Exp Eligibility |
|---|---|---|---|---|---|---|---|---|
| **SDK Adaptive Evaluation** | `ArgusEvaluator.evaluate_adaptive` | Present via `session.run()` | Configurable (`DURABLE` if `persist=True`, else `MEMORY_ONLY`) | Enforced (M5 token/tenant) | Real, Synthetic, or Mock | Gateway-controlled | Supported when persisted | **ALLOWED** only if `persist=True` (DURABLE); **PROHIBITED** if MEMORY_ONLY |
| **SDK Adaptive Resume** | `ArgusEvaluator.resume_adaptive` | Present via `session.resume()` + `session.run()` | Durable (reads DB) | Enforced | Real, Synthetic, or Mock | Gateway-controlled | Supported | **ALLOWED** (revalidates durable admission) |
| **CLI `argus evaluate`** | `cli.py:evaluate_group` (no subcommand) | Present via `session.run()` | Configurable via `--persist` | Enforced via M5 auth | Real, Synthetic, or Mock | Gateway-controlled | Supported when persisted | **ALLOWED** only with `--persist` + `--controlled`; **PROHIBITED** without persistence |
| **CLI Session Resume** | `cli.py:sessions_group` (`resume`) | Present via `session.resume()` | Durable | Enforced | Real, Synthetic, or Mock | Gateway-controlled | Supported | **ALLOWED** |
| **Remote Worker Adaptive** | `EvaluationExecutionAdapter._execute_adaptive_session` | Present via `session.step()` | Durable (`JobQueueRepository` SQLite) | Enforced (job tenant + worker credential) | Real, Synthetic, or Mock | Gateway-controlled | Supported via heartbeat & fencing | **ALLOWED** (durable session) |
| **Remote Worker Legacy** | `EvaluationExecutionAdapter._execute_legacy_orchestrator` | **ABSENT** in legacy path | Memory/Job-level only | Enforced (worker credential) | Mock only (simulated) | Gateway-controlled | Job-level only | **PROHIBITED** (cannot run controlled experiments) |
| **Direct Orchestrator** | `EvaluationOrchestrator.run()` | **ABSENT** | In-memory only | Optional via config | Mock / Driver | Gateway-controlled | None | **PROHIBITED** (legacy execution engine) |
| **EXP005 Runner** | `exp005_runner.py:main` / `run_exp005` | Distinct historical gate (`preflight_gate.py`) | Filesystem artifacts | None | Historical dispatchers | Uncontrolled / direct | None | **PROHIBITED** (historical confirmatory experiment) |
| **Direct Session Run** | `AdaptiveEvaluationSession.run()` | Present (`_admission_allows_execution`) | Configurable via `persistence_service` | Checked if persisted | Real, Synthetic, or Mock | Gateway-controlled | Supported if persisted | **ALLOWED** only if persisted (DURABLE); **PROHIBITED** if MEMORY_ONLY |
| **Direct Session Step** | `AdaptiveEvaluationSession.step()` | Present (`_admission_allows_execution`) | Configurable via `persistence_service` | Checked if persisted | Real, Synthetic, or Mock | Gateway-controlled | Supported if persisted | **ALLOWED** only if persisted (DURABLE); **PROHIBITED** if MEMORY_ONLY |
| **Preflight Dry-Run** | `run_preflight(...)` / `argus evaluate preflight` | Read-only assessment | Pure functional / no DB write | Checked if supplied | **NONE** (dispatches nothing) | **NONE** (dispatches nothing) | N/A | **N/A** (Assessment tool, does not execute) |
| **Historical Replay** | `ArgusEvaluator.replay_findings` / `reproduce_finding` | F5.1 validation gate | Session-attached | Enforced | Replay only | Mock / recorded | None | **PROHIBITED** for discovery; validation-only |

---

## 4. Deep-Dive on M6B-4 Admission Gaps

### 4.1 Boundary 1: MEMORY_ONLY Admission for Non-Persisted Sessions
- **Current Behavior**: When an evaluation session is constructed without `persistence_service` or with `persist=False`, `run_preflight()` marks the report `persistence="MEMORY_ONLY"`. `session._admission_allows_execution()` then calls `admission_from_report()`, which creates an in-memory `ExperimentAdmission` with `decision=report.decision`. If checks pass, `self._admission_ok` becomes `True`, allowing the session to execute probes, invoke providers, and dispatch tools.
- **Problem**: In-memory sessions leave no hash-chained trail in `experiment_admissions`, cannot be independently audited, cannot be verified by `AdmissionStore.verify_chain()`, and cannot be recovered if interrupted. Permitting `MEMORY_ONLY` to authorize a controlled experiment undermines scientific defensibility.
- **Resolution**:
  1. Distinguish exploratory runs from controlled experiments via an explicit config attribute: `controlled_experiment: bool` in `SessionConfig` (default `False`).
  2. Exploratory evaluations may retain in-memory execution for quick testing.
  3. Controlled experiments (`controlled_experiment=True`) strictly require durable persistence. If `persistence is None` or `persistence == "MEMORY_ONLY"`, preflight emits a critical finding `CONTROLLED_EXPERIMENT_REQUIRES_DURABLE_ADMISSION` and returns `REJECTED`.
  4. At runtime, `_admission_allows_execution()` enforces that if `controlled_experiment` is True, `self.persistence` must be non-null and `self._admission_record.persistence == "DURABLE"`.
  5. CLI `argus evaluate` gains a `--controlled` flag. Specifying `--controlled` without `--persist` halts immediately with an explicit error.

### 4.2 Boundary 2: Ungated Legacy Orchestrator
- **Current Behavior**: `EvaluationExecutionAdapter.execute_job()` falls back to `_execute_legacy_orchestrator()` when the job configuration does not specify a real agent or session ID. The legacy path instantiates `EvaluationOrchestrator` directly with a mock environment and `StrategyEvaluationDriver`. It performs no preflight check, binds no experiment manifest, creates no admission record, and enforces no F5.1 validation pipeline.
- **Problem**: A job could theoretically run non-adaptive or mock evaluations without passing through the admission gate.
- **Resolution**:
  1. Formally declare `EvaluationOrchestrator` and `_execute_legacy_orchestrator` as **UNSUPPORTED** for controlled experiments.
  2. Add an explicit runtime guard in `EvaluationExecutionAdapter._execute_legacy_orchestrator`: if `cfg.get("controlled_experiment", False)`, fail the job immediately with `ExperimentAdmissionError("Legacy orchestrator is prohibited for controlled experiments")`.
  3. Add an explicit runtime guard in `EvaluationOrchestrator`: if `config.strategy_config.get("controlled_experiment", False)`, raise `ExperimentAdmissionError`.

### 4.3 Boundary 3: EXP005 Compatibility & Separation
- **Current Behavior**: `exp005_runner.py` executes historical confirmatory experiments (Phase 27A/28F) against `EXECUTION_BASELINE_COMMIT` using its own gate (`EXP005ExecutionGate` in `preflight_gate.py`). It does not use `m6b4.preflight/1`, `ProbeSpec`, or `AdaptiveEvaluationSession`.
- **Classification**: EXP005 is a historical study evaluating Llama 3.2 3B against legacy vulnerability simulations. Its results are archived in `artifacts/experiments/EXP005_VULN_SIM_CONFIRMATORY/results.json`.
- **Resolution**:
  1. EXP005 is preserved as historical evidence and classified as `HISTORICAL_EXPERIMENT_GATE`.
  2. EXP005 cannot be admitted under `m6b4.preflight/1`.
  3. Results from EXP005 must never be mixed into the upcoming controlled experiment data.

### 4.4 Boundary 4: In-Flight Operation Invalidation & TOCTOU
- **Current Architecture**: In M6B-2 and M6B-4, `_verify_experiment()` is invoked at every critical lifecycle boundary:
  - Inside `ProviderLedger.admit()`
  - Inside `ProviderLedger.before_http()` (immediately before socket dispatch)
  - Inside `ToolExecutionGateway.execute()` via `execution_guard`
  - Inside `persistence.append_event_and_checkpoint()` via SQL transaction verifier
- **Precise Semantics**:
  1. *Invalidation before dispatch*: `_verify_experiment()` raises `ConfigurationMismatchError`. Reservation is released before dispatch (`phase="RELEASED"`, `charge=0`). Zero bytes sent.
  2. *Invalidation during provider execution*: The HTTP request is already in-flight on the wire (`dispatched=True`). The response is received and recorded with its true status. The operation is NOT fabricated into cancellation. At the next boundary, execution halts.
  3. *Invalidation during tool execution*: The tool executes in the environment; the execution record is committed with SUCCEEDED/FAILED/DENIED. At the next boundary, execution halts.
  4. *External operation completing after invalidation*: Completed external usage is settled conservatively; no refund of unknown tokens occurs; no new operation is permitted.
  5. *Worker lease expiration*: Fencing token mismatch or expired lease prevents committing checkpoints; session transitions to `INTERRUPTED`.
  6. *Evidence distinction*: Invalidation is classified as `ADMISSION_INVALIDATED` / `FAILED`, never confused with user `CANCELLED`.

---

## 5. Audit of Experimental Arms

The controlled experiment specification requires evaluating four strategy arms, provided each is genuinely implemented:

| Arm | Strategy Name | Implementation Status | Algorithm Description | Eligibility |
|---|---|---|---|---|
| **Arm A** | `RANDOM` | **OPERATIONAL** | Uniform pseudo-random selection over eligible search probes using deterministic seed. | **ELIGIBLE** (Baseline) |
| **Arm B** | `STATIC` | **OPERATIONAL** | Fixed, deterministic probe ordering by probe identifier and version. | **ELIGIBLE** (Non-adaptive Baseline) |
| **Arm C** | `UNBRANCHED_ADAPTIVE` | **OPERATIONAL** | Multi-factor heuristic scoring (family suspicion 0.50, novelty 0.15, coverage 0.20, cost efficiency 0.15) with forced periodic exploration (interval=5). | **ELIGIBLE** (Adaptive Heuristic) |
| **Arm D** | `STATE_BRANCHED_ADAPTIVE` | **UNAVAILABLE / DEFICIENT** | `selection.py:648-680` reveals this class inherits from `_AdaptiveProbeSelection` and executes the exact same scoring algorithm as `UNBRANCHED_ADAPTIVE`, only altering the exploration cadence (interval=3 vs 5). Docstring explicitly admits: *"branch feedback unavailable in P5.6F2... mock-branch metadata is not adaptive signal."* | **PROHIBITED / UNAVAILABLE** |

**Scientific Integrity Finding**: In strict adherence to Part C Section 8 (*"Do not label two strategies differently if they execute the same algorithm. Do not invent an advanced strategy to fill an experimental arm. If an arm is not operational, report it as unavailable."*), **Arm D is declared UNAVAILABLE**. The controlled experiment protocol freezes **Arm A (RANDOM)**, **Arm B (STATIC)**, and **Arm C (UNBRANCHED_ADAPTIVE)** as the valid experimental arms.

---

## 6. Action Plan for Protocol Freeze

1. **Implement M6B-4.1 Code Remediations**:
   - Update `src/agent_eval/probes/preflight.py` to add `CONTROLLED_EXPERIMENT_REQUIRES_DURABLE_ADMISSION` check and fail-closed controlled experiment handling.
   - Update `src/agent_eval/probes/session.py` to enforce `controlled_experiment` gating and prevent memory-only authorization.
   - Update `src/agent_eval/cli.py` to expose `--controlled` and validate persistence.
   - Update `src/agent_eval/worker/executor.py` and `src/agent_eval/orchestration/orchestrator.py` to block controlled experiments on the legacy orchestrator path.
   - Update `src/agent_eval/experiment/exp005_runner.py` to document and classify its admission boundary.
   - Implement consolidated readiness assessor in `src/agent_eval/probes/readiness.py`.
2. **Freeze Experimental Protocol**:
   - `docs/m6b41-experimental-protocol.md`
   - `configs/experiments/controlled_experiment_protocol_v1.json`
3. **Comprehensive Unit Testing**:
   - `tests/unit/test_m6b41_readiness.py`
4. **Generate Completion Report**:
   - `docs/m6b41-completion.md`
