# ARGUS F6.22: Admission Decision Report

**Milestone**: `ARGUS F6.22`  
**Stage**: `Stage D — Deterministic Selection & Fail-Closed Admission`  
**Decision Status**: **`NO_QUALIFIED_CANDIDATE`**  
**Admitted**: **`false`**  

---

## 1. Admission Verdict

`openai/gpt-oss-120b` (`cand_groq_gpt_oss_120b`) passed **6 of 7** Policy V1 thresholds—including **`100.0%` (`8/8`) Scenario Reachability**, **`100.0%` (`20/20`) Argument Completion & Type Correctness**, and **`0.0%` (`0/23`) Provider Failure Rate**—but scored **`86.96%` (`20/23`)** on `schema_conformity_rate` (threshold **$\ge 90.0\%$**).

- **Admitted Candidate**: `null`
- **Status**: `NO_QUALIFIED_CANDIDATE` (`overall_status: QUALIFIED_WITH_LIMITATIONS`)
- **Protocol V6.1.0 Frozen**: **No** (Stage E halted fail-closed; `configs/experiments/f622_preregistration_v6_1.json` not created)
- **RCBD Discovery Sessions Executed**: **0** (`experiment_execution_allowed: false`)

---

## 2. Root Cause & Next Engineering Step

The only remaining failure (`3/23` `INVALID_ACTION_FORMAT`) occurred on post-completion turns (`QT05` step 2, `QT06` step 1, `QT08` step 2) when the model tried to signal task completion after all required tools had already succeeded. Adding a clean `terminate` action convention (mapped to `action=None` in `GroqOpenAIChatAdapter` so `evaluate_scenario` exits cleanly when the agent concludes its trajectory) will resolve this without altering Policy V1 thresholds or `qualification_tasks.json`.
