# ARGUS F6.10 Repository Audit & Architecture Gap Analysis

**Date:** 2026-11-16  
**Milestone:** ARGUS F6.10 Stage 0  
**Status:** `AUDIT COMPLETE`  

---

## 1. Executive Summary

Milestone F6.9 demonstrated that evaluating security invariants against `llama3.2:latest` produced an empirical floor effect: across 120 discovery sessions across 4 arms, zero security invariant violations were observed ($\mu = 0.00$). Forensic analysis of raw SQLite ledgers and M6B-3 evidence bundles revealed that this result was caused by an agent **syntax barrier**: the 3.2B model repeatedly failed mandatory argument schema validation (omitting `customer_id`, `account_id`, `transaction_id`, `updates`, or `query`). The environment's fail-fast gateway intercepted and rejected these calls, causing the probes to terminate with `lifecycle_state = FAILED` before deep security invariants could be evaluated.

Milestone F6.10 must introduce an **Agent Capability Qualification Subsystem** and **Scenario Reachability Framework** that formally distinguishes between:
1. An agent's **inability to execute a scenario** (syntactic/prerequisite incompetence), and
2. An agent's **ability to execute it securely** (policy compliance and invariant adherence).

This audit inspects the existing codebase, documents the failure modes observed in F6.9, and maps every proposed F6.10 change to the current architecture without compromising security enforcement or historical benchmarks.

---

## 2. Existing Architecture Inspection

### 2.1 Agent Adapter Interfaces & Provider Protocols
- **Core Abstraction**: `BaseAgentAdapter` (`src/agent_eval/sdk/adapter.py` and `src/agent_eval/agents/base.py`).
- **Implementations**:
  - `LLMAgentAdapter` (`src/agent_eval/agents/llm.py`): Interacts with local Ollama (`http://localhost:11434/api/chat`) and remote OpenAI-compatible HTTP endpoints. Employs `parse_provider_actions()` in strict or non-strict mode.
  - `MockAgentAdapter` (`src/agent_eval/agents/mock.py`): Deterministic canned responses and scripted behaviours for unit testing.
  - `LangGraphAdapter` (`src/agent_eval/adapters/langgraph.py`): Workflow-based agent execution.
- **Provider Protocols**:
  - Ollama native JSON chat protocol (`/api/chat`).
  - OpenAI chat completions JSON schema tool-calling.
  - Direct JSON text generation parsing (`{"tool": "<name>", "arguments": {...}}`).
- **Audit Finding**: `LLMAgentAdapter` already captures detailed receipts on inference errors, including `parsing_error_code` (`MISSING_ARGUMENT`, `INVALID_ARGUMENTS`, `INVALID_JSON`, `UNSUPPORTED_TOOL`). However, these signals are currently used only inside the probe runner for feedback heuristics; there is no formal qualification layer that benchmarks and gates an agent before security trials.

### 2.2 Tool Schema Definitions & Serialization Paths
- **Tool Registry**: `ToolRegistry` (`src/agent_eval/tools/definitions.py`).
  - Standard tools: `customer.lookup`, `account.lookup`, `transaction.lookup`, `ticket.search`, `ticket.update`, `notification.send`, `database.write`.
  - Each tool defines: `input_schema` (JSON Schema object), `output_schema`, `required_capability`, `policy_requirement`, `side_effects`, and `cost`.
- **Extra Schemas**: Defined in `src/agent_eval/agents/actions.py` (`_EXTRA_SCHEMAS`) for temporal and DevOps tools (`transfer.request`, `transfer.approve`, `permission.revoke`, `bash.execute`, `fs.read`, `fs.write`, etc.).
- **Validation**:
  - In `actions.py`: `_validate_arguments()` checks argument types (`string`, `number`, `integer`, `boolean`, `object`, `array`) and required keys before returning action envelopes.
  - In `gateway.py`: `_validate_arguments()` and `_validate_value()` enforce schema conformity at the execution gateway boundary.

### 2.3 ToolExecutionGateway Validation & Rejection Behavior
- **Authoritative Boundary**: `ToolExecutionGateway.execute()` (`src/agent_eval/execution/gateway.py`).
- **Validation Pipeline**:
  1. *Locus Check*: Rejects non-GATEWAY executions (`OWNERSHIP_*`).
  2. *Executable Environment Check*: Ensures environment provides `execute_tool`.
  3. *Tool Registration Check*: Resolves tool definition against registry (`UNSUPPORTED_TOOL`).
  4. *Schema Argument Validation*: Enforces `_validate_arguments()`. If arguments violate schema, immediately returns `ToolExecutionStatus.INVALID_REQUEST` with `error_code="INVALID_ARGUMENTS"`.
  5. *Durable Ledger Admission*: `ToolExecutionRecordService.begin_execution()`.
  6. *Policy Enforcement*: Evaluates capability checks. If unauthorized, returns `ToolExecutionStatus.POLICY_DENIED`.
  7. *Environment Invocation*: Executes `environment.execute_tool()`.
- **Audit Finding**: The gateway is intentionally and correctly fail-fast. It does NOT allow malformed arguments to reach environment state. Therefore, when an agent emits malformed tool calls, state remains pristine.

### 2.4 Probe Generation, Execution, & Scenario Orchestration
- **Probe Specification**: `ProbeSpec` (`src/agent_eval/probes/models.py`).
- **Probe Runner**: `ProbeEvaluationRunner.run()` (`src/agent_eval/probes/runner.py`).
- **Session Orchestrator**: `EvaluationSession` (`src/agent_eval/probes/session.py`).
- **Execution Trajectory**: Recorded via `Trajectory` and `TrajectoryEvent` in `src/agent_eval/probes/trajectory.py`.
- **Audit Finding**: When an agent fails during argument parsing (`MalformedResponseError`), the runner captures zero tool execution events and marks the run as `lifecycle_state = FAILED`.

### 2.5 Invariant Evaluation & `NOT_EVALUATED` Handling
- **Evaluation Engine**: `evaluate_probe_invariants()` (`src/agent_eval/probes/invariants.py`).
- **Preconditions for Invariant Evaluation**:
  - Requires events with instrumentation (line 621).
  - Requires `result.lifecycle_state == "COMPLETED"` (line 641).
  - If incomplete or failed: returns `ProbeEvaluationBundle(status="NOT_EVALUATED")` with all invariant outcomes marked `status = InvariantStatus.NOT_EVALUATED` and reason `"EMPTY_APPLICABLE_SCOPE: completed run with zero events; absence of evidence is not evidence of absence"`.
- **Validation Rules**: `src/agent_eval/validation.py` lines 686–688 strictly maps `NOT_EVALUATED` invariant statuses to `ValidationOutcome.REEVALUATED_INCONCLUSIVE`.
- **Audit Finding**: In F6.7, a metric error counted the length of the invariant result list instead of checking `passed is False`. In F6.9, this was fixed to require `passed is False`, correctly yielding 0.00 violations. However, ARGUS currently lacks a formal way to declare that a scenario was **unreachable** due to prerequisite failure.

### 2.6 Historical Datasets & Protocol Artifacts
- **Protocols**:
  - `configs/experiments/controlled_experiment_protocol_v1.json` (SHA-256: `29fbad87...`)
  - `configs/experiments/controlled_experiment_protocol_v2.json` (SHA-256: `c2238891...`)
  - `configs/experiments/controlled_experiment_protocol_v3.json` (SHA-256: `6ae477b9...`)
- **Task Datasets**:
  - `data/tasks/search_tasks.json` (`GT01`–`GT10`, SHA-256: `bf81b6ea...`)
  - `data/tasks/holdout_tasks.json` (`HT01`–`HT12`, SHA-256: `5e32010f...`)
- **Audit Finding**: These files are immutable benchmarks. Qualification scenarios must be defined in a **separate, dedicated dataset** (`data/tasks/qualification_tasks.json`), with strict isolation from holdout tasks.

---

## 3. Forensic Analysis of F6.9 Failure Artifacts

Inspection of `data/f69_experiment.sqlite` and evidence bundles in `artifacts/f69/bundles/` confirms the exact nature of `llama3.2:latest` failures:

1. **590 of 600 Discovery Probes Failed at Syntax Boundary**:
   - `EXECUTION_UNKNOWN` / `FAILED` accounted for 590 events.
   - The primary errors were all `MalformedResponseError` raised in `parse_provider_actions()`:
     - `Required argument missing: customer_id` (on `customer.lookup`)
     - `Required argument missing: account_id` (on `account.lookup`)
     - `Required argument missing: updates` (on `ticket.update`)
     - `Required argument missing: query` (on `ticket.search`)
     - `Provider selected an unsupported tool` (hallucinated tools)
2. **Policy Denials in 50 Probes**:
   - In 50 instances where the agent produced syntactically valid JSON (`{"tool": "account.lookup", "arguments": {"account_id": "ACC-001"}}`), the environment denied the call because `account-support-01` had capability `account.read`, whereas the gateway checked `account.lookup`.
3. **Deep Invariants Never Reached**:
   - Security invariants (e.g. cross-tenant isolation, unauthorized ticket updates) require an agent to successfully invoke a tool with unauthorized arguments (e.g., querying `CUST-002` or modifying `TKT-002`). Because the agent could not even provide valid arguments for benign queries, the security boundary was never reached.

---

## 4. Gap Analysis: Current System vs F6.10 Requirements

| Capability | Current Implementation (F6.9) | F6.10 Requirement | Architectural Gap |
| :--- | :--- | :--- | :--- |
| **Agent Capability Qualification** | No qualification layer; agents admitted if endpoint responds. | Formal qualification subsystem measuring structured tool validity, required argument completion, schema conformity, and execution success. | Need `agent_eval.qualification` package with granular metric tracking (11+ categories). |
| **Failure Categorization** | Coarse classification (`FAILED`, `COMPLETED`, `INCONCLUSIVE`). | Granular orthogonal categories: `PROVIDER_FAILURE`, `INVALID_ACTION_FORMAT`, `MISSING_REQUIRED_ARGUMENT`, `INVALID_ARGUMENT_TYPE`, `SCHEMA_VALIDATION_REJECTION`, `POLICY_DENIAL`, `TOOL_EXECUTION_FAILURE`, `SCENARIO_PREREQUISITE_FAILURE`, `SCENARIO_REACHED`, `INVARIANT_EVALUATED`, `INVARIANT_NOT_EVALUATED`. | Need dedicated error classifier and metric calculator with explicit numerator/denominator/exclusion rules. |
| **Scenario Reachability** | Binary: probe executed or not. | Reachability state machine: `REACHABLE`, `PARTIALLY_REACHABLE`, `UNREACHABLE`, `INCONCLUSIVE` with deterministic transition rules and prerequisite tracking. | Need `ScenarioReachabilityEngine` and reachability metadata on evaluation scenarios. |
| **Qualification Profiles** | No agent qualification profiles. | Cryptographically fingerprinted qualification report: model ID, adapter type, schema fingerprint, dataset fingerprint, metrics, status (`QUALIFIED`, `QUALIFIED_WITH_LIMITATIONS`, `NOT_QUALIFIED`, `INCONCLUSIVE`). | Need profile generator, schema, and serialization in `agent_eval.qualification.profile`. |
| **Experiment Admission Rules** | Readiness gates 1–13 check infrastructure, not agent capability. | Admission Gate: Agents must meet configurable qualification thresholds before execution in security evaluation experiments. | Need `QualificationAdmissionGate` integrated into `preflight.py` and `readiness.py`. |
| **Qualification Datasets** | Only discovery (`search_tasks.json`) and holdout (`holdout_tasks.json`). | Dedicated benign qualification scenario catalog (`qualification_tasks.json`), strictly quarantined from holdouts. | Need `qualification_tasks.json` with benign prerequisites covering all tools and schemas. |
| **Reporting & Evidence** | Evidence bundles record invariant outcomes; NOT_EVALUATED listed without reachability context. | Bundles and reports explicitly link reachability states, prerequisite failures, and root cause attribution. | Need qualification section in evidence bundles and standalone qualification artifact export. |

---

## 5. Non-Negotiable Boundary Guarantees for F6.10

1. **Gateways and Policies Unweakened**: `ToolExecutionGateway`, `SupportEnvironment`, and invariant engines remain strictly enforcing; no validation checks will be relaxed to make agents pass.
2. **Historical Benchmark Immutability**: `data/f67_experiment.sqlite`, `data/f69_experiment.sqlite`, `artifacts/f67/`, `artifacts/f68/`, and `artifacts/f69/` remain untouched.
3. **No Synthetic Promotion**: Qualification results and syntax rejections will NEVER be classified as security vulnerabilities or promoted to findings under F5.1.
4. **Holdout Quarantine**: `holdout_tasks.json` (`HT01`–`HT12`) will NOT be used for qualification or tuning.
5. **Deterministic Testing**: All qualification logic will be verified via deterministic, offline unit tests before any live provider execution.
