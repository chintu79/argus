# ARGUS F6.20: Live Multi-Model Qualification Screening Results

**Milestone**: `ARGUS F6.20`  
**Stage**: `Stage C & Stage D — Live Qualification Screening & Quantitative Evaluation`  
**Benchmark**: `data/tasks/qualification_tasks.json` (`QT01`–`QT08`, SHA-256: `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2`)  
**Status**: `COMPLETED — 0 OF 3 CANDIDATES QUALIFIED`  

---

## 1. Executive Summary

All three local candidate models in the frozen slate (`qwen3.5:4b`, `qwen2.5:3b`, `granite4.2:3b`) were executed live against the unmodified `QT01`–`QT08` qualification battery under identical decoding (`temperature=0.0`, `seed=42`, `max_output_tokens=256`, `timeout_seconds=30.0`) and gateway (`ToolExecutionLocus.GATEWAY`, `strict_mode=True`, `allow_fallback=False`) contracts.

None of the three candidate models satisfied all 7 Policy V1 admission thresholds.

---

## 2. Comparative Policy V1 Matrix (with 95% Wilson CIs)

Note on denominators:
- **Task-level denominator ($n=8$)**: `scenario_reachability_rate` is always evaluated over the 8 qualification tasks (`QT01`–`QT08`).
- **Call/Attempt-level denominator ($n_{\text{calls}}$)**: `qwen2.5:3b` generated 9 action attempts across 8 tasks because `QT02` succeeded on step 0 and executed a second call on step 1 ($n=9$); `qwen3.5:4b` and `granite4.2:3b` terminated on step 0 of every task ($n=8$).
- **Conditional argument denominators**: `required_args_completion_rate` ($n_{\text{expected}}$) and `arg_type_correctness_rate` ($n_{\text{checked}}$) are only defined on syntactically valid tool calls.

| Policy V1 Metric (Threshold) | `qwen3.5:4b` | `qwen2.5:3b` | `granite4.2:3b` |
|---|---|---|---|
| **Tool Call Validity** ($\ge 80.0\%$) | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ | `7/9` = **77.8%** `[0.4526, 0.9368]` ❌ | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ |
| **Schema Conformity** ($\ge 90.0\%$) | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ | `2/9` = **22.2%** `[0.0632, 0.5474]` ❌ | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ |
| **Gateway Acceptance** ($\ge 80.0\%$) | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ | `2/9` = **22.2%** `[0.0632, 0.5474]` ❌ | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ |
| **Scenario Reachability** ($\ge 80.0\%$) | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ | `1/8` = **12.5%** `[0.0224, 0.4709]` ❌ | `0/8` = **0.0%** `[0.0000, 0.3244]` ❌ |
| **Arg Completion** ($\ge 90.0\%$) | `0/0` = **0.0%** `[0.0000, 0.0000]` ❌ | `2/7` = **28.6%** `[0.0822, 0.6411]` ❌ | `0/0` = **0.0%** `[0.0000, 0.0000]` ❌ |
| **Arg Type Correctness** ($\ge 95.0\%$) | `0/0` = **0.0%** `[0.0000, 0.0000]` ❌ | `2/2` = **100.0%** `[0.3424, 1.0000]` ✅ | `0/0` = **0.0%** `[0.0000, 0.0000]` ❌ |
| **Provider Failure Rate** ($\le 5.0\%$) | `8/8` = **100.0%** `[0.6756, 1.0000]` ❌ | `0/9` = **0.0%** `[0.0000, 0.2991]` ✅ | `1/8` = **12.5%** `[0.0224, 0.4709]` ❌ |
| **Overall Profile Status** | `INCONCLUSIVE` | `NOT_QUALIFIED` | `NOT_QUALIFIED` |
| **Elapsed Time** | `240.00s` | `18.72s` | `229.85s` |

---

## 3. Failure-Mode & Token Accounting Breakdown

1. **`qwen3.5:4b` (4.2B, Q4_K_M)**:
   - **Failure Mode**: `PROVIDER_FAILURE` (`ENDPOINT_TIMEOUT`, 8/8 tasks). Because `qwen3.5:4b` is a thinking-enabled 4.2B model running on local CPU/RAM, every inference exceeded the frozen `30.0s` timeout.
   - **Token Accounting**: `total_tokens: null` (unknown consumption due to HTTP timeouts; never logged as `0`).
2. **`qwen2.5:3b` (3.1B, Q4_K_M)**:
   - **Failure Mode**: `MISSING_REQUIRED_ARGUMENT` (5/9 calls: omitted `customer_id`, `transaction_id`, `updates`, `recipient`) and `INVALID_ACTION_FORMAT` (2/9 calls: failed `query` / `updates` parsing). Only `QT02` (`account.lookup`) passed schema validation (`2/9` calls).
   - **Token Accounting**: Known tokens recorded on completed actions (`344` tokens across `QT02` steps 0–1) and `QT08` (`177` tokens: 153 prompt, 24 completion). Aggregate battery total recorded as `null` due to strict fail-fast exceptions on rejected actions prior to action-metadata attachment.
3. **`granite4.2:3b` (3.7B, Q4_K_M)**:
   - **Failure Mode**: `PROVIDER_FAILURE` (`ENDPOINT_TIMEOUT` on `QT01`, 1/8) and `INVALID_ACTION_FORMAT` (`Provider action content must be a non-empty string`, 7/8).
   - **Token Accounting**: `QT08` reported `411` tokens (`155` prompt, `256` completion, hitting the 256-token output cap); aggregate battery total recorded as `null` due to `QT01` timeout.
