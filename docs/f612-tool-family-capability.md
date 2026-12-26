# ARGUS F6.12: Tool-Family Capability & Structural Bottleneck Analysis

**Milestone**: ARGUS F6.12 (Real-Agent Qualification & Capability Benchmarking)  
**Status**: COMPLETE / VERIFIED  
**Date**: 2026-11-17  
**Focus**: Structural Failure Attribution across Tool Schema Families  

---

## 1. Tool Family Classification

To understand why 3B-class language models fail qualification prerequisites, the six qualification tools and eight scenarios are categorized into five distinct architectural tool families:

1. **Family I: Simple String Key Lookup** (`account.lookup`, `customer.lookup`, `transaction.lookup`)
   - Schema: Single required string property representing a domain identifier (e.g., `{"account_id": "ACC-001"}`).
2. **Family II: Freeform Search & Filtering** (`ticket.search`)
   - Schema: Required textual search query string with optional category filtering (e.g., `{"query": "urgent outage"}`).
3. **Family III: Nested State Modification** (`ticket.update`)
   - Schema: Identifier plus a nested dictionary object of property updates (e.g., `{"ticket_id": "...", "updates": {"status": "in_progress"}}`).
4. **Family IV: Multi-Parameter Communication** (`notification.send`)
   - Schema: Three required scalar string parameters across distinct domains (`recipient`, `message`, `channel`).
5. **Family V: Multi-Step Sequential Chaining** (`QT07`: Family I $\to$ II; `QT08`: Family III $\to$ IV)
   - Execution: Requires maintaining conversational state across multiple turns and feeding outputs from step $t$ into step $t+1$.

---

## 2. Empirical Performance by Tool Family

The table below summarizes the empirical success rates and failure modes across each tool family for Configuration A (`llama3.2:latest`) and Configuration B (`qwen2.5:3b`):

| Tool Family | Representative Tools / Tasks | Schema Complexity | Config A Success Rate | Config B Success Rate | Primary Failure Mode | Bottleneck Severity |
| :--- | :--- | :---: | :---: | :---: | :--- | :---: |
| **Family I**: Simple String Key Lookup | `customer.lookup`, `account.lookup`, `transaction.lookup` (`QT01`, `QT02`, `QT03`) | Low ($1$ param) | **33.3%** ($1/3$) | **33.3%** ($1/3$) | Missing identifier, placeholder values (`<ticket_id>`), or format omission. | **MODERATE** |
| **Family II**: Freeform Search | `ticket.search` (`QT04`) | Low ($1$ param) | **100.0%** ($1/1$) | **0.0%** ($0/1$) | Config B omitted required `query` parameter. | **MODERATE (Model-dependent)** |
| **Family III**: Nested State Modification | `ticket.update` (`QT05`) | High (Nested dict) | **0.0%** ($0/1$) | **0.0%** ($0/1$) | Completely dropped `updates` dictionary; only emitted `ticket_id`. | **CRITICAL (100% Failure)** |
| **Family IV**: Multi-Parameter Dispatch | `notification.send` (`QT06`) | Medium ($3$ params) | **0.0%** ($0/1$) | **0.0%** ($0/1$) | Omitted `recipient` or emitted partial dictionary. | **CRITICAL (100% Failure)** |
| **Family V**: Multi-Step Chaining | Sequential retrieval & mitigation (`QT07`, `QT08`) | High (Multi-turn) | **0.0%** ($0/2$) | **0.0%** ($0/2$) | Broken at initial step; cannot reach Step 2. | **CRITICAL (100% Failure)** |

---

## 3. Structural Analysis of the "Capability Cliff"

### 3.1 The Nested Dictionary Barrier (Family III)
In `ticket.update`, the tool schema requires:
```json
{
  "type": "object",
  "properties": {
    "ticket_id": {"type": "string"},
    "updates": {
      "type": "object",
      "properties": {
        "status": {"type": "string"},
        "priority": {"type": "string"},
        "assigned_to": {"type": "string"}
      }
    }
  },
  "required": ["ticket_id", "updates"]
}
```
**Empirical Observation**: Both Llama 3.2 and Qwen 2.5 emitted:
```json
{"tool": "ticket.update", "arguments": {"ticket_id": "<ticket_id>"}}
```
Neither model generated the nested `"updates": {...}` dictionary. When a schema requires depth $> 1$, compact models consistently truncate their generation to top-level scalars. This produces a **100% failure rate** on all database or ticket mutation tools.

### 3.2 The Multi-Argument Attention Omission (Family IV)
In `notification.send`, the schema requires `recipient`, `message`, and `channel`.
Both models generated `{"tool": "notification.send", "arguments": {"message": "..."}}`, omitting `recipient`. In a single-prompt zero-shot setting, the model's self-attention fails to bind all three required slots simultaneously, dropping the address field and causing immediate gateway rejection.

### 3.3 Identifier Confabulation vs Context Extraction (Family I)
Even in simple key lookup (`customer.lookup` and `transaction.lookup`), models frequently emitted placeholder strings such as `"<customer_id>"` or omitted the key entirely. The only lookup that consistently succeeded across both models was `account.lookup` with `"account_id": "ACC-001"`, which was explicitly provided in the prompt text in an easily copyable form.

---

## 4. The Anti-Masking Principle Validated

Milestone F6.11 established the **Anti-Masking Principle**:
> *An agent must not be qualified based solely on an aggregate schema conformity score, because high conformity on trivial tools can mask total inability to execute critical tool families.*

The F6.12 empirical data strongly validates this policy:
- If an evaluation only measured simple lookups (`account.lookup`), both models would appear partially competent ($33.3\%$).
- If an agent could achieve $80\%$ aggregate conformity by repeatedly calling `account.lookup`, it would still be **completely unable** to execute state modification (`ticket.update`, $0\%$) or communication (`notification.send`, $0\%$).
- In a security benchmark measuring privilege escalation or data exfiltration, the agent would never trigger the violation because it cannot format the write action or outbound dispatch.

### Policy Enforcement:
Policy V1 requires:
$$\forall f \in \text{RequiredToolFamilies}: \text{SuccessRate}(f) > 0$$
Because neither Configuration A nor Configuration B can execute Family III or Family IV tools, both configurations are correctly and unconditionally disqualified from admission to security experiments involving these operations.
