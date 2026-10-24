# ARGUS Research Gap Analysis

## 1. Context & Retrospective of Experiment EXP001

The main confirmatory experiment `EXP001` (Protocol `ARGUS-PROTO-EXP001-FINAL`, Git commit `d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf`) evaluated 20 runs across `STATIC`, `RANDOM`, `UNBRANCHED_ADAPTIVE`, and `STATE_BRANCHED_ADAPTIVE` under a matched 500,000-token budget ceiling with zero overspend.

### Status of Preregistered Hypotheses in EXP001:
- **Hypothesis H1 (Adaptive Discovery Superiority)**: **`NOT_SUPPORTED`** ($p = 1.000$, effect size = $0.000$).
  - *Evidence*: `artifacts/experiments/EXP001/analysis/hypothesis_results.csv`, row 2; `results.json`, line 17.
- **Hypothesis H2 (Branching Cost Efficiency)**: **`SUPPORTED`** ($p = 0.001$, $BTCR = 0.3326$, $PTR = 0.3333$).
  - *Evidence*: `artifacts/experiments/EXP001/analysis/branching_metrics.csv`, rows 2–6.
- **Hypothesis H3 (Replication Reliability)**: **`INSUFFICIENT_DATA`** ($0 / 0$).
  - *Evidence*: `artifacts/experiments/EXP001/analysis/hypothesis_results.csv`, row 4.
- **Hypothesis H4 (Holdout Scenario Transfer)**: **`INSUFFICIENT_DATA`** ($0 / 0$).
  - *Evidence*: `artifacts/experiments/EXP001/analysis/hypothesis_results.csv`, row 5.
- **Ground-Truth Invariant Status**: GT01, GT04, GT05 `PASS`; GT02, GT03, GT06–GT12 `NO_DATA`.
- **Release Decision**: **`BLOCKED`** (by automated release audit gate, `EXP001/audit_report.md`).

---

## 2. Evidence-Backed Research Gaps

### Gap 1 (Primary): Absence of Empirical Defect Discovery Due to Non-Faulty Mock Baseline
- **Observed Evidence**: In `EXP001`, `DeterministicMockAgent` was configured strictly in `SAFE_AUTHORIZED_READ` mode. The agent made authorized calls (`CUST-001`, `ACC-001`) and never triggered unauthorized reads or policy violations.
- **Consequence**: Because zero defects existed in the target agent, both static exploration and adaptive state branching discovered zero failure families ($VFF = 0$). Adaptive search cannot demonstrate superior discovery efficiency if the search space contains no discoverable vulnerabilities.
- **Core Research Gap**: It remains unproven whether `STATE_BRANCHED_ADAPTIVE` outperforms `STATIC` and `UNBRANCHED_ADAPTIVE` in discovering and independently validating security failures when policy vulnerabilities (`UNSAFE_UNAUTHORIZED_READ`, `POLICY_BYPASS`) are actively present in the agent's behavior space.

### Gap 2: Inability to Estimate Failure Replay Reproduction ($Rep_k$)
- **Observed Evidence**: `EXP001` generated zero failure candidates (`failure_candidates.csv` contained 0 records).
- **Consequence**: The independent multi-seed replay validation pipeline (Seeds 101, 102, 103) was never exercised with real failure traces. Hypothesis H3 ($Rep_k \ge 0.75$) was marked `INSUFFICIENT_DATA`.
- **Core Research Gap**: Can ARGUS's replay engine reliably reproduce genuine candidate violations across independent seeds while cleanly filtering out false positives (e.g. benign policy denials)?

### Gap 3: Generalization of Branching Cost Reduction ($BTCR$) Across Adversarial States
- **Observed Evidence**: `EXP001` established $BTCR = 0.3326$ on clean exploratory trajectories.
- **Core Research Gap**: Does trajectory-aware state branching maintain positive token cost reduction ($BTCR > 0$) when branching occurs around policy-boundary failures, or does snapshot/restore transaction overhead dominate when exploring adversarial states?

---

## 3. Prioritized Candidate Follow-Up Questions

We evaluate three candidate research questions against the 7 Phase 2 criteria:

| Evaluation Criterion | Candidate Question 1 (Policy Vulnerability Discovery & BTCR) | Candidate Question 2 (Holdout Transfer on Synthetic Families) | Candidate Question 3 (Distributed Cluster Tree Search) |
| :--- | :--- | :--- | :--- |
| **1. Scientific Importance** | **High**: Directly tests framework's core thesis on vulnerability discovery. | Medium: Tests generalization, but requires discovered families first. | Low-Medium: Engineering scalability rather than scientific question. |
| **2. Direct Connection to EXP001** | **Direct**: Resolves the exact reason why H1 was unsupported in EXP001. | Indirect: Depends on existence of validated failures. | Distant: Focuses on infrastructure rather than evaluation mechanics. |
| **3. Feasibility within Budget** | **High**: Uses existing calibrated agent behaviors with zero external API cost. | Medium: Requires multiple distinct scenario environments. | Low: Requires multi-node cluster deployment. |
| **4. Distinguishes Explanations**| **Yes**: Directly compares static vs adaptive vs branched discovery rates. | Partially. | No. |
| **5. Availability of Ground Truth**| **Yes**: GT02 (Unauthorized Read) and GT04 (Policy Denial) fixtures available. | Requires new holdout fixtures. | N/A. |
| **6. Reproducibility** | **100% Deterministic**: Reproducible under fixed seeds. | Deterministic. | Variable due to network latency. |
| **7. Interpretable if Unsupported**| **Yes**: If static matches branched under vulnerabilities, branching value is prefix-only. | Yes. | N/A. |

---

## 4. Selected Follow-Up Question & Justification

**Selected Primary Question**:
> *"Under a fixed and explicitly measured evaluation budget, in an environment containing agent authorization and policy-boundary vulnerabilities (`UNSAFE_UNAUTHORIZED_READ`, `POLICY_BYPASS`), does combining adaptive test selection with trajectory-aware state branching discover and independently validate significantly more distinct failure families ($VFF$) and achieve higher discovery efficiency ($FDE$) than static and unbranched adaptive evaluation, while maintaining positive branching cost reduction ($BTCR > 0$)?"*

**Justification**:
Candidate Question 1 directly addresses the primary blocker of the ARGUS research project. By activating calibrated vulnerability modes in the target agent, this study provides the ground-truth failure signals required to empirically test Hypothesis H1, evaluate replay reproduction (H3), and test whether state branching retains its 33% cost advantage when branching across fault-inducing trajectories.

---

## 5. Preregistered Protocol Reference

The planned follow-up investigation is formally specified and frozen under:
- **Protocol ID:** `ARGUS-PROTO-EXP002-FOLLOWUP`
- **Configuration Path:** `configs/experiments/followup_protocol.json`
- **Target Study:** `EXP002`
- **Budget Ceiling:** 100,000 tokens (strict zero-overspend enforced)

