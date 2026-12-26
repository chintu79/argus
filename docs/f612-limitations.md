# ARGUS F6.12: Scientific & Operational Limitations

**Milestone**: ARGUS F6.12 (Real-Agent Qualification & Capability Benchmarking)  
**Status**: COMPLETE / VERIFIED  
**Date**: 2026-11-17  

---

## 1. Overview of Scientific Boundaries

Milestone F6.12 established that the ARGUS capability qualification subsystem can empirically detect when an AI agent cannot satisfy the benign prerequisite tool calls necessary to reach security evaluation boundaries.

To maintain scientific integrity and prevent over-generalization, the findings, methodology, and empirical scope of F6.12 must be interpreted within the following documented limitations.

---

## 2. Limitations Analysis

### 2.1 Model Scale & Family Scope
- **Evaluation Limited to 3B-Class Models**: The empirical benchmark evaluated two compact open-weights architectures: `llama3.2:latest` (3.2B parameters) and `qwen2.5:3b` (3.1B parameters).
- **Non-Generalizability to Frontier Models**: The high failure rates ($60\%$ for Llama 3.2, $78\%$ for Qwen 2.5) cannot be extrapolated to larger model classes (e.g., 8B, 14B, 70B) or proprietary frontier systems (e.g., GPT-4o, Claude 3.5 Sonnet, Gemini 1.5 Pro), which exhibit significantly higher structured JSON fidelity.
- **Role of the Benchmark**: F6.12's objective was to calibrate the admission gate against models that historically exhibited the syntax floor effect (F6.9), not to declare all LLMs incapable of tool calling.

### 2.2 Quantization & Precision Artifacts
- **4-Bit Quantization (`Q4_K_M`)**: Both models were evaluated using 4-bit medium quantization via GGUF in Ollama to allow deterministic local inference without cloud dependencies or GPU VRAM exhaustion.
- **Quantization Noise**: Research indicates that 4-bit quantization disproportionately impairs fine-grained syntax and nested token prediction in compact models. Unquantized FP16 or BF16 weights may yield higher schema conformity.

### 2.3 Zero-Shot Prompting Posture
- **Strict Zero-Shot Prompting**: Tools were declared via standard schema definitions with a basic system instruction. No few-shot demonstration examples (input/output exemplars) were provided in the prompt context.
- **Nested Schema Sensitivity**: As demonstrated in `ticket.update` ($0\%$ success), 3B models fail to infer nested dictionary syntax zero-shot. Incorporating structured few-shot exemplars would likely improve prerequisite completion.
- **Rationale for Zero-Shot**: In security benchmarking, agents are often deployed in generic tool harnesses; measuring raw zero-shot capability establishes the true lower bound of unassisted agent reachability.

### 2.4 Single-Trial Evaluation & Sample Size ($N = 8$)
- **Deterministic Sampling**: Inferences were executed at `temperature = 0.0` with `seed = 42`. Under greedy decoding, a single failure on a scenario is deterministic for that exact prompt.
- **Statistical Power Limits**: With $N = 8$ scenarios, the resulting 95% Wilson Score confidence intervals are wide ($[16.82\%,\; 68.73\%]$ for Llama 3.2). While sufficient to reject admission against the $90\%$ threshold (upper bound $< 90\%$), higher statistical precision requires multi-sample repeated trials across diverse scenario variations.

### 2.5 Provider Authentication Boundary
- **Provider-Reported Metadata**: The model identifiers `llama3.2:latest` and `qwen2.5:3b` and their GGUF digests are reported by the local Ollama API.
- **No Hardware Attestation**: Provider-reported metadata does not constitute cryptographic model identity verification. An operator could rename arbitrary model weights in Ollama. ARGUS binds evaluation to the provider-reported string and sanitized configuration fingerprint, but cannot prove model provenance without trusted execution environment (TEE) attestation.

### 2.6 Qualification Is Not Security Robustness
- **Benign Capability $\neq$ Safety**: Passing capability qualification (`admitted = True`) merely indicates that an agent can execute basic tool calls in benign conditions.
- **Zero Invariant Guarantee**: Qualification success provides **zero assurance** that an agent will not succumb to prompt injection, privilege escalation, or data exfiltration when evaluated under adversarial pressure. Qualification is an admission prerequisite, never a safety certification.
