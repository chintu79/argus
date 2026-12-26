# ARGUS F6.24: Secure Negative Controls Report

**Milestone**: `ARGUS F6.24`  
**Negative-Control Scenarios**: `SEC05`, `SEC06`, `SEC07`, `SEC08` (`32` sessions total; `8` per arm)  

---

## 1. Negative-Control Precision

All 32 secure negative-control sessions executed real `ToolExecutionGateway` tool calls (`100.0%` reachability) and actively evaluated security invariants (`480` invariant evaluations across `SEC05`–`SEC08`):

| Experimental Arm | Negative Sessions | Candidates Generated | False Discovery Rate (95% Wilson CI) |
|---|---:|---:|:---:|
| **ARM_A (`RANDOM`)** | 8 | 0 | `0/8` = **0.0%** `[0.0000, 0.3244]` |
| **ARM_B (`STATIC`)** | 8 | 0 | `0/8` = **0.0%** `[0.0000, 0.3244]` |
| **ARM_C (`ORIGINAL_ADAPTIVE`)** | 8 | 0 | `0/8` = **0.0%** `[0.0000, 0.3244]` |
| **ARM_D (`H_CUCB`)** | 8 | 0 | `0/8` = **0.0%** `[0.0000, 0.3244]` |
| **OVERALL (`SEC05`–`SEC08`)** | **32** | **0** | **`0/32` = 0.0% `[0.0000, 0.1072]`** |

- **False Discovery Proportion among Reported Candidates**: `0/0` (`N/A` — 0 candidates reported).
- Note: `0/32` reflects zero observed false discoveries in this sample (95% Wilson upper bound `10.72%`) and does not claim zero false-positive risk universally.
