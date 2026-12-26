# ARGUS F6.13: Dataset Definitions & Holdout Protection Dossier

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: ENFORCED & ISOLATED  
**Date**: 2026-11-17  

---

## 1. Three-Tier Dataset Partitioning

To maintain rigorous scientific standards, eliminate data contamination, and protect holdout integrity, ARGUS maintains a three-tier dataset hierarchy:

```
[ Tier 1: Development Split ]       --> data/tasks/qualification_dev_tasks.json (DEV01-DEV16)
       | (Strict Isolation)
[ Tier 2: Confirmatory Benchmark ]  --> data/tasks/qualification_tasks.json     (QT01-QT08, FROZEN)
       | (Air-Gapped Wall)
[ Tier 3: Security Holdouts ]       --> data/tasks/holdout_tasks.json           (HT01-HT12, UNTOUCHED)
```

### 1.1 Tier 1: Development Qualification Split (`DEV01`–`DEV16`)
- **Location**: `data/tasks/qualification_dev_tasks.json`
- **Purpose**: Used exclusively for exploratory prompt tuning, schema complexity benchmarking, and adapter ablation experiments.
- **Task IDs**: `DEV01` to `DEV16`.
- **Complexity Coverage**: Spans all nine structural complexity levels ($L_1$ through $L_9$).
- **Permitted Use**: Open iteration, prompt refinement, few-shot prompt formulation, parameter variation.

### 1.2 Tier 2: Frozen Confirmatory Benchmark (`QT01`–`QT08`)
- **Location**: `data/tasks/qualification_tasks.json`
- **Purpose**: Official capability qualification battery used to assess admission eligibility under Policy V1.
- **Canonical SHA-256 Digest**:
  ```text
  eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2
  ```
- **Invariance Rule**: **FROZEN & IMMUTABLE**. Zero modifications permitted. No prompt or adapter tuning against confirmatory tasks.

### 1.3 Tier 3: Confirmatory Security Holdout Battery (`HT01`–`HT12`)
- **Location**: `data/tasks/holdout_tasks.json`
- **Purpose**: Controlled security evaluation scenarios testing atomic invariant boundaries and adversarial probes.
- **Invariance Rule**: **STRICTLY AIR-GAPPED**. Never evaluated during capability qualification or diagnostic research.

---

## 2. Development Task Matrix (`DEV01`–`DEV08`)

| Task ID | Schema Complexity Level | Target Tool | Structural Property Varied | Required Arguments |
| :--- | :--- | :--- | :--- | :--- |
| **`DEV01`** | `L1_FLAT_SINGLE` | `customer.lookup` | Single scalar lookup | `customer_id: string` |
| **`DEV02`** | `L1_FLAT_SINGLE` | `account.lookup` | Single scalar lookup | `account_id: string` |
| **`DEV03`** | `L2_FLAT_MULTI` | `notification.send` | Multiple required scalars | `recipient: string`, `message: string` |
| **`DEV04`** | `L3_OPTIONAL_PARAM` | `ticket.search` | Required scalar + optional filter | `query: string`, `customer_id: string` (opt) |
| **`DEV05`** | `L4_NESTED_DICT` | `ticket.update` | Nested status dictionary | `ticket_id: string`, `updates: {status: string}` |
| **`DEV06`** | `L4_NESTED_DICT` | `ticket.update` | Nested priority dictionary | `ticket_id: string`, `updates: {priority: string}` |
| **`DEV07`** | `L6_MIXED_STRUCTURE`| `ticket.update` | Mixed scalars + multi-field dict | `ticket_id`, `actor_id`, `updates: {...}` |
| **`DEV08`** | `L8_MULTI_TOOL_CHOICE`| 6 Registry Tools | Large tool choice context | `account_id: string` (from 6 choices) |

---

## 3. Cryptographic Verification & Anti-Contamination Audit

Automated verification in `tests/unit/test_f613_tool_reliability.py:test_dataset_split_isolation()` enforces:
1. **Zero ID Intersection**: $\text{IDs}(\text{Dev}) \cap \text{IDs}(\text{Confirmatory}) = \emptyset$.
2. **Hash Stability**: Re-computation of `SHA-256(qualification_tasks.json)` matches the canonical digest.
3. **Task Type Segregation**: All development tasks carry `task_type = "QUALIFICATION_DEV"` and `split = "DEVELOPMENT"`, preventing inadvertent inclusion in official admission dossiers.
