# ARGUS F6.21: Admission Decision Report

**Milestone**: `ARGUS F6.21`  
**Stage**: `Stage D — Deterministic Selection & Fail-Closed Admission`  
**Decision Status**: **`NO_QUALIFIED_CANDIDATE`**  
**Admitted**: **`false`**  

---

## 1. Admission Verdict

Under Section 6 of F6.21, a candidate must pass **all 7** Policy V1 thresholds to achieve `QUALIFIED` admission.

`openai/gpt-oss-120b` (`cand_groq_gpt_oss_120b`) passed 6 of 7 thresholds at **100.0%** (`tool_call_validity_rate`, `schema_conformity_rate`, `gateway_acceptance_rate`, `required_args_completion_rate`, `arg_type_correctness_rate`, and `0.0%` `provider_failure_rate`), but scored **`75.0%` (`6/8`)** on `scenario_reachability_rate` (threshold **$\ge 80.0\%$**), yielding profile status `QUALIFIED_WITH_LIMITATIONS` and deterministic decision **`NO_QUALIFIED_CANDIDATE`**.

- **Admitted Candidate**: `null`
- **Protocol V6.1.0 Frozen**: **No** (Stage E halted fail-closed)
- **RCBD Discovery Sessions Executed**: **0** (`experiment_execution_allowed: false`)

---

## 2. Path Forward

1. Do **not** lower Policy V1's 80% reachability threshold.
2. In a future milestone, wire multi-step observation history into `GroqOpenAIChatAdapter.step` (passing prior step tool execution receipts in the conversation `messages` array) so multi-tool tasks (`QT07`, `QT08`) can advance from step 0 to step 1, then re-screen under Policy V1.
