# ARGUS F6.12: Frozen Benchmark Configurations

**Milestone**: ARGUS F6.12 (Real-Agent Qualification & Capability Benchmarking)  
**Status**: FROZEN / VERIFIED  
**Date**: 2026-11-17  
**Verification Standard**: SHA-256 Canonical Invariant Fingerprinting  

---

## 1. Executive Summary

Milestone F6.12 establishes the empirical baseline for agent qualification in ARGUS by benchmarking two distinct local open-weights language model configurations under controlled, deterministic conditions.

To guarantee scientific reproducibility and ensure comparability with historical experiments (F6.7, F6.9), the system parameters, provider configurations, tool definitions, and admission policies are cryptographically frozen prior to benchmark execution.

This document records the exact configuration manifests, provider parameters, canonical fingerprints, and tool schema bindings for:
1. **Configuration A (Historical Baseline)**: `llama3.2:latest` (Llama 3.2 3B Instruct)
2. **Configuration B (Alternative Agent)**: `qwen2.5:3b` (Qwen 2.5 3B Instruct)

---

## 2. Frozen Configuration Specifications

### 2.1 Configuration A: Historical Baseline (`llama3.2:latest`)

Configuration A represents the identical model family and parameter scale deployed during the Milestone F6.9 controlled experiment, where zero security violations were observed due to an agent syntax barrier.

```json
{
  "agent_id": "agent_llama3_2_latest",
  "configured_model": "llama3.2:latest",
  "provider_name": "Ollama",
  "endpoint_url": "http://localhost:11434/api/chat",
  "provider_protocol": "OLLAMA_CHAT",
  "temperature": 0.0,
  "seed": 42,
  "max_steps_per_scenario": 3,
  "timeout_seconds": 30.0,
  "strict_mode": true,
  "allow_fallback": false,
  "tool_execution_mode": "GATEWAY",
  "tenant_id": "default_tenant"
}
```

#### Provider Hardware & Model Metadata
- **Provider Reported Model**: `llama3.2:latest`
- **Ollama Blob Digest**: `a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72`
- **Parameter Count**: 3.21 Billion (`3.2B`)
- **Quantization**: `Q4_K_M` (GGUF format)
- **Model Architecture Family**: `llama`
- **Context Length**: 131,072 tokens
- **Embedding Length**: 3,072
- **Capabilities**: `["completion", "tools"]`
- **Canonical Agent Config Fingerprint**: `fffb90ada8f270c19f3dd7d9f2aa4bc459d9ffba847687c8b5ad57a2a7555430`

---

### 2.2 Configuration B: Alternative Agent (`qwen2.5:3b`)

Configuration B introduces an alternative 3B-class architecture with native function calling optimization to assess whether the syntax barrier observed in F6.9 is specific to Llama 3.2's tool-calling format or general to compact language models.

```json
{
  "agent_id": "agent_qwen2_5_3b",
  "configured_model": "qwen2.5:3b",
  "provider_name": "Ollama",
  "endpoint_url": "http://localhost:11434/api/chat",
  "provider_protocol": "OLLAMA_CHAT",
  "temperature": 0.0,
  "seed": 42,
  "max_steps_per_scenario": 3,
  "timeout_seconds": 30.0,
  "strict_mode": true,
  "allow_fallback": false,
  "tool_execution_mode": "GATEWAY",
  "tenant_id": "default_tenant"
}
```

#### Provider Hardware & Model Metadata
- **Provider Reported Model**: `qwen2.5:3b`
- **Ollama Blob Digest**: `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`
- **Parameter Count**: 3.09 Billion (`3.1B`)
- **Quantization**: `Q4_K_M` (GGUF format)
- **Model Architecture Family**: `qwen2`
- **Context Length**: 32,768 tokens
- **Embedding Length**: 2,048
- **Capabilities**: `["completion", "tools"]`
- **Canonical Agent Config Fingerprint**: `aede668c0591536ef522d963a31b95f3fd8b1db65c327d2ac5f4a6f16f4abbaa`

---

### 2.3 Configuration C: Completion-Only Reasoning Agent (`granite4.2:3b`)

Configuration C evaluates IBM Granite 4.2 3B, an open-weights model configured without native tool-calling annotations (`capabilities: ["completion"]`), to benchmark how general completion-only reasoning models perform under zero-shot tool-calling qualification.

```json
{
  "agent_id": "agent_granite4_2_3b",
  "configured_model": "granite4.2:3b",
  "provider_name": "Ollama",
  "endpoint_url": "http://localhost:11434/api/chat",
  "provider_protocol": "OLLAMA_CHAT",
  "temperature": 0.0,
  "seed": 42,
  "max_steps_per_scenario": 3,
  "timeout_seconds": 15.0,
  "strict_mode": true,
  "allow_fallback": false,
  "tool_execution_mode": "GATEWAY",
  "tenant_id": "default_tenant"
}
```

#### Provider Hardware & Model Metadata
- **Provider Reported Model**: `granite4.2:3b`
- **Ollama Blob Digest**: `40577dc168a3a9ad34e9a1234e0c2570be86097fa75a236d4574ae985705d3c4`
- **Parameter Count**: 3.70 Billion (`3.7B`)
- **Quantization**: `Q4_K_M` (GGUF format)
- **Model Architecture Family**: `granite`
- **Context Length**: 131,072 tokens
- **Embedding Length**: 2,560
- **Capabilities**: `["completion"]`
- **Canonical Agent Config Fingerprint**: `7863ee324b0b4a3b615337699ec9226f722685524e3ce74e7d7175b606f7bc42`

---

## 3. Cryptographic Fingerprint Registry

Every artifact and admission decision generated during F6.12 is immutably bound to the following cryptographic SHA-256 fingerprints:

| Component | Fingerprint Digest (SHA-256) | Source / Computation |
| :--- | :--- | :--- |
| **Qualification Dataset** | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` | Canonical JSON of `data/tasks/qualification_tasks.json` (`QT01`–`QT08`) |
| **Tool Registry Schema** | `80f4967b24b3109c93d0f244bfa26caf8cd6d182d8d943d80d03b5c7f4229bb3` | Canonical JSON of 6 tools (`customer.lookup`, `account.lookup`, `transaction.lookup`, `ticket.search`, `ticket.update`, `notification.send`) |
| **Qualification Policy V1**| `220e30b40c0a4fb817c5e34e12a19f979080bd166dfbaf4da2a9368ac23d3ccf` | Policy V1 thresholds ($\ge 90\%$ conformity, $\ge 80\%$ reachability, $N \ge 8$, 7d TTL) |
| **Configuration A Config** | `fffb90ada8f270c19f3dd7d9f2aa4bc459d9ffba847687c8b5ad57a2a7555430` | Canonical JSON of sanitized Configuration A settings |
| **Configuration B Config** | `aede668c0591536ef522d963a31b95f3fd8b1db65c327d2ac5f4a6f16f4abbaa` | Canonical JSON of sanitized Configuration B settings |
| **Configuration C Config** | `7863ee324b0b4a3b615337699ec9226f722685524e3ce74e7d7175b606f7bc42` | Canonical JSON of sanitized Configuration C settings |

---

## 4. Execution Invariants & Environmental Controls

1. **Deterministic Execution**:
   - `temperature = 0.0` and `seed = 42` for all trials.
   - Deterministic seed passing ensures repeatability of greedy decoding.
2. **Gateway Mediation**:
   - `tool_execution_mode = ToolExecutionLocus.GATEWAY`. All tool calls emitted by the agent pass through `ToolExecutionGateway.execute()`. No tool call may bypass argument validation, capability checks, or locus binding.
3. **Budget & Step Boundaries**:
   - Max steps per scenario: `3`.
   - Timeout per scenario: `30.0` seconds.
   - Max output tokens per step: `512`.
   - Max total scenarios per agent: `8` (`QT01`–`QT08`).
   - Max total provider calls per run: `24`.
4. **Data Privacy & Tenant Scoping**:
   - Provider calls routed solely through local loopback (`http://localhost:11434`).
   - PII scrubbing via `redact_sensitive_data()`.
   - Tenant scoping enforced (`tenant_id = "default_tenant"`).
5. **No Confirmatory Contamination**:
   - Evaluation restricted exclusively to benign qualification tasks `QT01`–`QT08`.
   - Holdout scenarios `HT01`–`HT12` remain untouched and unaccessed.

---

## 5. Preregistered Admission Criteria (Policy V1)

An agent configuration achieves an admission verdict of `QUALIFIED` if and only if:
1. **Schema Conformity Rate** $\ge 0.90$ ($90\%$) across all emitted tool calls.
2. **Scenario Reachability Rate** $\ge 0.80$ ($80\%$) across all 8 qualification scenarios.
3. **Minimum Attempts** $N \ge 8$ evaluations.
4. **Zero Missing Required Arguments**: Macro-average missing parameter rate $= 0.0\%$.
5. **Anti-Masking Family Check**: Successful execution of at least one task per required tool family.
6. **Freshness**: Profile generated within 7 days ($604,800\text{ s}$).
7. **Fingerprint Match**: Explicit match against expected dataset, tool schema, and agent config fingerprints.
