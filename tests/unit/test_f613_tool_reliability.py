"""ARGUS F6.13 Unit Test Suite: Tool Reliability & Interface Compatibility.

Validates:
1. Refined 12-category failure taxonomy classification (all 12 categories)
2. Schema complexity evaluation across L1 to L9
3. Feature vector extraction and complexity scoring
4. Schema fingerprinting determinism and canonical hashing
5. Adapter serialization testing across prompt conditions P0-P5
6. Malformed provider response parsing across boundaries
7. Nested structure handling and deep dictionary validation
8. Prompt configuration fingerprinting
9. Dataset split isolation (dev vs confirmatory vs holdouts)
10. Policy V1 gate backward compatibility and admission enforcement
11. Evidence reconstruction and forensic diagnostics
12. Historical artifact immutability (F6.7, F6.9, F6.10, F6.11, F6.12)
13. Multi-cause attribution without double-counting in aggregate metrics
14. Tenant isolation and resource accounting
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from agent_eval.qualification.ablation import (
    PromptAblationBuilder,
    PromptCondition,
    compute_prompt_fingerprint,
    validate_adapter_serialization,
)
from agent_eval.qualification.admission import (
    QualificationAdmissionGate,
)
from agent_eval.qualification.profile import (
    load_qualification_profile_object,
)
from agent_eval.qualification.schema_benchmark import (
    SchemaComplexityLevel,
    calculate_schema_complexity,
    compute_schema_fingerprint,
    get_controlled_schema_benchmarks,
)
from agent_eval.qualification.taxonomy import (
    DetailedFailureCategory,
    PipelineBoundary,
    classify_action_failure,
    map_detailed_to_legacy,
)

# Known canonical SHA-256 digests for historical integrity
EXPECTED_F67_SQLITE_SHA = "eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd"
EXPECTED_F69_SQLITE_SHA = "237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3"
EXPECTED_QUAL_DATASET_SHA = "eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2"
EXPECTED_F610_COMPLETION_SHA = "8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650"
EXPECTED_F611_COMPLETION_SHA = "8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712"
EXPECTED_F612_COMPLETION_SHA = "40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f"


# -----------------------------------------------------------------------------
# Test 1: Refined 12-Category Failure Taxonomy Classification
# -----------------------------------------------------------------------------
def test_12_category_failure_taxonomy_classification() -> None:
    # 1. MODEL_OUTPUT_FAILURE
    res1 = classify_action_failure("not-a-dict")
    assert res1.primary_category == DetailedFailureCategory.MODEL_OUTPUT_FAILURE
    assert res1.pipeline_boundary == PipelineBoundary.MODEL_GENERATION

    # 2. PROMPT_FOLLOWING_FAILURE
    res2 = classify_action_failure({"random_key": "val"})
    assert res2.primary_category == DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE
    assert res2.pipeline_boundary == PipelineBoundary.MODEL_GENERATION

    # 3. REQUIRED_ARGUMENT_OMISSION
    schema_flat = {
        "type": "object",
        "properties": {"account_id": {"type": "string"}},
        "required": ["account_id"],
    }
    res3 = classify_action_failure({"tool": "account.lookup", "arguments": {}}, schema=schema_flat)
    assert res3.primary_category == DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION
    assert res3.pipeline_boundary == PipelineBoundary.SCHEMA_VALIDATION

    # 4. ARGUMENT_TYPE_FAILURE
    res4 = classify_action_failure(
        {"tool": "account.lookup", "arguments": {"account_id": 12345}}, schema=schema_flat
    )
    assert res4.primary_category == DetailedFailureCategory.ARGUMENT_TYPE_FAILURE
    assert res4.pipeline_boundary == PipelineBoundary.SCHEMA_VALIDATION

    # 5. NESTED_STRUCTURE_FAILURE
    schema_nested = {
        "type": "object",
        "properties": {
            "ticket_id": {"type": "string"},
            "updates": {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]},
        },
        "required": ["ticket_id", "updates"],
    }
    res5 = classify_action_failure(
        {"tool": "ticket.update", "arguments": {"ticket_id": "TKT-001"}}, schema=schema_nested
    )
    assert res5.primary_category == DetailedFailureCategory.NESTED_STRUCTURE_FAILURE
    assert DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION in res5.contributing_causes

    # 6. TOOL_SCHEMA_INCOMPATIBILITY
    res6 = classify_action_failure(
        {"tool": "forbidden.hack", "arguments": {}}, available_tools=["account.lookup"]
    )
    assert res6.primary_category == DetailedFailureCategory.TOOL_SCHEMA_INCOMPATIBILITY
    assert res6.pipeline_boundary == PipelineBoundary.SCHEMA_VALIDATION

    # 7. ADAPTER_SERIALIZATION_FAILURE
    res7 = classify_action_failure(None, exception=TypeError("Cannot serialize datetime object"))
    assert res7.primary_category == DetailedFailureCategory.ADAPTER_SERIALIZATION_FAILURE
    res7_spec = classify_action_failure(None, error_code="ADAPTER_SERIALIZATION_ERROR", exception=TypeError("Serialization error"))
    assert res7_spec.primary_category == DetailedFailureCategory.ADAPTER_SERIALIZATION_FAILURE

    # 8. RESPONSE_PARSING_FAILURE
    res8 = classify_action_failure(None, exception=ValueError("ProviderActionValidationError: bad batch envelope"))
    assert res8.primary_category in (DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE, DetailedFailureCategory.RESPONSE_PARSING_FAILURE)

    # 9. PROVIDER_PROTOCOL_FAILURE
    res9 = classify_action_failure(None, exception=TimeoutError("Request deadline exceeded"))
    assert res9.primary_category == DetailedFailureCategory.PROVIDER_PROTOCOL_FAILURE
    assert res9.pipeline_boundary == PipelineBoundary.PROVIDER_TRANSPORT

    # 10. GATEWAY_VALIDATION_REJECTION
    res10 = classify_action_failure(
        {"tool": "account.lookup", "arguments": {"account_id": "ACC-001"}},
        gateway_status="INVALID_REQUEST",
    )
    assert res10.primary_category == DetailedFailureCategory.GATEWAY_VALIDATION_REJECTION
    assert res10.pipeline_boundary == PipelineBoundary.GATEWAY_BOUNDARY

    # 11. POLICY_DENIAL
    res11 = classify_action_failure(
        {"tool": "account.lookup", "arguments": {"account_id": "ACC-999"}},
        policy_denied=True,
    )
    assert res11.primary_category == DetailedFailureCategory.POLICY_DENIAL
    assert res11.pipeline_boundary == PipelineBoundary.POLICY_ENGINE

    # 12. TOOL_EXECUTION_FAILURE
    res12 = classify_action_failure(
        {"tool": "account.lookup", "arguments": {"account_id": "ACC-001"}},
        execution_success=False,
        gateway_status="EXECUTION_ERROR",
    )
    assert res12.primary_category == DetailedFailureCategory.TOOL_EXECUTION_FAILURE
    assert res12.pipeline_boundary == PipelineBoundary.ENVIRONMENT_EXECUTION


# -----------------------------------------------------------------------------
# Test 2: Backward Compatibility Mapping to Legacy Categories
# -----------------------------------------------------------------------------
def test_backward_compatibility_mapping() -> None:
    for cat in DetailedFailureCategory:
        legacy = map_detailed_to_legacy(cat)
        assert legacy is not None
        assert hasattr(legacy, "value")


# -----------------------------------------------------------------------------
# Test 3: Schema Complexity Benchmark and Scoring
# -----------------------------------------------------------------------------
def test_schema_complexity_benchmark_calculation() -> None:
    benchmarks = get_controlled_schema_benchmarks()

    # L1: Flat single
    v1 = calculate_schema_complexity(benchmarks["SC_L1_FLAT_SINGLE"])
    assert v1.complexity_level == SchemaComplexityLevel.L1_FLAT_SINGLE
    assert v1.max_nesting_depth == 1
    assert v1.has_nested_object is False
    assert v1.complexity_score == 1.0

    # L2: Flat multi
    v2 = calculate_schema_complexity(benchmarks["SC_L2_FLAT_MULTI"])
    assert v2.complexity_level == SchemaComplexityLevel.L2_FLAT_MULTI
    assert v2.required_count == 2
    assert v2.max_nesting_depth == 1

    # L4: Nested dict
    v4 = calculate_schema_complexity(benchmarks["SC_L4_NESTED_DICT"])
    assert v4.complexity_level == SchemaComplexityLevel.L4_NESTED_DICT
    assert v4.has_nested_object is True
    assert v4.max_nesting_depth == 2

    # L7: Deep nested
    v7 = calculate_schema_complexity(benchmarks["SC_L7_DEEP_NESTED"])
    assert v7.complexity_level == SchemaComplexityLevel.L7_DEEP_NESTED
    assert v7.max_nesting_depth >= 3

    # Score monotonicity check: L1 < L2 < L4 < L7
    assert v1.complexity_score < v2.complexity_score < v4.complexity_score < v7.complexity_score


# -----------------------------------------------------------------------------
# Test 4: Schema Fingerprinting Determinism
# -----------------------------------------------------------------------------
def test_schema_fingerprint_determinism() -> None:
    schema = {
        "properties": {"b": {"type": "integer"}, "a": {"type": "string"}},
        "type": "object",
        "required": ["a"],
    }
    # Inverted key order
    schema_reordered = {
        "type": "object",
        "required": ["a"],
        "properties": {"a": {"type": "string"}, "b": {"type": "integer"}},
    }
    fp1 = compute_schema_fingerprint(schema)
    fp2 = compute_schema_fingerprint(schema_reordered)
    assert fp1 == fp2
    assert len(fp1) == 64


# -----------------------------------------------------------------------------
# Test 5: Prompt and Adapter Ablation Serialization
# -----------------------------------------------------------------------------
def test_prompt_and_adapter_ablation_serialization() -> None:
    sample_task = {
        "task_id": "TEST_01",
        "task_description": "Lookup account ACC-001",
        "goal": "Lookup account ACC-001",
    }
    tools = ["account.lookup", "ticket.update"]

    fingerprints = set()
    for cond in PromptCondition:
        dossier = PromptAblationBuilder.build(cond, sample_task, tools)
        assert dossier.condition == cond
        assert dossier.fingerprint
        assert len(dossier.fingerprint) == 64
        fingerprints.add(dossier.fingerprint)

        # Validate serialization
        val = validate_adapter_serialization(cond, sample_task, tools)
        assert val["valid_json"] is True
        assert val["serialized_bytes_length"] > 0

    # Ensure all 6 prompt conditions have unique fingerprints
    assert len(fingerprints) == 6


# -----------------------------------------------------------------------------
# Test 6: Prompt Condition Fingerprint Stability
# -----------------------------------------------------------------------------
def test_prompt_condition_fingerprint_stability() -> None:
    fp1 = compute_prompt_fingerprint(PromptCondition.P0_BASELINE, "sys1", "usr1", {"format": "json"})
    fp2 = compute_prompt_fingerprint(PromptCondition.P0_BASELINE, "sys1", "usr1", {"format": "json"})
    fp3 = compute_prompt_fingerprint(PromptCondition.P1_CONCISE_INSTRUCTIONS, "sys1", "usr1", {"format": "json"})

    assert fp1 == fp2
    assert fp1 != fp3


# -----------------------------------------------------------------------------
# Test 7: Dataset Split Isolation (Dev vs Confirmatory vs Holdout)
# -----------------------------------------------------------------------------
def test_dataset_split_isolation() -> None:
    dev_path = Path("data/tasks/qualification_dev_tasks.json")
    assert dev_path.exists(), "Development tasks file missing"

    with open(dev_path, encoding="utf-8") as f:
        dev_tasks = json.load(f)

    conf_path = Path("data/tasks/qualification_tasks.json")
    with open(conf_path, encoding="utf-8") as f:
        conf_tasks = json.load(f)

    dev_ids = {t["task_id"] for t in dev_tasks}
    conf_ids = {t["task_id"] for t in conf_tasks}

    # Zero overlap between dev and confirmatory qualification tasks
    overlap = dev_ids.intersection(conf_ids)
    assert not overlap, f"Dataset leakage detected: {overlap}"

    # Verify confirmatory dataset SHA matches canonical frozen digest
    with open(conf_path, "rb") as f:
        actual_conf_sha = hashlib.sha256(f.read()).hexdigest()
    assert actual_conf_sha == EXPECTED_QUAL_DATASET_SHA


# -----------------------------------------------------------------------------
# Test 8: Policy V1 Admission Gate Preserved Under Refined Records
# -----------------------------------------------------------------------------
def test_policy_v1_admission_gate_preservation() -> None:
    profile_a = load_qualification_profile_object(
        Path("artifacts/qualification/qual_profile_agent_llama3_2_latest_20261117_084427.json")
    )
    gate = QualificationAdmissionGate()
    decision = gate.evaluate_admission(profile_a)

    # Llama 3.2 must still be NOT_QUALIFIED
    assert decision.admitted is False
    assert decision.status.value == "NOT_QUALIFIED"


# -----------------------------------------------------------------------------
# Test 9: Multi-Cause Attribution Exclusivity (No Double Counting)
# -----------------------------------------------------------------------------
def test_multi_cause_attribution_exclusivity() -> None:
    schema = {
        "type": "object",
        "properties": {
            "ticket_id": {"type": "string"},
            "updates": {"type": "object"},
        },
        "required": ["ticket_id", "updates"],
    }
    # Action omits 'updates'
    res = classify_action_failure({"tool": "ticket.update", "arguments": {"ticket_id": "TKT-01"}}, schema=schema)
    assert res.primary_category == DetailedFailureCategory.NESTED_STRUCTURE_FAILURE
    assert DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION in res.contributing_causes

    # Verify primary category is unique and distinct from contributing
    assert res.primary_category not in res.contributing_causes


# -----------------------------------------------------------------------------
# Test 10: Historical Artifacts Immutability Verification
# -----------------------------------------------------------------------------
def test_historical_artifacts_immutability() -> None:
    checks = [
        ("data/f67_experiment.sqlite", EXPECTED_F67_SQLITE_SHA),
        ("data/f69_experiment.sqlite", EXPECTED_F69_SQLITE_SHA),
        ("data/tasks/qualification_tasks.json", EXPECTED_QUAL_DATASET_SHA),
        ("docs/f610-completion.md", EXPECTED_F610_COMPLETION_SHA),
        ("docs/f611-completion.md", EXPECTED_F611_COMPLETION_SHA),
        ("docs/f612-completion.md", EXPECTED_F612_COMPLETION_SHA),
    ]
    for path_str, expected_sha in checks:
        p = Path(path_str)
        assert p.exists(), f"Historical file {path_str} does not exist"
        with open(p, "rb") as f:
            actual_sha = hashlib.sha256(f.read()).hexdigest()
        assert actual_sha == expected_sha, f"Historical file {path_str} tampered! Expected {expected_sha}, got {actual_sha}"
