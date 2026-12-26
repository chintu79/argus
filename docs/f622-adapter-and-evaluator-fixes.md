# ARGUS F6.22: Stateful Multi-Turn Adapter & Provider-Error Classification Fixes

**Milestone**: `ARGUS F6.22`  
**Stage**: `Stage B — Engineering Fixes (Adapter & Evaluator)`  
**Date**: `2026-11-25`  

---

## 1. Fix 1: Stateful Multi-Turn Execution History

- **`src/agent_eval/qualification/evaluator.py`**: Updated `AgentQualificationEvaluator.evaluate_scenario` so after `self.evaluate_action(...)` evaluates a step, it invokes `adapter.observe_execution_result(action, record)` if present.
- **`src/agent_eval/qualification/groq_adapter.py`**:
  - Added per-task isolated `self._conversation_history` (reset on `initialize()` and on new `task_id`).
  - Appends the assistant's JSON tool-call response and a sanitized `tool_execution_receipt` (`step_index`, `tool_name`, `gateway_status`, `execution_success`, `error_code`, `error_message`) for subsequent steps `t > 0`.
  - Records `message_count` (`2 -> 4 -> 6`) in `inference_events`.
  - Zero task-specific hints or hardcoded step sequences added.

---

## 2. Fix 2: Provider-Error Classification

- **`src/agent_eval/qualification/taxonomy.py`**: Updated `classify_action_failure` so `AuthenticationError`, `EndpointHTTPError`, `EndpointTimeoutError`, `ProviderConnectionError`, `ProviderTransportError`, `RetryExhaustedError`, and `ModelInferenceError` map strictly to `DetailedFailureCategory.PROVIDER_PROTOCOL_FAILURE` -> `QualificationFailureCategory.PROVIDER_FAILURE` (never `INVALID_ACTION_FORMAT` / `NON_DICT_OUTPUT`).
- Verified that failed provider calls leave `unknown_usage: true` and `total_tokens: null` (never `0`).
