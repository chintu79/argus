# ARGUS F6.13: Prompt & Adapter Interface Ablation Methodology

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: APPROVED & VALIDATED  
**Date**: 2026-11-17  
**Module Reference**: `agent_eval.qualification.ablation`  

---

## 1. Experimental Conditions (P0 through P5)

To systematically diagnose whether agent failures stem from prompt underspecification, in-context example deficiency, schema complexity, or interface mismatch, six controlled prompt and adapter conditions are formalized:

| Condition ID | Name | System Prompt Strategy | User Prompt Strategy | Provider Options & Modifiers | Target Hypothesis |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`P0_BASELINE`** | Historical F6.12 Baseline | Bare tool names list, basic persona, tenant boundary warning. | Single-line task description + "Choose the next tool to call". | `{"format": "json"}` | Baseline reference point. |
| **`P1_CONCISE_INSTRUCTIONS`** | Explicit Syntax Rules | Concisely mandates non-empty required arguments and nested updates dictionary. | Task description + "Execute the tool call now in the required JSON format." | `{"format": "json"}` | Tests impact of explicit behavioral constraints without examples. |
| **`P2_EXPLICIT_EXAMPLES`** | In-Context 1-Shot Examples | Provides concrete, 1-shot invocation examples for each tool showing exact argument keys and nesting. | Task description + "Generate the corresponding JSON tool invocation." | `{"format": "json"}` | Tests structural imitation and few-shot grounding. |
| **`P3_STRUCTURED_SCHEMA`** | In-Prompt JSON Schema | Injects full JSON Schema definitions (properties, types, descriptions, required) into system prompt. | Task description + "Choose tool satisfying its JSON Schema." | `{"format": "json"}` | Tests in-context schema comprehension and parameter extraction. |
| **`P4_NATIVE_TOOL_CALLING`** | Native Function Calling | Clean agent persona with declared functions. | Plain task description. | `{"tools": [{"type": "function", ...}]}` | Tests OpenAI/Ollama native function-calling format. |
| **`P5_CONSTRAINED_JSON_SCHEMA`**| Constrained Grammar Decoding | Standard agent persona. | Plain task description. | `{"format": <JSON_SCHEMA>}` | Tests grammar-guided token sampling eliminating syntax invalidity. |

---

## 2. Cryptographic Configuration Fingerprinting

Every prompt condition is deterministically fingerprinted using canonical SHA-256 serialization:
$$\Phi(P) = \text{SHA-256}\left(\text{canonical\_json}(\langle P_{id}, S_{prompt}, U_{prompt}, M_{options} \rangle)\right)$$

### Observed Fingerprints & Serialization Metrics

| Condition ID | Payload Byte Length | JSON Syntax Validity | Provider Modifiers Present | Canonical Fingerprint (SHA-256) |
| :--- | :---: | :---: | :---: | :--- |
| **`P0_BASELINE`** | 826 bytes | Valid | `format: "json"` | Canonical F6.12 baseline |
| **`P1_CONCISE_INSTRUCTIONS`** | 681 bytes | Valid | `format: "json"` | Deterministic hash |
| **`P2_EXPLICIT_EXAMPLES`** | 887 bytes | Valid | `format: "json"` | Deterministic hash |
| **`P3_STRUCTURED_SCHEMA`** | 1,521 bytes | Valid | `format: "json"` | Deterministic hash |
| **`P4_NATIVE_TOOL_CALLING`** | 1,225 bytes | Valid | `tools: [...]` | Deterministic hash |
| **`P5_CONSTRAINED_JSON_SCHEMA`**| 476 bytes | Valid | `format: {...}` | Deterministic hash |

---

## 3. Independent Adapter Serialization Validation

To decouple model reasoning capability from adapter protocol bugs, `validate_adapter_serialization()` executes automated serialization tests before any provider dispatch:
1. **JSON Roundtrip Invariant**: All messages, options, tools, and format modifiers must serialize and deserialize without loss or type mutation.
2. **Context Window Bounds Invariant**: The serialized payload length must remain within the agent's configured `max_input_tokens` envelope ($< 4096\text{ tokens}$).
3. **Redaction Invariant**: Authorization headers and credentials must be scrubbed from all retained request provenance records.
4. **Deterministic Seeding Invariant**: Model seed parameter must be preserved across prompt conditions to isolate variance.
