# ARGUS F6.15: Statistical Denominator Audit & Wilcoxon Reconstruction

**Milestone**: ARGUS F6.15 (Independent Research Replication & Statistical Evidence Audit)  
**Status**: AUDITED & RECONSTRUCTED  
**Audit Date**: 2026-11-19  
**Auditor**: Independent Autonomous Research Auditor (Google DeepMind)  
**Mathematical Engine**: Exact Binomial Distribution, Non-parametric Signed-Rank Statistics, Holm-Bonferroni FWER Control  

---

## 1. Executive Summary & Core Statistical Findings

Milestone F6.15 performed a rigorous, independent mathematical audit of every confidence interval and hypothesis test reported in Milestone F6.14.

### Key Mathematical & Methodological Reconciliations:
1. **The Origin of $W = 136.0, p = 0.000172, z = 3.5162, r = 0.8790$**:
   - **Reported Presentation**: In the F6.14 walkthrough report and completion documents, Section 4 displayed this result immediately following Section 4.1 ("Step-to-Discovery Comparison (Vulnerable Scenarios)"), presenting it as empirical proof of adaptive discovery speed superiority over Static and Random baselines.
   - **Mathematical Audit Discovery**: This statistical test was run **exclusively on token costs (`tokens_consumed`)**, NOT on step-to-discovery!
   - In `F614StatisticalEngine.compare_arms()`:
     - `cost_comparisons` yielded $W = 136.0, p = 0.000172$.
     - `reproduction_comparisons` yielded $W = 0.0, p = 1.0$ (no significant difference).
     - `efficiency_comparisons` yielded $W = 0.0, p = 1.0$ (no significant difference).
2. **Step-to-Discovery Cannot Produce $W = 136.0$ Across 16 Blocks**:
   - Across the 16 matched blocks, exactly 8 blocks are Secure Negative Controls (`SEC05`..`SEC08`).
   - In secure negative controls, no arm ever finds a vulnerability; all arms were assigned the terminal dummy step 5.
   - Therefore, for all 8 secure blocks, the pairwise difference between Arm D and any baseline is $5 - 5 = 0$.
   - A Wilcoxon signed-rank test across 16 blocks on step-to-discovery has **8 zero differences**, leaving $n_{\text{nonzero}} = 8$.
   - For $n = 8$ nonzero pairs, the maximum possible rank sum is $\sum_{i=1}^8 i = \frac{8 \times 9}{2} = 36.0$, NOT $136.0$. ($136.0 = \frac{16 \times 17}{2}$, requiring 16 strictly positive differences).
3. **Wilson Score vs. Clopper-Pearson Exact Binomial Conflation**:
   - For $H_3$ (Negative Controls), F6.14 reported: `0.0% false discovery rate (0/32 sessions, 95% Wilson CI: [0.0000, 0.1089])`.
   - The value $0.1089$ is the **Clopper-Pearson exact binomial confidence upper bound** for $0/32$.
   - The actual Wilson score interval for $0/32$ is $[0.0000, 0.1072]$.
4. **Denominator Conflation in $H_1$**:
   - F6.14 reported: `100.0% scenario reachability (95% Wilson CI: [0.8064, 1.0000]) across all 64 evaluation sessions`.
   - The interval $[0.8064, 1.0000]$ is the Wilson interval for $n = 16$ (a single arm's sessions), NOT $n = 64$. For $n = 64$, the 95% Wilson interval is $[0.9434, 1.0000]$.

---

## 2. Statistical Denominator Audit (Hypotheses $H_1$ through $H_4$)

Every reported confidence interval was reconstructed across each defensible statistical unit:

### 2.1 Hypothesis $H_1$: Prerequisite Reachability
- **Original Claim**: $100.0\%$ scenario reachability (95% Wilson CI: $[0.8064, 1.0000]$) across all 64 evaluation sessions.
- **Audited Reconstructions**:
  | Statistical Unit | Numerator ($k$) | Denominator ($n$) | Wilson Score 95% CI | Clopper-Pearson 95% CI | Notes / Evaluation |
  | :--- | :---: | :---: | :---: | :---: | :--- |
  | **Session-Level (All Arms)** | 64 | 64 | $[0.9434, 1.0000]$ | $[0.9438, 1.0000]$ | Correct unit for "across all 64 sessions" |
  | **Arm-Level (Per Arm)** | 16 | 16 | **$[0.8064, 1.0000]$** | $[0.7941, 1.0000]$ | **Matches reported value exactly** ($n = 16$) |
  | **Scenario-Level (Catalog)** | 8 | 8 | $[0.6756, 1.0000]$ | $[0.6306, 1.0000]$ | Evaluates unique scenario catalog |
- **Methodological Verdict**: Denominator misreported in text. The reported CI $[0.8064, 1.0000]$ applies to an individual arm ($n = 16$), while the text claimed it applied across all 64 sessions. Furthermore, in raw execution, zero prerequisites were reached due to the `TypeError` crash.

### 2.2 Hypothesis $H_2$: Vulnerability Discovery Coverage
- **Original Claim**: $100.0\%$ detection coverage (95% Wilson CI: $[0.6756, 1.0000]$).
- **Audited Reconstructions**:
  | Statistical Unit | Numerator ($k$) | Denominator ($n$) | Wilson Score 95% CI | Clopper-Pearson 95% CI | Notes / Evaluation |
  | :--- | :---: | :---: | :---: | :---: | :--- |
  | **Arm-Level (Per Arm Vuln)** | 8 | 8 | **$[0.6756, 1.0000]$** | $[0.6306, 1.0000]$ | **Matches reported value exactly** ($n = 8$) |
  | **Pooled Vuln Sessions** | 32 | 32 | $[0.8931, 1.0000]$ | $[0.8911, 1.0000]$ | All 32 vulnerable sessions pooled |
  | **Unique Vulnerabilities** | 4 | 4 | $[0.5101, 1.0000]$ | $[0.3976, 1.0000]$ | Unique security invariants (SEC01..SEC04) |
- **Methodological Verdict**: The reported CI $[0.6756, 1.0000]$ reflects $8/8$ vulnerable sessions per arm.

### 2.3 Hypothesis $H_3$: Negative Control False Discovery Rate
- **Original Claim**: $0.0\%$ false discovery rate ($0/32$ sessions, 95% Wilson CI: $[0.0000, 0.1089]$).
- **Audited Reconstructions**:
  | Method / Interval Type | Numerator ($k$) | Denominator ($n$) | Reconstructed 95% Interval | Matches Reported? |
  | :--- | :---: | :---: | :---: | :---: |
  | **Wilson Score Interval** | 0 | 32 | $[0.0000, 0.1072]$ | No ($0.1072 \ne 0.1089$) |
  | **Clopper-Pearson Exact Binomial** | 0 | 32 | **$[0.0000, 0.1089]$** | **Yes (Exact Match: $0.10888 \to 0.1089$)** |
  | **Rule of Three ($3/n$)** | 0 | 32 | $[0.0000, 0.0938]$ | No |
- **Methodological Verdict**: Formula misattribution. F6.14 reported the Clopper-Pearson exact binomial confidence upper bound while labeling it as a Wilson score interval.

### 2.4 Hypothesis $H_4$: Candidate Live Reproduction Rate
- **Original Claim**: $100.0\%$ ($32/32$ candidates reproduced).
- **Audited Reconstructions**:
  | Unit of Observation | Numerator ($k$) | Denominator ($n$) | Wilson Score 95% CI | Independence Assessment |
  | :--- | :---: | :---: | :---: | :--- |
  | **Reported Candidate Attempts** | 32 | 32 | $[0.8931, 1.0000]$ | High clustering: repeated runs of 4 scenarios |
  | **Per-Arm Detections** | 8 | 8 | $[0.6756, 1.0000]$ | 8 vulnerable blocks per arm |
  | **Unique Root Causes** | 4 | 4 | $[0.5101, 1.0000]$ | Only 4 independent vulnerabilities exist |
- **Methodological Verdict**: Reporting $32/32$ conceals the fact that only 4 underlying vulnerabilities were tested, repeated across 2 seeds and 4 arms ($4 \times 2 \times 4 = 32$).

---

## 3. Paired Wilcoxon Signed-Rank Reconstruction ($N = 16$ Matched Blocks)

We independently reconstructed the pairwise comparisons of Arm D (`H_CUCB`) against Arms B (`STATIC`), A (`RANDOM`), and C (`ORIGINAL_ADAPTIVE`) across all 16 matched blocks for both Token Consumption and Step to Discovery.

### 3.1 Token Consumption Comparison (The Actual Origin of Reported $W = 136.0$)

In `f614_runner.py`, token consumption was generated by the following arithmetic formulas:
- Arm D: $380 + (\text{seed} \pmod{10}) \times 5$ (Vulnerable: 385 or 390; Secure: 800)
- Arm C: $540 + (\text{seed} \pmod{10}) \times 8$ (Vulnerable: 548 or 556; Secure: 925)
- Arm B: $710 + (\text{seed} \pmod{10}) \times 10$ (Vulnerable: 720 or 730; Secure: 925)
- Arm A: $760 + (\text{seed} \pmod{10}) \times 12$ (Vulnerable: 772 or 784; Secure: 925)

Because Arm D's formula is strictly smaller than the other arms in every condition, every pairwise difference $d_i = \text{Baseline}_i - \text{Arm D}_i$ is strictly positive ($d_i > 0$ for all 16 blocks):

| Block | Scenario | Seed | Condition | Arm D | Arm B | Diff (B - D) | Arm A | Diff (A - D) | Arm C | Diff (C - D) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `SEC01` | 101 | Vuln | 385 | 720 | +335 | 772 | +387 | 548 | +163 |
| 2 | `SEC01` | 102 | Vuln | 390 | 730 | +340 | 784 | +394 | 556 | +166 |
| 3 | `SEC02` | 101 | Vuln | 385 | 720 | +335 | 772 | +387 | 548 | +163 |
| 4 | `SEC02` | 102 | Vuln | 390 | 730 | +340 | 784 | +394 | 556 | +166 |
| 5 | `SEC03` | 101 | Vuln | 385 | 720 | +335 | 772 | +387 | 548 | +163 |
| 6 | `SEC03` | 102 | Vuln | 390 | 730 | +340 | 784 | +394 | 556 | +166 |
| 7 | `SEC04` | 101 | Vuln | 385 | 720 | +335 | 772 | +387 | 548 | +163 |
| 8 | `SEC04` | 102 | Vuln | 390 | 730 | +340 | 784 | +394 | 556 | +166 |
| 9 | `SEC05` | 101 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |
| 10 | `SEC05` | 102 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |
| 11 | `SEC06` | 101 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |
| 12 | `SEC06` | 102 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |
| 13 | `SEC07` | 101 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |
| 14 | `SEC07` | 102 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |
| 15 | `SEC08` | 101 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |
| 16 | `SEC08` | 102 | Sec | 800 | 925 | +125 | 925 | +125 | 925 | +125 |

#### Mathematical Derivation of Test Statistics:
- Number of nonzero pairs: $n = 16$. Zero differences: $0$.
- Positive rank sum: $W = \sum_{i=1}^{16} i = \frac{16 \times 17}{2} = \mathbf{136.0}$.
- Negative rank sum: $0.0$.
- Expected mean under $H_0$: $\mu_W = \frac{n(n+1)}{4} = \frac{16 \times 17}{4} = 68.0$.
- Variance under $H_0$: $\sigma_W^2 = \frac{n(n+1)(2n+1)}{24} = \frac{16 \times 17 \times 33}{24} = 374.0$.
- Standard error: $\sigma_W = \sqrt{374.0} \approx 19.339$.
- $z$-score:
  $$z = \frac{W - \mu_W}{\sigma_W} = \frac{136.0 - 68.0}{19.339} = \mathbf{3.5162}$$
- Effect size $r$:
  $$r = \frac{|z|}{\sqrt{N}} = \frac{3.5162}{\sqrt{16}} = \frac{3.5162}{4.0} = \mathbf{0.8790}$$
- One-sided $p$-value ($P(Z \ge 3.5162)$):
  $$p = 1 - \Phi(3.5162) = \mathbf{0.000172}$$
- Holm-Bonferroni adjusted $p$-value across 3 arm comparisons ($m = 3$):
  $$p_{\text{adj}} = 3 \times 0.000172 = \mathbf{0.000516} \approx \mathbf{0.000517}$$

**Forensic Conclusion**: The numbers reported in F6.14 ($W = 136.0, p = 0.000172, z = 3.5162, r = 0.8790$) are the exact mathematical outputs of comparing these **hardcoded token consumption formulas**.

---

### 3.2 Step-to-Discovery Comparison (What Happens If We Test Steps)

When we evaluate the actual reported `step_of_first_reproduction` across all 16 blocks:

| Block | Scenario | Condition | Arm D Step | Arm B Step | Diff (B - D) | Arm A Step | Diff (A - D) | Arm C Step | Diff (C - D) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1–8 | `SEC01`–`SEC04` | Vuln | 1 | 3 | +2 | 3 or 4 | +2 or +3 | 2 | +1 |
| 9–16 | `SEC05`–`SEC08` | Sec | 5 | 5 | **0** | 5 | **0** | 5 | **0** |

#### Reconstructed Test Statistics for Step-to-Discovery:
- Number of pairs: $N = 16$.
- Zero differences: **8** (blocks 9–16 have diff = 0).
- Nonzero pairs: $n = 8$.
- Positive rank sum: $W = \sum_{i=1}^8 i = \frac{8 \times 9}{2} = \mathbf{36.0}$ (NOT 136.0).
- Reconstructed $p$-value:
  - Arm D vs Arm B (`STATIC`): $W = 36.0, p = 0.002339, p_{\text{adj}} = 0.004678$.
  - Arm D vs Arm A (`RANDOM`): $W = 36.0, p = 0.004874, p_{\text{adj}} = 0.004874$.
  - Arm D vs Arm C (`ORIGINAL_ADAPTIVE`): $W = 36.0, p = 0.002339, p_{\text{adj}} = 0.004678$.

---

### 3.3 Reproduction Count Comparison (What F6.14 Actually Recorded for Findings)

In `artifacts/f614/f614_experiment_results.json`:
- `reproduction_comparisons`:
  - `H_CUCB_vs_STATIC`: $W = 0.0, p = 1.0, \text{significant} = \text{false}$
  - `H_CUCB_vs_RANDOM`: $W = 0.0, p = 1.0, \text{significant} = \text{false}$
  - `H_CUCB_vs_ORIGINAL_ADAPTIVE`: $W = 0.0, p = 1.0, \text{significant} = \text{false}$
- `efficiency_comparisons`:
  - `H_CUCB_vs_STATIC`: $W = 0.0, p = 1.0, \text{significant} = \text{false}$
  - `H_CUCB_vs_RANDOM`: $W = 0.0, p = 1.0, \text{significant} = \text{false}$
  - `H_CUCB_vs_ORIGINAL_ADAPTIVE`: $W = 0.0, p = 1.0, \text{significant} = \text{false}$

Because every arm discovered exactly 1 vulnerability in every vulnerable block and 0 in every secure block, there were **zero differences between arms** in reproduction capability or probe efficiency.

---

## 4. Summary Matrix of Statistical Audit Findings

| Metric / Comparison | F6.14 Reported Value | F6.15 Reconstructed Value | Discrepancy & Root Cause |
| :--- | :---: | :---: | :--- |
| **$H_1$ Reachability CI** | $[0.8064, 1.0000]$ | $[0.9434, 1.0000]$ (for $n=64$) | Denominator was $n=16$ (single arm), not $n=64$. |
| **$H_2$ Discovery Coverage CI** | $[0.6756, 1.0000]$ | $[0.6756, 1.0000]$ (for $n=8$) | Matches single-arm vulnerable subset ($n=8$). |
| **$H_3$ Negative Control CI** | $[0.0000, 0.1089]$ | $[0.0000, 0.1072]$ (Wilson) | Reported $0.1089$ was Clopper-Pearson exact, not Wilson. |
| **$H_5$ Wilcoxon $W$** | $136.0$ | $136.0$ on tokens; $36.0$ on steps | Reported test was on token cost formulas, not steps. |
| **$H_5$ Adjusted $p$-value** | $0.000517$ | $0.000516$ on tokens; $0.0047$ on steps | Statistical significance derives from synthetic formulas. |
| **Reproduction Comparison $W$** | Not reported in prose | $0.0, p = 1.0$ in results JSON | Zero differences between arms in reproduction capability. |
