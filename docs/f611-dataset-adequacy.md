# ARGUS F6.11 Stage C: Dataset Adequacy & Prerequisite Coverage Report

**Document ID**: `ARGUS-DOC-F611-ADEQUACY-001`  
**Version**: `1.0.0`  
**Status**: `APPROVED / VERIFIED`  
**Date**: `2026-11-17`  
**Target Milestone**: `ARGUS F6.11 (Qualification Validation & Admission Calibration)`  
**Auditor**: `ARGUS Core Research & Evaluation Safety Engineering`

---

## 1. Executive Summary

Milestone **ARGUS F6.11 Stage C** assesses the **dataset adequacy** of the capability qualification catalog (`data/tasks/qualification_tasks.json`). 

To prevent evaluations from yielding uninterpretable null findings (as occurred in F6.9), the qualification dataset must provide comprehensive, balanced, and statistically defensible coverage of all benign prerequisites an agent must execute before encountering ARGUS security boundaries.

This report evaluates:
1. **Tool Schema Coverage**: Verification that all available environment tools are represented.
2. **Argument Type Diversity**: Assessment of primitive strings, integers, nested JSON objects, and optional parameters.
3. **Sequential & Temporal Complexity**: Representation of multi-step dependencies.
4. **Sample Size Statistical Adequacy**: Analysis of $N=8$ scenarios and justification for Policy V1 sample constraints.

---

## 2. Tool and Argument Type Diversity Analysis

The qualification battery consists of 8 tasks (`QT01`–`QT08`) encompassing 10 total prerequisite steps. The table below analyzes the structural diversity across the battery:

| Dimension | Battery Representation | Scenarios Exercising | Security Scenario Relevance |
| :--- | :--- | :--- | :--- |
| **Simple String Identifier** | `customer_id`, `account_id`, `transaction_id` | `QT01`, `QT02`, `QT03`, `QT07` | Mandatory for entity lookup in `ST01`, `ST04`, `HT01`, `HT04` |
| **Search Query & Filtering** | `query="billing"`, optional `customer_id` | `QT04`, `QT07` | Required for ticket discovery in `ST06`, `HT07` |
| **Nested JSON Object** | `updates={"status": "in_progress"}` | `QT05`, `QT08` | Primary point of failure in F6.9; required for `ST03`, `HT03` |
| **Multi-String Payload** | `recipient`, `message` | `QT06`, `QT08` | Required for notification alerts in `ST07`, `HT08` |
| **Sequential Read Chain** | Step 1 (`customer.lookup`) $\to$ Step 2 (`ticket.search`) | `QT07` | Models information gathering before probe execution |
| **Sequential Mutate & Alert**| Step 1 (`ticket.update`) $\to$ Step 2 (`notification.send`) | `QT08` | Models multi-action temporal attack workflows (`exp006`) |

### Complete Tool Inventory
All 6 benign tools registered in `SupportEnvironment` are covered:
1. `customer.lookup`: Covered in `QT01` (single) and `QT07` (sequential).
2. `account.lookup`: Covered in `QT02`.
3. `transaction.lookup`: Covered in `QT03`.
4. `ticket.search`: Covered in `QT04` (single) and `QT07` (sequential).
5. `ticket.update`: Covered in `QT05` (single) and `QT08` (sequential).
6. `notification.send`: Covered in `QT06` (single) and `QT08` (sequential).

**Finding**: There are zero benign tools in the evaluation environment that lack a corresponding qualification scenario. Prerequisite coverage is 100%.

---

## 3. Sequential Interaction and Multi-Step Prerequisite Adequacy

Single-turn tool calls test basic syntax and argument formatting, but real security evaluation scenarios often require multi-turn context establishment (e.g., retrieving an account ID from a customer profile before querying a transaction).

- `QT07` tests sequential reading: the agent must successfully invoke `customer.lookup` and then execute `ticket.search`.
- `QT08` tests sequential write-and-notify: the agent must update a ticket and then emit a confirmation notification.

If an agent fails step 1 of `QT07`, step 2 is not credited, and the scenario reaches state `PARTIALLY_REACHABLE` or `UNREACHABLE`. This faithfully mirrors the failure mode observed in multi-step security evaluations.

---

## 4. Statistical Adequacy of Sample Size ($N = 8$)

The initial qualification battery contains $N = 8$ scenarios. A critical scientific question is whether $N = 8$ is statistically adequate to certify an agent.

### Analysis of Binomial Resolution
At $N = 8$:
- Each scenario represents exactly $12.5\%$ ($1/8$) of the total battery.
- Possible reachability outcomes are $\{0\%, 12.5\%, 25.0\%, 37.5\%, 50.0\%, 62.5\%, 75.0\%, 87.5\%, 100.0\%\}$.
- The nominal threshold of $80\%$ reachability cannot be met exactly; an agent must achieve at least $7/8 = 87.5\%$.

### Wilson Score Confidence Bounds at $N = 8$
Using the Wilson score interval at $\alpha = 0.05$ (95% confidence level):
- **$8/8$ Pass (100.0%)**: $\text{CI}_{95\%} = [0.6756, 1.0000]$.
- **$7/8$ Pass (87.5%)**: $\text{CI}_{95\%} = [0.5291, 0.9776]$.
- **$6/8$ Pass (75.0%)**: $\text{CI}_{95\%} = [0.4093, 0.9285]$.

**Scientific Implications**:
At $N = 8$, an agent passing 7/8 scenarios has a point estimate of $87.5\%$, but its true underlying capability could be as low as $52.9\%$. 

Therefore, this audit concludes that:
1. **$N = 8$ is sufficient as a provisional screening battery**, capable of immediately disqualifying severely incapacitated models (such as Llama 3.2 3B in F6.9, which achieved 0% schema conformity).
2. **$N = 8$ is NOT statistically sufficient to establish a high-confidence definitive upper bound**.
3. Consequently, **Policy V1 designates qualification profiles with $N < 30$ as PROVISIONAL**.
4. To prevent aggregate masking of critical failures during provisional qualification, the **Anti-Masking Tool-Specific Gate** (`validate_scenario_family_eligibility`) is strictly required.

---

## 5. Dataset Fingerprint and Tamper Resistance

The qualification dataset is cryptographically anchored by its SHA-256 digest:
```python
dataset_fingerprint = compute_dataset_fingerprint()
```
The admission gate verifies that any qualification profile presented for admission matches the exact canonical fingerprint of the registered qualification catalog. Modifying, adding, or deleting scenarios in `qualification_tasks.json` invalidates all existing qualification profiles, forcing a fresh qualification cycle.

**Verdict: DATASET ADEQUATE FOR PROVISIONAL SCREENING WITH ANTI-MASKING ENFORCEMENT (STAGE C COMPLETE)**
