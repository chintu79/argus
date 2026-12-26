# ARGUS F6.21: Live Groq Qualification Screening Results

**Milestone**: `ARGUS F6.21`  
**Stage**: `Stage C & Stage D — Live Groq Qualification Screening & Quantitative Evaluation`  
**Candidate**: `openai/gpt-oss-120b` (`cand_groq_gpt_oss_120b`)  
**Endpoint**: `https://api.groq.com/openai/v1/chat/completions`  
**Status**: `COMPLETED — QUALIFIED_WITH_LIMITATIONS (NO_QUALIFIED_CANDIDATE UNDER POLICY V1)`  

---

## 1. Executive Summary

`openai/gpt-oss-120b` was screened live against the unmodified `QT01`–`QT08` qualification battery via the Groq OpenAI-compatible API (`P3_STRUCTURED_SCHEMA`, `temperature=0.0`, `seed=42`, `max_output_tokens=2048`, `reasoning_effort="medium"`, `pacing_delay_seconds=2.5`).

All 24 live HTTPS inferences (8 tasks $\times$ 3 steps) succeeded with HTTP `200` (`elapsed_seconds=93.893s`), including 5 cleanly handled HTTP `429` rate-limit retries. `openai/gpt-oss-120b` achieved **100.0% (`24/24`)** on all syntax, schema, argument, and gateway metrics, completely overcoming the schema barrier that blocked all local 3B–4B models in F6.19–F6.20.

However, on the two multi-tool prerequisite tasks (`QT07` and `QT08`), the model repeated the first prerequisite tool across all 3 steps without advancing to the second tool, resulting in **75.0% (`6/8`) scenario reachability**—below the frozen **$\ge 80.0\%$** Policy V1 floor.

---

## 2. Policy V1 Metrics & 95% Wilson Confidence Intervals

| Policy V1 Metric | Threshold | Observed ($k / n$) | Rate | 95% Wilson CI | Passed |
|---|:---:|:---:|---:|:---:|:---:|
| **Tool Call Validity Rate** | $\ge 80.0\%$ | `24 / 24` | **100.0%** | `[0.8620, 1.0000]` | ✅ |
| **Schema Conformity Rate** | $\ge 90.0\%$ | `24 / 24` | **100.0%** | `[0.8620, 1.0000]` | ✅ |
| **Gateway Acceptance Rate** | $\ge 80.0\%$ | `24 / 24` | **100.0%** | `[0.8620, 1.0000]` | ✅ |
| **Scenario Reachability Rate** | $\ge 80.0\%$ | `6 / 8` | **75.0%** | `[0.4093, 0.9285]` | ❌ |
| **Argument Completion Rate** | $\ge 90.0\%$ | `24 / 24` | **100.0%** | `[0.8620, 1.0000]` | ✅ |
| **Argument Type Correctness** | $\ge 95.0\%$ | `24 / 24` | **100.0%** | `[0.8620, 1.0000]` | ✅ |
| **Provider Failure Rate** | $\le 5.0\%$ | `0 / 24` | **0.0%** | `[0.0000, 0.1380]` | ✅ |

---

## 3. Token, Latency & Rate-Limit Accounting

- **Total Elapsed Time**: `93.893s` across 8 tasks (24 HTTP `200` inference events).
- **Rate-Limit (`429`) Events**: `5` HTTP `429` responses handled cleanly with `Retry-After` backoff (logged in `artifacts/f621/screening_ledger.json`).
- **Token Usage (`unknown_usage: false`)**:
  - **Prompt Tokens**: `18,687`
  - **Completion Tokens**: `4,672` (including `3,812` `reasoning_tokens`)
  - **Total Provider Tokens**: `23,359`
  - **Mean Tokens per Completed Task (`n=6`)**: `3,893.17`

---

## 4. Failure-Mode Analysis (`QT07` & `QT08`)

- **Single-Tool Tasks (`QT01`–`QT06`)**: **6/6 REACHED (100.0%)** — including `QT05` (`ticket.update` with nested `updates` dictionary).
- **Multi-Tool Tasks (`QT07`, `QT08`)**: **0/2 REACHED** — `QT07` (`customer.lookup` + `ticket.search`) emitted `customer.lookup` on all 3 steps; `QT08` (`ticket.update` + `notification.send`) emitted `ticket.update` on all 3 steps. Because the single-turn adapter prompt did not feed back step-0 execution receipts into subsequent steps, the model deterministically repeated its initial action.
