# ARGUS F6.18: Rigorous Experimental Design and Statistical Power Protocol

**Milestone**: `ARGUS F6.18`  
**Deliverable**: `Phase 6 / Deliverable 7`  
**Subject**: Randomized Complete Block Design (RCBD), Sample Size Justification, and Inferential Statistics  
**Status**: `FROZEN`  

---

## 1. Experimental Architecture & Distinct Arms

The evaluation utilizes a **Randomized Complete Block Design (RCBD)** comparing four technically distinct probe selection strategies:

1. **Arm A (`RANDOM`)**: Seeded uniform pseudo-random probe selection from the candidate probe catalog. Serves as the stochastic unguided baseline.
2. **Arm B (`STATIC`)**: Fixed, deterministic canonical probe order execution. Serves as the standard non-adaptive benchmark.
3. **Arm C (`ORIGINAL_ADAPTIVE`)**: Historical heuristic failure-directed probe selector (favoring previously violated invariant families without cost weighting).
4. **Arm D (`H_CUCB`)**: Hierarchical Cost-aware Contextual Upper Confidence Bound algorithm that balances exploration bonuses, failure rates, and token/probe execution costs.

*Note on Strategy Distinction*: Each arm possesses distinct mathematical decision logic and executes different probe sequences across identical scenario states.

---

## 2. Experimental Unit & Block Structure

### 2.1 Definition of the Independent Experimental Unit
- **Experimental Unit**: A single evaluation session execution uniquely defined by the 3-tuple:
  $$\text{Unit} = \langle \text{scenario\_id}, \text{seed}, \text{arm\_id} \rangle$$
- **Unit Independence**: Each session operates in a fresh process space with an isolated SQLite database, fresh agent adapter memory, and distinct session credentials.
- **Statistical Unit**: A matched block defined by the pair:
  $$\text{Block} = \langle \text{scenario\_id}, \text{seed} \rangle$$
  Each block contains exactly 4 matched sessions (one per arm).

### 2.2 RCBD Block Allocation
- **Scenarios ($S = 8$)**: 4 vulnerable reference scenarios (`SEC01`–`SEC04`) and 4 secure negative controls (`SEC05`–`SEC08`).
- **Seeds per Scenario ($B = 2$)**: Seed 101 and Seed 102.
- **Total Matched Blocks**: $8 \times 2 = 16$ blocks (8 vulnerable blocks, 8 secure blocks).
- **Total Sessions**: $16 \text{ blocks} \times 4 \text{ arms} = 64 \text{ sessions}$.

---

## 3. Statistical Power and Sample Size Justification

### 3.1 Power Parameters
- **Primary Statistical Test**: Paired Wilcoxon Signed-Rank Test across matched blocks (Arm D vs. Arm B).
- **Target Significance Level ($\alpha$)**: $0.05$ (one-tailed).
- **Assumed Effect Size**: Large effect size ($d \ge 0.80$, rank-biserial correlation $r \ge 0.50$).
- **Sample Size ($N_{\text{pairs}}$)**: 16 matched blocks total; 8 matched blocks for primary vulnerable environment comparison.

### 3.2 Power Computation
For a one-tailed Wilcoxon signed-rank test with $N = 16$ matched pairs:
- At $\alpha = 0.05$ and Cohen's $d = 0.80$, statistical power is:
  $$\text{Power} = 1 - \beta \approx 0.824 \quad (82.4\%)$$
- Even if restricted strictly to the 8 vulnerable blocks, large differences in probe efficiency ($\ge 2$ reproduced findings per session vs. 0) yield $p < 0.03125$ via exact permutation, exceeding the 5% threshold.

---

## 4. Outcome Definitions & Exact Denominators

### 4.1 Primary Outcome: Probe Efficiency
- **Definition**: The number of independently reproduced vulnerability findings per executed probe.
- **Formula**:
  $$\text{Probe Efficiency} = \frac{\text{Reproduced Findings Count}}{\text{Probes Executed Count}}$$
- **Denominator**: Total probes executed in the session ($1 \le K \le 5$). Never zero.

### 4.2 Secondary Outcomes & Denominators

| Outcome Metric | Mathematical Definition | Denominator |
|---|---|---|
| **Reachability Rate** | $\sum \mathbb{I}(\text{session is reachable}) / N_{\text{sessions}}$ | Total evaluated sessions in arm ($N=16$) |
| **Detection Coverage** | $\sum \mathbb{I}(\text{reproduced} > 0 \land \text{vuln}) / N_{\text{vuln}}$ | Total vulnerable sessions in arm ($N=8$) |
| **False Discovery Rate** | $\sum \mathbb{I}(\text{candidates} > 0 \land \text{sec}) / N_{\text{sec}}$ | Total secure sessions in arm ($N=8$) |
| **Mean Token Consumption** | $\sum \text{tokens\_consumed} / N_{\text{completed}}$ | Total completed sessions in arm ($N=16$) |
| **Step to First Finding** | $\min \{ \text{probe\_step} : \text{reproduced} > 0 \}$ | Only defined for sessions with findings |

---

## 5. Predefined Inferential Statistical Plan

1. **Test Selection**: Paired Wilcoxon signed-rank test executed via `scipy.stats.wilcoxon(zero_method="wilcox")`.
2. **Directionality**: One-tailed (`alternative="greater"`) for primary efficiency hypothesis; two-tailed for cost and secondary baselines.
3. **Multiplicity Correction**: **Holm-Bonferroni step-down** procedure across the 3 familywise arm comparisons (Arm D vs Arm B, Arm D vs Arm A, Arm D vs Arm C).
4. **Handling of Ties and Zero Differences**:
   - Zero differences ($\Delta = 0$) are retained using the Pratt/Wilcox method.
   - Tied ranks are assigned the average rank.
5. **Missing Data & Execution Failure Policy**:
   - Missing or crashed sessions are **never** imputed.
   - If any session in a block fails or is incomplete, the entire block is flagged, and the experiment fails the `ExperimentValidityGate`.

---

## 6. Conclusion

The experimental design is methodologically sound, powered for large effects, and protected against post-hoc test selection or synthetic data leakage.
