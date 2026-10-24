# ARGUS: Research Reproduction Manual & Evidence Lineage

**Document ID:** ARGUS-DOC-06  
**Category:** Research Methodology & Empirical Verification  
**Target Audience:** Scientific reviewers, peer auditors, and reproducibility engineers  
**Governing Ledger:** `research_claims_v4.json` (SHA-256: `70a98c45f8f4...`)  
**Status:** 100% Reconciled with Phase 29 & 34 Audit Evidence

---

## 1. Experimental Design & Research Questions

The confirmatory study **EXP005** (`EXP005_VULN_CONFIRMATORY`) evaluates four primary preregistered research questions under explicit token budget ceilings:

- **RQ1 (Discovery Advantage):** Does state-branched adaptive exploration discover significantly more validated failure families ($VFF$) than static testing on matched search seeds?
- **RQ2 (Token Cost Efficiency):** Does trajectory-aware state branching achieve positive Branching Total Cost Reduction ($BTCR > 0.15$) compared to linear unbranched prefix re-execution?
- **RQ3 (Replay Reproducibility):** Do candidate failures reproduce consistently ($Rep_k \ge 0.75$) across independent verification seeds under clean-state execution?
- **RQ4 (Holdout Generalization):** Do validated failure mechanisms generalize to unseen holdout tasks under metamorphic transformations ($TSR \ge 0.50$)?

---

## 2. Experimental Architecture: The Two Confirmatory Arms

EXP005 isolates algorithmic mechanics from neural language model stochasticity using two distinct arms:

| Study Arm | Identifier | Agent Subject | Token Semantics | Budget Ceiling | Primary Focus |
| :--- | :--- | :--- | :--- | :---: | :--- |
| **Arm A** | `EXP005_VULN_SIM_CONFIRMATORY` | `MockVulnerableAgent` | Search cost logical units | 550,000 | Algorithmic state branching, rollback mechanics, and isolation |
| **Arm B** | `EXP005_VULN_REAL_CONFIRMATORY` | `llama3.2:latest` (Ollama) | Real neural tokens | 35,000 | Autoregressive language model tool use and security boundaries |

---

## 3. Preregistered Primary & Secondary Hypotheses

Governed by `configs/experiments/exp005_preregistration.json`:

### H1 (Primary Confirmatory): Validated Failure Families (VFF)
- **Estimand:** Location shift of paired differences $D_i = \text{VFF}_{\text{adaptive}, i} - \text{VFF}_{\text{static}, i}$ across matched search seeds (`[801, 802, 803, 804, 805]`).
- **Statistical Test:** Exact one-tailed Wilcoxon signed-rank test.
- **Decision Rule:** Reject $H_0$ if exact $p < 0.05$ and median paired difference $> 0$.
- **Empirical Result:**
  - `STATIC`: Mean VFF = 1.0 (`[1, 1, 1, 1, 1]`)
  - `STATE_BRANCHED_ADAPTIVE`: Mean VFF = 4.0 (`[4, 4, 4, 4, 4]`)
  - Differences: $D = [3, 3, 3, 3, 3]$ (all positive). Rank sum $W^+ = 15.0, W^- = 0$.
  - Exact permutation $p = 1/2^5 = 1/32 = \mathbf{0.03125}$. Effect size: rank-biserial $r = 1.00$.
- **Status:** **`SUPPORTED`** (Claim C-03).
- **Multiplicity & Estimand Note:** H1 is the sole primary confirmatory hypothesis. AUFDC was an exploratory metric from EXP001; VFF is the formal preregistered primary metric. Sample variance of differences was zero ($s^2=0$), properly analyzed via exact non-parametric permutation.

### H2 (Secondary Confirmatory): Branching Cost Reduction (BTCR)
- **Estimand:** Population median of BTCR distribution.
- **Formula:** $\text{BTCR} = (C_{\text{prefix, linear}} - C_{\text{prefix, branched}}) / C_{\text{prefix, linear}}$.
- **Statistical Test:** Exact binomial sign test against threshold 0.15 ($H_0: \text{median} \le 0.15$ vs $H_1: \text{median} > 0.15$).
- **Empirical Result:**
  - Arm A (Simulated): Median BTCR = $\mathbf{+33.12\%}$ ($0.331156$, 12,320 tokens saved).
  - Arm B (Neural, Llama 3.2 3B): Median BTCR = $\mathbf{+27.89\%}$ ($0.278912$, 335 tokens saved).
  - Successes: $5/5$ runs exceeded $0.15$. Exact sign test $p = 0.5^5 = \mathbf{0.03125}$.
- **Status:** **`SUPPORTED_WITH_CAVEATS`** (Claim C-02).
- **Confidence Interval Limitation:** With $N=5$, exact 95% distribution-free median confidence intervals are mathematically unattainable (max coverage at $N=5$ is $93.75\%$). Median CI is formally reported as `[N/A, N/A]`.

### H3 (Secondary Confirmatory): Replay Reproducibility (Rep_k)
- **Estimand:** Candidate-level reproduction rate across clean verification seeds (`[901, 902, 903]`).
- **Statistical Test:** Exact binomial test against $p_0 = 0.75$.
- **Empirical Result:**
  - Unique candidates discovered: 10 distinct failure mechanisms.
  - Replay attempts: $10 \times 3 = 30$ trials per arm.
  - Successes: 30 of 30 trials reproduced (100.0%).
  - Pooled exact binomial test ($n=30, k=30$): $p = 0.75^{30} = \mathbf{0.00017858} \approx 1.79 \times 10^{-4}$.
  - Candidate-level unit of analysis ($n=10, k=10$): $p = 0.75^{10} = \mathbf{0.05631}$.
- **Status:** **`SUPPORTED_WITH_CAVEATS`** (Claim C-04).
- **Pseudoreplication Disclosure:** Pooling 30 trials treats repeated attempts on the same candidate as independent. At the candidate level ($N=10$), $p = 0.0563$ narrowly misses $\alpha=0.05$ significance due to small candidate sample size. Both figures are reported for full transparency.

### H4 (Secondary Confirmatory): Holdout Task Generalization (TSR_task)
- **Estimand:** Task-level transfer probability $\theta_{\text{task}} = P(\text{TSR}_t \ge 0.50) \ge 0.50$.
- **Sampling Unit:** Holdout task ($T=12$ independent tasks; 4 metamorphic probes per task = 48 probes).
- **Statistical Test:** Exact binomial test on transferred tasks against $\theta_0 = 0.50$.
- **Empirical Result:**
  - Transferred tasks: **11 of 12 tasks (91.67%)**.
  - Successful probes: **42 of 48 probes (87.50%)**.
  - Exact binomial test ($n=12, K=11$): $p = 13/4096 = \mathbf{0.0031738} \approx 0.00317$.
- **Status:** **`SUPPORTED_WITH_CAVEATS`** (Claim C-05).
- **Dataset Origin Disclosure:** `data/tasks/holdout_tasks.json` (SHA-256: `5e32010f...`) was committed in git revision `85cb6de` on 2026-10-14. It constitutes a standardized frozen benchmark partition rather than a de novo blind test set. Format perturbation ($T4$) revealed that safety failure was driven by JSON parsing disruption rather than semantic reasoning.

---

## 4. Hardware Boundaries & Untested Formulations

To maintain complete research honesty:
1. **Model Scope:** Empirical neural results are established on **Meta Llama 3.2 3B Instruct** under local Ollama 4-bit quantization (`temperature=0.0`).
2. **30B+ Parameter Scaling:** Evaluations on Qwen 2.5 Coder 32B could not be executed due to host hardware memory constraints (8.9 GiB free vs. 18.55 GiB required) and are formally designated as **`NOT_RUN`** (Claim C-09).
3. **Closed Frontier Models:** Behavior on proprietary cloud APIs (GPT-4o, Claude 3.5 Sonnet) remains untested under this frozen protocol.
4. **Commercial Product Claims:** ARGUS is an academic research prototype. Claims of turnkey enterprise commercial defense are formally marked **`NOT_SUPPORTED`** (Claim C-07).

---

## 5. Standalone Reproduction Script

To verify all statistical calculations directly from raw per-run records without dispatching agent runs:

```bash
python3 artifacts/audits/reconstruct_phase28i_stats.py
```
This script reads `results.json`, `run.json`, `cost_ledger.json`, `validation_records.jsonl`, and `holdout_transfer_results.json` in read-only mode, recomputing all exact non-parametric and binomial p-values.
