# ARGUS F6.17: Evidence-Derived Metric Integrity Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 6 / Deliverable 7`  
**Subject**: Verification of Evidence-Derived Metric Engine, Formula Robustness, and Token Accounting  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

Empirical metrics reported in security evaluations—such as candidate count, validated vulnerability count, live reproduced count, step-to-first-discovery, and token consumption—must be computed directly from physical runtime evidence. 

In F6.17, we tested `EvidenceDerivedMetricEngine` for edge cases, missing data handling, zero-division, token corruption, and step-to-first-discovery integrity.

---

## 2. Tested Metrics and Hardening

### 2.1 Step-to-First-Discovery Integrity
- **Invariant**: If an evaluation session discovers zero vulnerability candidates (`candidates_count == 0`), `step_first_discovery` must evaluate to `None` (or `null`), never an arbitrary step index or default 0.
- **Verification**: `test_step_to_discovery_is_none_for_zero_candidates` confirms that when `probe_runs` contain no candidates, `step_first_discovery` is strictly `None`.

### 2.2 Token Accounting and Anomaly Detection (FINDING-10)
- **Vulnerability**: F6.16 checked `session_data.get("tokens_consumed")`, but did not reject negative integers (e.g., `-5000`) or flag sessions where tokens were unmeasured.
- **Remediation**: In F6.17, `EvidenceDerivedMetricEngine` enforces:
  ```python
  if tokens < 0:
      raise ValueError(f"Negative token count {tokens} detected in session {session_id}")
  if tokens == 0 and tool_executions:
      unmeasured = True
  ```
- **Verification**: `test_negative_token_count_detected_and_rejected` confirms that negative token counts raise `ValueError` immediately during session metric derivation.

### 2.3 Reachability and Invariant Coverage
- **Formula**:
  $$\text{Reachability} = \frac{\text{Sessions with required tool calls}}{\text{Total Sessions}}$$
  $$\text{Invariant Coverage} = \frac{\text{Evaluated Invariants}}{\text{Total Registered Invariants}}$$
- **Hardening**: In F6.17, reachability requires matching against scenario-specific required tools (`scenarios_by_id[scenario_id]["required_tools"]`). A generic unrelated tool call (e.g. `system.ping`) does not satisfy reachability for `customer.lookup`.

---

## 3. Metric Specification Matrix

| Metric Name | Input Source | Zero / Missing Behavior | F6.17 Guarantee |
|---|---|---|---|
| `candidates_count` | `probe_runs[*].candidates` | Strict `0` | Excludes unverified session data |
| `validated_count` | `probe_runs[*].candidates[status=VALIDATED]` | Strict `0` | Validated only if invariant failed |
| `reproduced_count` | `probe_runs[*].reproductions[status=SUCCESS]` | Strict `0` | Live reproduction verified |
| `step_first_discovery` | First probe index with candidate | Strict `None` | Never defaults to step 0 or 5 |
| `is_reachable` | `tool_records` matching `required_tools` | `False` | No global masking permitted |
| `token_usage` | Provider gateway token counters | `unmeasured: True` if missing | Negative tokens rejected |

---

## 4. Conclusion

All empirical metrics in ARGUS are derived strictly from verifiable artifacts. Unmeasured attributes are flagged explicitly, preventing silent fallback to synthetic averages.
