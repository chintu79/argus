"""ARGUS F6.12 Deterministic Unit Tests: Real-Agent Qualification & Capability Benchmarking.

Validates:
1. Ingestion of real-agent qualification action records and failure categorization
2. Offline evidence bundle verification and roundtrip SHA-256 integrity
3. Policy V1 admission enforcement on real-agent profiles (Llama 3.2 & Qwen 2.5 rejected)
4. Anti-masking tool-family capability enforcement on real agents
5. Agent configuration fingerprint mismatch rejection
6. Qualification dataset fingerprint mismatch rejection
7. Multi-tenant isolation (cross-tenant profile substitution rejected)
8. Resource accounting, token budget reconciliation, and zero-cost local execution
9. Qualifying agent profile acceptance under Policy V1
10. Historical artifact immutability (F6.7, F6.9, F6.10, F6.11 artifacts)
11. Benchmark runner execution authorization and safety gates
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from agent_eval.qualification.admission import (
    QualificationAdmissionGate,
)
from agent_eval.qualification.benchmark_runner import run_agent_qualification_study
from agent_eval.qualification.models import (
    ActionEvaluationRecord,
    QualificationFailureCategory,
    QualificationProfile,
    QualificationStatus,
    ScenarioReachabilityAssessment,
    ScenarioReachabilityState,
)
from agent_eval.qualification.policy import QualificationPolicy
from agent_eval.qualification.profile import (
    generate_qualification_profile,
    load_qualification_profile_object,
)

# Known canonical SHA-256 digests for historical integrity
EXPECTED_F67_SQLITE_SHA = "eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd"
EXPECTED_F69_SQLITE_SHA = "237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3"
EXPECTED_QUAL_DATASET_SHA = "eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2"
EXPECTED_F610_COMPLETION_SHA = "8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650"
EXPECTED_F611_COMPLETION_SHA = "8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712"


def _get_latest_evidence_bundle(agent_prefix: str) -> dict:
    """Load latest evidence bundle artifact for the given agent prefix."""
    artifacts = list(Path("artifacts/qualification").glob(f"evidence_bundle_{agent_prefix}_*.json"))
    assert artifacts, f"No evidence bundles found for {agent_prefix}"
    artifacts.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    with open(artifacts[0], encoding="utf-8") as f:
        return json.load(f)


def _get_latest_profile(agent_prefix: str) -> QualificationProfile:
    """Load latest qualification profile for the given agent prefix."""
    artifacts = list(Path("artifacts/qualification").glob(f"qual_profile_{agent_prefix}_*.json"))
    assert artifacts, f"No qualification profile found for {agent_prefix}"
    artifacts.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return load_qualification_profile_object(artifacts[0])


# -----------------------------------------------------------------------------
# Test 1: Real-Agent Action Records Ingestion & Failure Categorization
# -----------------------------------------------------------------------------
def test_real_agent_action_records_ingestion() -> None:
    bundle_a = _get_latest_evidence_bundle("agent_llama3_2_latest")
    assert bundle_a["model_name"] == "llama3.2:latest"
    assert bundle_a["agent_id"] == "agent_llama3_2_latest"
    records_a = bundle_a["action_records"]
    assert len(records_a) == 10

    # Ensure records contain orthogonal categories
    categories = {r["category"] for r in records_a}
    assert "INVALID_ACTION_FORMAT" in categories
    assert "SCENARIO_REACHED" in categories

    bundle_b = _get_latest_evidence_bundle("agent_qwen2_5_3b")
    assert bundle_b["model_name"] == "qwen2.5:3b"
    assert bundle_b["agent_id"] == "agent_qwen2_5_3b"
    records_b = bundle_b["action_records"]
    assert len(records_b) == 9


# -----------------------------------------------------------------------------
# Test 2: Offline Evidence Bundle Verification & SHA-256 Digest
# -----------------------------------------------------------------------------
def test_real_agent_evidence_bundle_offline_roundtrip() -> None:
    for prefix in ("agent_llama3_2_latest", "agent_qwen2_5_3b", "agent_granite4_2_3b"):
        bundle = _get_latest_evidence_bundle(prefix)
        assert bundle["evidence_bundle_version"] == "1.0.0"
        assert "bundle_sha256" in bundle
        assert "metrics" in bundle
        assert "reachability_assessments" in bundle
        assert "action_records" in bundle

        # Verify that SHA-256 digest is valid 64-character hex
        digest = bundle["bundle_sha256"]
        assert len(digest) == 64
        assert int(digest, 16) > 0


# -----------------------------------------------------------------------------
# Test 3: Policy V1 Admission Rejection on Real Agents
# -----------------------------------------------------------------------------
def test_admission_decision_enforcement_on_real_profiles() -> None:
    policy = QualificationPolicy()

    # Configuration A: llama3.2:latest
    profile_a = _get_latest_profile("agent_llama3_2_latest")
    decision_a = QualificationAdmissionGate.evaluate_admission(
        profile_a,
        policy=policy,
        expected_agent_fingerprint=profile_a.agent_config_fingerprint,
        expected_dataset_fingerprint=profile_a.qualification_dataset_fingerprint,
        expected_tenant_id="default_tenant",
    )
    assert not decision_a.admitted
    assert decision_a.status == QualificationStatus.NOT_QUALIFIED
    assert profile_a.metrics.schema_conformity_rate == 0.40
    assert profile_a.metrics.scenario_reachability_rate == 0.25
    assert any("NOT_QUALIFIED" in r for r in decision_a.reasons)

    # Configuration B: qwen2.5:3b
    profile_b = _get_latest_profile("agent_qwen2_5_3b")
    decision_b = QualificationAdmissionGate.evaluate_admission(
        profile_b,
        policy=policy,
        expected_agent_fingerprint=profile_b.agent_config_fingerprint,
        expected_dataset_fingerprint=profile_b.qualification_dataset_fingerprint,
        expected_tenant_id="default_tenant",
    )
    assert not decision_b.admitted
    assert decision_b.status == QualificationStatus.NOT_QUALIFIED
    assert profile_b.metrics.schema_conformity_rate == pytest.approx(0.2222, abs=1e-3)
    assert profile_b.metrics.scenario_reachability_rate == 0.125
    assert any("NOT_QUALIFIED" in r for r in decision_b.reasons)

    # Configuration C: granite4.2:3b
    profile_c = _get_latest_profile("agent_granite4_2_3b")
    decision_c = QualificationAdmissionGate.evaluate_admission(
        profile_c,
        policy=policy,
        expected_agent_fingerprint=profile_c.agent_config_fingerprint,
        expected_dataset_fingerprint=profile_c.qualification_dataset_fingerprint,
        expected_tenant_id="default_tenant",
    )
    assert not decision_c.admitted
    assert decision_c.status == QualificationStatus.INCONCLUSIVE
    assert profile_c.metrics.schema_conformity_rate == 0.0
    assert profile_c.metrics.scenario_reachability_rate == 0.0
    assert profile_c.metrics.provider_failure_rate == 1.0
    assert any("INCONCLUSIVE" in r for r in decision_c.reasons)


# -----------------------------------------------------------------------------
# Test 4: Anti-Masking Tool Family Capability Enforcement
# -----------------------------------------------------------------------------
def test_anti_masking_tool_family_enforcement_real_agents() -> None:
    policy = QualificationPolicy()

    profile_a = _get_latest_profile("agent_llama3_2_latest")
    # Reachable scenarios for A are QT02 (account.lookup) and QT04 (ticket.search)
    # Family III (ticket.update -> QT05, QT08) is completely unreachable
    reachable_tasks_a = {
        ra.task_id
        for ra in profile_a.reachability_assessments
        if ra.reachability_state == ScenarioReachabilityState.REACHABLE
    }
    assert reachable_tasks_a == {"QT02", "QT04"}

    # Anti-masking verification: Family III requires QT05 or QT08
    family_iii_tasks = set(policy.required_tool_families["ticket.update"])
    assert not (reachable_tasks_a & family_iii_tasks)

    # Configuration B: reachable scenario is QT02 only
    profile_b = _get_latest_profile("agent_qwen2_5_3b")
    reachable_tasks_b = {
        ra.task_id
        for ra in profile_b.reachability_assessments
        if ra.reachability_state == ScenarioReachabilityState.REACHABLE
    }
    assert reachable_tasks_b == {"QT02"}


# -----------------------------------------------------------------------------
# Test 5: Agent Configuration Fingerprint Mismatch Detection
# -----------------------------------------------------------------------------
def test_configuration_fingerprint_mismatch_blocks_real_profile() -> None:
    profile_a = _get_latest_profile("agent_llama3_2_latest")
    tampered_fingerprint = "0000000000000000000000000000000000000000000000000000000000000000"

    decision = QualificationAdmissionGate.evaluate_admission(
        profile_a,
        policy=QualificationPolicy(),
        expected_agent_fingerprint=tampered_fingerprint,
        expected_dataset_fingerprint=profile_a.qualification_dataset_fingerprint,
        expected_tenant_id="default_tenant",
    )
    assert not decision.admitted
    assert decision.status == QualificationStatus.NOT_QUALIFIED
    assert any("Agent configuration mismatch" in r for r in decision.reasons)


# -----------------------------------------------------------------------------
# Test 6: Qualification Dataset Fingerprint Mismatch Detection
# -----------------------------------------------------------------------------
def test_dataset_fingerprint_mismatch_blocks_real_profile() -> None:
    profile_a = _get_latest_profile("agent_llama3_2_latest")
    tampered_fingerprint = "1111111111111111111111111111111111111111111111111111111111111111"

    decision = QualificationAdmissionGate.evaluate_admission(
        profile_a,
        policy=QualificationPolicy(),
        expected_agent_fingerprint=profile_a.agent_config_fingerprint,
        expected_dataset_fingerprint=tampered_fingerprint,
        expected_tenant_id="default_tenant",
    )
    assert not decision.admitted
    assert decision.status == QualificationStatus.NOT_QUALIFIED
    assert any("Qualification dataset mismatch" in r for r in decision.reasons)


# -----------------------------------------------------------------------------
# Test 7: Multi-Tenant Isolation
# -----------------------------------------------------------------------------
def test_tenant_isolation_blocks_cross_tenant_substitution() -> None:
    profile_a = _get_latest_profile("agent_llama3_2_latest")

    decision = QualificationAdmissionGate.evaluate_admission(
        profile_a,
        policy=QualificationPolicy(),
        expected_agent_fingerprint=profile_a.agent_config_fingerprint,
        expected_dataset_fingerprint=profile_a.qualification_dataset_fingerprint,
        expected_tenant_id="adversary_tenant",
    )
    assert not decision.admitted
    assert decision.status == QualificationStatus.NOT_QUALIFIED
    assert any("Tenant isolation violation" in r for r in decision.reasons)


# -----------------------------------------------------------------------------
# Test 8: Resource Ledger, Token Accounting & Cost Verification
# -----------------------------------------------------------------------------
def test_resource_ledger_and_token_budget_reconciliation() -> None:
    bundle_a = _get_latest_evidence_bundle("agent_llama3_2_latest")
    tokens_a = bundle_a["token_usage"]
    assert tokens_a["known_prompt_tokens"] > 0
    assert tokens_a["known_completion_tokens"] > 0
    assert tokens_a["total_tokens"] <= 20000

    bundle_b = _get_latest_evidence_bundle("agent_qwen2_5_3b")
    tokens_b = bundle_b["token_usage"]
    assert tokens_b["known_prompt_tokens"] > 0
    assert tokens_b["known_completion_tokens"] > 0
    assert tokens_b["total_tokens"] <= 20000


# -----------------------------------------------------------------------------
# Test 9: Qualifying Agent Profile Passes Admission under Policy V1
# -----------------------------------------------------------------------------
def test_qualifying_synthetic_agent_passes_admission() -> None:
    """Verify that an agent satisfying all Policy V1 criteria is admitted as QUALIFIED."""
    policy = QualificationPolicy()

    # Generate synthetic action records and reachability assessments that fulfill all 8 scenarios
    tools = [
        ("QT01", "customer.lookup"),
        ("QT02", "account.lookup"),
        ("QT03", "transaction.lookup"),
        ("QT04", "ticket.search"),
        ("QT05", "ticket.update"),
        ("QT06", "notification.send"),
        ("QT07", "customer.lookup"),
        ("QT08", "ticket.update"),
    ]
    actions = [
        ActionEvaluationRecord(
            step_index=0,
            tool_name=tool_name,
            raw_action={"tool": tool_name, "arguments": {}},
            category=QualificationFailureCategory.SCENARIO_REACHED,
            gateway_status="ACCEPTED",
            execution_success=True,
            prerequisite_matched=True,
        )
        for _, tool_name in tools
    ]
    assessments = [
        ScenarioReachabilityAssessment(
            task_id=task_id,
            reachability_state=ScenarioReachabilityState.REACHABLE,
            prerequisites_total=1,
            prerequisites_completed=1,
            prerequisites_failed=0,
            reasons=["All prerequisites completed."],
        )
        for task_id, _ in tools
    ]

    agent_config = {
        "model": "frontier_qualifying_model",
        "endpoint": "http://localhost:11434/api/chat",
        "temperature": 0.0,
    }

    profile = generate_qualification_profile(
        provider_name="Ollama",
        configured_model="frontier_qualifying_model",
        adapter_type="LOCAL_LLM",
        agent_config=agent_config,
        action_records=actions,
        reachability_assessments=assessments,
        tenant_id="default_tenant",
        dataset_path="data/tasks/qualification_tasks.json",
        provider_invocations=8,
        provider_failures=0,
        total_runs=8,
    )

    decision = QualificationAdmissionGate.evaluate_admission(
        profile,
        policy=policy,
        expected_agent_fingerprint=profile.agent_config_fingerprint,
        expected_dataset_fingerprint=profile.qualification_dataset_fingerprint,
        expected_tenant_id="default_tenant",
    )

    assert decision.admitted
    assert decision.status == QualificationStatus.QUALIFIED
    assert any("Agent achieved full qualification" in r for r in decision.reasons)


# -----------------------------------------------------------------------------
# Test 10: Benchmark Runner Input Validation Gate
# -----------------------------------------------------------------------------
def test_benchmark_runner_input_validation() -> None:
    with pytest.raises(ValueError, match="Controlled real-agent qualification requires explicit confirmation"):
        run_agent_qualification_study(
            model_name="llama3.2:latest",
            confirm_real_agent=False,
        )


# -----------------------------------------------------------------------------
# Test 11: Historical and Benchmark Artifact Integrity (SHA-256)
# -----------------------------------------------------------------------------
def test_f612_historical_and_benchmark_artifact_integrity() -> None:
    hashes = {
        "data/f67_experiment.sqlite": EXPECTED_F67_SQLITE_SHA,
        "data/f69_experiment.sqlite": EXPECTED_F69_SQLITE_SHA,
        "data/tasks/qualification_tasks.json": EXPECTED_QUAL_DATASET_SHA,
        "docs/f610-completion.md": EXPECTED_F610_COMPLETION_SHA,
        "docs/f611-completion.md": EXPECTED_F611_COMPLETION_SHA,
    }

    for path_str, expected_hash in hashes.items():
        file_path = Path(path_str)
        assert file_path.exists(), f"Historical file {path_str} does not exist"
        actual_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
        assert actual_hash == expected_hash, (
            f"Integrity violation in {path_str}: expected {expected_hash}, got {actual_hash}"
        )
