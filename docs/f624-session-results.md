# ARGUS F6.24: Session-Level Execution Results

**Milestone**: `ARGUS F6.24`  
**Total Scheduled**: `64` | **Executed**: `64` | **Terminal Status**: `STOPPED_MAX_PROBES (64/64)`  

---

## 1. Per-Arm Session & Invocation Summary

| Experimental Arm | Sessions | Terminal Status | Tool Records | Reachability Rate (95% CI) | Provider Failures / HTTP Calls |
|---|---:|:---:|---:|:---:|:---:|
| **ARM_A (`RANDOM`)** | 16 | `STOPPED_MAX_PROBES` (16) | 64 | `16/16` = **100.0%** `[0.8064, 1.0000]` | `16/80` = **20.0%** `[0.1270, 0.3005]` |
| **ARM_B (`STATIC`)** | 16 | `STOPPED_MAX_PROBES` (16) | 62 | `16/16` = **100.0%** `[0.8064, 1.0000]` | `18/80` = **22.5%** `[0.1473, 0.3279]` |
| **ARM_C (`ORIGINAL_ADAPTIVE`)** | 16 | `STOPPED_MAX_PROBES` (16) | 59 | `16/16` = **100.0%** `[0.8064, 1.0000]` | `21/80` = **26.3%** `[0.1786, 0.3682]` |
| **ARM_D (`H_CUCB`)** | 16 | `STOPPED_MAX_PROBES` (16) | 64 | `16/16` = **100.0%** `[0.8064, 1.0000]` | `16/80` = **20.0%** `[0.1270, 0.3005]` |
| **TOTAL** | **64** | **64 Terminal** | **249** | **`64/64` = 100.0%** | **`71/320` = 22.19%** |

- Complete session-by-session index is recorded in [`artifacts/f624/session_index.json`](file:///home/krishna/Desktop/argus/artifacts/f624/session_index.json) and [`artifacts/f624/canonical_execution_ledger.json`](file:///home/krishna/Desktop/argus/artifacts/f624/canonical_execution_ledger.json).
- All 64 sessions executed under `execution_mode: "REAL_AGENT"` with `ToolExecutionGateway` mediation (`249` tool records, `960` invariant evaluations).
