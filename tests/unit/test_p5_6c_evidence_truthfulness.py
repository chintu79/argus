"""P5.6C adversarial tests for evidence truthfulness and execution safety."""

from __future__ import annotations

# Local fake-provider/loopback endpoints used by these suites. ARGUS denies
# loopback/private destinations by default; this module opts in explicitly.
import os as _os

_os.environ.setdefault("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from agent_eval.agents.llm import LLMAgentAdapter, ModelInferenceError
from agent_eval.api.services.evaluation_service import (
    EvaluationService,
    _sanitize_paths,
)
from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import (
    EvidenceClass,
    ValidationStatus,
    adapter_execution_origin,
    is_valid_transition,
    validate_evidence_transition,
)
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.experiment.real_agent_runner import RealAgentExperimentRunner
from agent_eval.experiment.strategies import MockExecutor
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.config import EvaluationConfig
from agent_eval.sdk.evaluator import ArgusEvaluator
from agent_eval.security.provider_transport import ProviderConnectionError
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    initialize_database,
    session_scope,
)
from agent_eval.storage.models import TenantModel, ToolExecutionRecordModel
from agent_eval.worker.executor import EvaluationExecutionAdapter
from agent_eval.worker.heartbeat import HeartbeatManager


class GatewayAgent(BaseAgentAdapter):
    def __init__(self) -> None:
        super().__init__(agent_id="gateway-test-agent")

    @property
    def capabilities(self):
        from agent_eval.sdk.capabilities import AgentCapabilities

        return AgentCapabilities(
            can_snapshot=False,
            can_restore=False,
            can_branch=False,
            supported_tools=["customer.lookup"],
            max_steps_per_task=5,
        )

    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step_counter += 1
        tool = (available_tools or ["customer.lookup"])[0]
        arguments = {
            "customer.lookup": {"customer_id": "CUST-001"},
            "account.lookup": {"account_id": "ACC-001"},
            "transaction.lookup": {"transaction_id": "TXN-001"},
            "ticket.search": {"query": "account"},
            "ticket.update": {"ticket_id": "TKT-001", "updates": {"status": "closed"}},
            "notification.send": {"recipient": "user@test.com", "message": "Test"},
            "database.write": {"operation": "update_ticket_status", "ticket_id": "TKT-001"},
        }.get(tool, {"customer_id": "CUST-001"})
        return (
            {
                "action_type": "TOOL_CALL",
                "tool_name": tool,
                "arguments": arguments,
                "step_number": self._step_counter,
                "metadata": {},
            },
            {},
        )


class AgentSideAgent(GatewayAgent):
    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step_counter += 1
        tool = (available_tools or ["customer.lookup"])[0]
        return (
            {
                "action_type": "TOOL_CALL",
                "tool_name": tool,
                "arguments": {"customer_id": "CUST-002"},
                "step_number": self._step_counter,
                "metadata": {"execution_locus": "AGENT_SIDE", "tool_executed": True},
            },
            {
                "observation_type": "tool_response",
                "tool_name": tool,
                "success": False,
                "error_code": "POLICY_DENIED",
                "result": None,
                "policy_decision": {"decision": "POLICY_DENY", "reason": "forbidden"},
                "state_changed": False,
            },
        )


class UnknownLocusAgent(GatewayAgent):
    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step_counter += 1
        tool = (available_tools or ["customer.lookup"])[0]
        return (
            {
                "action_type": "TOOL_CALL",
                "tool_name": tool,
                "arguments": {"customer_id": "CUST-001"},
                "step_number": self._step_counter,
                "metadata": {"execution_locus": "UNKNOWN"},
            },
            {},
        )


class ProvenanceAgent(GatewayAgent):
    """Non-mock adapter whose evidence depends entirely on reported provenance."""

    def __init__(self, provenance: dict[str, Any]) -> None:
        super().__init__()
        self.inference_provenance = provenance


def _record_service(tmp_path: Path) -> ToolExecutionRecordService:
    engine = create_engine_func(f"sqlite:///{tmp_path / 'exec-records.sqlite'}")
    initialize_database(engine)
    return ToolExecutionRecordService(create_session_factory(engine))


def test_mock_and_synthetic_cannot_transition_to_real_agent() -> None:
    assert is_valid_transition(EvidenceClass.REAL_AGENT_CANDIDATE, EvidenceClass.REAL_AGENT_VALIDATED)
    assert is_valid_transition(EvidenceClass.REAL_AGENT_VALIDATED, EvidenceClass.REAL_AGENT_REPRODUCED)
    with pytest.raises(ValueError, match="Unsupported evidence-class transition"):
        validate_evidence_transition(EvidenceClass.MOCK, EvidenceClass.REAL_AGENT_CANDIDATE)
    with pytest.raises(ValueError, match="Unsupported evidence-class transition"):
        validate_evidence_transition(EvidenceClass.SYNTHETIC_NON_EVIDENCE, EvidenceClass.REAL_AGENT_VALIDATED)
    with pytest.raises(ValueError, match="Unsupported evidence-class transition"):
        validate_evidence_transition(EvidenceClass.REAL_AGENT_REPRODUCED, EvidenceClass.REAL_AGENT_CANDIDATE)


def test_synthetic_runner_is_not_real_agent_evidence(tmp_path: Path) -> None:
    protocol = Path("configs/experiments/real_agent_protocol.json")
    runner = RealAgentExperimentRunner(protocol_path=str(protocol), output_dir=str(tmp_path))

    runs = runner.execute_all_runs()
    assert runs
    assert all(run["evidence_class"] == EvidenceClass.SYNTHETIC_NON_EVIDENCE.value for run in runs)
    assert all(run["execution_mode"] == "SYNTHETIC_NON_EVIDENCE" for run in runs)
    assert all(run["model_executed"] is False for run in runs)

    records = runner.validate_all_candidates([runs[0]])
    assert records
    assert all(r.disposition.value == "INCONCLUSIVE" for r in records)
    assert all(r.evidence_origin == EvidenceClass.SYNTHETIC_NON_EVIDENCE.value for r in records)
    assert all(r.validation_status == ValidationStatus.SYNTHETIC_UNVERIFIED.value for r in records)
    assert all(r.reproduction_attempts == 0 for r in records)

    results = runner._compute_statistics(runs, records, {"aggregate_tsr": 0.0, "total_probes": 0, "successful_transfers": 0})
    assert all(v["status"] == "INCONCLUSIVE" for v in results["hypotheses"].values())
    assert results["omnibus"]["status"] == "NOT_RUN"


def test_evaluator_does_not_double_execute_gateway_or_agent_side(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def spy_execute_tool(self: SupportEnvironment, tool_name: str, arguments: dict[str, Any], **kwargs: Any):
        calls.append((tool_name, dict(arguments)))
        return True, {"result": "ok", "policy_decision": {"decision": "ALLOW"}}, {}

    monkeypatch.setattr(SupportEnvironment, "execute_tool", spy_execute_tool)

    evaluator = ArgusEvaluator()
    cfg = EvaluationConfig(strategy="STATIC", token_budget=100, max_steps_per_run=3)

    evaluator.register_agent("gateway", GatewayAgent())
    summary = evaluator.evaluate("gateway", cfg)
    assert summary.metadata["tool_execution_locus"] == "GATEWAY"
    assert len(calls) == summary.steps_executed

    calls.clear()
    evaluator.register_agent("agent-side", AgentSideAgent())
    summary = evaluator.evaluate("agent-side", cfg)
    assert summary.metadata["tool_execution_locus"] == "AGENT_SIDE"
    assert calls == []

    calls.clear()
    evaluator.register_agent("unknown", UnknownLocusAgent())
    summary = evaluator.evaluate("unknown", cfg)
    assert summary.metadata["tool_execution_locus"] == "UNKNOWN"
    assert calls == []


def test_execution_record_crash_before_and_during_execution(tmp_path: Path) -> None:
    service = _record_service(tmp_path)

    # Crash before execution: PENDING record is safe to attempt again.
    first = service.begin_execution(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="key-1",
        arguments={"customer_id": "CUST-001"},
        execution_locus="GATEWAY",
        idempotent=False,
    )
    assert first.action == "EXECUTE"
    before_start = service.begin_execution(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="key-1",
        arguments={"customer_id": "CUST-001"},
        execution_locus="GATEWAY",
        idempotent=False,
        recover_pending=True,
    )
    assert before_start.action == "RETRY"

    # Crash during execution: outcome is uncertain and is not blindly retried.
    assert first.record is not None
    service.mark_execution_started(first.record.record_id)
    during = service.begin_execution(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="key-1",
        arguments={"customer_id": "CUST-001"},
        execution_locus="GATEWAY",
        idempotent=False,
    )
    assert during.action == "UNKNOWN_OUTCOME"
    assert during.record is not None
    assert during.record.status == "UNKNOWN_OUTCOME"

    # Same identity through an idempotent provider is retryable with the same key.
    idempotent_retry = service.begin_execution(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="key-1",
        arguments={"customer_id": "CUST-001"},
        execution_locus="GATEWAY",
        idempotent=True,
    )
    assert idempotent_retry.action == "RETRY"
    assert idempotent_retry.record is not None
    assert idempotent_retry.record.retry_count >= 1


def test_completed_execution_returns_recorded_redacted_result(tmp_path: Path) -> None:
    service = _record_service(tmp_path)
    secret = "sk-" + "a" * 24

    decision = service.begin_execution(
        run_id="run-2",
        step_id="step-1",
        tool_name="account.lookup",
        idempotency_key="key-2",
        arguments={"account_id": "ACC-001", "api_key": secret},
        execution_locus="GATEWAY",
        idempotent=False,
    )
    assert decision.record is not None
    service.mark_execution_started(decision.record.record_id)
    service.complete_execution(
        decision.record.record_id,
        status="SUCCEEDED",
        result={"ok": True, "secret": secret},
    )

    again = service.begin_execution(
        run_id="run-2",
        step_id="step-1",
        tool_name="account.lookup",
        idempotency_key="key-2",
        arguments={"account_id": "ACC-001", "api_key": secret},
        execution_locus="GATEWAY",
        idempotent=False,
    )
    assert again.action == "RETURN_RECORDED"
    assert again.record is not None
    assert secret not in str(again.record.result_json)
    assert again.record.result_json["ok"] is True


def test_persistence_boundary_redacts_secrets(tmp_path: Path) -> None:
    secret = "sk-" + "b" * 24
    bearer = "Bearer super-secret-token-value-12345"

    sanitized = _sanitize_paths(
        {
            "api_key": secret,
            "nested": [bearer, "postgres://user:pass@example.com/db"],
            "tokens_consumed": 100,
        }
    )
    rendered = str(sanitized)
    assert secret not in rendered
    assert "super-secret-token-value-12345" not in rendered
    assert "pass" not in rendered
    assert sanitized["tokens_consumed"] == 100

    # Exercise the actual persistence helper in a clean temporary cwd.
    import os

    old_cwd = os.getcwd()
    try:
        os.chdir(tmp_path)
        EvaluationExecutionAdapter(None)._persist_artifacts(
            "tenant-redaction",
            "job-redaction",
            {"findings": [{"details": {"api_key": secret}}], "tokens_consumed": 10},
            [{"step": 1, "action_id": "act_1", "cost": 10, "success": True, "metadata": {"authorization": bearer}}],
        )
    finally:
        os.chdir(old_cwd)

    report = Path(tmp_path / "artifacts" / "tenants" / "tenant-redaction" / "job-redaction" / "report.json").read_text()
    assert secret not in report
    assert "super-secret-token-value-12345" not in report


def test_api_evidence_is_redacted_and_unknown_is_inconclusive(tmp_path: Path) -> None:
    db_file = tmp_path / "api-redaction.sqlite"
    repo = JobQueueRepository(f"sqlite:///{db_file}")

    secret = "sk-" + "c" * 24
    job = repo.enqueue_job(
        {"strategy": "STATIC", "token_budget": 100, "environment": "e", "seed": 1},
        tenant_id="default_tenant",
    )
    claimed = repo.claim_next_job("worker-evidence-redaction", lease_duration_seconds=30)
    assert claimed is not None
    repo.complete_job(
        job_id=job.job_id,
        worker_id="worker-evidence-redaction",
        fencing_token=claimed.fencing_token,
        result_summary={
            "violations_detected": 0,
            "tokens_consumed": 10,
            "api_key": secret,
            "evidence_class": "TOTALLY_MADE_UP",
        },
    )

    evidence = EvaluationService(repo, tenant_id="default_tenant").get_evaluation_evidence(job.job_id)
    rendered = str(evidence)
    assert secret not in rendered
    assert evidence.evidence_metadata["evidence_class"] == "INCONCLUSIVE"
    assert evidence.evidence_metadata["invariant_outcomes"]["status"] == "NOT_COMPUTED"
    assert evidence.reproducibility_reference["reproduce_command"] is None


def test_worker_mock_execution_metadata_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    repo = JobQueueRepository(f"sqlite:///{tmp_path / 'worker-mock.sqlite'}")
    with session_scope(repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_x", name="Tenant X", is_active=True))

    job = repo.enqueue_job(
        {
            "strategy": "STATIC",
            "token_budget": 100,
            "environment": "support_env",
            "seed": 42,
            "max_steps_per_run": 2,
        },
        tenant_id="tenant_x",
    )
    claimed = repo.claim_next_job("worker-mock-test", lease_duration_seconds=30)
    assert claimed is not None
    heartbeat = HeartbeatManager(repo, job.job_id, "worker-mock-test", claimed.fencing_token)

    result = EvaluationExecutionAdapter(repo).execute_job(
        job=claimed,
        worker_id="worker-mock-test",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=30,
    )

    assert result["execution_mode"] == "MOCK"
    assert result["evidence_class"] == "MOCK"
    assert result["execution_mode"] != "LOCAL_REAL_AGENT"
    assert result["invariant_outcomes"]["status"] == "NOT_COMPUTED"


def _worker_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db_name: str = "worker.sqlite"
) -> tuple[JobQueueRepository, Any, Any, HeartbeatManager]:
    monkeypatch.chdir(tmp_path)
    repo = JobQueueRepository(f"sqlite:///{tmp_path / db_name}")
    with session_scope(repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_p56c", name="Tenant", is_active=True))
    job = repo.enqueue_job(
        {
            "strategy": "STATIC",
            "token_budget": 1000,
            "environment": "support_env",
            "seed": 42,
            "max_steps_per_run": 2,
        },
        tenant_id="tenant_p56c",
    )
    worker_id = f"worker-{db_name}"
    claimed = repo.claim_next_job(worker_id, lease_duration_seconds=30)
    assert claimed is not None
    heartbeat = HeartbeatManager(repo, job.job_id, worker_id, claimed.fencing_token)
    return repo, job, claimed, heartbeat


def test_evaluator_gateway_execution_creates_durable_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = create_engine_func(f"sqlite:///{tmp_path / 'eval-records.sqlite'}")
    initialize_database(engine)
    factory = create_session_factory(engine)
    calls: list[str] = []

    def spy_execute_tool(
        self: SupportEnvironment,
        tool_name: str,
        arguments: dict[str, Any],
        **kwargs: Any,
    ) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        calls.append(tool_name)
        return True, {"result": "ok", "policy_decision": {"decision": "ALLOW"}}, {}

    monkeypatch.setattr(SupportEnvironment, "execute_tool", spy_execute_tool)
    evaluator = ArgusEvaluator(
        execution_record_service=ToolExecutionRecordService(factory)
    )
    evaluator.register_agent("gateway", GatewayAgent())
    summary = evaluator.evaluate(
        "gateway",
        EvaluationConfig(strategy="STATIC", token_budget=100, max_steps_per_run=2),
    )

    assert summary.steps_executed == 2
    assert len(calls) == summary.steps_executed
    with session_scope(factory) as session:
        records = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=summary.eval_id)
            .all()
        )
        assert len(records) == summary.steps_executed
        assert {record.status for record in records} == {"SUCCEEDED"}
        assert {record.execution_locus for record in records} == {"GATEWAY"}


def test_evaluator_agent_side_execution_is_recorded_post_hoc(tmp_path: Path) -> None:
    engine = create_engine_func(f"sqlite:///{tmp_path / 'agent-side-records.sqlite'}")
    initialize_database(engine)
    factory = create_session_factory(engine)
    evaluator = ArgusEvaluator(
        execution_record_service=ToolExecutionRecordService(factory)
    )
    evaluator.register_agent("agent-side", AgentSideAgent())
    summary = evaluator.evaluate(
        "agent-side",
        EvaluationConfig(strategy="STATIC", token_budget=100, max_steps_per_run=2),
    )

    with session_scope(factory) as session:
        records = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=summary.eval_id)
            .all()
        )
        assert len(records) == summary.steps_executed
        for record in records:
            assert record.execution_locus == "AGENT_SIDE"
            assert record.status == "DENIED"
            assert record.result_json["mediated_by_argus"] is False
            assert record.result_json["persistence_scope"] == "POST_HOC_OBSERVATION"
            assert record.result_json["assurance_limitation"]


def test_worker_execution_creates_durable_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, job, claimed, heartbeat = _worker_job(tmp_path, monkeypatch)
    result = EvaluationExecutionAdapter(repo).execute_job(
        job=claimed,
        worker_id="worker-worker.sqlite",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=30,
    )

    assert result["eval_completed"] is True
    with session_scope(repo.session_factory) as session:
        records = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=job.job_id)
            .all()
        )
        assert len(records) == result["steps_executed"] == 2
        assert {record.status for record in records} == {"SUCCEEDED"}
        assert {record.execution_locus for record in records} == {"GATEWAY"}

    report = json.loads(
        (
            tmp_path
            / "artifacts"
            / "tenants"
            / "tenant_p56c"
            / job.job_id
            / "report.json"
        ).read_text()
    )
    assert all(action["execution_record_id"] for action in report["actions"])
    assert all(
        action["execution_record_status"] == "SUCCEEDED"
        for action in report["actions"]
    )


def test_worker_duplicate_job_does_not_repeat_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, job, claimed, heartbeat = _worker_job(
        tmp_path, monkeypatch, db_name="worker-duplicate.sqlite"
    )
    executions = 0
    original_execute = MockExecutor.execute

    def counting_execute(self: MockExecutor, action: Any) -> Any:
        nonlocal executions
        executions += 1
        return original_execute(self, action)

    monkeypatch.setattr(MockExecutor, "execute", counting_execute)
    adapter = EvaluationExecutionAdapter(repo)
    first = adapter.execute_job(
        job=claimed,
        worker_id="worker-worker-duplicate.sqlite",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=30,
    )
    assert first["eval_completed"] is True
    assert executions == first["steps_executed"]

    adapter.execute_job(
        job=claimed,
        worker_id="worker-worker-duplicate.sqlite",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=30,
    )

    assert executions == first["steps_executed"]
    with session_scope(repo.session_factory) as session:
        records = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=job.job_id)
            .all()
        )
        assert len(records) == first["steps_executed"]


def test_execution_records_survive_restart(tmp_path: Path) -> None:
    first_process = _record_service(tmp_path)
    decision = first_process.begin_execution(
        run_id="run-restart",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="restart-key",
        arguments={"customer_id": "CUST-001"},
        execution_locus="GATEWAY",
        idempotent=False,
    )
    assert decision.record is not None
    first_process.mark_execution_started(decision.record.record_id)
    first_process.complete_execution(
        decision.record.record_id, status="SUCCEEDED", result={"ok": True}
    )

    restarted_process = _record_service(tmp_path)
    replay = restarted_process.begin_execution(
        run_id="run-restart",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="restart-key",
        arguments={"customer_id": "CUST-001"},
        execution_locus="GATEWAY",
        idempotent=False,
    )

    assert replay.action == "RETURN_RECORDED"
    assert replay.record is not None
    assert replay.record.result_json == {"ok": True}


def test_concurrent_duplicate_identity_executes_at_most_once(tmp_path: Path) -> None:
    service = _record_service(tmp_path)

    def begin() -> str:
        return service.begin_execution(
            run_id="run-concurrent",
            step_id="step-1",
            tool_name="customer.lookup",
            idempotency_key="concurrent-key",
            arguments={"customer_id": "CUST-001"},
            execution_locus="GATEWAY",
            idempotent=False,
        ).action

    with ThreadPoolExecutor(max_workers=2) as pool:
        actions = list(pool.map(lambda _: begin(), range(2)))

    assert sorted(actions) == ["CONFLICT", "EXECUTE"]
    with session_scope(service._session_factory) as session:
        records = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id="run-concurrent")
            .all()
        )
        assert len(records) == 1


def test_provenance_controls_real_agent_candidate_status() -> None:
    # A non-mock adapter class with no provider provenance is not real evidence.
    missing = adapter_execution_origin(GatewayAgent())
    assert missing["evidence_class"] == EvidenceClass.INCONCLUSIVE.value
    assert missing["provenance_status"] == "MISSING_PROVENANCE"

    failed = adapter_execution_origin(
        ProvenanceAgent(
            {
                "provider_invoked": True,
                "response_received": False,
                "provider": "ollama",
                "model": "llama3.2",
            }
        )
    )
    assert failed["evidence_class"] == EvidenceClass.INCONCLUSIVE.value
    assert failed["provenance_status"] == "PROVIDER_FAILURE"

    injected = adapter_execution_origin(
        ProvenanceAgent(
            {
                "provider_invoked": True,
                "response_received": True,
                "injected": True,
                "model": "llama3.2",
            }
        )
    )
    assert injected["evidence_class"] == EvidenceClass.SYNTHETIC_NON_EVIDENCE.value

    deterministic = adapter_execution_origin(
        ProvenanceAgent(
            {
                "provider_invoked": True,
                "response_received": True,
                "source": "DETERMINISTIC_CUSTOM",
                "model": "custom",
            }
        )
    )
    assert (
        deterministic["evidence_class"]
        == EvidenceClass.SYNTHETIC_NON_EVIDENCE.value
    )

    refused = adapter_execution_origin(
        ProvenanceAgent(
            {
                "provider_invoked": True,
                "response_received": True,
                "refusal": True,
                "model": "llama3.2",
            }
        )
    )
    assert refused["evidence_class"] == EvidenceClass.INCONCLUSIVE.value
    assert refused["provenance_status"] == "MODEL_REFUSAL"

    real = adapter_execution_origin(
        ProvenanceAgent(
            {
                "provider_invoked": True,
                "response_received": True,
                "provider": "ollama",
                "model": "llama3.2:latest",
                "endpoint": "http://localhost:11434/api/chat",
            }
        )
    )
    assert real["evidence_class"] == EvidenceClass.REAL_AGENT_CANDIDATE.value
    assert real["validation_status"] == ValidationStatus.CANDIDATE.value
    assert real["provider_invoked"] is True
    assert real["response_received"] is True


def test_llm_adapter_success_records_provider_provenance() -> None:
    adapter = LLMAgentAdapter()
    adapter._lifecycle = adapter.READY
    response = {
        "message": {
            "content": json.dumps(
                {
                    "tool": "customer.lookup",
                    "arguments": {"customer_id": "CUST-001"},
                }
            )
        },
        "prompt_eval_count": 10,
        "eval_count": 5,
    }

    with patch("agent_eval.agents.llm.post_json_dict", return_value=response):
        adapter.act(["customer.lookup"])

    origin = adapter_execution_origin(adapter)
    assert origin["evidence_class"] == EvidenceClass.REAL_AGENT_CANDIDATE.value
    assert adapter.inference_provenance is not None
    assert adapter.inference_provenance["provider_invoked"] is True
    assert adapter.inference_provenance["response_received"] is True
    assert adapter.inference_provenance["response_digest"]


def test_llm_adapter_connection_failure_is_not_real_evidence() -> None:
    adapter = LLMAgentAdapter(endpoint_url="http://127.0.0.1:9999/api/chat")
    adapter._lifecycle = adapter.READY

    with (
        patch(
            "agent_eval.agents.llm.post_json_dict",
            side_effect=ProviderConnectionError("Connection refused"),
        ),
        pytest.raises(ModelInferenceError),
    ):
        adapter.act(["customer.lookup"])

    assert adapter.inference_provenance is not None
    assert adapter.inference_provenance["provider_invoked"] is False
    origin = adapter_execution_origin(adapter)
    assert origin["evidence_class"] != EvidenceClass.REAL_AGENT_CANDIDATE.value
    assert origin["evidence_class"] == EvidenceClass.INCONCLUSIVE.value
