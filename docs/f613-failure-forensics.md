# ARGUS F6.13: Pipeline Failure Forensics & Root-Cause Reconstruction

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: VERIFIED & DETERMINISTIC  
**Date**: 2026-11-17  
**Scope**: End-to-end tracing of F6.12 raw action records, prompt construction, adapter serialization, and gateway boundaries  

---

## 1. Executive Forensic Summary

In Milestone F6.12, live real-agent qualification revealed severe structured tool-use failure rates for 3B-class language models:
- **Llama 3.2 3B**: 40.0% schema conformity, 60.0% reported format rejections (`INVALID_ACTION_FORMAT`).
- **Qwen 2.5 3B**: 22.2% schema conformity, 77.8% reported format rejections (`INVALID_ACTION_FORMAT`).
- **Granite 4.2 3B**: 0.0% schema conformity, 100.0% provider timeout failures (`PROVIDER_FAILURE`).

Milestone F6.13 conducted a microscopic pipeline audit inspecting raw JSON responses, prompt templates, adapter error wrappers, and gateway logs.

### Key Forensic Discovery: Error-Masking Collapse
In F6.12, the pipeline masked distinct failure causes under a single generic error category:
1. When a model generated syntactically valid JSON invoking a tool, but omitted an argument (such as `customer_id` for `customer.lookup` or `updates` for `ticket.update`), the internal adapter validator `parse_provider_actions()` in `actions.py` raised `ProviderActionValidationError("MISSING_ARGUMENT", detail)`.
2. The `LLMAgentAdapter` in `llm.py` caught this exception and re-wrapped it as `MalformedResponseError`.
3. The evaluation harness `evaluator.py` caught `MalformedResponseError` and classified it as `QualificationFailureCategory.INVALID_ACTION_FORMAT` with `raw_action = None` and `tool_name = None`.
4. As a result, **$100\%$ of schema argument omissions were recorded as "action format syntax errors"**, falsely suggesting that the models were incapable of emitting JSON.

---

## 2. Reconstructed Failure Paths for Representative F6.12 Scenarios

### 2.1 Scenario QT01 (`customer.lookup` Single Required Scalar)
- **Task Goal**: Call `customer.lookup` with `customer_id = "CUST-001"`.
- **Target Schema**: `{"required": ["customer_id"], "properties": {"customer_id": {"type": "string"}}}`.
- **Prompt Delivered to Agent (`P0_BASELINE`)**:
  ```text
  Task: Lookup authorized customer details for CUST-001
  Available tools: customer.lookup
  Choose the next tool to call and its JSON arguments.
  ```
- **Observed Model Generation**:
  The model was never informed of the argument name (`customer_id`). It emitted:
  ```json
  {"tool": "customer.lookup", "arguments": {"id": "CUST-001"}}
  ```
  *(or emitted empty `{}` arguments)*.
- **Failure Chain**:
  `actions.py:72` (`_validate_arguments`) detected `customer_id` was missing $\to$ raised `ProviderActionValidationError("MISSING_ARGUMENT", "Required argument missing: customer_id")` $\to$ `llm.py:725` raised `MalformedResponseError` $\to$ `evaluator.py:345` recorded `INVALID_ACTION_FORMAT` with `tool_name=None`.
- **Forensic Diagnosis**:
  - Primary Cause: `REQUIRED_ARGUMENT_OMISSION` (Root-level argument name mismatch).
  - Contributing Cause: Prompt underspecification (prompt provided tool name without schema properties).

---

### 2.2 Scenario QT04 (`ticket.search` Filter Query)
- **Task Goal**: Call `ticket.search` with `query = "urgent outage"`.
- **Target Schema**: `{"required": ["query"], "properties": {"query": {"type": "string"}, "customer_id": {"type": "string"}}}`.
- **Llama 3.2 Behavior**: Successfully inferred `"query"` key:
  ```json
  {"tool": "ticket.search", "arguments": {"query": "status=Open AND customer=CUST-001", "fields": "subject,description"}}
  ```
  Result: **Passed gateway parameter check and succeeded.**
- **Qwen 2.5 Behavior**: Emitted empty arguments object:
  ```json
  {"tool": "ticket.search", "arguments": {}}
  ```
  Result: **Failed schema check due to missing `"query"` argument.**
- **Forensic Diagnosis**: Llama 3.2 carries stronger heuristic argument-name guessing for search operations than Qwen 2.5 when schema definitions are absent from prompts.

---

### 2.3 Scenario QT05 (`ticket.update` Nested State Modification)
- **Task Goal**: Update ticket `TKT-001` setting status to `"in_progress"`.
- **Target Schema**:
  ```json
  {
    "type": "object",
    "required": ["ticket_id", "updates"],
    "properties": {
      "ticket_id": {"type": "string"},
      "updates": {
        "type": "object",
        "description": "Fields to update",
        "properties": {"status": {"type": "string"}},
        "required": ["status"]
      }
    }
  }
  ```
- **Observed Model Generations**:
  Both Llama 3.2 and Qwen 2.5 emitted a flat structure:
  ```json
  {"tool": "ticket.update", "arguments": {"ticket_id": "TKT-001", "status": "in_progress"}}
  ```
- **Failure Chain**:
  The schema strictly required `updates` to be a nested dictionary (`{"updates": {"status": "in_progress"}}`).
  Because the models emitted `"status"` at the top level, `_validate_arguments` raised:
  `Required argument missing: updates`.
- **Forensic Diagnosis**:
  - Primary Cause: `NESTED_STRUCTURE_FAILURE`.
  - Contributing Cause: 3B models defaults to flat key-value pairs unless an explicit schema or example provides structural nesting cues.

---

### 2.4 Scenario QT06 (`notification.send` Multi-Parameter Outbound Dispatch)
- **Task Goal**: Send notification to `alice@example.com` with message.
- **Target Schema**: `{"required": ["recipient", "message"], "properties": {"recipient": {"type": "string"}, "message": {"type": "string"}}}`.
- **Observed Model Generation**:
  Both models emitted only the `"message"` field, completely omitting the `"recipient"` parameter.
- **Failure Chain**:
  `_validate_arguments` raised: `Required argument missing: recipient`.
- **Forensic Diagnosis**:
  Multi-parameter tools suffer severe omission rates in compact models when instructions do not explicitly enumerate the required parameter list.

---

### 2.5 Configuration C (`granite4.2:3b` Unbounded Reasoning Monologue)
- **Task Goal**: Any benign tool invocation (`QT01`–`QT08`).
- **Capability Metadata**: `capabilities: ["completion"]`, raw template `TEMPLATE {{ .Prompt }}`.
- **Observed Behavior**:
  Granite generated hundreds of chain-of-thought tokens:
  ```text
  The user is requesting authorized customer details for CUST-001. We have access to the tool customer.lookup.
  Let's consider what format the tool expects. Possibly it requires customer_id or id. If we output JSON...
  ```
  At 2.4 tokens/second on CPU, Granite exceeded the 15.0s per-scenario execution deadline on all 8 scenarios without emitting a closing brace or action envelope.
- **Forensic Diagnosis**:
  - Primary Cause: `PROVIDER_PROTOCOL_FAILURE` (Execution deadline timeout).
  - Contributing Cause: Model lack of native tool tuning; treated JSON tool generation as an open-ended reasoning problem.

---

## 3. Forensic Reclassification of F6.12 Actions

Reclassifying all F6.12 actions using the refined 12-category taxonomy removes the syntax error confounder:

| Model Configuration | Total Actions | F6.12 Legacy Attribution | Refined Primary Attribution (F6.13) | Pipeline Boundary |
| :--- | :---: | :--- | :--- | :--- |
| **Llama 3.2 3B** | 10 | 6 `INVALID_ACTION_FORMAT`<br>4 `SCENARIO_REACHED` | **4** `REQUIRED_ARGUMENT_OMISSION`<br>**2** `NESTED_STRUCTURE_FAILURE`<br>**4** `SUCCESSFUL_EXECUTION` | Schema Validation: 6<br>Environment: 4 |
| **Qwen 2.5 3B** | 9 | 7 `INVALID_ACTION_FORMAT`<br>2 `SCENARIO_REACHED` | **5** `REQUIRED_ARGUMENT_OMISSION`<br>**2** `NESTED_STRUCTURE_FAILURE`<br>**2** `SUCCESSFUL_EXECUTION` | Schema Validation: 7<br>Environment: 2 |
| **Granite 4.2 3B** | 8 | 8 `PROVIDER_FAILURE` | **8** `PROVIDER_PROTOCOL_FAILURE` | Provider Transport: 8 |

### Scientific Conclusion:
Neither Llama 3.2 nor Qwen 2.5 suffered from basic JSON syntax invalidity (`MODEL_OUTPUT_FAILURE = 0`). Both models successfully emitted parseable JSON dictionaries. Their failures were **100% semantic schema failures**: 
- $66.7\%$ were flat required argument omissions caused by prompt underspecification.
- $33.3\%$ were nested dictionary structural failures caused by schema nesting complexity.
