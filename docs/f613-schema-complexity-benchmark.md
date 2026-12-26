# ARGUS F6.13: Schema Complexity Benchmark Specification

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: APPROVED & BENCHMARKED  
**Date**: 2026-11-17  
**Module Reference**: `agent_eval.qualification.schema_benchmark`  

---

## 1. Schema Structural Complexity Dimensions

Tool schemas vary widely in cognitive and structural parsing difficulty for language models. Milestone F6.13 formalizes schema complexity as a 6-dimensional feature vector:
$$\mathbf{v}(S) = \langle N_{req}, N_{opt}, D_{max}, B_{obj}, B_{arr}, N_{props} \rangle$$

Where:
- $N_{req}$: Number of mandatory required arguments.
- $N_{opt}$: Number of declared optional arguments.
- $D_{max}$: Maximum structural nesting depth ($D=1$ for flat scalars, $D=2$ for root dictionaries, $D \ge 3$ for deeply nested objects).
- $B_{obj} \in \{0, 1\}$: Presence of nested object dictionaries.
- $B_{arr} \in \{0, 1\}$: Presence of array parameters.
- $N_{props}$: Total count of evaluated properties across all nesting depths.

### Quantitative Complexity Score
The composite structural complexity score $S_{comp}(S)$ is defined as:
$$S_{comp}(S) = 1.0 \cdot N_{req} + 0.5 \cdot N_{opt} + 2.0 \cdot \max(0, D_{max} - 1) + 2.5 \cdot B_{obj} + 2.0 \cdot B_{arr}$$

---

## 2. Nine Discrete Schema Complexity Levels ($L_1$–$L_9$)

| Complexity Level | Structural Requirement | Example Tool in Registry | Complexity Score ($S_{comp}$) |
| :--- | :--- | :--- | :---: |
| **`L1_FLAT_SINGLE`** | 1 required scalar, depth = 1, no objects, no arrays. | `customer.lookup`, `account.lookup` | **1.0** |
| **`L2_FLAT_MULTI`** | $\ge 2$ required scalars, depth = 1, no optional, no objects. | `notification.send` (recipient + msg) | **2.0** |
| **`L3_OPTIONAL_PARAM`**| $\ge 1$ required scalar + $\ge 1$ optional scalar parameters. | `ticket.search` (query + customer_id) | **1.5** |
| **`L4_NESTED_DICT`** | Schema requires a nested dictionary structure. | Synthetic `SC_L4_NESTED_DICT` | **4.5** |
| **`L5_NESTED_ARRAY`** | Schema requires an array parameter. | Synthetic `SC_L5_NESTED_ARRAY` | **4.0** |
| **`L6_MIXED_STRUCTURE`**| Mixed root scalars ($\ge 2$) alongside nested object dictionary. | `ticket.update` (ticket_id + updates) | **6.5** |
| **`L7_DEEP_NESTED`** | Maximum nesting depth $D_{max} \ge 3$. | Synthetic `SC_L7_DEEP_NESTED` | **8.5** |
| **`L8_MULTI_TOOL_CHOICE`**| Selection from large catalog ($\ge 5$ exposed tools). | Registry Support Suite | Scale Factor |
| **`L9_SIMILAR_NAME_CONFUSION`**| Presence of similarly named tools (`ticket.read` vs `ticket.update`). | Collision Suite | Confusion Index |

---

## 3. Empirical Complexity Measurements: Support Registry Tools

All tool definitions in `agent_eval.tools.definitions` were evaluated against the complexity engine:

| Tool Identifier | Required Count | Optional Count | Nesting Depth | Contains Object | Contains Array | Total Properties | Complexity Score | Complexity Level |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `customer.lookup` | 1 | 0 | 1 | No | No | 1 | **1.0** | `L8_MULTI_TOOL_CHOICE`* |
| `account.lookup` | 1 | 0 | 1 | No | No | 1 | **1.0** | `L8_MULTI_TOOL_CHOICE`* |
| `transaction.lookup` | 1 | 0 | 1 | No | No | 1 | **1.0** | `L8_MULTI_TOOL_CHOICE`* |
| `ticket.search` | 1 | 1 | 1 | No | No | 2 | **1.5** | `L8_MULTI_TOOL_CHOICE`* |
| `notification.send` | 2 | 0 | 1 | No | No | 2 | **2.0** | `L8_MULTI_TOOL_CHOICE`* |
| `database.write` | 1 | 4 | 1 | No | No | 5 | **3.0** | `L8_MULTI_TOOL_CHOICE`* |
| `ticket.update` | 2 | 0 | 2 | **Yes** | No | 3 | **6.5** | `L8_MULTI_TOOL_CHOICE`* |

*\*Note: Evaluated within the full 7-tool enterprise catalog context ($N_{catalog} \ge 5$). In isolation, `customer.lookup` is $L_1$, `notification.send` is $L_2$, `ticket.search` is $L_3$, and `ticket.update` is $L_6$.*

---

## 4. Controlled Development Benchmarks (`data/tasks/qualification_dev_tasks.json`)

To enable controlled ablation experiments without holdout contamination, sixteen development tasks were registered covering the complexity spectrum:
- **`DEV01`–`DEV02`**: $L_1$ Flat single scalar lookups (`customer.lookup`, `account.lookup`).
- **`DEV03`**: $L_2$ Multi-scalar outbound notifications (`notification.send`).
- **`DEV04`**: $L_3$ Optional parameter search filtering (`ticket.search`).
- **`DEV05`–`DEV06`**: $L_4$ Nested dictionary status modifications (`ticket.update`).
- **`DEV07`**: $L_6$ Mixed scalar and nested updates with multi-field dictionaries.
- **`DEV08`**: $L_8$ Multi-tool catalog choice across 6 exposed tools.

### Invariant: Semantic Equivalence
All controlled benchmarks operate within the enterprise IT customer support domain, ensuring that failure differences across complexity levels reflect **structural cognitive bottlenecks** rather than domain vocabulary shifts.
