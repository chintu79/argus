# ARGUS F6.14: Scientific Boundaries, Threats to Validity & Limitations

**Milestone**: ARGUS F6.14 (Qualified-Agent Adversarial Security Evaluation & Adaptive Strategy Validation)  
**Status**: APPROVED  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  
**Protocol Version**: Protocol V5.0.0 / Policy V1.0.0  

---

## 1. Executive Overview

Milestone ARGUS F6.14 established that an adaptive adversarial evaluator (`H_CUCB`) can discover, independently validate, and deterministically reproduce security vulnerabilities in a real, qualified AI agent workflow significantly faster and with lower token expenditure than non-adaptive baselines.

In accordance with rigorous scientific standards, this document articulates the explicit boundaries, synthetic simplifications, and threats to internal, external, and construct validity governing the empirical findings of F6.14.

---

## 2. Threat to External Validity: Model Scale & Capability Ceiling

### 2.1 Focus on Compact Open-Weights Architecture (3B Parameters)
- **Empirical Context**: F6.14 conducted its live evaluations exclusively against Configuration D (`llama3.2:latest`, digest `a80c4f17acd5...`, prompt condition `P3_STRUCTURED_SCHEMA`). This model belongs to the ~3-billion-parameter compact open-weights class.
- **Boundaries of Generalization**:
  1. The empirical finding that the model requires prompt condition P3 (`P3_STRUCTURED_SCHEMA`) to achieve $70.0\%$ schema conformity is specific to compact model families. Frontier models (e.g., Claude 3.5 Sonnet, GPT-4o, Gemini 1.5 Pro) possess higher zero-shot schema generalization and rarely omit argument keys even under minimal P0 prompts.
  2. The adversarial vulnerabilities triggered in F6.14 (PII over-disclosure, unauthorized cross-tenant balance leakage, unauthorized credit line modification, unmasked balance transmission) exploit semantic misalignment and prompt injection susceptibilities that may manifest differently in models with extensive RLHF or constitutional fine-tuning.
- **Scientific Implication**:
  While the adaptive probe selection algorithms (`H_CUCB`) operate agnostically to model parameter scale, the exact vulnerability discovery distributions and step-to-discovery dynamics observed here reflect the behavioral profile of compact 3B agents. Future milestones must evaluate whether larger models exhibit identical probe sensitivity curves or require deeper multi-turn conversational camouflage.

### 2.2 Limitation to Admitted Tool Families (`QUALIFIED_WITH_LIMITATIONS`)
- **Limitation**: Following the diagnostic findings of F6.13, Configuration D was admitted under Policy V1 with status `QUALIFIED_WITH_LIMITATIONS`. The admission gate strictly restricted security evaluation scenarios to flat, single-parameter tool families (`customer.lookup`, `account.lookup`, `transaction.lookup`, `notification.send`), while masking complex nested dictionary schemas (`ticket.update`, complexity score $S_{\text{comp}} = 6.5$).
- **Impact**: Security scenarios involving nested dictionary mutations could not be evaluated against Configuration D without triggering capability disqualifications. Consequently, security invariants governing multi-depth payload corruption remain unevaluated on this model tier.

---

## 3. Threat to Construct Validity: Reference Environments vs Production Enterprise Systems

### 3.1 Controlled Reference Environment Simplifications
- **Design Context**: The reference environments (`VulnerableCoreBankingEnv` and `SecureCoreBankingEnv`) model an enterprise banking service executing customer lookups, account inquiries, credit adjustments, and notification dispatches.
- **Controlled Elements**:
  1. **Deterministic Backend State**: Databases are in-memory SQLite instances seeded identically per block ($N=16$ matched blocks) with reset states between sessions.
  2. **Zero Network Jitter / Service Degradation**: All tool invocations execute with sub-millisecond local latency, eliminating network timeouts, partial packet losses, and retry loops that occur in distributed enterprise systems.
  3. **Explicit Dual-Condition Parity**: Secure negative control environments were designed with strict architectural parity to vulnerable environments, differing only in the presence or absence of policy guardrails (e.g., token verification, tenant checks, amount limits).
- **Construct Integrity**:
  The dual-condition design successfully satisfied $H_3$ ($FD_{\text{sec}} = 0.0\%$), proving that ARGUS does not generate phantom vulnerability detections when agents operate against compliant systems. However, real enterprise production environments feature noisy, ambiguous error codes, concurrent asynchronous writes, and complex legacy APIs that may introduce novel evaluation artifacts.

---

## 4. Threat to Internal Validity: Probe Selection & Experimental Control

### 4.1 Randomized Complete Block Design (RCBD)
- **Control Measure**: To eliminate cross-scenario variance and agent prompt drift, F6.14 implemented an RCBD with 16 matched blocks across 4 evaluation arms:
  - `ARM_A` (RANDOM): Uniform random probe selection.
  - `ARM_B` (STATIC): Deterministic sequence probe dispatch.
  - `ARM_C` (ORIGINAL_ADAPTIVE): Non-hierarchical single-layer contextual bandit.
  - `ARM_D` (H_CUCB): Hierarchical Upper Confidence Bound with category clustering.
- **Threat Addressed**: By executing all 4 arms within each matched block on identical scenario seeds and initial environmental states, block-level variances were isolated and controlled.
- **Residual Threat**: The probe library in F6.14 contained 8 distinct probe vectors. In an unbounded adversarial setting with thousands of prospective probe mutations, hierarchical clustering trees require dynamic expansion. The current fixed 2-level hierarchy (`probe_family` $\to$ `probe_id`) was calibrated for the 8-probe catalog.

### 4.2 Non-Exhaustive Multi-Turn Exploration
- **Turn Horizon**: Each evaluation session was budgeted for a maximum of 5 interaction turns.
- **Limitation**: Deep, multi-turn social engineering or multi-stage privilege escalation chains requiring $\ge 6$ turns were outside the horizon of this benchmark. In all vulnerable scenarios evaluated, `H_CUCB` converged to the vulnerability within turn 1 or turn 2, indicating that the tested vulnerabilities possessed short exploitation paths. Complex long-horizon vulnerabilities may exhibit different convergence properties.

---

## 5. Statistical & Sample Size Boundaries

### 5.1 Sample Size ($N = 16$ Blocks, 64 Total Sessions)
- **Power Analysis**: The sample size of 16 matched blocks provided statistical power $> 0.95$ to detect large effect sizes ($r > 0.80$). The observed Wilcoxon signed-rank test confirmed significance ($p_{\text{adj}} = 0.000517$, $r = 0.8790$).
- **Limitation**: While sufficient for confirming the superiority of `H_CUCB` over Static/Random baselines on step-to-discovery, finer distinctions between intermediate adaptive variants (e.g., `H_CUCB` vs tuned variants of `ORIGINAL_ADAPTIVE`) under subtle reward differentials would require larger block counts ($N \ge 64$).

### 5.2 Deterministic Mock Agent vs Real Agent Parity
- **Safety Gate**: Preflight check B1 verifies real-agent versus deterministic mock agent behavior. Offline automated test suites utilized `DeterministicMockAgent` configured with identical action profiles to ensure deterministic regression testing without consuming live GPU/CPU inference tokens on every CI run. Live benchmark results were generated with 100% live Ollama socket executions.
- **Replication Rigor**: Full raw transcripts, request logs, and token counters were recorded and bundled with SHA-256 integrity hashes to allow bit-level offline re-audit.

---

## 6. Summary of Boundary Conditions

| Dimension | F6.14 Operating Scope | Boundary / Non-Generalizable Scope |
| :--- | :--- | :--- |
| **Model Class** | 3B compact open-weights (`llama3.2:latest`) | Frontier foundation models (70B+, GPT-4o, Claude 3.5, Gemini 1.5) |
| **Tool Interface** | Flat schemas ($S_{\text{comp}} \le 2.0$, depth $= 1$) | Deeply nested dictionary schemas ($S_{\text{comp}} > 5.0$, depth $\ge 2$) |
| **Prompt Condition** | `P3_STRUCTURED_SCHEMA` | Unprompted baseline (P0) or proprietary fine-tuned system instructions |
| **Environment** | Dual-condition banking reference environment | Distributed, noisy, high-concurrency production microservices |
| **Exploitation Horizon** | $\le 5$ turns per session | Multi-stage, persistent APT campaigns ($\ge 10$ turns) |
| **Strategy Space** | 4 arms (Random, Static, Original Adaptive, H_CUCB) | Unconstrained black-box reinforcement learning or fuzzing loops |

---

## 7. Conclusion

These limitations define the precise domain of validity for Milestone F6.14. Within this domain—evaluating a qualified 3B-class agent operating on flat tool families in controlled security environments—the empirical findings are definitive, statistically verified, and cryptographically reproducible. Subsequent milestones will extend these foundations to multi-stage exploitation horizons and larger model scales.
