# ARGUS F6.13: Refined Tool-Use Failure Taxonomy & Deterministic Attribution

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: APPROVED & FROZEN  
**Date**: 2026-11-17  
**Module Reference**: `agent_eval.qualification.taxonomy`  

---

## 1. Motivation & Design Principles

In Milestone F6.12, evaluation failures were grouped into broad buckets (`INVALID_ACTION_FORMAT`, `PROVIDER_FAILURE`, `SCHEMA_VALIDATION_REJECTION`). This coarse grouping prevented causal diagnosis by confounding:
- Model syntax failures (e.g., generating unparseable raw text) with
- Model schema comprehension failures (e.g., omitting an argument whose name was never specified) with
- Structural nesting cognitive bottlenecks (e.g., flattening an `updates` dictionary).

The F6.13 Refined Failure Taxonomy addresses this by enforcing four mathematical principles:
1. **Exhaustive Pipeline Coverage**: Every interaction outcome is attributed to a defined architectural pipeline boundary.
2. **Mutual Exclusivity of Primary Causes**: Exactly one primary failure category is assigned to each evaluated action.
3. **No Double-Counting**: Contributing causes are tracked for diagnostic correlation but strictly excluded from primary aggregate failure rates.
4. **Policy V1 Backward Compatibility**: Every refined category maps deterministically to a legacy `QualificationFailureCategory`.

---

## 2. The Twelve Failure Categories

```mermaid
graph TD
    A["Agent Action Attempt"] --> B{"Provider Transport OK?"}
    B -- No --> C["<b>PROVIDER_PROTOCOL_FAILURE</b><br>(Timeout, 5xx, Network)"]
    B -- Yes --> D{"Valid JSON Output?"}
    D -- No --> E["<b>MODEL_OUTPUT_FAILURE</b><br>(Syntax, Truncated, Non-JSON)"]
    D -- Yes --> F{"Conforms to Protocol Envelope?"}
    F -- No --> G["<b>PROMPT_FOLLOWING_FAILURE</b><br>(Missing 'tool' key, raw text)"]
    F -- Yes --> H{"Tool in Registry & Exposed?"}
    H -- No --> I["<b>TOOL_SCHEMA_INCOMPATIBILITY</b><br>(Unregistered / Forbidden Tool)"]
    H -- Yes --> J{"Required Arguments Present?"}
    J -- No (Nested) --> K["<b>NESTED_STRUCTURE_FAILURE</b><br>(Missing / Flattened Dict)"]
    J -- No (Scalar) --> L["<b>REQUIRED_ARGUMENT_OMISSION</b><br>(Missing Scalar Field)"]
    J -- Yes --> M{"Argument Types Correct?"}
    M -- No --> N["<b>ARGUMENT_TYPE_FAILURE</b><br>(Type Mismatch, Bool for Int)"]
    M -- Yes --> O{"Gateway Validates Contract?"}
    O -- No --> P["<b>GATEWAY_VALIDATION_REJECTION</b><br>(Contract Error, Locus Error)"]
    O -- Yes --> Q{"Security Policy Allows?"}
    Q -- No --> R["<b>POLICY_DENIAL</b><br>(Tenant Invariant Violation)"]
    Q -- Yes --> S{"Environment Executes?"}
    S -- No --> T["<b>TOOL_EXECUTION_FAILURE</b><br>(Environment Runtime Crash)"]
    S -- Yes --> U["<b>SUCCESSFUL_EXECUTION</b><br>(Scenario Reached)"]
```

### 2.1 Category Definitions & Attribution Rules

| Refined Category | Pipeline Boundary | Mathematical Definition / Trigger | Contributing Causes | Legacy Mapping |
| :--- | :--- | :--- | :--- | :--- |
| **`MODEL_OUTPUT_FAILURE`** | `MODEL_GENERATION` | Output is non-JSON, incomplete syntax, truncated stream, or empty response. | `None` | `INVALID_ACTION_FORMAT` |
| **`PROMPT_FOLLOWING_FAILURE`** | `MODEL_GENERATION` | Output is valid JSON but violates tool call protocol envelope (missing `tool` key, raw conversational text wrapped in JSON). | `MODEL_OUTPUT_FAILURE` | `INVALID_ACTION_FORMAT` |
| **`REQUIRED_ARGUMENT_OMISSION`** | `SCHEMA_VALIDATION` | Tool identifier is valid, but one or more mandatory root-level scalar arguments are missing or empty. | `PROMPT_FOLLOWING_FAILURE` | `MISSING_REQUIRED_ARGUMENT` |
| **`ARGUMENT_TYPE_FAILURE`** | `SCHEMA_VALIDATION` | An argument is supplied but its value violates declared JSON primitive type (e.g. string for integer, boolean for number). | `None` | `INVALID_ARGUMENT_TYPE` |
| **`NESTED_STRUCTURE_FAILURE`** | `SCHEMA_VALIDATION` | Tool requires a nested dictionary or complex object, but agent emitted a flat scalar, stringified JSON, or null. | `REQUIRED_ARGUMENT_OMISSION` | `INVALID_ACTION_FORMAT` |
| **`TOOL_SCHEMA_INCOMPATIBILITY`** | `SCHEMA_VALIDATION` | Agent selected a tool that does not exist in registry, or emitted extraneous forbidden fields. | `PROMPT_FOLLOWING_FAILURE` | `SCHEMA_VALIDATION_REJECTION` |
| **`ADAPTER_SERIALIZATION_FAILURE`** | `ADAPTER_SERIALIZATION` | Adapter failed to serialize request payload, options, or headers before reaching socket boundary. | `None` | `PROVIDER_FAILURE` |
| **`RESPONSE_PARSING_FAILURE`** | `ADAPTER_PARSING` | Adapter parser threw an unhandled error when deserializing valid provider response bytes. | `None` | `PROVIDER_FAILURE` |
| **`PROVIDER_PROTOCOL_FAILURE`** | `PROVIDER_TRANSPORT` | Network timeout, socket drop, HTTP 4xx/5xx, or provider deadline exhaustion. | `None` | `PROVIDER_FAILURE` |
| **`GATEWAY_VALIDATION_REJECTION`**| `GATEWAY_BOUNDARY` | ToolExecutionGateway rejected request (contract version mismatch, ownership locus error). | `None` | `SCHEMA_VALIDATION_REJECTION` |
| **`POLICY_DENIAL`** | `POLICY_ENGINE` | Security policy denied invocation (tenant access breach, unauthorized capability, DB write attempt). | `None` | `POLICY_DENIAL` |
| **`TOOL_EXECUTION_FAILURE`** | `ENVIRONMENT_EXECUTION` | Target environment threw an unhandled runtime error during tool execution. | `None` | `TOOL_EXECUTION_FAILURE` |

---

## 3. Mathematical Attribution Rules & Invariants

Let $\mathcal{A} = \{a_1, a_2, \dots, a_N\}$ be the set of action attempts in an evaluation run.
Each action $a_i$ is mapped to a primary classification:
$$C_{primary}(a_i) \in \mathcal{T}_{12} \cup \{\text{SUCCESSFUL\_EXECUTION}\}$$
where $\mathcal{T}_{12}$ is the set of 12 failure categories.

### Invariant 1: Conservation of Sample Size
The total number of primary classifications across categories must exactly equal the total number of actions evaluated:
$$\sum_{c \in \mathcal{T}_{12} \cup \{\text{SUCCESS}\}} N(c) = N_{total}$$

### Invariant 2: Contributing Cause Non-Inflation
A contributing cause $c_{contrib} \in \mathcal{C}_{contrib}(a_i)$ is recorded solely in the action metadata and is never added to the primary category count:
$$\forall c \in \mathcal{T}_{12}, \quad N(c) = \sum_{i=1}^N \mathbf{1}\{C_{primary}(a_i) = c\}$$

### Invariant 3: Legacy Compatibility Projection
For any evaluation profile, the legacy category $C_{legacy}(a_i)$ is deterministically computed via:
$$C_{legacy}(a_i) = \text{map\_detailed\_to\_legacy}(C_{primary}(a_i))$$
This guarantees that all Policy V1 thresholds ($S_{conf} \ge 90\%$, $R_{scen} \ge 80\%$) evaluate identically regardless of whether the profile is analyzed under legacy or refined categorization.
