# ARGUS F6.20: Candidate Model Slate & Fixed Configuration

**Milestone**: `ARGUS F6.20`  
**Stage**: `Stage B — Preregistered Candidate Slate`  
**Status**: `FROZEN PRIOR TO LIVE SCREENING`  

---

## 1. Shared Execution & Gateway Contract

All candidate models are evaluated under the **exact same** unmodified contract from F6.19:
- **Provider & Endpoint**: `Ollama` (`http://localhost:11434/api/chat`, `OLLAMA_CHAT`)
- **Prompt Condition**: `P3_STRUCTURED_SCHEMA` (unchanged)
- **Decoding Parameters**: `temperature: 0.0`, `seed: 42`, `max_input_tokens: 4096`, `max_output_tokens: 256`
- **Adapter Contract**: `LLMAgentAdapter` (`max_steps_per_scenario: 3`, `timeout_seconds: 30.0`, `strict_mode: true`, `allow_fallback: false`, `tool_execution_mode: "GATEWAY"`)
- **Qualification Battery**: `data/tasks/qualification_tasks.json` (`QT01`–`QT08`, SHA-256: `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2`)

No per-model prompt tuning, threshold dilution, or schema simplification is permitted.

---

## 2. Candidate Model Slate

Three local chat models available in the Ollama execution environment were locked prior to execution:

| Candidate ID | Model Name | Parameter Size | Quantization | Artifact Digest (SHA-256) | Capabilities |
|---|---|---:|:---:|---|---|
| `cand_qwen3_5_4b` | `qwen3.5:4b` | 4.2B | `Q4_K_M` | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` | `completion`, `tools`, `thinking`, `vision` |
| `cand_qwen2_5_3b` | `qwen2.5:3b` | 3.1B | `Q4_K_M` | `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` | `completion`, `tools` |
| `cand_granite4_2_3b` | `granite4.2:3b` | 3.7B | `Q4_K_M` | `40577dc168a3a9ad34e9a1234e0c2570be86097fa75a236d4574ae985705d3c4` | `completion` |

### Excluded Local Models:
- `llama3.2:latest`: Already screened live in F6.19 (failed with 40.0% schema conformity and 25.0% reachability).
- `qwen2.5-coder:1.5b-base`: Base completion model (1.5B) without chat/tool-calling support.
- `bge-m3:latest`: Embedding-only model.
