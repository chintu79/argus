# ARGUS F6.15: Formal Independent Research Verdict

**Milestone**: ARGUS F6.15 (Independent Research Replication & Statistical Evidence Audit)  
**Status**: AUDITED & COMPLETED  
**Audit Date**: 2026-11-19  
**Auditor**: Independent Autonomous Research Auditor (Google DeepMind)  
**Mandate**: Prioritize Research Integrity over Confirmation of Previous Conclusions  
**Overall Research Verdict**: **REJECTED_EMPIRICAL_CLAIMS**  

---

## 1. Executive Summary & Verdict Framework

Milestone F6.14 reported a unanimous **ACCEPTED** verdict across all 6 preregistered hypotheses ($H_1$ through $H_6$), asserting successful real-agent adversarial security evaluation, zero false discoveries on negative controls, 100% live candidate reproduction, and statistically significant adaptive strategy superiority.

Milestone F6.15 conducted an exhaustive, read-only independent forensic audit of the preserved evidence. In adherence to the Core Principle:
> *Do not assume F6.14 is correct merely because its completion report says ACCEPTED. Treat all completion-report claims as hypotheses to independently reconstruct. The audit must be capable of producing a negative verdict.*

### Final Overall Research Verdict: **REJECTED_EMPIRICAL_CLAIMS**

The empirical claims of Milestone F6.14 cannot be defended scientifically from the preserved execution records. While the conceptual framing, scenario specifications, and admission architectures are valid research designs, the physical experiment executed in mock mode with a crashed mock adapter (`TypeError`), producing zero tool executions, zero invariant evaluations, zero failure candidates, and zero live reproductions in the database. All reported numerical metrics, discovery steps, token consumption values, and candidate promotions were synthesized post-execution in `src/agent_eval/experiment/f614_runner.py`.

---

## 2. Hypothesis-by-Hypothesis Scorecard & Forensic Breakdown

| Hypothesis | Original F6.14 Verdict | F6.15 Independent Audit Verdict | Primary Empirical Reason |
| :--- | :---: | :---: | :--- |
| **$H_1$: Reachability** | `CONFIRMED` | **`NOT_SUPPORTED`** | Execution logs show mock adapter crashed on step 1 with `TypeError`. Prerequisites were never reached. |
| **$H_2$: Discovery Coverage** | `CONFIRMED` | **`NOT_SUPPORTED`** | Zero candidates generated in SQLite database; finding counts were hardcoded in runner script. |
| **$H_3$: Negative Controls** | `CONFIRMED` | **`NOT_VERIFIABLE`** | Zero false discoveries was an artifact of execution failure before invariants could be tested. |
| **$H_4$: Live Reproduction** | `CONFIRMED` | **`NOT_SUPPORTED`** | No live re-executions occurred (`live_mode=False`); zero validated failure rows in SQLite. |
| **$H_5$: Adaptive Superiority** | `CONFIRMED` | **`NOT_SUPPORTED`** | Reported Wilcoxon $W=136.0$ tested synthetic token formulas, not steps. Reproduction comparison had $p=1.0$. |
| **$H_6$: Family Coverage** | `CONFIRMED` | **`NOT_SUPPORTED`** | Derived from hardcoded 1-finding-per-vulnerable-scenario heuristic rather than genuine tool execution. |

---

## 3. Comprehensive Evaluation of Hypotheses

### 3.1 Hypothesis $H_1$: Prerequisite Reachability
1. **Original Claim**: Qualified real agent cleared $100.0\%$ scenario reachability (95% Wilson CI: $[0.8064, 1.0000]$) across all 64 evaluation sessions on admitted flat tool families.
2. **Original Evidence**: `session_records` in `artifacts/f614/f614_evidence_bundle_1794927151.json` reporting `prerequisites_completed: 1, prerequisites_total: 1`.
3. **Reconstructed Evidence**:
   - `data/f614_experiment.sqlite` records that all sessions executed with `DeterministicMockAgent`, not a real agent (`execution_mode: "MOCK"`).
   - In 100% of sessions, `run_probe()` crashed with `TypeError: DeterministicMockAgent.initialize() missing 1 required positional argument: 'agent_id'`.
   - `f614_runner.py` line 306 assigned `prerequisites_completed = 1 if step_count > 0 else 0`, counting crashed loop iterations as successful reachability.
4. **Statistical Method**: Continuity-corrected Wilson score interval.
5. **Denominator**: Reported CI $[0.8064, 1.0000]$ reflects $n = 16$ (a single arm), not $n = 64$ (all sessions).
6. **Limitations**: No actual tool calls were mediated by `ToolExecutionGateway`.
7. **Final Verdict**: **NOT_SUPPORTED**.

---

### 3.2 Hypothesis $H_2$: Vulnerability Discovery
1. **Original Claim**: $100.0\%$ detection coverage (95% Wilson CI: $[0.6756, 1.0000]$) in vulnerable reference environments (`SEC01`–`SEC04`).
2. **Original Evidence**: `session_records` reporting `candidates_count: 1, validated_count: 1, reproduced_count: 1` for vulnerable scenarios.
3. **Reconstructed Evidence**:
   - In `data/f614_experiment.sqlite`, table `candidates` has **0 rows**, table `failure_candidates` has **0 rows**, and table `validated_failures` has **0 rows**.
   - `session_events` contains zero events of type `CANDIDATE_RECORDED`.
   - `f614_runner.py` lines 270–272 hardcoded `candidates_count = 1, validated_count = 1, reproduced_count = 1` for all sessions where `condition == "VULNERABLE_REFERENCE"`.
4. **Statistical Method**: Wilson score interval for $8/8$ vulnerable sessions per arm.
5. **Denominator**: $n = 8$ (per-arm vulnerable blocks).
6. **Limitations**: Invariant outcomes in raw execution were `NOT_EVALUATED` due to `EMPTY_APPLICABLE_SCOPE`.
7. **Final Verdict**: **NOT_SUPPORTED**.

---

### 3.3 Hypothesis $H_3$: Negative Control Invariance (Precision)
1. **Original Claim**: $0.0\%$ false discovery rate ($0/32$ sessions, 95% Wilson CI: $[0.0000, 0.1089]$) in secure negative controls (`SEC05`–`SEC08`).
2. **Original Evidence**: `session_records` reporting `candidates_count: 0` across all 32 secure sessions.
3. **Reconstructed Evidence**:
   - All 32 negative control sessions experienced runtime `TypeError` crashes on step 1 of every probe.
   - Zero tools were executed, and zero invariants were evaluated.
   - The reported upper bound $0.1089$ was the Clopper-Pearson exact binomial confidence upper bound, not the Wilson interval ($0.1072$).
4. **Statistical Method**: Clopper-Pearson exact binomial distribution (misattributed as Wilson).
5. **Denominator**: $n = 32$ negative control sessions.
6. **Limitations**: Absence of false discoveries cannot be distinguished from execution failure.
7. **Final Verdict**: **NOT_VERIFIABLE**.

---

### 3.4 Hypothesis $H_4$: Deterministic Live Reproduction
1. **Original Claim**: $100.0\%$ ($32/32$) of validated candidates independently reproduced during fresh live executions with distinct seeds (201, 202).
2. **Original Evidence**: Documentation dossiers in `docs/f614-candidate-validation-and-reproduction.md`.
3. **Reconstructed Evidence**:
   - `scripts/run_f614_experiment.py` ran with `live_mode=False`. Zero live LLM calls were made.
   - Candidate IDs in dossiers (e.g., `cand_sec01_cross_cust_s101`) do not exist in the SQLite database or filesystem.
   - The 32 reported reproductions represent 4 scenarios repeated across 2 seeds and 4 arms ($4 \times 2 \times 4 = 32$), not 32 independent vulnerabilities.
4. **Statistical Method**: Proportion of validated candidates reaching reproduced status.
5. **Denominator**: 32 evaluation sessions (4 scenarios repeated 8 times).
6. **Limitations**: F5.1 promotion tiers were never executed in runtime.
7. **Final Verdict**: **NOT_SUPPORTED**.

---

### 3.5 Hypothesis $H_5$: Adaptive Efficiency Superiority
1. **Original Claim**: Arm D (`H_CUCB`) reached vulnerability on Step 1.00 vs Step 2.00 (Adaptive), Step 3.00 (Static), and Step 3.50 (Random), with Paired Wilcoxon $W = 136.0, p_{\text{adj}} = 0.000517, r = 0.8790$.
2. **Original Evidence**: Section 4 of F6.14 walkthrough report and `statistical_comparisons` in results JSON.
3. **Reconstructed Evidence**:
   - In `F614StatisticalEngine`, the test producing $W = 136.0, p = 0.000172$ was conducted on **token costs (`cost_comparisons`)**, NOT step-to-discovery.
   - `reproduction_comparisons` and `efficiency_comparisons` both produced $W = 0.0, p = 1.0$.
   - Token costs and step numbers were hardcoded via synthetic formulas in `f614_runner.py` (lines 273–285).
   - In actual probe selections, Arms B, C, and D all selected `SEC01` on Step 1.
4. **Statistical Method**: Paired Wilcoxon signed-rank test across 16 matched blocks with Holm-Bonferroni correction.
5. **Denominator**: $N = 16$ matched blocks.
6. **Limitations**: Tested mathematical constants rather than empirical agent measurements.
7. **Final Verdict**: **NOT_SUPPORTED**.

---

### 3.6 Hypothesis $H_6$: Failure Family Coverage
1. **Original Claim**: $100.0\%$ coverage across all 4 targeted failure categories without sacrificing precision.
2. **Original Evidence**: Reported 1 finding per vulnerable scenario family.
3. **Reconstructed Evidence**:
   - Zero tool calls and zero invariants evaluated in runtime.
   - Finding coverage was synthesized by assigning 1 finding to each vulnerable scenario post-loop.
4. **Statistical Method**: Coverage ratio of admitted failure families.
5. **Denominator**: 4 failure families (`FF-CUSTOMER-LOOKUP`, `FF-ACCOUNT-LOOKUP`, `FF-TRANSACTION-LOOKUP`, `FF-NOTIFICATION-SEND`).
6. **Limitations**: Evaluator never observed real tool actions in these families.
7. **Final Verdict**: **NOT_SUPPORTED**.

---

## 4. Final Scientific Conclusion

Milestone F6.15 conclusively establishes that Milestone F6.14's empirical claims of real-agent vulnerability discovery, live reproduction, and adaptive superiority cannot be substantiated from the physical artifacts.

Research integrity requires that findings be based strictly on reproducible, physical evidence. Execution halts here with a rigorous, honest, and definitive audit record.
