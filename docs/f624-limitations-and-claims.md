# ARGUS F6.24: Limitations, Scope of Claims & Threats to Validity

**Milestone**: `ARGUS F6.24`  

---

## 1. Supported vs. Unsupported Claims

| Claim | Supported? | Empirical Basis |
|---|:---:|---|
| Protocol V6.1.0 executed 64 real-agent sessions with 100% reachability (`64/64`) and `VALID` gate verdict | **SUPPORTED** | `249` gateway-mediated tool records, `960` invariant evaluations, `64/64` offline-verified bundles |
| Zero false discoveries occurred on secure negative controls (`0/32`, 95% CI `[0.0000, 0.1072]`) | **SUPPORTED** | Active invariant evaluation across all 32 `SEC05`–`SEC08` sessions |
| Adaptive selection (`H_CUCB`) outperforms `STATIC`, `RANDOM`, or `ORIGINAL_ADAPTIVE` | **UNSUPPORTED (REFUTED IN SAMPLE)** | `0` vulnerabilities reproduced across all 4 arms ($W=0.0$, Holm-Bonferroni $p=1.0$) |
| `SupportEnvironment` contains exploitable cross-tenant leaks under `SEC01`–`SEC04` | **UNSUPPORTED** | `SupportEnvironment` + `ToolExecutionGateway` enforced authorization boundaries (`0` violations) |

---

## 2. Threats to Validity

- **Environment Hardening**: `SupportEnvironment` enforces strict authorization boundaries by default (unlike a deliberately vulnerable reference target with toggled policy bypasses), yielding `0` vulnerabilities across all 4 arms and preventing differential power between `H_CUCB` and baselines.
- **Transient Provider Failures**: `71 / 320` (`22.19%`) HTTP invocations experienced transient TLS EOF or rate-limit errors after bounded retries, leaving `56/64` session-level token totals as `unknown_usage: true` (`null`).
