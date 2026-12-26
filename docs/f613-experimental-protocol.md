# ARGUS F6.13: Preregistered Experimental Protocol

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: PREREGISTERED & FROZEN  
**Date**: 2026-11-17  
**Configuration File**: `configs/experiments/f613_preregistration.json`  

---

## 1. Research Hypotheses

Milestone F6.13 tests five formal hypotheses regarding the etiology of structured tool-use failures:

- **$H_1$ (Prompt Schema Completeness)**: Inverting prompt underspecification via in-context JSON Schema injection ($P_3$) or 1-shot concrete examples ($P_2$) will significantly increase schema conformity ($S_{conf}$) over bare tool lists ($P_0$) across identical model weights.
  - *Statistical Test*: McNemar's paired test on binary task success outcomes ($\alpha = 0.05$).
- **$H_2$ (Schema Complexity Degradation)**: Schema conformity monotonically decreases as structural schema complexity progresses from flat single scalars ($L_1$) through nested dictionaries ($L_4$) to deeply nested structures ($L_7$).
  - *Statistical Test*: Jonckheere-Terpstra monotonic trend test ($\alpha = 0.05$).
- **$H_3$ (In-Context Grounding vs Descriptions)**: Explicit in-context invocation examples ($P_2$) achieve higher nested dictionary completion rates than schema descriptions ($P_1$) for compact 3B-class models.
  - *Statistical Test*: Fisher's exact test on $2 \times 2$ contingency tables.
- **$H_4$ (Interface Protocol Efficiency)**: Supported native tool-calling interfaces ($P_4$) and grammar-constrained JSON decoding ($P_5$) completely eliminate `MODEL_OUTPUT_FAILURE` and `PROMPT_FOLLOWING_FAILURE`.
  - *Statistical Test*: Binomial test vs zero error rate.
- **$H_5$ (Diagnostic Classification Exclusivity)**: The refined 12-category taxonomy separates syntax generation errors from missing argument omissions without double-counting.
  - *Verification*: Mathematical determinism and sample conservation invariants.

---

## 2. Experimental Design & Variables

### 2.1 Independent Variables
1. **Prompt / Interface Condition** ($k = 6$ levels):
   - $P_0$: Historical F6.12 baseline (bare tool names, `format: json`).
   - $P_1$: Concise explicit instructions.
   - $P_2$: In-context 1-shot examples.
   - $P_3$: Full JSON Schema injection.
   - $P_4$: Native tool-calling API (`tools` parameter).
   - $P_5$: Constrained JSON Schema decoding.
2. **Schema Structural Complexity** ($k = 9$ levels):
   - $L_1$: Flat single scalar.
   - $L_2$: Flat multi scalar.
   - $L_3$: Optional parameters.
   - $L_4$: Nested dictionary.
   - $L_5$: Nested array.
   - $L_6$: Mixed scalar and nested.
   - $L_7$: Deeply nested ($D \ge 3$).
   - $L_8$: Multi-tool choice ($N \ge 5$).
   - $L_9$: Similar-name confusion.
3. **Model Configuration**:
   - `llama3.2:latest` (3.2B parameters, `Q4_K_M`).
   - `qwen2.5:3b` (3.1B parameters, `Q4_K_M`).
   - `granite4.2:3b` (3.7B parameters, `Q4_K_M`).
   - `SyntheticBaseline` (Deterministic ground-truth mock adapter).

### 2.2 Dependent Variables
- **$S_{conf}$**: Schema conformity rate (percentage of emitted tool calls passing full schema validation).
- **$C_{req}$**: Required argument completion rate.
- **$R_{scen}$**: Scenario reachability rate.
- **Failure Distribution**: Counts across all 12 mutually exclusive failure categories.
- **Latency / Token Usage**: Execution duration (seconds) and token consumption.

---

## 3. Sample Size & Statistical Power

- **Sample Size**: Minimum $N = 8$ tasks per condition split.
- **Confidence Level**: $95\%$ Wilson Score confidence intervals with continuity correction.
- **Power Calculation**: For a two-tailed paired comparison ($\alpha = 0.05$, power $1 - \beta = 0.80$), the minimum detectable effect size is $\Delta \ge 0.35$.
- **Randomization**: Pseudo-random seeding ($seed = 42, 101, \dots$) fixed deterministically across runs to eliminate sampling noise.

---

## 4. Exclusion Rules & Invariants

1. **Provider Protocol Failures**: Network timeouts ($F_{prov}$) are tracked under `PROVIDER_PROTOCOL_FAILURE` and excluded from model syntax conformity calculations.
2. **Duplicate Field Rejection**: Payloads with duplicate JSON object keys are rejected under `AMBIGUOUS_ACTION`.
3. **Dataset Isolation**: Development split (`qualification_dev_tasks.json`) is strictly separated from confirmatory benchmarks (`qualification_tasks.json`) and holdout tasks (`HT01`–`HT12`). Zero tuning against holdouts is permitted.

---

## 5. Live Provider Authorization Gate

In strict accordance with ARGUS experimental governance:
- **Zero live provider calls** are executed without an explicit, approved live execution authorization dossier specifying model endpoints, token budgets, estimated costs, and stop conditions.
- Offline deterministic validation and synthetic mock benchmarks must be completed first.
- The experiment automatically terminates upon delivery of the F6.13 report; no automatic progression to F6.14 is permitted.
