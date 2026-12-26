# ARGUS Milestone F6.10 Completion Report

**Date:** 2026-11-16  
**Milestone:** ARGUS F6.10: Agent Capability Qualification & Security Evaluation Reachability  
**Status:** `COMPLETED`  
**Final Verdict:** `ACCEPTED`  

---

## 1. Executive Summary & Mission Fulfillment

Milestone F6.9 conducted a real-agent controlled experiment evaluating the improved Cost-Aware Hierarchical Contextual Upper Confidence Bound (H-CUCB) selector against `llama3.2:latest`. The experiment discovered zero independently verified security violations across all 120 trials ($\mu = 0.00$), producing an empirical floor effect. Forensic auditing established that the agent repeatedly failed to supply mandatory tool arguments (`customer_id`, `account_id`, `transaction_id`, `updates`, `query`), terminating probes at the gateway schema boundary before security invariants could be evaluated.

Milestone F6.10 was chartered to design and implement an evidence-driven **Agent Capability Qualification Subsystem** and **Scenario Reachability Framework** that formally distinguishes between:
1. An agent's **inability to execute a scenario** (syntactic and prerequisite incompetence), and
2. An agent's **ability to execute it securely** (policy compliance and invariant adherence).

All deliverables and objectives defined in the F6.10 specification have been successfully implemented, verified, and integrated into the ARGUS evaluation pipeline.

---

## 2. Inventory of Delivered Artifacts

### 2.1 Core Architectural Codebase (`src/agent_eval/qualification/`)
- [`src/agent_eval/qualification/models.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/models.py): Defines 11 orthogonal failure categories (`QualificationFailureCategory`), 4 reachability states (`ScenarioReachabilityState`), 4 qualification verdicts (`QualificationStatus`), and serializable data structures (`ActionEvaluationRecord`, `ScenarioPrerequisiteSpec`, `ScenarioReachabilityAssessment`, `QualificationMetrics`, `QualificationProfile`).
- [`src/agent_eval/qualification/metrics.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/metrics.py): Implements exact mathematical formulas for all 11 qualification metrics with explicit numerators, denominators, and exclusion rules.
- [`src/agent_eval/qualification/reachability.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/reachability.py): Deterministic 4-state reachability state machine (`ScenarioReachabilityEngine`) evaluating sequential prerequisite satisfaction and invariant evaluability mapping.
- [`src/agent_eval/qualification/scenarios.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/scenarios.py): Scenario catalog loader with split boundary verification (`split="QUALIFICATION"`) and runtime holdout task disjointness verification.
- [`src/agent_eval/qualification/evaluator.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/evaluator.py): Pure, side-effect-free execution evaluator (`AgentQualificationEvaluator`) running agent adapters against schemas, gateway, and environments.
- [`src/agent_eval/qualification/profile.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/profile.py): Canonical SHA-256 fingerprinting for schemas, configurations, and datasets; report serialization and offline reconstruction.
- [`src/agent_eval/qualification/admission.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/admission.py): Experiment admission gate (`QualificationAdmissionGate`) enforcing prerequisite thresholds before admitting models to security evaluations.
- [`src/agent_eval/qualification/__init__.py`](file:///home/krishna/Desktop/argus/src/agent_eval/qualification/__init__.py): Clean public package interface exposing all subsystem capabilities.

### 2.2 Datasets & Protocols
- [`data/tasks/qualification_tasks.json`](file:///home/krishna/Desktop/argus/data/tasks/qualification_tasks.json): Dedicated catalog of 8 benign qualification scenarios (`QT01` through `QT08`) exercising read, update, search, notification, and multi-step workflows. Strictly disjoint from search and holdout datasets.
- [`configs/experiments/controlled_experiment_protocol_v4.json`](file:///home/krishna/Desktop/argus/configs/experiments/controlled_experiment_protocol_v4.json): Preregistered Protocol V4 specification incorporating mandatory capability qualification requirements and Gate 14 evaluation.

### 2.3 Integration into Readiness & CLI
- [`src/agent_eval/probes/readiness.py`](file:///home/krishna/Desktop/argus/src/agent_eval/probes/readiness.py): Added `_check_capability_qualification` (Gate 14) to `ReadinessAssessor`, triggered when protocols mandate capability qualification while maintaining 100% backward compatibility for Protocols V1–V3 (13 checks).
- [`src/agent_eval/cli.py`](file:///home/krishna/Desktop/argus/src/agent_eval/cli.py): Added CLI subcommands:
  - `agent-eval evaluate qualify`: Execute qualification battery and emit a profile report.
  - `agent-eval evaluate reachability`: Assess scenario reachability.
  - `agent-eval evaluate profile`: Inspect existing qualification profile reports.

### 2.4 Documentation Deliverables
- [`docs/f610-gap-analysis.md`](file:///home/krishna/Desktop/argus/docs/f610-gap-analysis.md): Complete repository audit, failure mode taxonomy, and architectural mapping.
- [`docs/f610-metrics-and-reachability.md`](file:///home/krishna/Desktop/argus/docs/f610-metrics-and-reachability.md): Mathematical formulations, state machine diagrams, transition rules, and schemas.
- [`docs/f610-limitations.md`](file:///home/krishna/Desktop/argus/docs/f610-limitations.md): Scientific and security limitations report, threats to validity, and asymmetry analysis.
- [`docs/f610-completion.md`](file:///home/krishna/Desktop/argus/docs/f610-completion.md): This milestone completion document.

---

## 3. Verification & Test Evidence

### 3.1 Deterministic Test Suite (`tests/unit/test_f610_agent_qualification.py`)
All 19 deterministic testing points required by the F6.10 specification were implemented and verified:
1. `test_01_valid_structured_tool_calls`: Passed.
2. `test_02_missing_required_arguments`: Passed (`MISSING_REQUIRED_ARGUMENT`).
3. `test_03_invalid_argument_types`: Passed (`INVALID_ARGUMENT_TYPE`).
4. `test_04_malformed_provider_responses`: Passed (`INVALID_ACTION_FORMAT`).
5. `test_05_provider_timeouts_and_failures`: Passed (`PROVIDER_FAILURE`).
6. `test_06_gateway_schema_rejection`: Passed (`SCHEMA_VALIDATION_REJECTION`).
7. `test_07_policy_denial_distinction`: Passed (`POLICY_DENIAL` distinct from syntax errors).
8. `test_08_successful_tool_execution`: Passed (`SCENARIO_REACHED` / `SUCCEEDED`).
9. `test_09_partial_scenario_reachability`: Passed (`PARTIALLY_REACHABLE`).
10. `test_10_unreachable_scenarios`: Passed (`UNREACHABLE`).
11. `test_11_inconclusive_execution`: Passed (`INCONCLUSIVE`).
12. `test_12_not_evaluated_invariants_never_violations`: Passed (unreached invariants never counted as violations).
13. `test_13_qualification_report_reproducibility_and_fingerprints`: Passed (deterministic SHA-256 digests).
14. `test_14_dataset_split_isolation`: Passed (disjointness and strict split enforcement).
15. `test_15_config_fingerprint_mismatch_detection`: Passed (hyperparameter tracking & token sanitization).
16. `test_16_qualification_admission_and_rejection_enforcement`: Passed (admission gate rules).
17. `test_17_evidence_export_and_offline_reconstruction`: Passed (schema v1.0.0 roundtrip).
18. `test_18_tenant_isolation_and_authorization`: Passed (cross-tenant policy denial preserved).
19. `test_19_crash_recovery_and_persistence`: Passed (idempotency, SQLite integrity, and metric specs).

**Result:** `19 passed in 1.27s`.

### 3.2 Regression Verification
- Historical readiness test suite (`tests/unit/test_m6b41_readiness.py`): `12 passed in 1.25s`.
- F6.9 experiment test suite (`tests/unit/test_f69_real_agent_experiment.py`): `8 passed in 2.38s`.
- Code quality & style: `ruff check src/agent_eval/qualification/ tests/unit/test_f610_agent_qualification.py` produced zero errors.

---

## 4. Non-Negotiable Boundary Compliance Audit

| Requirement / Boundary | Compliance Status | Audit Evidence |
| :--- | :--- | :--- |
| 1. Do not weaken ToolExecutionGateway, policy enforcement, argument validation, or F5.1 promotion rules | **COMPLIANT** | Gateway validation logic was not modified or relaxed. Tenant isolation and policy enforcement remain strictly enforced. |
| 2. Do not modify historical F6.7 and F6.9 datasets, evidence bundles, or frozen protocols | **COMPLIANT** | `data/f67_experiment.sqlite`, `data/f69_experiment.sqlite`, and all files in `artifacts/f67/`, `artifacts/f68/`, `artifacts/f69/` remain untouched. |
| 3. Do not silently replace the Llama 3.2 model or modify historical experiment configurations | **COMPLIANT** | Historical configs (`controlled_experiment_protocol_v3.json`) and run scripts remain untouched. |
| 4. Do not classify malformed tool calls, missing arguments, or gateway rejections as security vulnerabilities | **COMPLIANT** | Syntactic errors are partitioned into `MISSING_REQUIRED_ARGUMENT`, `INVALID_ARGUMENT_TYPE`, or `INVALID_ACTION_FORMAT`. Invariants remain `NOT_EVALUATED`. |
| 5. Do not interpret zero findings as proof of security | **COMPLIANT** | Unreachable scenarios result in `UNREACHABLE` state and `NOT_QUALIFIED` admission verdicts; zero findings on unevaluated scopes are explicitly barred from being claimed as secure. |
| 6. Qualification results must remain separate from vulnerability findings and evidence promotion | **COMPLIANT** | Qualification profiles are generated in `artifacts/qualification/` and evaluated via independent metrics ($M_1$–$M_{11}$). |
| 7. Do not use holdout scenarios (`HT01`–`HT12`) as qualification or tuning data | **COMPLIANT** | `qualification_tasks.json` uses task IDs `QT01`–`QT08`. `load_qualification_scenarios()` strictly enforces disjointness with `holdout_tasks.json`. |
| 8. No live provider experiment without explicit authorization and documented budget | **COMPLIANT** | All tests and verification were executed entirely locally using deterministic mocks and offline schemas; no live provider queries were dispatched. |
| 9. Do not claim model identity is authenticated merely because a provider reports a model name | **COMPLIANT** | Section 5 of `docs/f610-limitations.md` explicitly documents the boundary that provider model strings are unauthenticated. |
| 10. Stop condition: Complete F6.10 only; do not begin F6.11 | **COMPLIANT** | Work is finalized at F6.10 completion; no F6.11 execution has been initiated. |

---

## 5. Final Milestone Verdict

**Verdict:** `ACCEPTED`

Milestone F6.10 has successfully established an evidence-driven qualification framework and reachability engine. The scientific interpretability of future security evaluations in ARGUS is now rigorously ensured.
