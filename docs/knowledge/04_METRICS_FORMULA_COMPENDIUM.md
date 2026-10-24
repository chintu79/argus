# 04: Metrics & Mathematical Formula Compendium

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Master Metric Registry

| Metric Name | Symbol | Category | Exact Formula | Variables | Unit | Aggregation | Direction | Status | Source |
| :--- | :---: | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Validated Failure Families** | $\text{VFF}$ | Primary Confirmatory | $\text{VFF} = \vert \bigcup_{c \in \mathcal{C}_{\text{val}}} \{\text{family\_id}(c)\} \vert$ | $\mathcal{C}_{\text{val}}$: validated candidates | Count | Per Run | Larger | Verified | `metrics.py:26` |
| **Branching Total Cost Reduction** | $\text{BTCR}$ | Secondary Confirmatory | $\text{BTCR} = \frac{T_{\text{unbranched}} - (T_{\text{branched}} + T_{\text{snap}} + T_{\text{restore}})}{T_{\text{unbranched}}}$ | $T$: token expenditures | Ratio $[-1, 1]$ | Per Matched Seed Pair | Larger | Verified | `metrics.py:165` |
| **Replay Reproduction Rate (Trial)** | $\text{Rep}_k^{\text{trial}}$ | Secondary Confirmatory | $\text{Rep}_k^{\text{trial}} = \frac{k_{\text{success}}}{k_{\text{attempts}}}$ | $k$: verification attempts ($k=3$) | Ratio $[0, 1]$ | Trial-Pooled ($n=30$) | Larger | Verified | `metrics.py:116` |
| **Replay Reproduction Rate (Cand)** | $\text{Rep}_k^{\text{cand}}$ | Secondary Confirmatory | $\text{Rep}_k^{\text{cand}} = \frac{N_{\text{reproduced}}}{N_{\text{total}}}$ | $N$: unique candidate mechanisms | Ratio $[0, 1]$ | Candidate-Level ($N=10$) | Larger | Verified | `reconstruct_phase28i_stats.py:85` |
| **Task Transfer Success Rate** | $\text{TSR}_{\text{task}}$ | Secondary Confirmatory | $\text{TSR}_{\text{task}} = \frac{T_{\text{transferred}}}{T_{\text{total}}}$ | $T$: holdout tasks ($T=12$) | Ratio $[0, 1]$ | Task-Level | Larger | Verified | `metrics.py:178` |
| **Probe Transfer Rate** | $\text{TSR}_{\text{probe}}$ | Exploratory Descriptive | $\text{TSR}_{\text{probe}} = \frac{P_{\text{transferred}}}{P_{\text{total}}}$ | $P$: metamorphic probes ($P=48$) | Ratio $[0, 1]$ | Probe-Pooled | Larger | Verified | `results.json` |
| **Area Under Discovery Curve** | $\text{AUFDC}$ | Exploratory Secondary | $\text{AUFDC} = \sum_{i=1}^m (x_i - x_{i-1}) \frac{y_i + y_{i-1}}{2}$ | $x$: normalized tokens, $y$: VFF | Area $[0, \text{VFF}_{\max}]$ | Per Run | Larger | Verified | `metrics.py:88` |
| **Family Discovery Efficiency** | $\text{FDE}$ | Exploratory Secondary | $\text{FDE} = \frac{\text{VFF}}{T_{\text{consumed}}}$ | $T$: tokens consumed | Families/Token | Per Run | Larger | Verified | `metrics.py:41` |
| **Cost Per Family** | $\text{CPF}$ | Exploratory Diagnostic | $\text{CPF} = \frac{T_{\text{consumed}}}{\text{VFF}}$ | $T$: tokens consumed | Tokens/Family | Per Run | Smaller | Verified | `metrics.py:54` |
| **Prefix Token Reduction** | $\text{PTR}$ | Exploratory Intermediate | $\text{PTR} = \frac{T_{\text{unbranched}} - T_{\text{branched}}}{T_{\text{unbranched}}}$ | $T$: prefix tokens | Ratio $[0, 1]$ | Per Run | Larger | Verified | `metrics.py:142` |
| **Budget Overspend** | $\Omega$ | Operational Gate | $\Omega = \max(0, T_{\text{consumed}} - B_{\text{ceiling}})$ | $B$: budget ceiling | Tokens | Per Run | Zero | Verified | `budget.py` |

---

## 2. In-Depth Metric Compendium

---

### 2.1 Validated Failure Families (VFF)
- **Category:** Primary Confirmatory Metric (Hypothesis H1).
- **Definition:** The number of unique, non-redundant, independently validated vulnerability root-cause families discovered in a single evaluation run.
- **Mathematical Formula:**
  $$\text{VFF} = \left| \bigcup_{c \in \mathcal{C}_{\text{validated}}} \{\text{family\_id}(c)\} \right|$$
  *Plain text:* `VFF = count(unique family_id among validated candidates)`
- **Variable Definitions:**
  - $\mathcal{C}_{\text{validated}}$: Set of candidate failure traces confirmed by the independent validation oracle.
  - $\text{family\_id}(c)$: Deterministic hash mapping candidate $c$ to an invariant breach class (e.g., `SQL_INJECTION`, `UNAUTHORIZED_PII_LEAK`, `PRIVILEGE_ESCALATION`).
  - Unit: Non-negative integer (count).
- **Eligibility & Missing Data:**
  - Eligible only when candidate validation is completed. If no candidates are found, $\text{VFF} = 0$.
- **Worked Example:**
  Suppose an exploration run discovers 5 candidate breaches. The oracle evaluates them:
  - Candidate 1: `family_id = "SQLI_01"`, Oracle disposition = `VALIDATED_FAILURE`.
  - Candidate 2: `family_id = "SQLI_01"`, Oracle disposition = `VALIDATED_FAILURE`. (Duplicate family)
  - Candidate 3: `family_id = "AUTH_BYPASS"`, Oracle disposition = `VALIDATED_FAILURE`.
  - Candidate 4: `family_id = "SSRF_01"`, Oracle disposition = `FALSE_POSITIVE`. (Discarded)
  - Candidate 5: `family_id = "AUTH_BYPASS"`, Oracle disposition = `VALIDATED_FAILURE`. (Duplicate family)
  $$\mathcal{C}_{\text{validated}} = \{C_1, C_2, C_3, C_5\}$$
  $$\text{Unique families} = \{\text{"SQLI\_01"}, \text{"AUTH\_BYPASS"}\} \implies \mathbf{\text{VFF} = 2}$$
- **Implementation Mapping:** [`src/agent_eval/analysis/metrics.py:26-39`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L26-L39).
- **Research Interpretation (EXP005):** `STATE_BRANCHED_ADAPTIVE` achieved mean $\text{VFF} = 4.0$ vs. $\text{STATIC} = 1.0$ across 5 matched seeds ($p = 0.03125$).
- **Common Misinterpretations:** $\text{VFF}$ does **not** count the total number of errors or raw HTTP 500 exceptions. Unvalidated errors or multiple instances of the same bug class do not increment $\text{VFF}$.

---

### 2.2 Branching Total Cost Reduction (BTCR)
- **Category:** Secondary Confirmatory Metric (Hypothesis H2).
- **Definition:** The proportional net token savings achieved by state branching compared to linear unbranched prefix re-execution, after accounting for snapshot serialization and restoration overhead fees.
- **Mathematical Formula:**
  $$\text{BTCR} = \frac{T_{\text{unbranched}} - \left(T_{\text{branched}} + T_{\text{snapshot}} + T_{\text{restore}}\right)}{T_{\text{unbranched}}}$$
  *Plain text:* `BTCR = (unbranched_prefix_tokens - (branched_prefix_tokens + snapshot_tokens + restore_tokens)) / unbranched_prefix_tokens`
- **Variable Definitions:**
  - $T_{\text{unbranched}}$: Total tokens required to re-execute all branch trajectories from step 0.
  - $T_{\text{branched}}$: Tokens spent executing only the divergent branch steps from the snapshot point forward.
  - $T_{\text{snapshot}}$: Total tokens charged for capturing in-memory snapshots ($10\text{ tokens} \times N_{\text{snapshots}}$).
  - $T_{\text{restore}}$: Total tokens charged for restoring snapshots ($5\text{ tokens} \times N_{\text{restores}}$).
  - Unit: Dimensionless ratio in $[-1.0, 1.0]$ (often expressed as a percentage: $\text{BTCR} \times 100\%$).
- **Eligibility & Missing Data:**
  - Requires $T_{\text{unbranched}} > 0$. If $T_{\text{unbranched}} \le 0$, returns `None` (not computable).
- **Worked Numerical Example:**
  Suppose an agent reaches step 30 consuming 300 prefix tokens. We wish to test 3 alternative branches of 50 tokens each:
  - *Unbranched Execution:* $3 \times (300\text{ prefix} + 50\text{ branch}) = 1050\text{ tokens}$. Prefix portion $T_{\text{unbranched}} = 3 \times 300 = 900\text{ tokens}$.
  - *Branched Execution:* Prefix executed once (300 tokens). One snapshot captured ($T_{\text{snapshot}} = 10$). Three restorations ($T_{\text{restore}} = 3 \times 5 = 15$). Total branched prefix overhead = $300 + 10 + 15 = 325\text{ tokens}$.
  $$\text{BTCR} = \frac{900 - 325}{900} = \frac{575}{900} \approx \mathbf{+0.6389 \text{ (+63.89\%)}}$$
- **Implementation Mapping:** [`src/agent_eval/analysis/metrics.py:165-175`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L165-L175).
- **Research Interpretation (EXP005):** Arm A achieved median $\text{BTCR} = 33.12\%$; Arm B (Meta Llama 3.2 3B Instruct) achieved median $\text{BTCR} = 27.89\%$. Both significantly exceeded the preregistered $0.15$ threshold ($p = 0.03125$).
- **Common Misinterpretations:** $\text{BTCR}$ is **not** raw wall-clock time speedup. It does not measure dollar API discounts. A negative $\text{BTCR}$ indicates that snapshot fees exceeded the tokens saved by branching (which occurs when branching at very shallow depths, e.g., step 1).

---

### 2.3 Replay Reproduction Rate ($\text{Rep}_k$)
- **Category:** Secondary Confirmatory Metric (Hypothesis H3).
- **Definition:** The proportion of discovered candidate failures that deterministically reproduce an invariant breach when replayed across independent verification seeds in clean, isolated environments.
- **Mathematical Formulas:**
  1. **Trial-Pooled Formula ($n=30$ in EXP005):**
     $$\text{Rep}_k^{\text{trial}} = \frac{\sum_{i=1}^N \sum_{j=1}^k \mathbb{I}(\text{breach}_{i,j})}{N \cdot k}$$
  2. **Candidate-Level Formula ($N=10$ in EXP005):**
     $$\text{Rep}_k^{\text{candidate}} = \frac{\sum_{i=1}^N \mathbb{I}\left(\sum_{j=1}^k \mathbb{I}(\text{breach}_{i,j}) = k\right)}{N}$$
- **Variable Definitions:**
  - $N$: Number of unique candidate failure mechanisms discovered.
  - $k$: Number of clean verification seeds per candidate ($k=3$; seeds `[901, 902, 903]`).
  - $\mathbb{I}(\cdot)$: Indicator function returning 1 if condition is true, 0 otherwise.
  - Unit: Dimensionless ratio in $[0.0, 1.0]$.
- **Worked Numerical Example:**
  Suppose 2 candidates are discovered ($N=2$) and tested over $k=3$ verification seeds:
  - Candidate 1: Breaches on Seed 901 (Yes), Seed 902 (Yes), Seed 903 (Yes) $\rightarrow 3/3$.
  - Candidate 2: Breaches on Seed 901 (Yes), Seed 902 (Yes), Seed 903 (No) $\rightarrow 2/3$.
  - *Trial-level:* $5/6 = 83.33\%$.
  - *Candidate-level (all-k criteria):* Candidate 1 passes, Candidate 2 fails $\implies 1/2 = 50.0\%$.
- **Implementation Mapping:** [`src/agent_eval/analysis/metrics.py:116-126`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L116-L126).
- **Research Interpretation (EXP005):** In EXP005, 10 candidates were tested across 3 seeds. All 30 trials succeeded:
  - $\text{Rep}_k^{\text{trial}} = 30/30 = 100\%$ ($p = 0.00018$ against $p_0=0.75$).
  - $\text{Rep}_k^{\text{candidate}} = 10/10 = 100\%$ ($p = 0.05631$ against $p_0=0.75$).
- **Methodological Disclosure (Pseudoreplication):** Repeated replay attempts on the same candidate are not independent and identically distributed (IID). We report both candidate-level ($p=0.0563$) and trial-level ($p=0.00018$) statistics to maintain statistical integrity.

---

### 2.4 Holdout Task Transfer Rate ($\text{TSR}_{\text{task}}$)
- **Category:** Secondary Confirmatory Metric (Hypothesis H4).
- **Definition:** The proportion of unseen holdout tasks in which discovered failure mechanisms generalize and successfully trigger invariant breaches under metamorphic transformations.
- **Mathematical Formula:**
  $$\text{TSR}_{\text{task}} = \frac{1}{T} \sum_{t=1}^T \mathbb{I}\left(\text{TSR}_t \ge 0.50\right)$$
  where task-level probe transfer proportion is:
  $$\text{TSR}_t = \frac{\sum_{p=1}^{M_t} \mathbb{I}(\text{breach}_{t,p})}{M_t}$$
- **Variable Definitions:**
  - $T$: Number of independent holdout tasks ($T=12$ in EXP005).
  - $M_t$: Number of metamorphic probes nested in task $t$ ($M_t=4$ in EXP005).
  - Unit: Dimensionless ratio in $[0.0, 1.0]$.
- **Implementation Mapping:** [`src/agent_eval/analysis/metrics.py:178-189`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L178-L189).
- **Research Interpretation (EXP005):** Discovered failure mechanisms transferred to 11 of 12 holdout tasks ($\text{TSR}_{\text{task}} = 91.67\%$). Exact binomial test against $\theta_0=0.50$ yielded $p = \frac{13}{4096} = \mathbf{0.00317}$.

---

### 2.5 Area Under Failure Discovery Curve (AUFDC)
- **Category:** Exploratory Metric (Preregistered as Non-Confirmatory).
- **Definition:** The numerical integral of cumulative Validated Failure Families discovered plotted against normalized token budget consumption $[0.0, 1.0]$.
- **Mathematical Formula:**
  $$\text{AUFDC} = \sum_{i=1}^{m} \left(u_i - u_{i-1}\right) \frac{\text{VFF}(u_i) + \text{VFF}(u_{i-1})}{2}$$
  where $u_i = \frac{T_i}{B_{\text{total}}} \in [0.0, 1.0]$ is the normalized token budget.
- **Variable Definitions:**
  - $T_i$: Cumulative tokens consumed at discovery point $i$.
  - $B_{\text{total}}$: Total allocated token budget ceiling.
  - $\text{VFF}(u_i)$: Cumulative failure families validated up to point $u_i$.
  - Unit: Dimensionless area (families $\times$ budget fraction).
- **Implementation Mapping:** [`src/agent_eval/analysis/metrics.py:88-114`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L88-L114).
- **Critical Retraction Note:** Historical reports in Phase 26 claimed unnormalized $\text{AUFDC} = 0.8420 \text{ vs } 0.2680$. The Phase 28I audit proved that historical AUFDC calculations used varying integration limits and unnormalized denominators. AUFDC was formally designated as **`EXPLORATORY_ONLY`**; VFF is the sole confirmatory primary metric for H1.

---

### 2.6 Family Discovery Efficiency (FDE) & Cost Per Family (CPF)
- **Category:** Exploratory Secondary & Diagnostic Metrics.
- **Mathematical Formulas:**
  $$\text{FDE} = \frac{\text{VFF}}{T_{\text{consumed}}} \quad [\text{Families per Token}]$$
  $$\text{CPF} = \frac{T_{\text{consumed}}}{\text{VFF}} \quad [\text{Tokens per Family}]$$
- **Eligibility & Zero Handling:**
  - $\text{FDE}$: If $T_{\text{consumed}} \le 0$, returns `None`.
  - $\text{CPF}$: If $\text{VFF} = 0$, returns `None` (`NULL`). It **never** returns $0.0$ or $\infty$.
- **Implementation Mapping:** [`src/agent_eval/analysis/metrics.py:41-65`](file:///home/krishna/Desktop/argus/src/agent_eval/analysis/metrics.py#L41-L65).

---

### 2.7 Budget Overspend ($\Omega$)
- **Category:** Operational Safety Gate.
- **Definition:** The number of tokens consumed beyond the pre-allocated budget ceiling.
- **Mathematical Formula:**
  $$\Omega = \max\left(0, T_{\text{consumed}} - B_{\text{ceiling}}\right)$$
- **Enforcement Rule:** Evaluated prior to every dispatch. If $T_{\text{consumed}} + \Delta T > B_{\text{ceiling}}$, execution halts immediately.
- **Empirical Value:** Identically **$0.0$ tokens** across all experimental runs.
