# ARGUS F6.20: Admission Decision Report

**Milestone**: `ARGUS F6.20`  
**Stage**: `Stage D — Deterministic Selection & Fail-Closed Admission`  
**Decision Status**: **`NO_QUALIFIED_CANDIDATE`**  
**Admitted**: **`false`**  

---

## 1. Deterministic Selection Rule Evaluation

Under Section 6 of F6.20, candidates are filtered strictly against all 7 Policy V1 thresholds before applying tie-breaking:

1. **Filter (`QUALIFIED` = passes all 7 thresholds)**:
   - `cand_qwen3_5_4b` (`qwen3.5:4b`): **REJECTED** (failed 7/7 thresholds; 100% provider timeout).
   - `cand_qwen2_5_3b` (`qwen2.5:3b`): **REJECTED** (failed 5/7 thresholds; 22.2% schema conformity, 12.5% reachability).
   - `cand_granite4_2_3b` (`granite4.2:3b`): **REJECTED** (failed 7/7 thresholds; 12.5% provider timeout, 87.5% empty action format).
2. **Tie-Breaker**: Not applicable (`0` eligible candidates).
3. **Fail-Closed Fallback**: Emitted `NO_QUALIFIED_CANDIDATE` in [`artifacts/f620/admission_decision.json`](file:///home/krishna/Desktop/argus/artifacts/f620/admission_decision.json).

---

## 2. Stage E Halt (Protocol V6.1.0 Not Frozen)

Because zero candidates achieved `QUALIFIED`:
- **Protocol V6.1.0 (`f620_preregistration_v6_1.json`) was NOT frozen**.
- **RCBD Discovery Sessions Executed**: `0` (`experiment_execution_allowed` remains `false`).
- **Threshold Integrity**: Zero Policy V1 thresholds were lowered, zero schemas were simplified, and zero prompts were tuned to rescue failing candidates.

---

## 3. Capability Gap Diagnosis & Path Forward

Across F6.19 (`llama3.2:latest`: 40.0% conformity, 25.0% reachability) and F6.20 (`qwen3.5:4b`, `qwen2.5:3b`, `granite4.2:3b`), all available 3B–4.2B local Q4_K_M models failed the 90% schema conformity and 80% reachability floor under zero-shot `P3_STRUCTURED_SCHEMA` with a 30s/256-token budget.

To admit a real agent in a future milestone without compromising Policy V1:
1. Screen a larger-capacity model ($\ge 14\text{B}$–$70\text{B}$ or frontier API model with native structured tool-calling) or a GPU-accelerated endpoint capable of completing inference well within `timeout_seconds`.
2. Do not dilute Policy V1 thresholds or modify `qualification_tasks.json`.
