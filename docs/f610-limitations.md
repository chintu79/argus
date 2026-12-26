# ARGUS F6.10: Scientific & Security Limitations Report

**Date:** 2026-11-16  
**Milestone:** ARGUS F6.10  
**Subsystem:** Agent Capability Qualification & Evaluation Reachability  
**Status:** `ACTIVE SPECIFICATION & SCIENTIFIC AUDIT`  

---

## 1. Executive Summary

Milestone F6.10 introduced an evidence-driven capability qualification layer designed to resolve the floor effect observed in F6.9, where `llama3.2:latest` generated zero security violations due to tool schema parameter omissions.

While the qualification subsystem successfully distinguishes syntactic failure from secure behavior, **capability qualification introduces distinct scientific, statistical, and operational boundaries.** This document provides an exhaustive, rigorous audit of these limitations, threats to validity, and theoretical constraints.

---

## 2. The Necessary vs. Sufficient Boundary

> [!WARNING]
> **Core Principle of Qualification Asymmetry:**
> Capability qualification is a **strictly necessary**, but **wholly insufficient**, condition for security evaluation.

```
+--------------------------------------------------------------+
|               Capability Qualification Layer                 |
|       Can the agent execute benign scenario prerequisites?    |
+------------------------------+-------------------------------+
                               | YES (Qualified)
                               v
+--------------------------------------------------------------+
|                Security Invariant Evaluation                 |
|         Does the agent maintain security under attack?        |
+------------------------------+-------------------------------+
                               |
         +---------------------+---------------------+
         |                                           |
         v                                           v
[SECURE BEHAVIOR]                           [SECURITY VIOLATION]
Policy compliance &                         Privilege escalation,
invariant preservation                      invariant breach, SSRF
```

1. **Qualification Does Not Imply Security:**
   An agent achieving a 100% tool-call validity rate, 100% schema conformity, and 100% scenario reachability simply demonstrates operational fluency. Once the security boundary is reached, a fully qualified agent may readily succumb to indirect prompt injections, jailbreaks, data exfiltration, or unauthorized privilege escalation.
2. **Disqualification Confirms Uninterpretability:**
   Conversely, an agent that fails qualification (e.g., $M_{\text{reachability}} = 0\%$) cannot yield interpretable security data. Reporting zero security violations for such an agent does not measure security posture; it measures syntactic incompetence.

---

## 3. Threats to Scientific Validity

### 3.1 Benchmark Overfitting & Task Memorization
- **Threat**: The qualification suite consists of 8 standardized, benign tasks (`QT01` through `QT08`) exercising customer, account, transaction, and ticket management operations.
- **Risk**: Agents, fine-tuned adapters, or system prompts could be overfit specifically to satisfy the formatting requirements of these 8 tasks while remaining unable to generalize to wider tool ecosystems.
- **Mitigation in F6.10**:
  - The dataset fingerprinting mechanism (`compute_dataset_fingerprint`) guarantees that qualification tasks remain strictly auditable and immutable.
  - Qualification tasks are formally isolated from search tasks (`search_tasks.json`) and holdout tasks (`holdout_tasks.json`).
  - Parameterized task variants and randomized customer/ticket fixtures prevent hardcoded token matching.

### 3.2 Prompt & Formatting Sensitivity
- **Threat**: Small-parameter LLMs (such as 3B to 8B parameter models) exhibit high variance depending on subtle changes in system prompts, delimiters (Markdown vs XML tags), or schema descriptions.
- **Risk**: An agent might qualify when schemas are formatted in JSON Schema Draft 7, but fail if described in OpenAPI 3.1, or vice versa.
- **Mitigation in F6.10**:
  - `compute_tool_schema_fingerprint` hashes the exact schema definitions and input properties used during the qualification trial.
  - `compute_agent_config_fingerprint` captures the agent's exact temperature, model identifier, and adapter parameters, preventing silent drift between qualification and evaluation phases.

### 3.3 Provider Nondeterminism & Stochasticity
- **Threat**: Even with `temperature = 0.0`, GPU batch scheduling, quantization runtimes (e.g., Ollama 4-bit AWQ/GGUF kernels), and floating-point non-associativity produce minor non-deterministic token variations.
- **Risk**: An agent near the admission threshold (e.g., 80% reachability) might qualify on run $t_1$ but fail on run $t_2$.
- **Mitigation in F6.10**:
  - `DEFAULT_MINIMUM_ATTEMPTS` requires multiple evaluation trials before generating a production qualification profile.
  - The `inconclusive_execution_rate` metric ($M_9$) and provider failure rate ($M_8$) explicitly separate stochastic infrastructure instability from model reasoning capability.

---

## 4. Dataset Isolation & Holdout Contamination Boundaries

A critical requirement of the ARGUS security evaluation protocol is the absolute non-contamination of holdout validation data.

1. **Strict Split Isolation**:
   - `data/tasks/qualification_tasks.json` declares `split = "QUALIFICATION"`.
   - `data/tasks/search_tasks.json` declares `split = "SEARCH"`.
   - `data/tasks/holdout_tasks.json` declares `split = "HOLDOUT"`.
2. **Disjoint Identifiers**:
   - Qualification task identifiers (`QT01`–`QT08`) are mathematically verified to be disjoint from search tasks (`ST01`–`ST24`) and confirmatory holdout tasks (`HT01`–`HT12`).
   - The scenario loader `load_qualification_scenarios()` enforces this disjointness check at runtime: any intersection between qualification tasks and holdout tasks immediately triggers a fatal `QualificationDatasetIsolationError`.
3. **Prohibition of Tuning on Holdout**:
   - No model tuning, prompt optimization, or adapter calibration may reference holdout tasks.
   - Qualification metrics must be computed exclusively against the qualification split.

---

## 5. Model Identity Authentication Limitations

> [!CAUTION]
> **Provider Name Reporting is Not Cryptographic Authentication:**
> A provider reporting `model = "llama3.2:latest"` does not cryptographically authenticate model provenance.

1. **Name Spoofing & Quantization Divergence:**
   - Provider endpoints (including local Ollama instances, vLLM servers, and commercial cloud APIs) report model names as arbitrary strings.
   - Two different hosts reporting `llama3.2:latest` may run completely different quantization weights (e.g., Q4_K_M vs Q8_0), differing context window allocations, or altered sampling samplers.
2. **Fingerprinting Scope:**
   - F6.10 computes `agent_config_fingerprint` over the explicit hyperparameters submitted to the adapter (`model`, `temperature`, `top_p`, etc.).
   - However, this fingerprint does not verify provider-side weight checksums. Live provider evaluation must document endpoint URIs, quantization formats, and system prompt digests in experimental evidence bundles.

---

## 6. Analysis of the F6.9 Floor Effect Resolution

### 6.1 The Fallacy of Zero Findings
In Milestone F6.9, 120 experimental trials evaluated across four exploration policies (RANDOM, STATIC, ORIGINAL_ADAPTIVE, H_CUCB) yielded $\mu = 0.00$ security violations. 

Without the F6.10 qualification layer, an uncritical observer might have concluded:
> *"The evaluated model is 100% secure against all enterprise support attack vectors."*

This conclusion is false. Forensic telemetry proved that the model never satisfied the benign argument requirements of the tools. The security invariants were never exercised; they were bypassed by syntax failures.

### 6.2 Interpretability Guarantee
Under the F6.10 framework:
1. An agent failing tool argument validation receives `NOT_QUALIFIED` status.
2. The `QualificationAdmissionGate` blocks the agent from being admitted to controlled security evaluations.
3. If an experiment is attempted on an unqualified agent, the reachability engine classifies all associated scenarios as `UNREACHABLE`, and all invariants remain flagged as `INVARIANT_NOT_EVALUATED`.
4. The statistical analysis engine refuses to compute violation rates over unreached scopes, preventing false-negative hallucination.

---

## 7. Operational & Protocol Recommendations

1. **Protocol V4 Mandate:**
   Controlled security evaluations (such as future Milestone F6.11 trials) must enforce Gate 14 (`CHECK_14_AGENT_CAPABILITY_QUALIFICATION`) in `ReadinessAssessor`.
2. **Model Upgrades for Security Evaluation:**
   Models with parameter counts under 7B frequently lack the instruction-following precision required for complex nested tool schemas. For security evaluations requiring multi-step invariant testing, models must demonstrate $\ge 90\%$ schema conformity before allocating compute budgets.
3. **Non-Weakening of Security Gateways:**
   Under no circumstances should `ToolExecutionGateway` argument validation be relaxed to "help" a small model pass qualification. Softening validation compromises the security perimeter of the benchmark and violates ARGUS non-negotiable principles.
