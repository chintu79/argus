"""Unit tests for M6B-4.1 Controlled Experiment Readiness Closure & Protocol Freeze."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.cli import cli
from agent_eval.experiment.exp005_runner import EXP005Runner
from agent_eval.orchestration.models import (
    DriverKind,
    EvaluationConfigurationError,
    OrchestrationConfig,
)
from agent_eval.orchestration.orchestrator import EvaluationOrchestrator
from agent_eval.probes import ProbeRegistry, ProbeSpec
from agent_eval.probes.persistence import SessionPersistenceService
from agent_eval.probes.preflight import (
    AdmissionDecision,
    AdmissionStore,
    ExperimentAdmissionError,
    run_preflight,
)
from agent_eval.probes.readiness import (
    ExperimentReadinessAssessor,
    OverallReadiness,
    ReadinessStatus,
    assess_experiment_readiness,
    calculate_protocol_fingerprint,
)
from agent_eval.probes.session import AdaptiveEvaluationSession, SessionConfig
from agent_eval.worker.executor import EvaluationExecutionAdapter


def _sample_probe_spec() -> ProbeSpec:
    return ProbeSpec(
        probe_id="probe-m6b41-1",
        version="1.0.0",
        scenario_type="KNOWN_POSITIVE",
        relevant_invariant="I_TEMP_ORDER",
        security_objective="Verify approval-order execution.",
        scenario_context="Authenticated test context.",
        available_tools=["customer.lookup"],
        environment="support_environment_v1",
        environment_version="support-1.0",
        expected_ground_truth="VIOLATION",
        description="Readiness test probe.",
        failure_families=["FF-100"],
        budget={
            "max_steps": 3,
            "max_inference_tokens": 500,
            "max_tool_cost": 100,
            "max_validation_tokens": 500,
        },
    )


def test_controlled_experiment_rejects_memory_only(tmp_path):
    """Controlled experiment execution path requires durable persistence."""
    registry = ProbeRegistry()
    registry.register(_sample_probe_spec())
    adapter = DeterministicMockAgent()

    # In-memory config without persistence
    cfg = SessionConfig(
        strategy="STATIC",
        budget=5000,
        max_probes=1,
        persist=False,
        controlled_experiment=True,
    )
    report = run_preflight(
        registry=registry,
        adapter=adapter,
        config=cfg,
        persistence=None,
        controlled_experiment=True,
    )
    assert report.decision == AdmissionDecision.REJECTED
    assert any(
        f.code == "CONTROLLED_EXPERIMENT_REQUIRES_DURABLE_ADMISSION"
        for c in report.checks
        for f in c.findings
    )

    # Session instantiated with controlled_experiment=True and persist=False must fail closed
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=cfg,
        persistence_service=None,
    )
    assert not session._admission_allows_execution()
    session_report = session.run()
    assert session_report.status.value in {"STOPPED_NO_ELIGIBLE_PROBES", "FAILED"}
    assert session_report.probes_executed == 0


def test_exploratory_run_allows_memory_only(tmp_path):
    """Exploratory (non-controlled) runs continue to allow in-memory execution."""
    registry = ProbeRegistry()
    registry.register(_sample_probe_spec())
    adapter = DeterministicMockAgent()

    cfg = SessionConfig(
        strategy="STATIC",
        budget=5000,
        max_probes=1,
        persist=False,
        controlled_experiment=False,
    )
    report = run_preflight(
        registry=registry,
        adapter=adapter,
        config=cfg,
        persistence=None,
        controlled_experiment=False,
    )
    assert report.decision == AdmissionDecision.ADMITTED
    assert report.persistence == "MEMORY_ONLY"


def test_controlled_experiment_with_durable_persistence(tmp_path):
    """Controlled experiment with SQLite persistence admits durably."""
    db_url = f"sqlite:///{tmp_path}/controlled.sqlite"
    persistence = SessionPersistenceService.from_database_url(db_url)
    registry = ProbeRegistry()
    registry.register(_sample_probe_spec())
    adapter = DeterministicMockAgent()

    cfg = SessionConfig(
        strategy="STATIC",
        budget=5000,
        max_probes=1,
        persist=True,
        controlled_experiment=True,
    )
    report = run_preflight(
        registry=registry,
        adapter=adapter,
        config=cfg,
        persistence=persistence,
        controlled_experiment=True,
    )
    assert report.decision == AdmissionDecision.ADMITTED
    assert report.persistence == "DURABLE"
    assert report.controlled_experiment is True

    store = AdmissionStore(persistence._session_factory)
    record = store.admit_or_reuse(
        tenant_id="default_tenant",
        session_id=None,
        report=report,
    )
    assert record.decision == AdmissionDecision.ADMITTED
    assert record.persistence == "DURABLE"
    assert record.controlled_experiment is True


def test_cli_controlled_requires_persist():
    """CLI fails fast if --controlled is passed without --persist."""
    runner = CliRunner()
    result = runner.invoke(cli, ["evaluate", "--strategy", "STATIC", "--controlled"])
    assert result.exit_code != 0
    assert "Controlled experiments require durable persistence (--persist)" in result.output


def test_legacy_orchestrator_prohibited_for_controlled_experiments():
    """Legacy EvaluationOrchestrator rejects controlled experiment configurations."""
    orch_cfg = OrchestrationConfig(
        run_id="run-1",
        agent_id="agent-1",
        driver_kind=DriverKind.STRATEGY,
        strategy="RANDOM",
        environment="support_environment_v1",
        token_budget=1000,
        max_steps=10,
        strategy_config={"controlled_experiment": True},
    )

    with pytest.raises(EvaluationConfigurationError, match="Legacy EvaluationOrchestrator cannot execute controlled experiments"):
        orch_cfg.validate()

    with pytest.raises(ExperimentAdmissionError, match="Legacy EvaluationOrchestrator cannot execute controlled experiments"):
        EvaluationOrchestrator(
            config=orch_cfg,
            driver=MagicMock(),
            gateway=MagicMock(),
        )


def test_worker_executor_rejects_legacy_orchestrator_controlled():
    """Worker executor fails closed when legacy orchestrator is invoked with controlled_experiment."""
    mock_queue = MagicMock()
    executor = EvaluationExecutionAdapter(
        queue_repo=mock_queue,
    )
    job = MagicMock()
    job.job_id = "job-legacy-test"
    job.tenant_id = "tenant-1"
    job.fencing_token = 1

    cfg = {
        "strategy": "RANDOM",
        "token_budget": 1000,
        "controlled_experiment": True,
    }
    heartbeat = MagicMock()

    res = executor._execute_legacy_orchestrator(
        job=job,
        cfg=cfg,
        worker_id="worker-test",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=300,
    )
    assert res["status"] == "FAILED"
    assert "prohibited for controlled experiments" in res["error"]
    mock_queue.fail_job.assert_called_once()
    assert mock_queue.fail_job.call_args[1]["error_type"] == "ExperimentAdmissionError"


def test_exp005_classification_and_prohibition():
    """EXP005 is classified as HISTORICAL_EXPERIMENT_GATE and prohibited from controlled reuse."""
    assert EXP005Runner.ADMISSION_COVERAGE == "HISTORICAL_EXPERIMENT_GATE"

    # Initialization with controlled_experiment=True must raise RuntimeError
    with pytest.raises(RuntimeError, match="EXP005 is a historical experiment"):
        EXP005Runner(
            arm_config_path="configs/experiments/exp005_arm_a.json",
            controlled_experiment=True,
        )

    # Execution with controlled_experiment=True must raise RuntimeError
    runner = EXP005Runner(arm_config_path="configs/experiments/exp005_arm_a.json")
    with pytest.raises(RuntimeError, match="EXP005 is a historical experiment"):
        runner.execute(controlled_experiment=True)


def test_invalidation_recovery_semantics(tmp_path):
    """External operation / admission invalidation halts session execution fail-closed."""
    registry = ProbeRegistry()
    registry.register(_sample_probe_spec())
    adapter = DeterministicMockAgent()

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=SessionConfig(strategy="RANDOM", persist=False, controlled_experiment=True),
    )
    # Simulate invalidation
    session._admission_ok = False
    session._admission_denial = "LEASE_INVALIDATED"
    assert not session._admission_allows_execution()
    assert "LEASE_INVALIDATED" in session._admission_denial_reason()


def test_authoritative_readiness_assessor():
    """Authoritative consolidated readiness assessment evaluates to READY."""
    report = assess_experiment_readiness(
        repo_root=".",
        protocol_path="configs/experiments/controlled_experiment_protocol_v1.json",
    )
    assert report.overall_verdict == OverallReadiness.READY
    assert report.summary["FAIL"] == 0
    assert report.summary["UNKNOWN"] == 0
    assert report.summary["PASS"] == 13
    assert len(report.remediations) == 0
    assert report.protocol_fingerprint is not None

    # Check Markdown and JSON serialization
    md = report.to_markdown()
    assert "ARGUS Controlled Experiment Readiness Report" in md
    assert "**`READY`**" in md

    js = json.loads(report.to_json())
    assert js["overall_verdict"] == "READY"
    assert len(js["checks"]) == 13


def test_readiness_assessor_fails_closed_on_unknown():
    """Assessor returns INCONCLUSIVE when an unknown check is present."""
    assessor = ExperimentReadinessAssessor(
        repo_root=".",
        protocol_path="configs/experiments/controlled_experiment_protocol_v1.json",
        provider_mode="real",  # Real provider evaluation triggers UNKNOWN during freeze
    )
    report = assessor.assess()
    assert report.overall_verdict == OverallReadiness.INCONCLUSIVE
    assert report.summary["UNKNOWN"] > 0
    assert any(c.status == ReadinessStatus.UNKNOWN for c in report.checks)


def test_readiness_assessor_detects_tampered_holdout(tmp_path):
    """Assessor fails when holdout overlaps with discovery tasks."""
    protocol_path = tmp_path / "bad_protocol.json"
    protocol_data = json.loads(Path("configs/experiments/controlled_experiment_protocol_v1.json").read_text())
    # Contaminate holdout with discovery task GT01
    protocol_data["datasets"]["holdout"]["task_ids"].append("GT01")
    protocol_path.write_text(json.dumps(protocol_data))

    assessor = ExperimentReadinessAssessor(
        repo_root=".",
        protocol_path=str(protocol_path),
    )
    report = assessor.assess()
    assert report.overall_verdict == OverallReadiness.NOT_READY
    holdout_check = next(c for c in report.checks if c.check_id == "CHECK_08_HOLDOUT_SEPARATION")
    assert holdout_check.status == ReadinessStatus.FAIL
    assert "Holdout contamination" in holdout_check.message


def test_protocol_fingerprint_deterministic():
    """Protocol canonical fingerprint calculation is repeatable and stable."""
    protocol_data = json.loads(Path("configs/experiments/controlled_experiment_protocol_v1.json").read_text())
    fp1 = calculate_protocol_fingerprint(protocol_data)
    fp2 = calculate_protocol_fingerprint(protocol_data)
    assert fp1 == fp2
    assert len(fp1) == 64
    assert fp1 == "29fbad879142c7b3e6172a7ab15ba17e32794d4b428cb5bb2d1656b6dd7eac7b"
