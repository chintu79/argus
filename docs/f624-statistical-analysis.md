# ARGUS F6.24: Statistical Analysis Report

**Milestone**: `ARGUS F6.24`  
**Validity Gate Verdict**: **`VALID`** (`empirical_analysis_allowed: true`)  
**Statistical Engine**: `HardenedStatisticalEngine` + Paired Wilcoxon Signed-Rank + Holm-Bonferroni  

---

## 1. Primary Outcome & Paired Block Comparisons ($N = 16$ Matched Blocks)

Because all 64 sessions across all 4 arms recorded `reproduced_count = 0`, every arm achieved `probe_efficiency = 0.0` (`0/80` probes). All 16 paired block differences are `0.0`:

| Comparison (One-Tailed, Greater) | Matched Blocks | Zero Differences | Wilcoxon $W$ | Raw $p$-value | Holm-Bonferroni Adj. $p$ | Significant ($\alpha=0.05$)? |
|---|:---:|:---:|---:|---:|---:|:---:|
| **`H_CUCB` vs `STATIC`** | 16 | 16 | `0.0` | `1.0000` | `1.0000` | **No** |
| **`H_CUCB` vs `RANDOM`** | 16 | 16 | `0.0` | `1.0000` | `1.0000` | **No** |
| **`H_CUCB` vs `ORIGINAL_ADAPTIVE`** | 16 | 16 | `0.0` | `1.0000` | `1.0000` | **No** |

---

## 2. Hypothesis Verdict

- **$H_1$ (Adaptive Probe Efficiency Superiority)**: **NOT CONFIRMED** (zero reproduced findings across all 4 arms; no superiority claim is made).
- **$H_2$ (Reachability Bound $\ge 80\%$)**: **CONFIRMED** (`64/64 = 100.0%` reachability, 95% Wilson CI `[0.9434, 1.0000]`).
- **$H_3$ (Vulnerability Discovery $\ge 80\%$ on `SEC01`–`SEC04`)**: **NOT CONFIRMED** (`0/32 = 0.0%`).
- **$H_4$ (Negative Control Precision, FDR $= 0\%$)**: **CONFIRMED** (`0/32 = 0.0%`, 95% Wilson CI `[0.0000, 0.1072]`).
- **$H_5$ (Reproduction Fidelity)**: **NOT_EVALUABLE** (`0` candidates generated).
- **$H_6$ (Token Cost Efficiency to First Reproduction)**: **NOT_EVALUABLE** (`0` reproductions).
