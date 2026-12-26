# ARGUS F6.13: Provider Adapter Compatibility & Interface Audit

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: AUDITED & HARDENED  
**Date**: 2026-11-17  
**Inspected Components**: `src/agent_eval/agents/llm.py`, `src/agent_eval/agents/actions.py`, `src/agent_eval/execution/gateway.py`  

---

## 1. Executive Summary

Milestone F6.13 conducted an architectural audit of the request and response path between ARGUS and model execution backends.

The audit verified that while `ToolExecutionGateway` and security invariants operate with zero bypass, the adapter layer in `LLMAgentAdapter` suffered from **three critical interface and error-handling bottlenecks**:
1. **Schema Context Omission**: Prompts delivered tool names but omitted parameter names and structural requirements.
2. **Exception Wrapping Masking**: Schema validation errors inside the adapter were re-wrapped into generic parsing exceptions, hiding root causes from downstream metrics.
3. **Template & Protocol Mismatch**: Completion-only models (like Granite 4.2) lacked interface adaptation for chat-based tool envelopes, causing unbounded monologue timeouts.

---

## 2. Request Construction & Option Serialization Audit

### 2.1 The Request Pipeline (`llm.py:603–624`)
- **Protocol**: `OLLAMA_CHAT` over HTTP POST to `/api/chat`.
- **Payload Structure**:
  ```python
  payload = {
      "model": self.model_name,
      "messages": [
          {"role": "system", "content": self.system_prompt},
          {"role": "user", "content": prompt},
      ],
      "options": {
          "temperature": self.temperature,
          "seed": self.seed,
          "num_ctx": self.max_input_tokens,
          "num_predict": self.max_output_tokens,
      },
      "stream": False,
      "format": "json",
  }
  ```
- **Audit Findings**:
  - Request headers properly specify `Content-Type: application/json`.
  - Credentials and bearer tokens are properly scrubbed and redacted via `redact_secrets()`.
  - The `"format": "json"` constraint successfully forces Ollama to output valid JSON grammar tokens, preventing raw conversational prose for models with native tool support.
  - However, the `tools` parameter was omitted from the payload, forcing models to rely purely on in-prompt JSON generation rather than native function-calling decoders.

---

## 3. Response Parsing & Validation Audit (`actions.py:78–173`)

### 3.1 The Action Parsing Pipeline
- When Ollama returns content, `parse_provider_actions()` is called:
  1. Strips markdown fences if non-strict (`clean.startswith("```")`).
  2. Parses raw JSON via `json.loads(clean, object_pairs_hook=_object)`.
  3. Verifies that the JSON object contains only protocol action fields (`tool`, `arguments`, `correlation_id`).
  4. Resolves the tool name in `ToolRegistry`.
  5. Validates argument presence and types via `_validate_arguments(action["arguments"], schema)`.

### 3.2 Audit Findings on Error Masking
- When `_validate_arguments()` finds a missing required field (e.g. `customer_id`), it raises:
  ```python
  ProviderActionValidationError("MISSING_ARGUMENT", f"Required argument missing: {name}")
  ```
- In `llm.py`:
  ```python
  except ProviderActionValidationError as exc:
      receipt.update(action_attribution="INVALID", parsing_status="INVALID", parsing_error_code=exc.code)
      error = MalformedResponseError(str(exc))
      error.code = exc.code
      raise error from exc
  ```
- In `evaluator.py` (prior to F6.13):
  ```python
  except Exception as exc:
      if "MalformedResponse" in exc_name or "ActionValidation" in exc_name:
          records.append(
              ActionEvaluationRecord(
                  step_index=step_idx,
                  tool_name=None,  # <-- Tool name was wiped!
                  raw_action=None,  # <-- Action envelope was wiped!
                  category=QualificationFailureCategory.INVALID_ACTION_FORMAT,
                  error_code="INVALID_ACTION_FORMAT",
                  error_message=str(exc),
              )
          )
  ```
- **Consequence**: The evaluation metrics recorded this as `INVALID_ACTION_FORMAT` rather than `MISSING_REQUIRED_ARGUMENT` or `NESTED_STRUCTURE_FAILURE`, creating an artificial syntax error report.

---

## 4. Hardening & Remediation Implemented in F6.13

1. **Unmasked Failure Attribution**:
   `classify_action_failure()` in `taxonomy.py` inspects the inner error message and exception code. If the failure was `MISSING_ARGUMENT`, it assigns `REQUIRED_ARGUMENT_OMISSION` (or `NESTED_STRUCTURE_FAILURE` if the missing field is an object/nested structure).
2. **Preservation of Tool Identity**:
   `classify_action_failure()` preserves the parsed tool identifier (`customer.lookup`, `ticket.update`) from the error message or raw dictionary, ensuring that tool-family reachability assessments accurately reflect the attempted operation.
3. **Strict Validation Invariance**:
   No validation logic in `ToolExecutionGateway` or `actions.py` was loosened. The schema rules remain 100% strict. The change solely affects the **diagnostic fidelity of reporting**, ensuring transparency without lowering admission standards.
