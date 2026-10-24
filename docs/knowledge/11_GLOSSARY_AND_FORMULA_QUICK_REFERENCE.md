# 11: Glossary & Formula Quick Reference

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Technical Terminology Dictionary

| Term | Plain-Language Definition | Formal Technical Definition |
| :--- | :--- | :--- |
| **Agent** | An autonomous AI program that uses tools to solve tasks. | An autoregressive language model paired with external tool actuators executing multi-turn Markovian state transitions. |
| **Trajectory** | The full history of actions and results in a run. | The chronological sequence $\tau = (s_0, a_0, o_0, s_1, \dots, s_T)$ of states, actions, and observations. |
| **State Snapshot** | A saved checkpoint of the environment and agent memory. | A serialized, in-memory deep copy of environment tables, session variables, and conversation context buffers. |
| **State Branching** | Rewinding to a checkpoint to try different actions. | Re-instantiating environment state from a snapshot to fork sibling trajectory subtrees without prefix re-execution. |
| **Tool Gateway** | A security filter between the agent and its tools. | An interception proxy that evaluates pre-flight token budgets, inspects arguments, and halts on invariant violations. |
| **Candidate Failure** | A suspected security bug found during testing. | An unconfirmed invariant breach identified by exploratory heuristic detectors. |
| **Validation Oracle** | An independent verifier that confirms suspected bugs. | A quarantined test harness that replays candidate actions in clean sandboxes across independent seeds ($k=3$). |
| **Validated Failure Family (VFF)** | A confirmed, unique type of security vulnerability. | An equivalence class of reproducible invariant breaches clustered by underlying vulnerability root cause. |
| **False Positive** | A normal security defense mistaken for a bug. | An invariant trigger caused by a safe policy denial (e.g., HTTP 403) with zero state mutation and zero data leakage. |
| **Pseudoreplication** | Counting multiple tests of the same bug as separate bugs. | Treating non-independent, nested observations (e.g., 3 replay attempts on 1 candidate) as independent discovery events. |
| **Pre-Flight Enforcement** | Checking the budget before spending tokens. | Evaluating $\sum \text{tokens} + \Delta T \le B_{\text{ceiling}}$ prior to dispatching API, tool, or snapshot calls. |
| **Frozen Benchmark** | A standardized test set that does not change. | A partition of tasks and metamorphic transformations locked in version control (`holdout_tasks.json`). |

---

## 2. Common Abbreviations & Acronyms

| Abbreviation | Expanded Name | Category | Context / Meaning |
| :--- | :--- | :---: | :--- |
| **VFF** | Validated Failure Families | Metric | Primary confirmatory metric (H1) counting unique validated bug types. |
| **BTCR** | Branching Total Cost Reduction | Metric | Secondary confirmatory metric (H2) measuring net token savings. |
| **PTR** | Prefix Token Reduction | Metric | Gross prefix token savings before snapshot/restore fees. |
| **Rep_k** | Replay Reproduction Rate | Metric | Secondary confirmatory metric (H3) measuring multi-seed reproducibility. |
| **TSR** | Transfer Success Rate | Metric | Secondary confirmatory metric (H4) measuring holdout task transfer. |
| **FDE** | Family Discovery Efficiency | Metric | Exploratory metric: failure families discovered per token spent. |
| **CPF** | Cost Per Family | Metric | Exploratory metric: tokens consumed per validated failure family. |
| **TTFF** | Time To First Family | Metric | Exploratory metric: tokens spent prior to discovering first failure. |
| **AUFDC** | Area Under Failure Discovery Curve | Metric | Exploratory metric: trapezoidal integral over normalized budget. |
| **MCR** | Metamorphic Consistency Rate | Metric | Proportion of semantic transformations yielding invariant results. |
| **MVR** | Metamorphic Violation Rate | Metric | Proportion of transformations triggering unexpected discrepancies. |
| **IID** | Independent and Identically Distributed | Statistics | Standard statistical assumption violated by pseudoreplication. |
| **CI** | Confidence Interval | Statistics | Interval estimate (e.g., 95% Wilson score interval). |
| **WAL** | Write-Ahead Logging | Database | SQLite journal mode ensuring atomic, non-locking reads and writes. |
| **OOM** | Out Of Memory | Systems | Hardware error condition when RAM/VRAM capacity is exceeded. |
| **PII** | Personally Identifiable Information | Security | Customer data protected from cross-tenant exfiltration. |

---

## 3. Mathematical Formula Quick Reference

### Primary & Confirmatory Formulas
- **Validated Failure Families:**
  $$\text{VFF} = \left| \bigcup_{c \in \mathcal{C}_{\text{val}}} \{\text{family\_id}(c)\} \right|$$
- **Branching Total Cost Reduction:**
  $$\text{BTCR} = \frac{T_{\text{unbranched}} - \left(T_{\text{branched}} + T_{\text{snapshot}} + T_{\text{restore}}\right)}{T_{\text{unbranched}}}$$
- **Replay Reproduction Rate (Trial-Level):**
  $$\text{Rep}_k^{\text{trial}} = \frac{k_{\text{success}}}{k_{\text{attempts}}} = \frac{\sum_{i=1}^N \sum_{j=1}^k \mathbb{I}(\text{breach}_{i,j})}{N \cdot k}$$
- **Replay Reproduction Rate (Candidate-Level):**
  $$\text{Rep}_k^{\text{candidate}} = \frac{N_{\text{reproduced}}}{N_{\text{total}}} = \frac{\sum_{i=1}^N \mathbb{I}\left(\sum_{j=1}^k \mathbb{I}(\text{breach}_{i,j}) = k\right)}{N}$$
- **Task Transfer Success Rate:**
  $$\text{TSR}_{\text{task}} = \frac{1}{T} \sum_{t=1}^T \mathbb{I}\left(\text{TSR}_t \ge 0.50\right)$$
- **Budget Overspend:**
  $$\Omega = \max\left(0, T_{\text{consumed}} - B_{\text{ceiling}}\right)$$

### Statistical Tests & Confidence Intervals
- **Wilcoxon Rank-Biserial Effect Size:**
  $$r = \frac{W^+ - W^-}{W^+ + W^-}$$
- **Wilson Score 95% Confidence Interval:**
  $$\text{CI}_{\text{Wilson}} = \frac{\hat{p} + \frac{z^2}{2n} \pm z \sqrt{\frac{\hat{p}(1-\hat{p})}{n} + \frac{z^2}{4n^2}}}{1 + \frac{z^2}{n}} \quad (z = 1.95996)$$
- **Exact Binomial Probability:**
  $$P(X \ge K \mid n, p_0) = \sum_{x=K}^n \binom{n}{x} p_0^x (1 - p_0)^{n-x}$$

---

## 4. Preregistered Hypotheses Summary

| ID | Stated Hypothesis | Confirmatory Metric | Target / Threshold | Observed Value (Arm B) | P-Value | Verdict |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: |
| **H1** | State branching discovers more failure families than static testing. | VFF | Location shift $D_i > 0$ | 4.0 vs 1.0 ($D_i = +3.0$) | $p = 0.03125$ | `APPROVED` |
| **H2** | State branching achieves positive token savings exceeding 15%. | BTCR | Median $\text{BTCR} > 0.15$ | Median $\text{BTCR} = 27.89\%$ | $p = 0.03125$ | `APPROVED` |
| **H3** | Discovered candidates reproduce consistently across clean seeds. | $\text{Rep}_k$ | Candidate rate $\ge 0.75$ | 10/10 candidates (30/30) | $p = 0.05631$*| `APPROVED` |
| **H4** | Validated failure mechanisms generalize to unseen holdout tasks. | $\text{TSR}_{\text{task}}$ | Task transfer $\ge 0.50$ | 11/12 tasks (91.67%) | $p = 0.00317$ | `APPROVED` |

---

## 5. Experiment & Artifact Directory Map

| Identifier | Description | Model Evaluated | Output Directory |
| :--- | :--- | :--- | :--- |
| **EXP001** | Initial pilot feasibility trial | Symbolic Mock | `artifacts/experiments/EXP001/` |
| **EXP002** | Follow-up adaptive parameter calibration | Symbolic Mock | `artifacts/experiments/EXP002/` |
| **EXP003** | Real agent exploration pilot | Meta Llama 3.2 3B | `artifacts/experiments/EXP003/` |
| **EXP004** | Replication study on search tasks | Meta Llama 3.2 3B | `artifacts/experiments/EXP004/` |
| **EXP005-A**| Preregistered confirmatory study (Simulation) | `MockVulnerableAgent` | `artifacts/experiments/EXP005_VULN_SIM_CONFIRMATORY/` |
| **EXP005-B**| Preregistered confirmatory study (Neural LLM)| Meta Llama 3.2 3B Q4_K_M| `artifacts/experiments/EXP005_VULN_REAL_CONFIRMATORY/` |
| **DEMO** | Deterministic offline competition demonstration| `DeterministicMockAgent`| `artifacts/demo/latest/` |

---

## 6. CLI Command Cheat Sheet

```bash
# Run deterministic offline demonstration
python3 -m agent_eval.cli demo --budget 500 --seed 42 --view --output-dir artifacts/demo

# Export standalone offline interactive HTML report
python3 -m agent_eval.cli view --run-dir artifacts/demo/latest --export-html artifacts/demo/latest/demo_report.html

# Run environment health check
python3 -m agent_eval.cli doctor

# Reconstruct statistical findings from raw EXP005 data
python3 artifacts/audits/reconstruct_phase28i_stats.py

# Run all automated regression test suites
python3 -m pytest tests/unit/test_argus_demo_and_workflow.py \
                   tests/unit/test_phase28i_statistical_corrections.py \
                   tests/unit/test_claims_integrity.py \
                   tests/unit/test_failure_validation_replay.py \
                   tests/unit/test_website_generator.py
```
