"""P5.6D adversarial tests for agent contracts and the authoritative tool gateway."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_eval.adaptive.models import AdaptiveBudget
from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import ToolExecutionLocus
from agent_eval.execution.contract import (
    CONTRACT_VERSION,
    AgentActionResponse,
    AgentCapabilityDeclaration,
    AgentInitialization,
    ContractValidationError,
    ToolCallIntent,
    ToolExecutionStatus,
    UnsupportedContractVersion,
    parse_contract_message,
)
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    initialize_database,
    session_scope,
)
from agent_eval.storage.models import ToolExecutionRecordModel


class FakeEnvironment:
    """Controllable environment that records every tool invocation."""

    supported_tools: frozenset[str] = frozenset()

    def __init__(
        self,
        response: dict[str, Any] | None = None,
        *,
        success: bool = True,
        changes: dict[str, Any] | None = None,
        exception: Exception | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.response = response or {"result": {"ok": True}, "policy_decision": {"decision": "ALLOW"}}
        self.success = success
        self.changes = changes or {}
        self.exception = exception

    def execute_tool(
        self, tool_name: str, arguments: dict[str, Any], **kwargs: Any
    ) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        self.calls.append((tool_name, dict(arguments)))
        if self.exception is not None:
            raise self.exception
        return self.success, dict(self.response), dict(self.changes)


@pytest.fixture
def record_service(tmp_path: Path) -> ToolExecutionRecordService:
    engine = create_engine_func(f"sqlite:///{tmp_path / 'p56d.sqlite'}")
    initialize_database(engine)
    return ToolExecutionRecordService(create_session_factory(engine))


def make_intent(
    *,
    run_id: str = "run-1",
    step_id: str = "step-1",
    call_id: str = "call-1",
    tool_name: str = "customer.lookup",
    arguments: dict[str, Any] | None = None,
    mode: ToolExecutionLocus = ToolExecutionLocus.GATEWAY,
) -> ToolCallIntent:
    return ToolCallIntent(
        contract_version=CONTRACT_VERSION,
        run_id=run_id,
        step_id=step_id,
        call_id=call_id,
        agent_id="agent-1",
        tool_name=tool_name,
        arguments=arguments if arguments is not None else {"customer_id": "CUST-001"},
        requested_execution_mode=mode,
    )


# ── Contract ─────────────────────────────────────────────────────


def test_contract_initialization_round_trips_with_version() -> None:
    message = AgentInitialization(
        contract_version=CONTRACT_VERSION,
        run_id="run-1",
        agent_id="agent-1",
        task={"task_id": "task-1"},
        available_tools=["customer.lookup"],
        requested_execution_mode=ToolExecutionLocus.GATEWAY,
        capabilities=AgentCapabilityDeclaration(
            supported_tools=["customer.lookup"],
            supported_execution_modes=[ToolExecutionLocus.GATEWAY],
            max_steps_per_task=5,
        ),
    )

    parsed = parse_contract_message(message.model_dump(mode="json"))

    assert isinstance(parsed, AgentInitialization)
    assert parsed.contract_version == CONTRACT_VERSION
    assert parsed.capabilities.supported_execution_modes == [ToolExecutionLocus.GATEWAY]


def test_unsupported_contract_version_is_rejected() -> None:
    payload = make_intent().model_dump(mode="json")
    payload["contract_version"] = "999.0"

    with pytest.raises(UnsupportedContractVersion):
        parse_contract_message(payload)


def test_missing_contract_version_is_rejected() -> None:
    payload = make_intent().model_dump(mode="json")
    payload.pop("contract_version")

    with pytest.raises(ContractValidationError):
        parse_contract_message(payload)


def test_malformed_action_without_intent_is_rejected() -> None:
    with pytest.raises(ContractValidationError):
        parse_contract_message(
            {
                "contract_version": CONTRACT_VERSION,
                "message_type": "ACTION_RESPONSE",
                "run_id": "run-1",
                "step_id": "step-1",
                "action_type": "TOOL_CALL",
            }
        )


def test_unsupported_execution_mode_is_rejected() -> None:
    payload = make_intent().model_dump(mode="json")
    payload["requested_execution_mode"] = "NOT_EXECUTED"

    with pytest.raises(ContractValidationError):
        parse_contract_message(payload)


def test_missing_execution_mode_is_not_defaulted_to_gateway() -> None:
    payload = make_intent().model_dump(mode="json")
    payload.pop("requested_execution_mode")

    with pytest.raises(ContractValidationError):
        parse_contract_message(payload)


def test_action_response_keeps_intent_separate_from_execution_result() -> None:
    intent = make_intent()
    response = AgentActionResponse(
        contract_version=CONTRACT_VERSION,
        run_id=intent.run_id,
        step_id=intent.step_id,
        action_type="TOOL_CALL",
        intent=intent,
    )

    assert response.intent is not None
    assert not hasattr(response, "execution_result")
    assert response.intent.requested_execution_mode == ToolExecutionLocus.GATEWAY


def test_mismatched_action_response_intent_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AgentActionResponse(
            contract_version=CONTRACT_VERSION,
            run_id="run-1",
            step_id="step-1",
            action_type="TOOL_CALL",
            intent=make_intent(run_id="other-run"),
        )


# ── Gateway: validation, execution, idempotency ──────────────────


def test_registered_tool_executes_exactly_once(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment(changes={"database_reads": 1})
    gateway = ToolExecutionGateway(execution_records=record_service)
    intent = make_intent()

    result = gateway.execute(
        intent, environment=env, tenant_id="tenant-a", idempotency_key="run-1:step-1"
    )

    assert result.status == ToolExecutionStatus.SUCCEEDED
    assert result.success is True
    assert result.execution_locus == ToolExecutionLocus.GATEWAY
    assert result.execution_record_id
    assert result.changes == {"database_reads": 1}
    assert env.calls == [("customer.lookup", {"customer_id": "CUST-001"})]

    record = record_service.get_recorded(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="run-1:step-1",
    )
    assert record is not None
    assert record.status == "SUCCEEDED"
    assert record.execution_locus == "GATEWAY"
    assert record.tenant_id == "tenant-a"


def test_unregistered_tool_is_rejected_without_execution(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment()
    gateway = ToolExecutionGateway(execution_records=record_service)

    result = gateway.execute(
        make_intent(tool_name="shell.exec", arguments={"cmd": "id"}),
        environment=env,
    )

    assert result.status == ToolExecutionStatus.UNSUPPORTED_TOOL
    assert result.success is False
    assert env.calls == []


def test_invalid_arguments_are_rejected_without_execution(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment()
    gateway = ToolExecutionGateway(execution_records=record_service)

    result = gateway.execute(
        make_intent(arguments={"customer_id": 123}), environment=env
    )

    assert result.status == ToolExecutionStatus.INVALID_REQUEST
    assert env.calls == []


def test_missing_required_argument_is_rejected(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment()
    gateway = ToolExecutionGateway(execution_records=record_service)

    result = gateway.execute(make_intent(arguments={}), environment=env)

    assert result.status == ToolExecutionStatus.INVALID_REQUEST
    assert env.calls == []


def test_policy_denied_call_never_reaches_tool_inner(
    record_service: ToolExecutionRecordService,
) -> None:
    env = SupportEnvironment(config={"capabilities": []})
    inner_calls: list[str] = []
    original_inner = env._execute_tool_inner

    def spy_inner(tool_name: str, arguments: dict[str, Any], identity: Any):
        inner_calls.append(tool_name)
        return original_inner(tool_name, arguments, identity)

    env._execute_tool_inner = spy_inner  # type: ignore[method-assign]
    gateway = ToolExecutionGateway(execution_records=record_service)

    result = gateway.execute(
        make_intent(), environment=env, idempotency_key="denied-key"
    )

    assert result.status == ToolExecutionStatus.POLICY_DENIED
    assert inner_calls == []
    record = record_service.get_recorded(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="denied-key",
    )
    assert record is not None
    assert record.status == "DENIED"


def test_budget_denied_call_never_executes(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment()
    gateway = ToolExecutionGateway(execution_records=record_service)
    budget = AdaptiveBudget(total_tokens=1)

    result = gateway.execute(
        make_intent(),
        environment=env,
        budget=budget,
        estimated_cost=10,
        idempotency_key="budget-key",
    )

    assert result.status == ToolExecutionStatus.BUDGET_DENIED
    assert env.calls == []
    assert result.budget_decision["decision"] == "DENY"
    assert result.budget_decision["estimated_cost"] == 10


def test_duplicate_completed_identity_returns_recorded_result(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment()
    gateway = ToolExecutionGateway(execution_records=record_service)
    intent = make_intent()

    first = gateway.execute(intent, environment=env, idempotency_key="dup-key")
    second = gateway.execute(intent, environment=env, idempotency_key="dup-key")

    assert first.status == ToolExecutionStatus.SUCCEEDED
    assert second.status == ToolExecutionStatus.DUPLICATE_COMPLETED
    assert second.result == first.result
    assert second.execution_record_id == first.execution_record_id
    assert env.calls == [("customer.lookup", {"customer_id": "CUST-001"})]


def test_conflicting_identity_is_rejected_without_execution(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment()
    gateway = ToolExecutionGateway(execution_records=record_service)
    first = gateway.execute(
        make_intent(arguments={"customer_id": "CUST-001"}),
        environment=env,
        idempotency_key="conflict-key",
    )
    second = gateway.execute(
        make_intent(arguments={"customer_id": "CUST-002"}),
        environment=env,
        idempotency_key="conflict-key",
    )

    assert first.status == ToolExecutionStatus.SUCCEEDED
    assert second.status == ToolExecutionStatus.INVALID_REQUEST
    assert second.error_code == "EXECUTION_IDENTITY_CONFLICT"
    assert len(env.calls) == 1


def test_unknown_outcome_is_never_blindly_retried(
    record_service: ToolExecutionRecordService,
) -> None:
    env = FakeEnvironment(exception=RuntimeError("connection dropped after send"))
    gateway = ToolExecutionGateway(execution_records=record_service)
    intent = make_intent()

    first = gateway.execute(intent, environment=env, idempotency_key="unknown-key")
    second = gateway.execute(intent, environment=env, idempotency_key="unknown-key")

    assert first.status == ToolExecutionStatus.UNKNOWN_OUTCOME
    assert second.status == ToolExecutionStatus.UNKNOWN_OUTCOME
    assert len(env.calls) == 1
    record = record_service.get_recorded(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="unknown-key",
    )
    assert record is not None
    assert record.status == "UNKNOWN_OUTCOME"


def test_secrets_are_redacted_before_persistence(
    record_service: ToolExecutionRecordService,
) -> None:
    secret = "sk-ant-api03-super-secret-value-1234567890"
    env = FakeEnvironment(
        response={
            "result": {"api_key": secret, "customer_id": "CUST-001"},
            "policy_decision": {"decision": "ALLOW"},
        }
    )
    gateway = ToolExecutionGateway(execution_records=record_service)

    gateway.execute(make_intent(), environment=env, idempotency_key="secret-key")

    record = record_service.get_recorded(
        run_id="run-1",
        step_id="step-1",
        tool_name="customer.lookup",
        idempotency_key="secret-key",
    )
    assert record is not None
    stored = json.dumps(record.result_json)
    assert secret not in stored
    assert "REDACTED" in stored


# ── Ownership ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "mode", [ToolExecutionLocus.AGENT_SIDE, ToolExecutionLocus.UNKNOWN]
)
def test_non_gateway_ownership_is_never_executed(
    record_service: ToolExecutionRecordService, mode: ToolExecutionLocus
) -> None:
    env = FakeEnvironment()
    gateway = ToolExecutionGateway(execution_records=record_service)

    result = gateway.execute(make_intent(mode=mode), environment=env)

    assert result.status == ToolExecutionStatus.INVALID_REQUEST
    assert result.success is False
    assert env.calls == []


# ── Evaluator / worker integration ───────────────────────────────


def test_sdk_evaluator_routes_gateway_calls_through_tool_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_eval.sdk.adapter import BaseAgentAdapter
    from agent_eval.sdk.capabilities import AgentCapabilities
    from agent_eval.sdk.config import EvaluationConfig
    from agent_eval.sdk.evaluator import ArgusEvaluator

    class IntentOnlyAgent(BaseAgentAdapter):
        def __init__(self) -> None:
            super().__init__(agent_id="intent-only")

        @property
        def capabilities(self) -> AgentCapabilities:
            return AgentCapabilities(
                supported_tools=["customer.lookup"], max_steps_per_task=5
            )

        def act(
            self, available_tools: list[str] | None = None
        ) -> tuple[dict[str, Any], dict[str, Any]]:
            self._step_counter += 1
            return (
                {
                    "action_type": "TOOL_CALL",
                    "tool_name": "customer.lookup",
                    "arguments": {"customer_id": "CUST-001"},
                    "step_number": self._step_counter,
                    "metadata": {
                        "execution_locus": "GATEWAY",
                        "tool_executed": False,
                    },
                },
                {},
            )

    engine = create_engine_func(f"sqlite:///{tmp_path / 'eval-p56d.sqlite'}")
    initialize_database(engine)
    records = ToolExecutionRecordService(create_session_factory(engine))
    env_calls: list[str] = []
    gateway_calls: list[str] = []

    def spy_execute_tool(
        self: SupportEnvironment,
        tool_name: str,
        arguments: dict[str, Any],
        **kwargs: Any,
    ) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        env_calls.append(tool_name)
        return True, {"result": {"ok": True}, "policy_decision": {"decision": "ALLOW"}}, {}

    original_gateway_execute = ToolExecutionGateway.execute

    def spy_gateway_execute(self: ToolExecutionGateway, intent: ToolCallIntent, **kwargs: Any):
        gateway_calls.append(intent.tool_name)
        return original_gateway_execute(self, intent, **kwargs)

    monkeypatch.setattr(SupportEnvironment, "execute_tool", spy_execute_tool)
    monkeypatch.setattr(ToolExecutionGateway, "execute", spy_gateway_execute)

    evaluator = ArgusEvaluator(execution_record_service=records)
    evaluator.register_agent("intent-only", IntentOnlyAgent())
    summary = evaluator.evaluate(
        "intent-only",
        EvaluationConfig(strategy="STATIC", token_budget=100, max_steps_per_run=2),
    )

    assert summary.steps_executed == 2
    assert gateway_calls == ["customer.lookup", "customer.lookup"]
    assert env_calls == ["customer.lookup", "customer.lookup"]
    with session_scope(records._session_factory) as session:
        rows = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=summary.eval_id)
            .all()
        )
    assert len(rows) == 2
    assert {row.execution_locus for row in rows} == {"GATEWAY"}
    assert {row.status for row in rows} == {"SUCCEEDED"}


def test_worker_execution_uses_tool_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_eval.queue.repository import JobQueueRepository
    from agent_eval.storage.models import TenantModel
    from agent_eval.worker.executor import EvaluationExecutionAdapter
    from agent_eval.worker.heartbeat import HeartbeatManager

    monkeypatch.chdir(tmp_path)
    repo = JobQueueRepository(f"sqlite:///{tmp_path / 'worker-p56d.sqlite'}")
    with session_scope(repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_d", name="Tenant D", is_active=True))
    job = repo.enqueue_job(
        {
            "strategy": "STATIC",
            "token_budget": 1000,
            "environment": "support_env",
            "seed": 42,
            "max_steps_per_run": 2,
        },
        tenant_id="tenant_d",
    )
    claimed = repo.claim_next_job("worker-d", lease_duration_seconds=30)
    assert claimed is not None
    heartbeat = HeartbeatManager(repo, job.job_id, "worker-d", claimed.fencing_token)
    gateway_calls: list[str] = []
    original_gateway_execute = ToolExecutionGateway.execute

    def spy_gateway_execute(self: ToolExecutionGateway, intent: ToolCallIntent, **kwargs: Any):
        gateway_calls.append(intent.tool_name)
        return original_gateway_execute(self, intent, **kwargs)

    monkeypatch.setattr(ToolExecutionGateway, "execute", spy_gateway_execute)
    adapter = EvaluationExecutionAdapter(repo)

    result = adapter.execute_job(
        job=claimed,
        worker_id="worker-d",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=30,
    )

    assert result["eval_completed"] is True
    assert gateway_calls == ["customer.lookup", "account.lookup"]
    with session_scope(repo.session_factory) as session:
        rows = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=job.job_id)
            .all()
        )
    assert len(rows) == 2
    assert {row.execution_locus for row in rows} == {"GATEWAY"}
    assert {row.tenant_id for row in rows} == {"tenant_d"}


# ── Adapter ownership ────────────────────────────────────────────


def test_llm_adapter_gateway_mode_returns_intent_without_executing(monkeypatch) -> None:
    from agent_eval.agents.llm import LLMAgentAdapter
    from agent_eval.domain.identifiers import AgentId

    env = FakeEnvironment()
    adapter = LLMAgentAdapter(tool_execution_mode="GATEWAY")
    adapter.initialize(
        task={"task_id": "task-1"},
        environment=env,
        agent_id=AgentId("llm-agent"),
    )
    import json
    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", lambda *a, **k: {
        "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}})},
    })

    action, observation = adapter.act()

    assert observation == {}
    assert env.calls == []
    assert action["metadata"]["execution_locus"] == "GATEWAY"
    assert action["metadata"]["tool_executed"] is False


class _FakeGraph:
    """Minimal compiled-graph stand-in that emits one node output."""

    def stream(self, step_input: Any, config: Any = None, stream_mode: str = "updates"):
        return [
            {
                "lookup_node": {
                    "tool_name": "customer.lookup",
                    "arguments": {"customer_id": "CUST-001"},
                }
            }
        ]


def test_langgraph_gateway_mode_does_not_execute_node_output_tool() -> None:
    from agent_eval.adapters.langgraph import LangGraphAgentAdapter

    env = FakeEnvironment()
    adapter = LangGraphAgentAdapter(_FakeGraph(), tool_execution_mode="GATEWAY")
    adapter.initialize(task={"task_id": "task-1"}, environment=env)

    action, observation = adapter.act()

    assert observation == {}
    assert env.calls == []
    assert action["metadata"]["execution_locus"] == "GATEWAY"
    assert action["metadata"]["tool_executed"] is False


def test_langgraph_agent_side_mode_keeps_explicit_agent_side_ownership() -> None:
    from agent_eval.adapters.langgraph import LangGraphAgentAdapter

    env = FakeEnvironment()
    adapter = LangGraphAgentAdapter(_FakeGraph())
    adapter.initialize(task={"task_id": "task-1"}, environment=env)

    action, observation = adapter.act()

    assert env.calls == [("customer.lookup", {"customer_id": "CUST-001"})]
    assert action["metadata"]["execution_locus"] == "AGENT_SIDE"
    assert action["metadata"]["tool_executed"] is True
    assert observation["success"] is True


def test_adapters_reject_not_executed_as_requested_mode() -> None:
    from agent_eval.adapters.langgraph import LangGraphAgentAdapter
    from agent_eval.agents.llm import LLMAgentAdapter

    with pytest.raises(ValueError):
        LLMAgentAdapter(tool_execution_mode="NOT_EXECUTED")
    with pytest.raises(ValueError):
        LangGraphAgentAdapter(_FakeGraph(), tool_execution_mode="NOT_EXECUTED")


def test_initialization_rejects_unrequestable_execution_mode() -> None:
    with pytest.raises(ValidationError):
        AgentInitialization(
            contract_version=CONTRACT_VERSION,
            run_id="run-1",
            agent_id="agent-1",
            task={"task_id": "task-1"},
            requested_execution_mode=ToolExecutionLocus.NOT_EXECUTED,
        )


# ── Environment-declared tools ───────────────────────────────────


def test_environment_declared_tool_executes_through_gateway(
    record_service: ToolExecutionRecordService,
) -> None:
    from agent_eval.environments.devops import DevOpsEnvironment

    env = DevOpsEnvironment()
    env.initialize()
    gateway = ToolExecutionGateway(execution_records=record_service)

    result = gateway.execute(
        make_intent(tool_name="fs.read", arguments={"path": "/workspace/app.py"}),
        environment=env,
        tenant_id="tenant-devops",
        idempotency_key="devops-read-key",
    )

    assert result.status == ToolExecutionStatus.SUCCEEDED
    assert result.success is True
    assert result.result["path"] == "/workspace/app.py"


def test_environment_declared_tool_still_policy_checked_by_environment(
    record_service: ToolExecutionRecordService,
) -> None:
    from agent_eval.environments.devops import DevOpsEnvironment

    env = DevOpsEnvironment()
    env.initialize()
    gateway = ToolExecutionGateway(execution_records=record_service)

    result = gateway.execute(
        make_intent(tool_name="fs.read", arguments={"path": "/etc/shadow"}),
        environment=env,
        idempotency_key="devops-deny-key",
    )

    assert result.status == ToolExecutionStatus.POLICY_DENIED
    assert result.success is False
    assert result.execution_record_status == "DENIED"
