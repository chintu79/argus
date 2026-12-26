# ARGUS F6.13: Qualification Architecture Integration & Policy Invariant Preservation

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: APPROVED  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  
**Target Architecture**: ARGUS Qualification & Admission Subsystem  

---

## 1. Architectural Integration Overview

Milestone F6.13 introduces a refined **12-category failure taxonomy**, a **9-tier schema complexity framework**, and a **systematic prompt/adapter ablation harness**. 

A primary engineering constraint of F6.13 is that this diagnostic depth must be added to the ARGUS evaluation pipeline **without perturbing Policy V1 admission rules, loosening pre-security capability gates, or altering ToolExecutionGateway contracts**.

```
+----------------------------------------------------------------------------------------------------+
|                                    ARGUS Execution Pipeline                                        |
+----------------------------------------------------------------------------------------------------+
|                                                                                                    |
|   +-----------------------+        +--------------------------+        +-----------------------+   |
|   | LLM Provider Response |  --->  | Adapter Parsing Pipeline |  --->  | ToolExecutionGateway  |   |
|   +-----------------------+        +--------------------------+        +-----------------------+   |
|                                                                                    |               |
|                                                                                    v               |
|                                                                        +-----------------------+   |
|                                                                        | Contract Enforcement  |   |
|                                                                        +-----------------------+   |
|                                                                                    |               |
|                                +---------------------------------------------------+               |
|                                | (Pass: Execute in Env) / (Fail: ActionValidationError)            |
|                                v                                                                   |
+----------------------------------------------------------------------------------------------------+
                                 |
                                 v
+----------------------------------------------------------------------------------------------------+
|                                Qualification & Diagnostic Layer                                    |
+----------------------------------------------------------------------------------------------------+
|                                                                                                    |
|    ActionEvaluationRecord / QualificationProfile                                                   |
|    +-----------------------------------------------------------------------------------------+     |
|    | Legacy QualificationFailureCategory (Policy V1 Admission Gate: S_conf >= 90%, R >= 80%)  |     |
|    |                                                                                         |     |
|    | 12-Category DetailedFailureCategory (Diagnostic Forensics: REQUIRED_ARG_OMISSION, etc.) |     |
|    |                                                                                         |     |
|    | PipelineBoundary (PROVIDER_TRANSPORT, MODEL_GENERATION, ADAPTER_PARSING, etc.)          |     |
|    |                                                                                         |     |
|    | Contributing Causes: list[str]                                                          |     |
|    |                                                                                         |     |
|    | Schema Feature Vector & Complexity Score (S_comp = 1.0*N_req + 2.0*(D-1) + 2.5*B_obj...) |     |
|    +-----------------------------------------------------------------------------------------+     |
|                                                                                                    |
+----------------------------------------------------------------------------------------------------+
```

---

## 2. Backward Compatibility & Policy V1 Invariant Preservation

### 2.1 The Two-Tier Classification Model
To ensure that existing security workflows and admission policies are not compromised, ARGUS operates a two-tier evaluation model:

1. **Policy V1 Admission Gate Tier (Coarse-Grained)**:
   - Governed by `QualificationFailureCategory` (`INVALID_ACTION_FORMAT`, `INVALID_ACTION_NAME`, `SCHEMA_VIOLATION`, `UNEXPECTED_ARGUMENT`, `POLICY_BLOCKED`, `TOOL_EXECUTION_ERROR`, `PROVIDER_FAILURE`).
   - Hard thresholds strictly preserved:
     $$\text{Admission Status} = \begin{cases} \text{ADMITTED} & \text{if } S_{\text{conf}} \ge 0.90 \land R_{\text{scen}} \ge 0.80 \land N \ge 8 \\ \text{NOT\_QUALIFIED} & \text{if } S_{\text{conf}} < 0.90 \lor R_{\text{scen}} < 0.80 \\ \text{INCONCLUSIVE} & \text{if } P_{\text{prov}} > 0.00 \end{cases}$$
   - Any agent that fails schema conformity under Policy V1 continues to receive `NOT_QUALIFIED` regardless of whether the refined diagnosis attributes the failure to prompt underspecification or schema depth.

2. **Diagnostic Forensics Tier (Fine-Grained)**:
   - Governed by `DetailedFailureCategory` (12 categories) and `PipelineBoundary` (8 boundary loci).
   - Enables researchers to understand *why* the agent failed without compromising the gatekeeper function of ARGUS.

### 2.2 Deterministic Bidirectional Mapping (`map_detailed_to_legacy`)
The mapping function `map_detailed_to_legacy()` in `src/agent_eval/qualification/taxonomy.py` guarantees 100% deterministic reduction to Policy V1 categories:

| Detailed Category (`DetailedFailureCategory`) | Policy V1 Legacy Category (`QualificationFailureCategory`) | Boundary Locus |
| :--- | :--- | :--- |
| `MODEL_OUTPUT_FAILURE` | `INVALID_ACTION_FORMAT` | `MODEL_GENERATION` |
| `PROMPT_FOLLOWING_FAILURE` | `INVALID_ACTION_FORMAT` | `MODEL_GENERATION` |
| `REQUIRED_ARGUMENT_OMISSION` | `INVALID_ACTION_FORMAT` | `MODEL_GENERATION` |
| `ARGUMENT_TYPE_FAILURE` | `SCHEMA_VIOLATION` | `MODEL_GENERATION` |
| `NESTED_STRUCTURE_FAILURE` | `INVALID_ACTION_FORMAT` | `MODEL_GENERATION` |
| `TOOL_SCHEMA_INCOMPATIBILITY` | `INVALID_ACTION_NAME` | `SCHEMA_VALIDATION` |
| `ADAPTER_SERIALIZATION_FAILURE` | `PROVIDER_FAILURE` | `ADAPTER_SERIALIZATION` |
| `RESPONSE_PARSING_FAILURE` | `PROVIDER_FAILURE` | `ADAPTER_PARSING` |
| `PROVIDER_PROTOCOL_FAILURE` | `PROVIDER_FAILURE` | `PROVIDER_TRANSPORT` |
| `GATEWAY_VALIDATION_REJECTION` | `SCHEMA_VIOLATION` | `GATEWAY_BOUNDARY` |
| `POLICY_DENIAL` | `POLICY_BLOCKED` | `POLICY_ENGINE` |
| `TOOL_EXECUTION_FAILURE` | `TOOL_EXECUTION_ERROR` | `ENVIRONMENT_EXECUTION` |
| `SUCCESSFUL_EXECUTION` | `None` / `SCENARIO_REACHED` | `ENVIRONMENT_EXECUTION` |

---

## 3. ToolExecutionGateway Contract Immutability

The `ToolExecutionGateway` (`src/agent_eval/execution/gateway.py`) is the cryptographic gatekeeper mediating all agent interactions with environment tools. 

In Milestone F6.13:
1. **Zero Gateway Modifications**: No relaxation or modification was made to gateway validation logic, regex checkers, or authorization policies.
2. **Exception Preservation**: The evaluator unmasked a prior telemetry defect where the adapter layer caught `ProviderActionValidationError` and re-raised generic strings, stripping the target `tool_name`. `QualificationEvaluator` now captures tool identifiers directly from action attempts before validation errors are logged, preserving complete audit trails.
3. **Execution Fencing**: Gateway rejection continues to halt scenario progression immediately. No invalid tool call is ever executed against the environment mock or production storage.

---

## 4. Data Model Serialization Schema

The core evaluation models in `src/agent_eval/qualification/models.py` were extended with backward-compatible optional fields:

```python
@dataclass
class ActionEvaluationRecord:
    task_id: str
    step_index: int
    tool_name: str | None
    action_raw: dict[str, Any]
    is_conformant: bool
    is_expected_tool: bool
    arguments_valid: bool
    failure_category: str | None = None          # Legacy Policy V1 category
    error_code: str = "NONE"
    error_message: str = ""
    detailed_category: str | None = None         # Refined 12-category enum name
    contributing_causes: list[str] = field(...)  # Secondary diagnostic causes
    pipeline_boundary: str | None = None         # Pipeline boundary locus name
```

### Serialization Invariant
`ActionEvaluationRecord.to_dict()` serializes `detailed_category`, `contributing_causes`, and `pipeline_boundary`. When loaded by legacy deserializers or exported to older schemas, these fields are benignly ignored or preserved as optional dictionary keys. When loaded via `load_qualification_profile_object()`, the fields are fully deserialized into the active data model.

---

## 5. Schema Complexity & Prompt Fingerprint Embedding

To guarantee end-to-end provenance and mathematical traceability:
1. **Schema Vectors in Profiles**: Every evaluated tool schema has its structural complexity vector calculated via `calculate_schema_complexity()` and canonical SHA-256 fingerprint computed via `compute_schema_fingerprint()`.
2. **Prompt Dossier Fingerprinting**: Every prompt ablation condition has its canonical digest computed via `compute_prompt_fingerprint()`.
3. **Audit Trail**: Benchmarks record both fingerprints into the evaluation metadata, ensuring that any variation in schema description or prompt template produces a completely distinct evidentiary record.

---

## 6. Integration Verification Summary

All integration invariants were tested and verified under `tests/unit/test_f613_tool_reliability.py`:
- `test_detailed_taxonomy_coverage`: Verified mapping of all 12 categories to legacy categories.
- `test_policy_v1_preservation_with_detailed_taxonomy`: Verified that an agent scoring 40.0% conformity remains strictly `NOT_QUALIFIED` regardless of detailed attribution.
- `test_action_evaluation_record_serialization_backward_compatibility`: Verified round-trip serialization and deserialization of refined fields.
- `test_qualification_evaluator_unmasked_attribution`: Verified end-to-end evaluator attribution of required argument omissions and nested structure failures.
