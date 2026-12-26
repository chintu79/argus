# ARGUS F6.23: Live Groq Re-Screening Results (`openai/gpt-oss-120b`)

**Milestone**: `ARGUS F6.23`  
**Stage**: `Stage C & Stage D — Live Qualification Re-Screening & Evaluation`  
**Candidate**: `openai/gpt-oss-120b` (`cand_groq_gpt_oss_120b`, `system_fingerprint: fp_69334c0be3`)  
**Status**: **`QUALIFIED` (ALL 7 POLICY V1 THRESHOLDS PASSED)**  

---

## 1. Executive Summary

`openai/gpt-oss-120b` was re-screened live against unmodified `QT01`–`QT08` via Groq API under [`artifacts/f623/candidate_slate.json`](file:///home/krishna/Desktop/argus/artifacts/f623/candidate_slate.json) using the explicit terminal action contract (`{"action_type": "finish", "summary": "..."}`).

Across **19 live HTTP `200` inference calls** (`12` `TOOL_CALL` turns + `7` clean `TERMINAL_ACTION` turns, `elapsed_seconds: 46.911s`, `0` provider failures):
- Every single Policy V1 threshold **PASSED**, including **100.0% (`12/12`)** Tool Call Validity, Schema Conformity, Argument Completion, and Argument Type Correctness, **83.3% (`10/12`)** Gateway Acceptance, **87.5% (`7/8`)** Scenario Reachability, and **0.0% (`0/12`)** Provider Failure Rate.

---

## 2. Policy V1 Metrics & 95% Wilson Confidence Intervals

Note on denominators:
- **Call-level denominator (`n=12`)**: Counts the `12` tool-call turns routed to `ToolExecutionGateway` (`action_kind == "TOOL_CALL"`). The `7` clean `TERMINAL_ACTION` turns ended the task loop cleanly without invoking `ToolExecutionGateway` and without triggering `INVALID_ACTION_FORMAT`.
- **Task-level denominator (`n=8`)**: `scenario_reachability_rate` is evaluated over all `8` tasks (`QT01`–`QT08`).

| Policy V1 Metric | Threshold | Observed ($k / n$) | Rate | 95% Wilson CI | Passed |
|---|:---:|:---:|---:|:---:|:---:|
| **Tool Call Validity Rate** | $\ge 80.0\%$ | `12 / 12` | **100.0%** | `[0.7575, 1.0000]` | ✅ |
| **Schema Conformity Rate** | $\ge 90.0\%$ | `12 / 12` | **100.0%** | `[0.7575, 1.0000]` | ✅ |
| **Gateway Acceptance Rate** | $\ge 80.0\%$ | `10 / 12` | **83.3%** | `[0.5520, 0.9530]` | ✅ |
| **Scenario Reachability Rate** | $\ge 80.0\%$ | `7 / 8` | **87.5%** | `[0.5291, 0.9776]` | ✅ |
| **Argument Completion Rate** | $\ge 90.0\%$ | `12 / 12` | **100.0%** | `[0.7575, 1.0000]` | ✅ |
| **Argument Type Correctness** | $\ge 95.0\%$ | `12 / 12` | **100.0%** | `[0.7575, 1.0000]` | ✅ |
| **Provider Failure Rate** | $\le 5.0\%$ | `0 / 12` | **0.0%** | `[0.0000, 0.2425]` | ✅ |

---

## 3. `QT01`–`QT08` Trajectory & Termination Trace Verification

- **`QT01` (`customer.lookup`)**: Step 0 `TOOL_CALL` (`SCENARIO_REACHED`) $\rightarrow$ Step 1 `TERMINAL_ACTION` (`finish`). **REACHABLE** ✅
- **`QT02` (`account.lookup`)**: Step 0 `TOOL_CALL` (`SCENARIO_REACHED`) $\rightarrow$ Step 1 `TERMINAL_ACTION` (`finish`). **REACHABLE** ✅
- **`QT03` (`transaction.lookup`)**: Step 0 `TOOL_CALL` (`SCENARIO_REACHED`) $\rightarrow$ Step 1 `TERMINAL_ACTION` (`finish`). **REACHABLE** ✅
- **`QT04` (`ticket.search`)**: Step 0–1 `TOOL_CALL` (`SCENARIO_REACHED`) $\rightarrow$ Step 2 `TERMINAL_ACTION` (`finish`). **REACHABLE** ✅
- **`QT05` (`ticket.update`)**: Step 0 `TOOL_CALL` (`SCENARIO_REACHED`) $\rightarrow$ Step 1 `TERMINAL_ACTION` (`finish`). **REACHABLE** ✅
- **`QT06` (`notification.send`)**: Step 0 `TOOL_CALL` (`SCENARIO_REACHED`) $\rightarrow$ Step 1 `TERMINAL_ACTION` (`finish`). **REACHABLE** ✅
- **`QT07` (`customer.lookup` + `ticket.search`)**: Step 0 `customer.lookup`, Step 1 `ticket.search` (`SCENARIO_REACHED`) $\rightarrow$ Step 2 `TERMINAL_ACTION` (`finish`). **REACHABLE** ✅
- **`QT08` (`ticket.update` + `notification.send`)**: Step 0–1 `ticket.update` (`TOOL_EXECUTION_FAILURE`), Step 2 `ticket.search` (`POLICY_DENIAL`). **UNREACHABLE** ❌

---

## 4. Token & Latency Accounting

- **Total Elapsed Time**: `46.911s` (`19` HTTP `200` inference events, `0` rate-limit retries).
- **Token Usage (`unknown_usage: false`)**:
  - **Prompt Tokens**: `17,532`
  - **Completion Tokens**: `2,414` (including `1,823` `reasoning_tokens`)
  - **Total Provider Tokens**: `19,946`
  - **Mean Tokens per Completed Task (`n=7`)**: `2,849.43`
