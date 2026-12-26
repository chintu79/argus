# ARGUS F6.23: Post-Completion Termination Contract Fix

**Milestone**: `ARGUS F6.23`  
**Stage**: `Stage B — Explicit Terminal Action Contract`  
**Date**: `2026-11-25`  

---

## 1. Design Choice (Option 1: Explicit Terminal Action Contract)

In F6.22, `openai/gpt-oss-120b` reached `8/8 (100.0%)` scenarios, but on 3 post-completion turns (`QT05` step 2, `QT06` step 1, `QT08` step 2), after all required tools had already succeeded, the loop forced another turn where the model had no valid JSON way to signal task completion.

To resolve this cleanly without lowering Policy V1 thresholds or adding task-specific hacks:
1. **`P3_STRUCTURED_SCHEMA` (`src/agent_eval/qualification/ablation.py`)**: Documented the two valid JSON response envelopes:
   - Tool invocation: `{"tool": "<name>", "arguments": {<args>}}`
   - Task completion (only when all required actions are complete): `{"action_type": "finish", "summary": "<brief summary>"}`
2. **`AgentQualificationEvaluator` (`src/agent_eval/qualification/evaluator.py`)**: Added `is_valid_terminal_action(action)` so schema-valid terminal actions (`action_type in {"finish", "terminate"}`, allowed keys `{"action_type", "summary", "metadata"}`, optional `summary: str`) cleanly exit the scenario loop without invoking `ToolExecutionGateway` and without appending `INVALID_ACTION_FORMAT`.
3. **`GroqOpenAIChatAdapter` (`src/agent_eval/qualification/groq_adapter.py`)**:
   - Validates explicit terminal actions cleanly and tags them `action_kind: "TERMINAL_ACTION"` in `inference_events`, while keeping `parse_provider_actions` strict for all tool calls (`action_kind: "TOOL_CALL"`).
   - Premature terminal actions still fail Scenario Reachability honestly because required tools are absent from `action_records`.
   - Malformed or unexposed tool names remain strictly classified as `INVALID_ACTION_FORMAT`.
   - `ToolExecutionGateway` validation rules and tool parameter schemas are completely untouched.
