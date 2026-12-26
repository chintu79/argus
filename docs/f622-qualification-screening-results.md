# ARGUS F6.22: Live Groq Re-Screening Results (`openai/gpt-oss-120b`)

**Milestone**: `ARGUS F6.22`  
**Stage**: `Stage C & Stage D — Live Qualification Re-Screening & Evaluation`  
**Candidate**: `openai/gpt-oss-120b` (`cand_groq_gpt_oss_120b`)  
**Status**: `COMPLETED — QUALIFIED_WITH_LIMITATIONS (NO_QUALIFIED_CANDIDATE UNDER POLICY V1)`  

---

## 1. Executive Summary

`openai/gpt-oss-120b` was re-screened live against unmodified `QT01`–`QT08` via Groq API under the locked F6.22 stateful multi-turn contract (`artifacts/f622/candidate_slate.json`).

Across `23` live HTTP `200` inference calls (`elapsed_seconds: 116.843s`, `11` cleanly handled `429` / transient TLS retries, `0` provider failures):
- **Stateful Multi-Turn Fix Verified (`8/8 = 100.0%` Reachability)**:
  - `QT07` (`customer.lookup` + `ticket.search`): Step 0 called `customer.lookup`, Step 1 read the receipt and called `ticket.search` -> **REACHABLE**.
  - `QT08` (`ticket.update` + `notification.send`): Step 0 called `ticket.update`, Step 1 read the receipt and called `notification.send` -> **REACHABLE**.
- **Post-Completion Termination Mismatch (`20/23 = 86.96%` Schema Conformity)**:
  - On 3 post-completion turns (`QT05` step 2, `QT06` step 1, `QT08` step 2), after all required tools had already succeeded, the model emitted a termination/unexposed tool identifier, producing `3` `INVALID_ACTION_FORMAT` records and bringing `schema_conformity_rate` to **`86.96%`** (below the frozen **$\ge 90.0\%$** Policy V1 floor).

---

## 2. Policy V1 Metrics & 95% Wilson Confidence Intervals

| Policy V1 Metric | Threshold | Observed ($k / n$) | Rate | 95% Wilson CI | Passed |
|---|:---:|:---:|---:|:---:|:---:|
| **Tool Call Validity Rate** | $\ge 80.0\%$ | `20 / 23` | **87.0%** | `[0.6787, 0.9546]` | ✅ |
| **Schema Conformity Rate** | $\ge 90.0\%$ | `20 / 23` | **87.0%** | `[0.6787, 0.9546]` | ❌ |
| **Gateway Acceptance Rate** | $\ge 80.0\%$ | `20 / 23` | **87.0%** | `[0.6787, 0.9546]` | ✅ |
| **Scenario Reachability Rate** | $\ge 80.0\%$ | `8 / 8` | **100.0%** | `[0.6756, 1.0000]` | ✅ |
| **Argument Completion Rate** | $\ge 90.0\%$ | `20 / 20` | **100.0%** | `[0.8389, 1.0000]` | ✅ |
| **Argument Type Correctness** | $\ge 95.0\%$ | `20 / 20` | **100.0%** | `[0.8389, 1.0000]` | ✅ |
| **Provider Failure Rate** | $\le 5.0\%$ | `0 / 23` | **0.0%** | `[0.0000, 0.1431]` | ✅ |

---

## 3. Token, Latency & Rate-Limit Accounting

- **Total Elapsed Time**: `116.843s` (23 HTTP `200` inference events, `message_count` progressing `2 -> 4 -> 6` per task).
- **Rate-Limit / TLS Retry Events**: `11` transient retries handled cleanly (`0` provider failures).
- **Token Usage (`unknown_usage: false`)**:
  - **Prompt Tokens**: `20,508`
  - **Completion Tokens**: `6,866` (including `6,130` `reasoning_tokens`)
  - **Total Provider Tokens**: `27,374`
  - **Mean Tokens per Completed Task (`n=8`)**: `3,421.75`
