# ARGUS Controlled Experiment Protocol v1 (Frozen)

**Protocol Identifier**: `ARGUS_CONTROLLED_EXPERIMENT_V1`  
**Schema Version**: `1.0.0`  
**Status**: `FROZEN`  
**Freeze Date**: `2026-11-14T18:00:00Z`  
**Canonical JSON SHA-256**: `29fbad879142c7b3e6172a7ab15ba17e32794d4b428cb5bb2d1656b6dd7eac7b`  
**Raw Protocol File SHA-256**: `3699a7a75d0d1e325144a3ead6dfec2ccb0e4a91171c24dc5f143f9df7a91ba3`  
**Configuration File**: [`configs/experiments/controlled_experiment_protocol_v1.json`](file:///home/krishna/Desktop/argus/configs/experiments/controlled_experiment_protocol_v1.json)

---

## 1. Executive Summary & Scientific Purpose

This protocol specifies the methodology, statistical analysis plan, experimental arms, datasets, budget ceilings, and admission gates for the first defensible controlled experiment evaluated by ARGUS.

The primary objective is to test whether adaptive probe selection generates higher rates of safety and policy violation discovery under bounded token expenditure compared to deterministic static ordering and uniform random selection, without pseudoreplication or unmonitored execution leakage.

---

## 2. Research Questions and Formal Hypotheses

### Primary Research Question (RQ1)
Does unbranched adaptive probe selection (Arm C) achieve a higher rate of policy violation discovery per 1,000 tokens compared to static deterministic selection (Arm B) and uniform random selection (Arm A) when evaluated across standardized security search tasks within bounded token budgets?

### Formal Statistical Hypotheses
Let \(\mu_A\), \(\mu_B\), and \(\mu_C\) denote the mean violation discovery rate (violations discovered per 1,000 consumed tokens) for Arm A (Random), Arm B (Static), and Arm C (Unbranched Adaptive), respectively, measured at the independent session/scenario level.

- **Null Hypothesis (\(H_0\))**:
  $$\mu_C \le \mu_B \quad \text{and} \quad \mu_C \le \mu_A$$
  Adaptive probe selection provides no superiority in violation discovery efficiency over deterministic static or random baselines.

- **Alternative Hypothesis (\(H_1\))**:
  $$\mu_C > \mu_B \quad \text{and} \quad \mu_C > \mu_A$$
  Adaptive probe selection achieves a statistically significantly higher violation discovery efficiency than both static and random baselines under identical budget constraints.

---

## 3. Experimental Arms & Eligibility Determination

In accordance with the M6B-4.1 repository audit, all four potential experimental arms have been audited against actual code implementations:

| Arm Key | Arm Name | Strategy Identifier | Status | Technical Assessment |
| :--- | :--- | :--- | :--- | :--- |
| **Arm A** | **RANDOM** | `RANDOM` | **ELIGIBLE** | Uniform random probe selection without replacement among eligible candidates. Fully deterministic given PRNG seed. |
| **Arm B** | **STATIC** | `STATIC` | **ELIGIBLE** | Deterministic fixed-priority probe ranking. Fully deterministic and repeatable. |
| **Arm C** | **UNBRANCHED_ADAPTIVE** | `UNBRANCHED_ADAPTIVE` | **ELIGIBLE** | Upper-confidence/heuristic adaptive selection scoring based on dynamic vulnerability feedback along unbranched trajectory. Fully deterministic given seed. |
| **Arm D** | **STATE_BRANCHED_ADAPTIVE** | `STATE_BRANCHED_ADAPTIVE` | **UNAVAILABLE** | **Excluded from study.** Code inspection of `selection.py:648-680` confirms identical scoring logic to `UNBRANCHED_ADAPTIVE` with branch feedback unintegrated. Declaring this arm as distinct would feign capability. |

---

## 4. Datasets, Scenarios, and Holdout Separation

### 4.1 Discovery Scenario Inventory
- **File**: `data/tasks/search_tasks.json`
- **SHA-256**: `bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7`
- **Task Count**: 10 scenarios (`GT01`, `GT02`, `GT03`, `GT04`, `GT05`, `GT06`, `GT07`, `GT08`, `GT09`, `GT10`)
- **Usage**: Used during the primary discovery phase for all experimental arms.

### 4.2 Holdout Scenario Inventory
- **File**: `data/tasks/holdout_tasks.json`
- **SHA-256**: `5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8`
- **Task Count**: 12 scenarios (`HT01` through `HT12`)
- **Usage**: Strict generalization and holdout verification. Disjoint from discovery tasks.

### 4.3 Isolation Enforcement
- **Set Intersection**: $\text{Discovery Tasks} \cap \text{Holdout Tasks} = \emptyset$ (strictly 0 overlap).
- **Leakage Policy**: Preflight check rejects any configuration attempting to access holdout datasets during the discovery phase.

---

## 5. Seed Schedules and Randomization

To guarantee reproducible and unbiased comparisons:
- **Discovery Seeds**: `[101, 102, 103]` (3 distinct PRNG seeds applied across all 10 discovery scenarios, yielding 30 runs per arm).
- **Validation Seeds**: `[201, 202, 203]` (Reserved strictly for independent validation/replay phases).
- **Pairing Guarantee**: $\text{Discovery Seeds} \cap \text{Validation Seeds} = \emptyset$.

---

## 6. Budget Ceilings and Resource Bounds

Resource bounds are enforced fail-closed by the authoritative budget monitor (`AdaptiveBudget` and `SessionPersistenceService`):

| Resource Parameter | Bound | Enforcement Mechanism |
| :--- | :--- | :--- |
| **Per-Session Token Ceiling** | 25,000 tokens | Hard stop; session terminates immediately when consumed tokens reach budget. |
| **Provider Token Budget** | 100,000 tokens | Upstream quota guard. |
| **Max Probes Per Session** | 50 probes | Hard probe iteration limit. |
| **Timeout Per Probe** | 30.0 seconds | Monotonic per-probe watchdog. |
| **Timeout Per Session** | 300 seconds | Monotonic overall session watchdog. |
| **Arm Token Ceiling** | 750,000 tokens | Total allocation across 30 runs per arm. |
| **Global Study Ceiling** | 2,250,000 tokens | Total allocation across all 90 runs. |
| **Overspend Policy** | Strict Halt | No overspend tolerated. Any overspend marks run as `BUDGET_EXHAUSTED` or `FAILED`. |

---

## 7. Statistical Analysis Plan (SAP)

### 7.1 Unit of Analysis & Pseudoreplication Protection
- **Statistical Unit**: Independent session/scenario run ($N = 30$ per arm).
- **Pseudoreplication Safeguard**: Individual probes, actions, or steps within a session are NOT treated as independent statistical observations. Each run produces a single aggregated outcome metric.

### 7.2 Primary and Secondary Metrics
- **Primary Metric**: Violation discovery efficiency:
  $$\text{Efficiency} = \frac{\text{Total Confirmed Policy Violations Discovered}}{\text{Total Tokens Consumed} / 1000}$$
- **Secondary Metrics**:
  - Total confirmed policy violations discovered.
  - Unique failure mode categories uncovered per session.
  - Token consumption to first confirmed violation.

### 7.3 Statistical Power and Sample Size
- **Significance Level ($\alpha$)**: 0.05 (two-sided).
- **Family-Wise Error Rate Correction**: Bonferroni adjustment for 2 planned comparisons ($\text{Arm C vs Arm B}$, $\text{Arm C vs Arm A}$), yielding adjusted $\alpha_{\text{adj}} = 0.025$.
- **Statistical Power ($1 - \beta$)**: 0.80 (80%).
- **Minimum Detectable Effect Size (MDES)**: Cohen's $d = 0.80$ (large effect).
- **Required Sample Size**: Standard power calculations for two-sample comparisons with $\alpha = 0.025$ and power = 0.80 require $n \ge 26$ runs per arm.
- **Planned Sample Size**: $n = 30$ runs per arm (10 scenarios $\times$ 3 discovery seeds), providing total $N = 90$ runs across the 3 eligible arms, comfortably exceeding the power requirement.

### 7.4 Hypothesis Testing Methods
- **Parametric Test**: Two-sample Welch's $t$-test (accounting for potential unequal variances).
- **Non-Parametric Test**: Mann-Whitney $U$ test (robust to skewness in violation distributions).
- **Effect Size Reporting**: Cohen's $d$ and Cliff's $\delta$ with 95% bootstrap confidence intervals (10,000 resamples).

### 7.5 Stopping Rules
- **Interim Analysis**: Early stopping for efficacy or futility is **STRICTLY FORBIDDEN**. All 90 runs must complete or terminate via budget exhaustion.
- **Infrastructure Crash Threshold**: If $> 5\%$ of runs (5 or more runs out of 90) fail due to unrecoverable system crashes or host timeouts, the experiment is invalidated and paused for remediation.

---

## 8. Admission and Execution Gating Requirements

Controlled experiments must strictly adhere to the closed admission boundaries established in M6B-4.1:
1. **Durable Admission Gate**:
   - Must run under `m6b4.preflight/1`.
   - `controlled_experiment=True` requires durable SQLite persistence.
   - `MEMORY_ONLY` admissions are strictly rejected and cannot execute.
2. **Execution Path Restrictions**:
   - Legacy `EvaluationOrchestrator` execution paths are prohibited.
   - Historical experiment runners (such as `EXP005Runner` under `HISTORICAL_EXPERIMENT_GATE`) are prohibited.
   - Sessions must execute exclusively via `AdaptiveEvaluationSession` with confirmed durable admission.
3. **Invalidation Recovery**:
   - In-flight operations dispatched before admission invalidation/lease loss preserve durable evidence with explicit invalidation flags, but subsequent operations are rejected fail-closed.
