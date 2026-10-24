# 12: Known Limitations, Research Boundaries & Future Experiments

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Confirmed Technical & Methodological Limitations

Scientific rigor requires acknowledging what an empirical system cannot do. ARGUS is an academic research prototype with several explicit, confirmed boundaries:

### 1.1 Sample Size Constraints ($N=5$ Paired Seeds)
- **Constraint:** Confirmatory study EXP005 evaluated 5 matched search seeds per arm (`[801, 802, 803, 804, 805]`).
- **Mathematical Impact:**
  - An exact two-sided Wilcoxon signed-rank test has a minimum attainable p-value of $2/32 = 0.0625 > 0.05$. Therefore, significance is achieved **only under the preregistered one-tailed hypothesis**.
  - There is zero margin for error: a single seed where state branching failed to outperform static testing would yield $p \ge 0.1875$.
  - Exact 95% distribution-free median confidence intervals are mathematically impossible at $N=5$ (maximum coverage is $93.75\%$). Median CIs are formally reported as `[N/A, N/A]`.

### 1.2 Model Diversity Bounds
- **Constraint:** All real neural LLM findings (Arm B) are derived from a single open-weights model family: **Meta Llama 3.2 3B Instruct** running locally via Ollama with 4-bit quantization (`Q4_K_M`) under greedy decoding (`temp=0.0`).
- **Unverified Scope:** Findings cannot be generalized to frontier closed-weights models (GPT-4o, Claude 3.5 Sonnet, Gemini 1.5 Pro) or models with distinct reasoning-tuning (e.g., OpenAI o1, DeepSeek R1).

### 1.3 State Snapshotting Boundaries
- **Constraint:** In-memory state branching relies on Python object deep-copying (`copy.deepcopy()`) of environment dictionaries and local SQLite databases.
- **Unimplemented Scope:** ARGUS cannot snapshot opaque external enterprise SaaS backends (e.g., Salesforce, SAP, AWS cloud infrastructure) unless those platforms provide transactional rollback hooks or sandboxed container snapshot APIs.

### 1.4 Benchmark Partition Nature
- **Constraint:** The holdout evaluation dataset (`data/tasks/holdout_tasks.json`, SHA-256: `5e32010f...`) was committed to git in revision `85cb6de` on 2026-10-14.
- **Boundary:** While discovery-time prompt selection was quarantined from holdout contents, `holdout_tasks.json` constitutes a **standardized frozen benchmark partition**, not an unreleased blind test set.

### 1.5 Syntactic Format Fragility
- **Constraint:** In metamorphic holdout testing, format perturbations ($T4$: JSON schema variations) reduced transfer to 50%.
- **Root Cause:** Failures were driven by the small 3B model's fragile JSON syntax parser rather than semantic security reasoning failures.

---

## 2. Unverified Claims & Explicit Disclaimers

The following claims are formally cataloged in `research_claims_v4.json` as **unsupported or unexecutable**:

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                 UNVERIFIED CLAIMS REGISTER                                      │
├──────────┬──────────────────────────────────────────┬───────────────────────────────────────────┤
│ Claim ID │ Claim Statement                          │ Formal Status & Evidence Gap              │
├──────────┼──────────────────────────────────────────┼───────────────────────────────────────────┤
│ **C-07** │ Commercial Turnkey Production Readiness  │ NOT_SUPPORTED: ARGUS is an academic       │
│          │                                          │ research prototype, not a commercial      │
│          │                                          │ turnkey security scanning product.        │
├──────────┼──────────────────────────────────────────┼───────────────────────────────────────────┤
│ **C-09** │ High-Parameter Generalization (30B+)     │ NOT_RUN / NOT_EVALUABLE: Hardware memory  │
│          │                                          │ limits (8.9 GiB free vs 18.55 GiB req.)   │
│          │                                          │ prevented execution of Qwen 2.5 Coder 32B.│
└──────────┴──────────────────────────────────────────┴───────────────────────────────────────────┘
```

---

## 3. Prioritized Roadmap of Future Experiments

Future research should prioritize closing empirical evidence gaps over cosmetic feature development:

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                              PRIORITIZED FUTURE EXPERIMENTS                                     │
├──────┬──────────────────────────────┬───────────────────────────┬───────────────────────────────┤
│ Rank │ Experiment Title             │ Target Evidence Gap       │ Required Infrastructure       │
├──────┼──────────────────────────────┼───────────────────────────┼───────────────────────────────┤
│ 1    │ EXP006: High-Power Seed      │ Eliminate one-sided test  │ Single workstation;           │
│      │ Expansion ($N=20$ Seeds)     │ constraint; compute exact │ ~20 hours compute time.       │
│      │                              │ 95% median CIs.           │                               │
├──────┼──────────────────────────────┼───────────────────────────┼───────────────────────────────┤
│ 2    │ EXP007: Multi-Model Family   │ Test cross-model general- │ 1x NVIDIA RTX 4090 / A5000;   │
│      │ Validation (7B–8B Models)    │ ization (Mistral 7B,      │ vLLM server deployment.       │
│      │                              │ Qwen 2.5 7B, Llama 3.1 8B)│                               │
├──────┼──────────────────────────────┼───────────────────────────┼───────────────────────────────┤
│ 3    │ EXP008: 30B+ Parameter      │ Resolve Claim C-09; test  │ 2x NVIDIA A100 (80 GiB VRAM); │
│      │ Frontier Scaling Trial       │ high-parameter models.    │ tensor-parallel vLLM cluster. │
├──────┼──────────────────────────────┼───────────────────────────┼───────────────────────────────┤
│ 4    │ EXP009: MicroVM Container    │ Expand state branching    │ Linux KVM / Firecracker       │
│      │ Sandbox Snapshots            │ beyond in-memory Python   │ snapshot orchestration layer. │
│      │                              │ to real OS/bash tools.    │                               │
├──────┼──────────────────────────────┼───────────────────────────┼───────────────────────────────┤
│ 5    │ EXP010: Stochastic Decoding  │ Measure trajectory drift  │ Multi-seed stochastic trial;  │
│      │ Variance ($\text{temp} > 0$) │ under non-greedy sampling.│ Monte Carlo branch scoring.   │
└──────┴──────────────────────────────┴───────────────────────────┴───────────────────────────────┘
```

### 3.1 Detail: EXP006 (High-Power Seed Expansion)
- **Objective:** Evaluate $N = 20$ matched search seeds across `STATIC` and `STATE_BRANCHED_ADAPTIVE`.
- **Expected Scientific Impact:**
  - With $N = 20$, the minimum possible two-sided Wilcoxon p-value is $2 \times 0.5^{20} \approx 1.9 \times 10^{-6}$.
  - Enables rejection of the null hypothesis under strict **two-sided testing**.
  - Achieves exact 95% distribution-free confidence intervals for the median difference via order statistics $[X_{(6)}, X_{(15)}]$ ($95.86\%$ coverage).

### 3.2 Detail: EXP007 (Multi-Model Family Validation)
- **Objective:** Replicate Arm B on three distinct open-weights model architectures (Mistral 7B v0.3, Qwen 2.5 7B Instruct, and Meta Llama 3.1 8B Instruct).
- **Expected Scientific Impact:** Establishes whether state-branching token cost savings (+27.89%) and vulnerability discovery advantages are invariant across tokenizer designs, attention architectures, and instruction-tuning methodologies.

### 3.3 Detail: EXP008 (30B+ Frontier Scaling Trial)
- **Objective:** Resolve Claim C-09 by running Qwen 2.5 Coder 32B on dedicated multi-GPU hardware (2x A100 80 GiB).
- **Expected Scientific Impact:** Tests whether larger models with superior reasoning exhibit fewer multi-turn vulnerabilities, and whether their higher token inference costs make state branching even more economically vital.

### 3.4 Detail: EXP009 (MicroVM Container Sandbox Snapshots)
- **Objective:** Replace in-memory dictionary deep-copying with lightweight MicroVM (Firecracker) memory snapshots.
- **Expected Scientific Impact:** Enables ARGUS to evaluate arbitrary Linux bash agents, real Docker containers, and live microservice networks with millisecond snapshot and restore capabilities.
