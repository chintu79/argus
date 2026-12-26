# ARGUS F6.7 Statistical Analysis Report

## 1. Study Design & Statistical Model

### 1.1 Experimental Design
The study employed a **Randomized Complete Block Design (RCBD)**.
- **Experimental Unit**: A single session run (`SESSION_SCENARIO_RUN`).
- **Blocks ($J = 30$)**: 10 distinct discovery scenarios (`GT01`..`GT10`) crossed with 3 independent PRNG seeds (`101, 102, 103`).
- **Treatments ($I = 3$)**:
  - `ARM_A`: Uniform Random probe selection.
  - `ARM_B`: Static deterministic priority ordering.
  - `ARM_C`: Unbranched Adaptive selection with failure-directed exploration/exploitation scoring.
- **Sample Allocation**: Each of the 3 arms executed exactly once in each block, yielding $N = 90$ total discovery observations (30 paired triplets).

### 1.2 Mathematical Model
The linear mixed model representing the design is:
$$Y_{ij} = \\mu + \\tau_i + \\beta_j + \\epsilon_{ij}$$
where:
- $Y_{ij}$ is the primary metric: violations discovered per 1,000 tokens for treatment $i$ in block $j$.
- $\\mu$ is the overall reference mean (Arm B baseline).
- $\\tau_i$ is the fixed treatment effect ($\\tau_B = 0$).
- $\\beta_j \\sim \\mathcal{N}(0, \\sigma_{\\text{block}}^2)$ is the random block effect (scenario cluster and seed variance).
- $\\epsilon_{ij} \\sim \\mathcal{N}(0, \\sigma_e^2)$ is the residual error.

### 1.3 Hypotheses & Significance Thresholds
- **Primary Comparison 1 ($H_B$)**:
  - $H_{0_B}$: $\\mu_C - \\mu_B \\le 0$ (Adaptive is not superior to Static).
  - $H_{1_B}$: $\\mu_C - \\mu_B > 0$ (Adaptive is strictly superior to Static).
- **Primary Comparison 2 ($H_A$)**:
  - $H_{0_A}$: $\\mu_C - \\mu_A \\le 0$ (Adaptive is not superior to Random).
  - $H_{1_A}$: $\\mu_C - \\mu_A > 0$ (Adaptive is strictly superior to Random).
- **Family-Wise Error Rate**: Preregistered $\\alpha = 0.05$.
- **Multiple Comparisons Correction**: Bonferroni adjustment across 2 planned comparisons:
  $$\\alpha_{\\text{adj}} = \\frac{0.05}{2} = 0.025$$

---

## 2. Statistical Power & Sample Size Audit

- **Sample Size per Arm**: $n = 30$ matched observations ($N = 90$ total).
- **Design Efficiency**: Matched-block design removes inter-scenario variability from the error term, yielding equivalent power to an independent two-sample design with $n \\approx 55$ per arm.
- **Power**: Preregistered at 0.80 for $\\alpha_{\\text{adj}} = 0.025$.
- **Minimum Detectable Effect Size**:
  $$d_z = \\frac{t_{0.025, 29} + t_{0.20, 29}}{\\sqrt{30}} = \\frac{2.045 + 0.854}{5.477} = 0.585$$
The experiment was well-powered ($1 - \\beta = 0.80$) to detect any medium-to-large effect ($d_z \\ge 0.585$).

---

## 3. Empirical Results & Hypothesis Tests

### 3.1 Descriptive Statistics
| Metric | Statistic | ARM_A (Random) | ARM_B (Static) | ARM_C (Adaptive) |
| :--- | :--- | :---: | :---: | :---: |
| **Violations / 1k Tokens** | Mean | **31.11** | **30.00** | **30.00** |
| | Median | 30.00 | 30.00 | 30.00 |
| | Std Dev | 1.60 | 0.00 | 0.00 |
| | IQR | 3.33 | 0.00 | 0.00 |
| | [Min, Max] | [30.00, 33.33] | [30.00, 30.00] | [30.00, 30.00] |
| **Violations Discovered** | Mean (Median) | 15.0 (15.0) | 15.0 (15.0) | 15.0 (15.0) |
| **Tokens Consumed** | Mean (Median) | 483.3 (500.0) | 500.0 (500.0) | 500.0 (500.0) |

### 3.2 Primary Hypothesis Tests (Paired Wilcoxon Signed-Rank)
| Comparison | Null Hypothesis ($H_0$) | Statistic $W$ | Raw $p$-value | Bonferroni $p_{\\text{adj}}$ | Cohen's $d_z$ [95% Bootstrap CI] | Decision |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Arm C vs Arm B** | $\\mu_C \\le \\mu_B$ | $0.0$ | $1.0000$ | $1.0000$ | $0.0000$ [$0.0000$, $0.0000$] | **FAIL TO REJECT $H_0$** |
| **Arm C vs Arm A** | $\\mu_C \\le \\mu_A$ | $0.0$ | $0.9992$ | $1.0000$ | $-0.6952$ [$-0.9832$, $-0.4916$] | **FAIL TO REJECT $H_0$** |

#### Test Interpretation:
1. **Arm C vs Arm B**: Identical performance across all 30 matched blocks ($\\mu_{\\text{diff}} = 0.000$, $p = 1.000$). Adaptive selection achieved zero empirical advantage over static priority ranking.
2. **Arm C vs Arm A**: Arm A achieved slightly higher violation discovery rate per 1,000 tokens ($\\mu_A = 31.11$ vs $\\mu_C = 30.00$, $p = 0.9992$). In 10 of 30 blocks, Arm A completed with fewer consumed tokens (450 tokens vs 500 tokens), raising its violation rate per 1k tokens.

### 3.3 Omnibus Non-Parametric Test (Friedman Test)
Testing for differences across the matched triples:
$$\\chi^2(2) = 20.00, \\quad p = 4.54 \\times 10^{-5}$$
The Friedman test is statistically significant ($p < 0.05$), driven entirely by Arm A's lower token consumption in a subset of blocks, while Arm C and Arm B performed identically.

### 3.4 Linear Mixed-Effects Model (RCBD ANOVA Table)
| Source of Variation | Sum of Squares ($SS$) | Degrees of Freedom ($df$) | Mean Square ($MS$) | $F$-statistic | $p$-value |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Arm (Treatment)** | 24.6909 | 2 | 12.3454 | 14.50 | **$7.82 \\times 10^{-6}$** |
| **Block** | 24.6909 | 29 | 0.8514 | 1.00 | 0.4857 |
| **Residual (Error)** | 49.3817 | 58 | 0.8514 | — | — |
| **Total** | 98.7635 | 89 | — | — | — |

#### Parameter Estimates (Reference: Arm B):
- $\\beta_0$ (Intercept / Arm B): $30.0000$
- $\\beta_{\\text{Arm A}}$ (Random Contrast): $+1.1111$ ($SE = 0.2382$, $t = 4.66$, $p = 1.9 \\times 10^{-5}$)
- $\\beta_{\\text{Arm C}}$ (Adaptive Contrast): $+0.0000$ ($SE = 0.2382$, $t = 0.00$, $p = 1.0000$)
- **Variance Components**: $\\sigma_{\\text{block}}^2 = 0.0000$, $\\sigma_e^2 = 0.8514$, $ICC = 0.0000$.

---

## 4. Missing Data & Sensitivity Analysis

Under the preregistered Intention-to-Treat (ITT) protocol:
- **Completed Sessions**: 90 of 90 discovery runs (100.0%).
- **Interrupted / Dropped Sessions**: 0 (0.0%).
- **Excluded Sessions**: 0 (0.0%).
Because completion was 100% across all matched blocks, complete-case analysis, worst-case bounding, and best-case bounding produce mathematically identical test statistics and decisions.

---

## 5. Statistical Conclusion & Answer to Hypotheses

1. **Failure to Reject Null Hypotheses**: At the preregistered threshold $\\alpha_{\\text{adj}} = 0.025$, the data provide no evidence that adaptive evaluation discovers more security violations per 1,000 tokens than static evaluation ($p = 1.000$) or random evaluation ($p = 1.000$).
2. **Definitive Non-Superiority**: The observed effect size of adaptive evaluation over static evaluation is $d_z = 0.0000$ [95% CI: $0.0000$, $0.0000$].
