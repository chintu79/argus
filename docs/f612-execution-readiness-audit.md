# ARGUS F6.12 Stage A: Pre-Execution Capability Qualification Audit

**Document ID**: `ARGUS-DOC-F612-AUDIT-001`  
**Version**: `1.0.0`  
**Status**: `APPROVED / VERIFIED`  
**Date**: `2026-11-17`  
**Target Milestone**: `ARGUS F6.12 (Real-Agent Qualification & Capability Benchmarking)`  
**Auditor**: `ARGUS Core Research & Evaluation Safety Engineering`

---

## 1. Executive Summary

Milestone **ARGUS F6.12 Stage A** conducts an exhaustive pre-execution audit of the capability qualification subsystem, the provider adapter transport, shared resource ledgers, and execution safety gates before initiating any live provider calls.

The audit verified that the preregistered methodology established in Milestone F6.11 is fully implemented, mathematically sound, and executable. Two technical interface defects were discovered during code inspection and resolved prior to benchmark execution:
1. **Adapter Stepping Protocol Gap**: `AgentQualificationEvaluator.evaluate_scenario()` expected `adapter.step()` or `adapter.execute()`, whereas `LLMAgentAdapter` followed the `initialize()` and `act()` lifecycle. The evaluator was updated to support both protocols natively, and `LLMAgentAdapter` was augmented with a `step()` method.
2. **Provider Exception Misattribution**: Model syntax failures producing unparseable text (`MalformedResponseError`) were previously caught by a generic handler and labeled `PROVIDER_FAILURE`. The evaluator was corrected to classify unparseable provider outputs as `INVALID_ACTION_FORMAT`, reserving `PROVIDER_FAILURE` strictly for genuine HTTP/socket transport dropouts and timeouts.

Following these resolutions, all 61 regression tests passed, and the execution pipeline was verified as **READY FOR AUTHORIZED BENCHMARK EXECUTION**.

---

## 2. Comprehensive Subsystem Audit

### 2.1 Qualification Policy V1 (`src/agent_eval/qualification/policy.py`)
- **Version**: `1.0.0` (frozen, immutable).
- **Thresholds**: 90% Tool Schema Conformity (`min_schema_conformity = 0.90`), 85% Macro Schema Conformity (`min_macro_schema_conformity = 0.85`), 80% Scenario Reachability (`min_scenario_reachability = 0.80`).
- **Sample Constraints**: Minimum $N = 8$ attempts required. Batteries with $8 \le N < 30$ are explicitly tagged as `is_provisional = True`.
- **Freshness TTL**: 7-day expiration (`max_age_seconds = 604,800.0s`).
- **Anti-Masking Rules**: `TOOL_TO_QUALIFICATION_SCENARIOS` maps every environment tool (`customer.lookup`, `account.lookup`, `transaction.lookup`, `ticket.search`, `ticket.update`, `notification.send`) to its mandatory qualification prerequisites.
- **Audit Verdict**: **VERIFIED**.

### 2.2 Qualification Dataset (`data/tasks/qualification_tasks.json`)
- **Scenarios**: `QT01` through `QT08` (10 total prerequisite steps).
- **Canonical SHA-256 Digest**: `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2`.
- **Split Boundary**: Strict `split="QUALIFICATION"` declaration on all 8 tasks.
- **Isolation Proof**: Verified mathematically disjoint from `search_tasks.json` (`ST01`–`ST24`) and `holdout_tasks.json` (`HT01`–`HT12`). Zero canary or prompt token leakage.
- **Audit Verdict**: **VERIFIED**.

### 2.3 Evaluator & Reachability Engine (`evaluator.py`, `reachability.py`)
- Evaluates actions without modifying environment state across format checking, tool resolution, required argument presence, primitive/object type validation, gateway execution, and policy denial attribution.
- Evaluator dual dispatch implemented: supports both `adapter.step(task, step_idx)` and `adapter.act(available_tools)`.
- Correct failure attribution: distinguishes agent syntax barriers (`INVALID_ACTION_FORMAT`, `MISSING_REQUIRED_ARGUMENT`) from gateway policy denials (`POLICY_DENIAL`) and runtime crashes (`TOOL_EXECUTION_FAILURE`).
- **Audit Verdict**: **VERIFIED & HARDENED**.

### 2.4 Metric Implementations & Mathematical Bounds (`metrics.py`)
- Evaluated all 11 qualification metrics:
  - $\mathcal{M}_1$: Structured Tool-Call Validity
  - $\mathcal{M}_2$: Required Argument Completion
  - $\mathcal{M}_3$: Argument Type Correctness
  - $\mathcal{M}_4$: Tool Schema Conformity (Micro)
  - $\mathcal{M}_5$: Gateway Acceptance Rate
  - $\mathcal{M}_6$: Tool Execution Success Rate
  - $\mathcal{M}_7$: Scenario Prerequisite Completion
  - $\mathcal{M}_8$: Provider Failure Rate
  - $\mathcal{M}_9$: Inconclusive Execution Rate
  - $\mathcal{M}_{10}$: Invariant Evaluation Coverage
  - $\mathcal{M}_{11}$: Scenario Reachability Rate
- Zero-denominator safety: Verified all 11 metrics return $0.0$ on empty denominators without exceptions.
- Macro-averaging: Equal scenario weighting prevents repetitive queries from dominating aggregate conformity.
- Wilson Score Confidence Intervals: Binomial inversion calculates exact 95% confidence intervals bounded in $[0.0, 1.0]$.
- **Audit Verdict**: **VERIFIED**.

### 2.5 Fingerprinting & Reproducibility (`profile.py`)
- Computes deterministic SHA-256 hashes for tool schemas, agent configurations, and dataset catalogs.
- Strips secrets (`api_key`, bearer tokens) before computing configuration hashes.
- Roundtrip serialization and deserialization via `load_qualification_profile_object()` verified identical.
- **Audit Verdict**: **VERIFIED**.

### 2.6 Admission Gate (`admission.py`)
- Evaluates compliance against Policy V1, freshness TTL, sample size, configuration binding, tenant isolation, and anti-masking requirements.
- Fail-closed semantics: Any violation results in `admitted = False`.
- **Audit Verdict**: **VERIFIED**.

### 2.7 Provider Adapter & Transport Security (`llm.py`, `provider_transport.py`)
- `LLMAgentAdapter` verified against local Ollama endpoint (`http://localhost:11434/api/chat`).
- Secret scrubbing via `redact_sensitive_data()` active on all outbound and inbound streams.
- Security-policy enforcement: Prohibits private network SSRF, redirects, and non-whitelisted endpoints.
- `confirm_real_agent=True` strictly enforced: Attempting live invocation without this flag raises `UnconfirmedRealAgentExecutionError`.
- **Audit Verdict**: **VERIFIED**.

### 2.8 Budget Accounting & Resource Fencing
- Hard token limits: Maximum 4,096 input tokens, maximum 512 output tokens per step.
- Max steps per scenario: Bounded to 3 steps. Total battery budget: $\le 24$ invocations per agent.
- Monetary cost: $0.00$ (Local open-weights Ollama execution on user hardware).
- **Audit Verdict**: **VERIFIED**.

### 2.9 Multi-Tenant Isolation
- Profiles explicitly track `tenant_id` (default `"default_tenant"`). Cross-tenant profile reuse is strictly rejected by `QualificationAdmissionGate`.
- **Audit Verdict**: **VERIFIED**.

---

## 3. Pre-Execution Readiness Conclusion

All prerequisite software components, datasets, security boundaries, and transport layers are in verified operational condition.

**Audit Status: PASSED / EXECUTION AUTHORIZED UNDER SECTION 12 PLAN**
