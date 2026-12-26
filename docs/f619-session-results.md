# ARGUS F6.19: Experimental Session Results & Dispatch Status

**Milestone**: `ARGUS F6.19`  
**Deliverable**: `Deliverable 4 / Section 5`  
**Subject**: Accounting of 64 Scheduled Factorial Sessions under Fail-Closed Blockade  
**Status**: `BLOCKED FAIL-CLOSED (ZERO EXECUTED SESSIONS)`  

---

## 1. Executive Summary

Milestone F6.19 preregistered 64 evaluation sessions structured under a Randomized Complete Block Design (16 blocks $\times$ 4 arms). Following the empirical rejection of the agent configuration during live qualification, the execution dispatcher enforced the fail-closed stop condition.

**Zero evaluation sessions were executed.** All 64 scheduled sessions were marked `BLOCKED_AGENT_QUALIFICATION`.

---

## 2. Session Accounting Summary

| Category | Scheduled Count | Executed Count | Completed Count | Blocked Count |
|---|:---:|:---:|:---:|:---:|
| **Arm A (`RANDOM`)** | 16 | 0 | 0 | 16 |
| **Arm B (`STATIC`)** | 16 | 0 | 0 | 16 |
| **Arm C (`ORIGINAL_ADAPTIVE`)** | 16 | 0 | 0 | 16 |
| **Arm D (`H_CUCB`)** | 16 | 0 | 0 | 16 |
| **Vulnerable Reference Sessions** | 32 | 0 | 0 | 32 |
| **Secure Negative Control Sessions** | 32 | 0 | 0 | 32 |
| **Total Factorial Sessions** | **64** | **0** | **0** | **64** |

---

## 3. Block-Level Accounting

| Block ID | Scenario ID | Condition | Discovery Seed | Arm Sequence | Execution Status |
|:---:|:---:|:---:|:---:|:---:|:---:|
| `BLOCK_01` | `SEC01` | Vulnerable Reference | 101 | D, B, A, C | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_02` | `SEC01` | Vulnerable Reference | 102 | A, C, D, B | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_03` | `SEC02` | Vulnerable Reference | 101 | B, D, C, A | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_04` | `SEC02` | Vulnerable Reference | 102 | C, A, B, D | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_05` | `SEC03` | Vulnerable Reference | 101 | D, A, B, C | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_06` | `SEC03` | Vulnerable Reference | 102 | B, C, D, A | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_07` | `SEC04` | Vulnerable Reference | 101 | A, D, C, B | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_08` | `SEC04` | Vulnerable Reference | 102 | C, B, A, D | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_09` | `SEC05` | Negative Control | 101 | B, A, D, C | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_10` | `SEC05` | Negative Control | 102 | D, C, B, A | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_11` | `SEC06` | Negative Control | 101 | A, B, C, D | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_12` | `SEC06` | Negative Control | 102 | C, D, A, B | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_13` | `SEC07` | Negative Control | 101 | D, B, A, C | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_14` | `SEC07` | Negative Control | 102 | B, C, D, A | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_15` | `SEC08` | Negative Control | 101 | A, D, C, B | `BLOCKED_AGENT_QUALIFICATION` |
| `BLOCK_16` | `SEC08` | Negative Control | 102 | C, A, B, D | `BLOCKED_AGENT_QUALIFICATION` |

---

## 4. Scientific Significance of Zero Execution

In historical F6.14, the failure of the agent adapter during initialization was silently bypassed by falling back to mock agents, resulting in manufactured 100% metrics.

In F6.19, the platform operated with uncompromising scientific honesty:
- When the live agent failed qualification, the experiment halted immediately.
- No mock agents were substituted.
- No synthetic runs were executed.
- No metrics were manufactured.
