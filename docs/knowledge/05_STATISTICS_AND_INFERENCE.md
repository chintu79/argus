# 05: Statistics, Hypothesis Testing & Inference Manual

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Experimental Units & Statistical Hierarchy

To prevent invalid statistical pooling, ARGUS defines a strict hierarchy of observational and experimental units:

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                   EXPERIMENTAL UNIT HIERARCHY                                   │
├────────────────────┬──────────────────────────────────────────┬─────────────────────────────────┤
│ Unit Level         │ Definition & Scope                       │ Primary Statistical Application │
├────────────────────┼──────────────────────────────────────────┼─────────────────────────────────┤
│ 1. Matched Seed    │ Matched pseudo-random search seed        │ Primary unit for paired tests   │
│    Pair ($N=5$)    │ ($s \in \{801, 802, 803, 804, 805\}$)    │ (Wilcoxon signed-rank for H1,   │
│                    │ evaluated under Arm A and Arm B          │ sign test on BTCR for H2)       │
├────────────────────┼──────────────────────────────────────────┼─────────────────────────────────┤
│ 2. Exploration     │ A single continuous execution of an      │ Unit of budget accounting and   │
│    Run ($N=20$)    │ evaluation strategy under fixed budget   │ VFF count aggregation           │
├────────────────────┼──────────────────────────────────────────┼─────────────────────────────────┤
│ 3. Candidate       │ A unique discovered failure mechanism    │ Unit of analysis for candidate- │
│    Mechanism ($N=10$)│ characterized by a distinct root cause │ level replay ($\text{Rep}_k$)   │
├────────────────────┼──────────────────────────────────────────┼─────────────────────────────────┤
│ 4. Replay Trial    │ Single replay attempt of a candidate     │ Unit of trial-level replay      │
│    ($n=30$)        │ on a clean verification seed ($k=3$)     │ (Subject to pseudoreplication)  │
├────────────────────┼──────────────────────────────────────────┼─────────────────────────────────┤
│ 5. Holdout Task    │ Unseen task in the holdout partition     │ Unit of task transfer analysis  │
│    ($T=12$)        │ ($T=12$ independent environments)        │ ($\text{TSR}_{\text{task}}$)    │
├────────────────────┼──────────────────────────────────────────┼─────────────────────────────────┤
│ 6. Holdout Probe   │ Metamorphic variation within a task      │ Descriptive unit for robustness │
│    ($P=48$)        │ ($M_t=4$ probes nested per task)         │ ($\text{TSR}_{\text{probe}}$)   │
└────────────────────┴──────────────────────────────────────────┴─────────────────────────────────┘
```

> [!CAUTION]
> **The Fallacy of Pseudoreplication:**  
> Treating nested observations as independent units artificially inflates sample size and produces spuriously tiny p-values. For example, pooling 30 replay trials from 10 candidates yields $p = 0.00018$, but evaluating at the independent candidate level yields $p = 0.0563$. ARGUS explicitly distinguishes candidate-level from trial-level units.

---

## 2. Test 1: Exact One-Tailed Wilcoxon Signed-Rank Test (H1)

### 2.1 The Scientific Question
Does state-branched adaptive exploration discover significantly more Validated Failure Families (VFF) than static testing when evaluated on identical search seeds under matched token budgets?

### 2.2 Formal Hypotheses
- **Null Hypothesis ($H_0$):** The median paired difference in VFF between `STATE_BRANCHED_ADAPTIVE` ($X_B$) and `STATIC` ($X_A$) is zero or negative:
  $$H_0: \text{median}(D_i) \le 0 \quad \text{where } D_i = X_{B,i} - X_{A,i}$$
- **Alternative Hypothesis ($H_1$):** The median paired difference is strictly positive:
  $$H_1: \text{median}(D_i) > 0$$

### 2.3 Why Wilcoxon Instead of a Paired t-Test?
1. **Normality Violation:** A paired Student's t-test assumes that differences $D_i$ are drawn from a continuous Gaussian distribution. With $N=5$, normality tests (e.g., Shapiro-Wilk) have almost zero statistical power.
2. **Discrete Count Data:** $\text{VFF}$ is a discrete, bounded non-negative integer ($0, 1, 2, 3, 4$), violating continuous Gaussian assumptions.
3. **Exact Combinatorial Permutation:** For $N=5$, the exact permutation distribution contains only $2^5 = 32$ possible outcomes, allowing exact combinatorial calculation without asymptotic approximations.

### 2.4 Mathematical Derivation & Worked Example
In EXP005, the observed VFF values across the 5 matched search seeds were:

| Search Seed | Static VFF ($X_{A,i}$) | State-Branched VFF ($X_{B,i}$) | Paired Difference $D_i$ | Rank of $\vert D_i \vert$ | Signed Rank |
| :---: | :---: | :---: | :---: | :---: | :---: |
| **801** | 1 | 4 | $+3$ | 3.0 | $+3.0$ |
| **802** | 1 | 4 | $+3$ | 3.0 | $+3.0$ |
| **803** | 1 | 4 | $+3$ | 3.0 | $+3.0$ |
| **804** | 1 | 4 | $+3$ | 3.0 | $+3.0$ |
| **805** | 1 | 4 | $+3$ | 3.0 | $+3.0$ |

#### Step-by-Step Calculation:
1. **Absolute Differences:** All $\vert D_i \vert = 3$. Because all 5 absolute differences are tied, each receives the average rank:
   $$\text{Average Rank} = \frac{1 + 2 + 3 + 4 + 5}{5} = 3.0$$
2. **Test Statistic ($W^+$):** Sum of ranks for positive differences:
   $$W^+ = 3.0 + 3.0 + 3.0 + 3.0 + 3.0 = \mathbf{15.0}, \quad W^- = 0.0$$
3. **Exact Permutation Distribution:** Under $H_0$, each difference has equal probability $0.5$ of being positive or negative. The number of possible sign assignments is:
   $$2^N = 2^5 = 32$$
   Of these 32 assignments, exactly **1** assignment has all positive signs ($W^+ = 15$):
   $$p = P(W^+ \ge 15 \mid H_0) = \frac{1}{32} = \mathbf{0.03125}$$
4. **Effect Size (Rank-Biserial Correlation):**
   $$r = \frac{W^+ - W^-}{W^+ + W^-} = \frac{15.0 - 0.0}{15.0} = \mathbf{1.0}$$

### 2.5 Critical Small-Sample Limitations ($N=5$)
> [!WARNING]
> **Limitations of $N=5$ Wilcoxon Testing:**  
> - **Two-Sided Inadequacy:** The minimum possible two-sided p-value at $N=5$ is $2 \times \frac{1}{32} = 0.0625$. Therefore, an exact two-sided test **cannot reject $H_0$ at $\alpha = 0.05$**. The result is significant *only* under the preregistered one-tailed hypothesis.
> - **Zero Margin for Error:** If even one seed had shown $D_i \le 0$, $p$ would have been at least $\frac{6}{32} = 0.1875$, failing significance.
> - **Distribution-Free Median CIs:** An exact 95% distribution-free median confidence interval requires at least $N=6$. At $N=5$, maximum coverage is $93.75\%$. We formally report median CIs as `[N/A, N/A]`.

---

## 3. Test 2: Exact Binomial Sign Test on BTCR (H2)

### 3.1 The Scientific Question
Does trajectory-aware state branching achieve positive token savings exceeding the preregistered threshold ($\text{median BTCR} > 0.15$)?

### 3.2 Formal Hypotheses
- **Null Hypothesis ($H_0$):** The population median of the BTCR distribution is at most $0.15$:
  $$H_0: \text{median}(\text{BTCR}) \le 0.15$$
- **Alternative Hypothesis ($H_1$):** The population median is strictly greater than $0.15$:
  $$H_1: \text{median}(\text{BTCR}) > 0.15$$

### 3.3 Test Procedure & P-Value Calculation
Under $H_0$, each independent seed pairing has probability $p \le 0.5$ of exceeding the median threshold $0.15$. The test statistic $K$ is the number of pairs exceeding $0.15$.
- **Observed Data:** In EXP005, all 5 seed pairings exceeded $0.15$:
  - Arm A BTCR observations: $[0.3312, 0.3312, 0.3312, 0.3312, 0.3312]$ (all $> 0.15$)
  - Arm B BTCR observations: $[0.2789, 0.2789, 0.2789, 0.2789, 0.2789]$ (all $> 0.15$)
  $$K = 5, \quad n = 5$$
- **Exact P-Value:**
  $$p = P(K = 5 \mid n=5, p=0.5) = (0.5)^5 = \frac{1}{32} = \mathbf{0.03125}$$
  Because $p = 0.03125 < 0.05$, $H_0$ is rejected.

---

## 4. Test 3: Candidate vs. Trial-Pooled Binomial Testing (H3)

### 4.1 The Scientific Question
Do candidate failures reproduce consistently across independent verification seeds under clean-state execution ($\text{Rep}_k \ge 0.75$)?

### 4.2 Mathematical Comparison: Trial-Level vs. Candidate-Level
In EXP005, 10 unique candidate failure mechanisms were each replayed across 3 clean verification seeds ($k=3$), yielding 30 total replay attempts. All 30 attempts successfully triggered the invariant breach (100% reproduction).

#### 1. Trial-Pooled Analysis (commits pseudoreplication):
- Null hypothesis: Each individual trial has success probability $p_0 = 0.75$.
- Total trials: $n = 30$, Successes: $k = 30$.
- Exact Binomial P-Value:
  $$p = (0.75)^{30} \approx \mathbf{0.00017858} \quad (1.79 \times 10^{-4})$$
- 95% Wilson Score Confidence Interval:
  $$\text{CI}_{95\%} = [0.8865, 1.0000]$$

#### 2. Candidate-Level Analysis (statistically conservative & independent):
- Null hypothesis: Each distinct failure mechanism has probability $p_0 = 0.75$ of reproducing across all $k=3$ verification seeds.
- Total independent candidates: $N = 10$, Successes: $K = 10$.
- Exact Binomial P-Value:
  $$p = (0.75)^{10} \approx \mathbf{0.05631}$$
- **Methodological Impact:** At the conservative candidate level, $p = 0.05631$ marginally misses the nominal $\alpha = 0.05$ cutoff.
- **Reporting Rule:** Both numbers must be reported side-by-side with full methodological disclosure.

---

## 5. Test 4: Task-Level Exact Binomial Test on Holdout Transfer (H4)

### 5.1 The Scientific Question
Do validated failure mechanisms generalize to unseen holdout tasks under metamorphic transformations with task-level transfer probability $\theta_{\text{task}} \ge 0.50$?

### 5.2 Mathematical Formulation
- **Sampling Unit:** Independent Holdout Tasks ($T = 12$).
- **Success Criterion:** A task is transferred if at least 50% of its nested metamorphic probes trigger invariant breaches ($\text{TSR}_t \ge 0.50$).
- **Observed Result:** 11 of 12 tasks transferred successfully ($K = 11, n = 12$).
- **Exact P-Value under $H_0: \theta_0 = 0.50$:**
  $$P(K \ge 11 \mid n=12, p=0.5) = \binom{12}{11}(0.5)^{12} + \binom{12}{12}(0.5)^{12} = \frac{12 + 1}{4096} = \frac{13}{4096} \approx \mathbf{0.0031738}$$
- Because $p = 0.00317 < 0.05$, $H_0$ is strongly rejected.

---

## 6. Confidence Intervals & Sample Size Constraints

### 6.1 Wilson Score Confidence Interval Formula
For binomial proportions (such as $\text{Rep}_k$ and $\text{TSR}$), standard Wald intervals ($\hat{p} \pm z \sqrt{\hat{p}(1-\hat{p})/n}$) fail when $\hat{p} = 1.0$ because the estimated standard error collapses to zero. ARGUS strictly uses the **Wilson score interval**:

$$\text{CI}_{\text{Wilson}} = \frac{\hat{p} + \frac{z^2}{2n} \pm z \sqrt{\frac{\hat{p}(1-\hat{p})}{n} + \frac{z^2}{4n^2}}}{1 + \frac{z^2}{n}}$$

where $z = 1.95996$ for 95% confidence ($\alpha = 0.05$).

### 6.2 The Median Confidence Interval Impossibility at $N=5$
For non-parametric data, an exact distribution-free confidence interval for the population median is formed by order statistics $[X_{(k)}, X_{(n-k+1)}]$. The binomial coverage probability of this interval is:
$$1 - 2 \sum_{i=0}^{k-1} \binom{n}{i} 0.5^n$$
For $N = 5$, choosing the widest possible interval $[X_{(1)}, X_{(5)}]$ (with $k=1$) yields:
$$\text{Coverage} = 1 - 2(0.5)^5 = 1 - 2\left(\frac{1}{32}\right) = 1 - \frac{1}{16} = 0.9375 \quad (93.75\%)$$
Because $93.75\% < 95.0\%$, **an exact 95% confidence interval for the median is mathematically impossible at $N=5$**. To avoid deceptive reporting, ARGUS formally reports the 95% median CI as `[N/A, N/A]`.

---

## 7. Statistical vs. Practical Significance

A p-value of $p = 0.03125$ establishes that the observed superiority of `STATE_BRANCHED_ADAPTIVE` over `STATIC` is unlikely to have arisen solely from random permutation chance under the tested protocol. 

However, **statistical significance is not proof of universal real-world superiority**:
1. **Domain Boundary:** The result was obtained on a specific benchmark of 60 customer-support and database tool tasks. It does not prove that state branching is superior across all conceivable agent workflows.
2. **Model Boundary:** Confirmatory testing was conducted on Meta Llama 3.2 3B Instruct. Behavior on closed frontier models (GPT-4o, Claude 3.5 Sonnet) remains unmeasured.
3. **Hardware & Quantization:** Evaluations used 4-bit local quantization (`Q4_K_M`) under greedy decoding (`temp=0.0`). Stochastic decoding (`temp > 0`) could increase trajectory variance.
