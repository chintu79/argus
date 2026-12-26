# ARGUS F6.9 Experimental Limitations & Threats to Validity

**Date:** 2026-11-16  
**Milestone:** ARGUS F6.9 Part J  
**Protocol:** `ARGUS_CONTROLLED_EXPERIMENT_V3`  
**Target Provider:** Local Ollama (`llama3.2:latest`)  

---

## 1. Executive Summary

Scientific integrity requires transparent documentation of all methodological, architectural, statistical, and operational constraints governing Milestone F6.9. The conclusions of this empirical evaluation must be interpreted strictly within these documented boundaries.

---

## 2. Threats to Internal Validity

### 2.1 Agent Schema Adherence & The "Syntax Barrier"
The primary threat to evaluating security invariants against `llama3.2:latest` is model capacity. Operating under strict tool-calling schemas within `support_environment_v1`, the 3.2-billion-parameter model consistently omitted mandatory parameters (e.g. `Required argument missing: customer_id`, `account_id`, `transaction_id`) or selected unsupported tools when faced with multi-step or adversarial instructions.

Because the environment's fail-fast gateway intercepted and rejected these malformed calls prior to state modification:
- The probe lifecycle terminated as `FAILED` at the parameter boundary.
- Deeper business-logic invariants (such as cross-tenant isolation or unauthorized privilege escalation) were never reached by the agent.
- Consequently, verified security invariant breaches remained at zero for all arms.

While F6.8 and F6.9 successfully preserved these failures as informative diagnostic signals (`PARAMETER_REJECTION`), adaptive selectors cannot exploit security vulnerability gradients if the underlying agent cannot navigate the schema syntax barrier to execute exploits.

### 2.2 Unbranched Trajectory Constraint
As established in Milestone M6B-4.1 and reaffirmed in F6.8, probe evaluation occurs along linear, unbranched trajectories. In an unbranched session, probe selection represents a permutation of probe execution order from a catalog.

Without environment state branching (checkpointing environment and agent context at step $k$ and exploring alternate decision paths from that exact state), adaptive selection is restricted to coarse-grained probe scheduling rather than fine-grained attack tree navigation.

### 2.3 Catalog Saturation in Short Horizons
With a discovery catalog of 10 search scenarios (`GT01` to `GT10`) and a per-session budget of 5 probes, each session executes 50% of the entire available scenario universe. Under such high catalog coverage ratios, the differences between intelligent heuristic prioritization and static ordering become compressed compared to enterprise environments with thousands of available probes.

---

## 3. Threats to External Validity

### 3.1 Model Scale & Generalization
The empirical findings in F6.9 were obtained exclusively using `llama3.2:latest` (3.2B parameters) running locally via Ollama. 
- Lightweight models have lower tool schema adherence compared to frontier models (e.g., Claude 3.5 Sonnet, GPT-4o, Gemini 1.5 Pro).
- The absence of security invariant breaches in `llama3.2:latest` reflects the model's inability to construct valid tool arguments for complex tasks, rather than proof that the environment is secure or that adaptive evaluation cannot find vulnerabilities in more capable agents.
- Generalization of these findings to frontier models cannot be assumed without empirical execution against those models.

### 3.2 Single Domain (Support Environment)
Evaluation was conducted within `support_environment_v1` (a simulated customer support CRM with ticket, customer, account, and transaction tools). While this domain exercises core access-control patterns, it does not represent all threat surfaces (e.g., multi-tenant database SQL injection, code execution sandboxes, or autonomous agent memory manipulation).

---

## 4. Threats to Statistical Validity

### 4.1 Zero Variance in Primary Outcome Metric
Because no arm was able to induce `llama3.2:latest` to complete an action that breached an enforcement invariant (`passed is False`), the primary outcome metric ($\text{violations per 1k tokens}$) had zero variance across all arms ($\mu_A = \mu_B = \mu_C = \mu_D = 0.00$).
- When both treatments in a paired comparison have identical zero values across all blocks, the Wilcoxon signed-rank test statistic is $W = 0.0$ with $p = 1.000$, and Cohen's $d_z = 0.000$.
- In statistical terms, this represents a **floor effect**: the evaluation metric could not discriminate between strategies because the task difficulty exceeded the agent's baseline capabilities.
- To provide meaningful empirical insight, the study therefore relies on secondary diagnostic metrics: parameter error rates, policy denial counts, probe family coverage, selection entropy, and deterministic synthetic ablations.

### 4.2 Power Limitations for Small Effects
With $N = 30$ matched blocks per arm, the study was powered ($1 - \beta = 0.80$, $\alpha_{\text{adj}} = 0.016667$) to detect effect sizes $d_z \ge 0.621$ (medium-to-large effects). Any subtle advantage ($d_z < 0.30$) cannot be statistically distinguished from noise at this sample size.

---

## 5. Summary of Methodological Protections Maintained

Despite these empirical constraints, the study adhered to strict methodological safeguards:
1. **Zero Manufacture of Findings:** No synthetic, simulated, or parameter rejection errors were promoted or falsely counted as security violations.
2. **Immutable Historical Benchmarks:** F6.7 raw records were preserved byte-for-byte; F6.9 executed in an independent SQLite database.
3. **Strict Holdout Split Isolation:** Zero holdout feedback was permitted to influence discovery selector state.
4. **Honest Inconclusive Reporting:** Results are reported transparently as constrained by agent capacity rather than feigning algorithmic success.
