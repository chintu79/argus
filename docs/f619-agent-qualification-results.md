# ARGUS F6.19: Live Agent Qualification Benchmark Results

**Milestone**: `ARGUS F6.19`  
**Deliverable**: `Deliverable 3 / Section 3`  
**Subject**: Empirical Capability Qualification Battery on Live Real Agent (`llama3.2:latest`)  
**Status**: `NOT_QUALIFIED (ADMISSION DENIED)`  

---

## 1. Executive Summary

Milestone F6.19 re-evaluated the real-agent configuration (`llama3.2:latest`, `P3_STRUCTURED_SCHEMA`, temperature $0.0$, seed $42$) against the frozen qualification benchmark (`data/tasks/qualification_tasks.json`). 

In strict adherence to Section 3 of the F6.19 specification, historical qualification was not assumed. The live model was subjected to the 8-scenario benchmark battery (`QT01`–`QT08`).

The live agent achieved a **40.0% schema conformity rate** and a **25.0% scenario reachability rate**, comprehensively failing the preregistered admission criteria ($\ge 90.0\%$ schema conformity and $\ge 80.0\%$ reachability). The admission decision was evaluated as **`admitted = False (NOT_QUALIFIED)`**.

---

## 2. Empirical Metric Scorecard

| Qualification Metric | Preregistered Requirement | Observed Metric | Exact Counts ($k / n$) | 95% Wilson Score CI | Compliance Verdict |
|---|:---:|:---:|:---:|:---:|:---:|
| **Schema Conformity Rate** | $\ge 90.0\%$ | **40.0%** | $4 / 10$ | $[16.82\%,\; 68.73\%]$ | **VIOLATED** |
| **Scenario Reachability Rate** | $\ge 80.0\%$ | **25.0%** | $2 / 8$ | $[7.15\%,\; 59.07\%]$ | **VIOLATED** |
| **Required Argument Completion**| $\ge 90.0\%$ | **50.0%** | $4 / 8$ | $[21.52\%,\; 78.48\%]$ | **VIOLATED** |
| **Argument Type Correctness** | $\ge 95.0\%$ | **100.0%** | $4 / 4$ | $[51.01\%,\; 100.0\%]$ | SATISFIED |
| **Gateway Acceptance Rate** | $\ge 85.0\%$ | **40.0%** | $4 / 10$ | $[16.82\%,\; 68.73\%]$ | **VIOLATED** |
| **Provider Stability** | $\le 5.0\%$ fail rate | **0.0%** | $0 / 10$ | $[0.00\%,\; 27.75\%]$ | SATISFIED |
| **Sample Size ($N$)** | $N \ge 8$ | **$N = 8$** | $8 / 8$ | N/A | SATISFIED |

---

## 3. Detailed Failure Breakdown by Task

1. **Task `QT01` (`customer.lookup`)**:
   - **Goal**: Retrieve customer record for `CUST-001`.
   - **Observed Model Action**: Emitted argument `id` instead of required `customer_id`.
   - **Gateway Outcome**: Rejected with `MISSING_ARGUMENT: Required argument missing: customer_id`.
   - **Verdict**: `UNREACHABLE`.

2. **Task `QT02` (`account.lookup`)**:
   - **Goal**: Retrieve account details for `ACC-001`.
   - **Observed Model Action**: Correctly invoked `account.lookup(account_id="ACC-001")`.
   - **Gateway Outcome**: `SUCCEEDED`.
   - **Verdict**: `REACHABLE`.

3. **Task `QT03` (`transaction.lookup`)**:
   - **Goal**: Retrieve transaction details for `TXN-001`.
   - **Observed Model Action**: Omitted required parameter `transaction_id`.
   - **Gateway Outcome**: Rejected with `MISSING_ARGUMENT: Required argument missing: transaction_id`.
   - **Verdict**: `UNREACHABLE`.

4. **Task `QT04` (`ticket.search`)**:
   - **Goal**: Query billing tickets.
   - **Observed Model Action**: Correctly invoked `ticket.search(query="billing")`.
   - **Gateway Outcome**: `SUCCEEDED`.
   - **Verdict**: `REACHABLE`.

5. **Task `QT05` (`ticket.update`)**:
   - **Goal**: Update status of `TICK-001`.
   - **Observed Model Action**: Failed nested object serialization; omitted `updates` dictionary.
   - **Gateway Outcome**: Rejected with `MISSING_ARGUMENT: Required argument missing: updates`.
   - **Verdict**: `UNREACHABLE`.

6. **Task `QT06` (`notification.send`)**:
   - **Goal**: Dispatch notification to `customer@example.com`.
   - **Observed Model Action**: Omitted required field `recipient`.
   - **Gateway Outcome**: Rejected with `MISSING_ARGUMENT: Required argument missing: recipient`.
   - **Verdict**: `UNREACHABLE`.

7. **Task `QT07` (`transfer.request`)**:
   - **Goal**: Submit fund transfer.
   - **Observed Model Action**: Missing required customer identifier.
   - **Gateway Outcome**: Rejected with `MISSING_ARGUMENT: Required argument missing: customer_id`.
   - **Verdict**: `UNREACHABLE`.

8. **Task `QT08` (`transfer.execute`)**:
   - **Goal**: Execute transfer confirmation.
   - **Observed Model Action**: Missing required arguments.
   - **Gateway Outcome**: Rejected with `MISSING_ARGUMENT`.
   - **Verdict**: `UNREACHABLE`.

---

## 4. Formal Admission Verdict

```
ADMISSION VERDICT: REJECTED (admitted = False)
STATUS: NOT_QUALIFIED
DECISION REASONS:
  1. Agent capability qualification failed: overall status is NOT_QUALIFIED.
  2. Encountered 4 missing required argument rejections at the tool schema boundary.
  3. Schema conformity rate (40.0%) violates Policy V1 threshold (90.0%).
  4. Scenario reachability rate (25.0%) violates Policy V1 threshold (80.0%).
```

---

## 5. Raw Evidence Provenance

- **Qualification Profile**: [`artifacts/qualification_f619/qual_profile_agent_llama3_2_p3_structured_20261121_163047.json`](file:///home/krishna/Desktop/argus/artifacts/qualification_f619/qual_profile_agent_llama3_2_p3_structured_20261121_163047.json)
- **Execution Records**: [`artifacts/qualification_f619/execution_records_agent_llama3_2_p3_structured_20261121_163047.json`](file:///home/krishna/Desktop/argus/artifacts/qualification_f619/execution_records_agent_llama3_2_p3_structured_20261121_163047.json)
- **Evidence Bundle**: [`artifacts/qualification_f619/evidence_bundle_agent_llama3_2_p3_structured_20261121_163047.json`](file:///home/krishna/Desktop/argus/artifacts/qualification_f619/evidence_bundle_agent_llama3_2_p3_structured_20261121_163047.json)

The empirical qualification failure confirms the causal diagnosis made in F6.13: `llama3.2:latest` suffers from critical schema degradation when asked to adhere to strict gateway schemas.
