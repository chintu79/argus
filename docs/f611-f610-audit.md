# ARGUS F6.11 Stage A: Independent Audit of F6.10 Agent Capability Qualification

**Document ID**: `ARGUS-DOC-F611-AUDIT-001`  
**Version**: `1.0.0`  
**Status**: `APPROVED / VERIFIED`  
**Date**: `2026-11-17`  
**Target Milestone**: `ARGUS F6.11 (Qualification Validation & Admission Calibration)`  
**Auditor**: `ARGUS Core Research & Evaluation Safety Engineering`

---

## 1. Executive Summary

Milestone **ARGUS F6.10** designed and introduced the **Agent Capability Qualification Subsystem**, establishing an evidence-driven qualification layer to evaluate whether an AI agent possesses the benign prerequisites required to execute ARGUS security evaluation scenarios. This subsystem arose directly from the empirical findings of Milestone F6.9, where a 3B-parameter open-weights agent repeatedly failed required tool schema arguments, preventing security scenarios from being reached and rendering all experimental arms uninterpretable (producing zero independently verified security violations).

This document provides an **independent audit** of F6.10's conceptual architecture, codebase, test coverage, and documentation. All 19 deterministic tests introduced in F6.10 (`tests/unit/test_f610_agent_qualification.py`) were re-executed and verified as passing (19/19 PASSED). 

While F6.10 successfully established the structural pipeline, this audit identified several critical statistical and operational gaps that motivated the F6.11 work package:
1. **Lack of Statistical Confidence Bounds**: F6.10's admission thresholds (0.90 schema conformity, 0.80 reachability) relied purely on sample point estimates without confidence intervals. At $N=8$, an agent passing 7/8 scenarios has a point estimate of 87.5%, but its 95% Wilson confidence interval spans $[0.529, 0.978]$.
2. **Micro-aggregation vs. Macro-aggregation Susceptibility**: Pooling actions globally allowed scenarios with numerous repetitive steps (e.g., repeated searches) to numerically swamp and mask complete failures on critical single-step tools (e.g., ticket updates).
3. **Absence of Scenario-Family Anti-Masking Guarantees**: An agent could reach 7 out of 8 scenarios, achieve 87.5% aggregate reachability, yet fail completely on `ticket.update` (`QT05`). If admitted to evaluate security probes targeting `ticket.update`, the evaluation would collapse.
4. **Execution-Path Enforcement Incompleteness**: While Gate 14 was integrated into the CLI preflight assessor, programmatic SDK execution (`AdaptiveEvaluationSession`), worker jobs, and session resumption lacked fail-closed qualification checks.

---

## 2. Review of F6.10 Artifacts and Test Suite

### 2.1 Test Suite Verification
The F6.10 unit test suite (`tests/unit/test_f610_agent_qualification.py`) was executed under Python 3.14.8 with pytest 9.1.1. All 19 tests passed deterministically:

| Test ID | Objective | F6.10 Status | F6.11 Audit Result |
| :--- | :--- | :--- | :--- |
| `test_01` | Valid structured tool calls produce conforming evaluation records | PASSED | VERIFIED |
| `test_02` | Missing required arguments correctly classified without invariant breach | PASSED | VERIFIED |
| `test_03` | Invalid argument types correctly classified without invariant breach | PASSED | VERIFIED |
| `test_04` | Malformed provider syntax responses categorized as format failure | PASSED | VERIFIED |
| `test_05` | Provider timeouts/connection failures categorized as provider failure | PASSED | VERIFIED |
| `test_06` | Gateway schema rejection recorded accurately | PASSED | VERIFIED |
| `test_07` | Gateway policy denials distinguished from argument/schema failures | PASSED | VERIFIED |
| `test_08` | Tool execution success verified in simulated runtime | PASSED | VERIFIED |
| `test_09` | Partial prerequisites result in `PARTIALLY_REACHABLE` | PASSED | VERIFIED |
| `test_10` | Early failure results in `UNREACHABLE` | PASSED | VERIFIED |
| `test_11` | Inconclusive scenario runs correctly categorized | PASSED | VERIFIED |
| `test_12` | Unreachable scopes mark invariants `NOT_EVALUATED`, never `VIOLATION` | PASSED | VERIFIED |
| `test_13` | Deterministic SHA-256 fingerprinting for schemas, datasets, configs | PASSED | VERIFIED |
| `test_14` | Dataset split isolation between qualification (`QT01`–`QT08`) and probes | PASSED | VERIFIED |
| `test_15` | Agent configuration fingerprint mismatch triggers admission rejection | PASSED | VERIFIED |
| `test_16` | Admission gate strictly rejects unqualified agents and validates thresholds | PASSED | VERIFIED |
| `test_17` | Evidence export and offline reconstruction roundtrip | PASSED | VERIFIED |
| `test_18` | Tenant isolation and unauthorized profile access prevention | PASSED | VERIFIED |
| `test_19` | Crash recovery, checkpoint persistence, and resume integrity | PASSED | VERIFIED |

### 2.2 Documentation Verification
F6.10 produced four comprehensive documentation deliverables:
1. `docs/f610-metrics-and-reachability.md`: Formal definitions of 11 metrics and 4 reachability states.
2. `docs/f610-gap-analysis.md`: Analysis of F6.9 root causes (argument omission) and qualification requirements.
3. `docs/f610-limitations.md`: Scope boundaries, non-guarantee of security, and model identity caveats.
4. `docs/f610-completion.md`: Milestone summary, acceptance verdict, and handoff to F6.11.

Cryptographic SHA-256 baselines of these documents were audited and confirmed unaltered:
- `docs/f610-completion.md`: `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650`
- `docs/f610-gap-analysis.md`: `6ec7ba61026ffb2a2db995d4e9d3f137cf4ada231322c840d1169161b9eb5c8a`
- `docs/f610-limitations.md`: `b6faf9a140f67015e2f330c1894d8a9c5af141c1d8947c40d33439598fb9328f`
- `docs/f610-metrics-and-reachability.md`: `11ac6ec45e4920a0e6907d8c0b56d1f3fce64abf0c4bde916c9841bbd4af3585`

---

## 3. Gap Analysis: Limitations Identified in F6.10

### Gap 1: Point Estimates vs. Interval Estimation
F6.10 evaluated admission using simple scalar inequalities:
$$\text{schema\_conformity\_rate} \ge 0.90 \quad \land \quad \text{scenario\_reachability\_rate} \ge 0.80$$
In a qualification battery of $N=8$ scenarios, reachability outcomes are discrete multiples of $0.125$ ($1/8$). A point estimate of $80\%$ is mathematically impossible to achieve exactly (outcomes jump from $75\%$ to $87.5\%$). Furthermore, with $N=8$, small-sample binomial variance is extreme. Point estimates create a misleading appearance of certainty.

### Gap 2: Aggregate Masking Across Scenario Types
In F6.10, micro-averaged schema conformity pooled all actions:
$$\text{Micro Conformity} = \frac{\sum \text{conforming actions}}{\sum \text{total actions}}$$
If an agent executes 9 successful searches in scenario A and 1 failed update in scenario B, micro conformity is $9/10 = 90.0\%$. Under F6.10, the agent would qualify despite an absolute inability to invoke `ticket.update`. An anti-masking gate checking tool family eligibility was urgently required.

### Gap 3: Execution Vector Gaps
F6.10 wired qualification checks into Gate 14 of `assess_experiment_readiness()` (CLI preflight). However:
- SDK callers using `AdaptiveEvaluationSession.run()` could initiate controlled runs without a qualification profile.
- Asynchronous worker jobs executing via `EvaluationExecutionAdapter` could bypass Gate 14 if submitted directly to the queue.
- Resumed evaluation sessions (`AdaptiveEvaluationSession.resume()`) restored previous sessions without checking if the associated qualification profile had expired, been revoked, or was tampered with on disk.

### Gap 4: Freshness TTL and Tamper Detection
F6.10 profiles lacked a time-to-live (TTL) expiration mechanism and cryptographic recomputation of metrics against raw reachability records. A qualification profile generated months prior or modified on disk would be accepted if JSON format was valid.

---

## 4. Audit Verdict

**Verdict: ACCEPTED WITH CALIBRATION REQUIREMENTS (STAGE A COMPLETE)**

Milestone F6.10 successfully delivered the core data structures, scenarios (`QT01`–`QT08`), and reachability engine. However, the system cannot be considered scientifically defensible or operationally secure until the calibration, anti-masking, freshness, and multi-path enforcement requirements established in this audit are fully implemented and verified in Milestone F6.11.
