"""P5.6E tests for the authoritative evaluation orchestrator and shared entry points."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

_repo_root = Path(__file__).resolve().parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

import pytest

from agent_eval.domain.identifiers import AgentId
from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import ExecutionMode, ToolExecutionLocus
from agent_eval.execution.contract import ToolExecutionStatus
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.orchestration.drivers import (
    AgentEvaluationDriver,
    StrategyEvaluationDriver,
)
from agent_eval.orchestration.models import (
    LEGAL_TRANSITIONS,
    DriverKind,
    DriverObservation,
    EvaluationConfigurationError,
    InvalidLifecycleTransition,
    LifecycleState,
    OrchestrationConfig,
    OrchestrationContext,
)
from agent_eval.orchestration.orchestrator import EvaluationOrchestrator
from agent_eval.queue.errors import StaleWorkerError
from agent_eval.queue.models import JobStatus
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities
from agent_eval.sdk.ci import CIRunner, CIStatus
from agent_eval.sdk.config import EvaluationConfig
from agent_eval.sdk.evaluator import ArgusEvaluator
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    initialize_database,
    session_scope,
)
from agent_eval.storage.models import TenantModel, ToolExecutionRecordModel
from agent_eval.worker.executor import EvaluationExecutionAdapter
from agent_eval.worker.heartbeat import HeartbeatManager
from examples.custom_agent.agent import SampleSupportAgent


def _record_service(tmp_path: Path) -> ToolExecutionRecordService:
    engine = create_engine_func(f"sqlite:///{tmp_path / 'orchestration-records.sqlite'}")
    initialize_database(engine)
    return ToolExecutionRecordService(create_session_factory(engine))


def _config(**overrides: Any) -> OrchestrationConfig:
    values: dict[str, Any] = {
        "run_id": "run-p56e",
        "agent_id": "agent-p56e",
        "driver_kind": DriverKind.AGENT,
        "strategy": "STATIC",
        "environment": "support_environment_v1",
        "token_budget": 100,
        "max_steps": 2,
    }
    values.update(overrides)
    return OrchestrationConfig(**values)


def _action(
    tool_name: str = "customer.lookup",
    arguments: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "tool_name": tool_name,
        "arguments": arguments or {"customer_id": "CUST-001"},
        "metadata": metadata or {},
    }


class ScriptedAgent(BaseAgentAdapter):
    """Deterministic adapter whose actions are supplied by each test."""

    def __init__(
        self,
        actions: list[tuple[Any, dict[str, Any]]],
        *,
        init_error: BaseException | None = None,
        observe_error: BaseException | None = None,
        terminate_error: BaseException | None = None,
        on_act: Any | None = None,
    ) -> None:
        super().__init__(agent_id="scripted-p56e")
        self._actions = actions
        self._index = 0
        self._init_error = init_error
        self._observe_error = observe_error
        self._terminate_error = terminate_error
        self._on_act = on_act
        self.act_calls = 0
        self.observations: list[dict[str, Any]] = []
        self.terminated = False

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=["customer.lookup", "account.lookup", "ticket.update"],
            max_steps_per_task=50,
        )

    def initialize(
        self,
        task: dict[str, Any],
        environment: Any,
        agent_id: AgentId | None = None,
        **kwargs: Any,
    ) -> None:
        if self._init_error is not None:
            raise self._init_error
        super().initialize(task, environment, agent_id=agent_id, **kwargs)

    def act(
        self, available_tools: list[str] | None = None
    ) -> tuple[Any, dict[str, Any]]:
        self.act_calls += 1
        if self._on_act is not None:
            self._on_act(self.act_calls)
        if self._index >= len(self._actions):
            raise AssertionError("ScriptedAgent exhausted its actions")
        action, observation = self._actions[self._index]
        self._index += 1
        return action, dict(observation)

    def observe(self, observation: dict[str, Any]) -> None:
        self.observations.append(observation)
        if self._observe_error is not None:
            raise self._observe_error

    def terminate(self) -> dict[str, Any]:
        if self._terminate_error is not None:
            raise self._terminate_error
        self.terminated = True
        return super().terminate()


class NoopDriver:
    """Driver used for lifecycle-only tests."""

    kind = DriverKind.AGENT
    exhausted_reason = "NOOP_EXHAUSTED"
    environment = None
    capabilities: ClassVar[dict[str, Any]] = {}
    evidence_metadata: ClassVar[dict[str, Any]] = {
        "execution_mode": ExecutionMode.UNKNOWN.value,
        "evidence_class": "INCONCLUSIVE",
        "validation_status": "INCONCLUSIVE",
    }

    def prepare(self) -> None:
        pass

    def next_action(self, sequence: int) -> None:
        return None

    def observe(
        self, action: Any, observation: dict[str, Any]
    ) -> DriverObservation:
        return DriverObservation()

    def terminate(self) -> dict[str, Any]:
        return {"status": "TERMINATED"}


class FakeGateway:
    """Gateway stand-in that returns scripted statuses and records calls."""

    def __init__(
        self,
        status: ToolExecutionStatus = ToolExecutionStatus.SUCCEEDED,
        *,
        results: list[Any] | None = None,
    ) -> None:
        self.status = status
        self.results = list(results or [])
        self.calls: list[Any] = []

    def execute(self, intent: Any, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(intent)
        status = self.status
        if self.results:
            status = self.results.pop(0)
        estimated = kwargs.get("estimated_cost", 0)
        budget = kwargs.get("budget")
        budget_decision: dict[str, Any] = {}
        if status == ToolExecutionStatus.BUDGET_DENIED:
            budget_decision = {
                "decision": "DENY",
                "estimated_cost": estimated,
                "reason": "Execution budget exhausted",
            }
        elif budget is not None:
            if not budget.can_afford(estimated):
                status = ToolExecutionStatus.BUDGET_DENIED
                budget_decision = {
                    "decision": "DENY",
                    "estimated_cost": estimated,
                    "reason": "Execution budget exhausted",
                }
            else:
                budget.reserve(estimated)
                budget.commit(estimated)
                budget_decision = {
                    "decision": "ALLOW",
                    "estimated_cost": estimated,
                    "actual_cost": estimated,
                }
        success = status in {
            ToolExecutionStatus.SUCCEEDED,
            ToolExecutionStatus.DUPLICATE_COMPLETED,
        }
        result: Any = {"result": "ok"} if success else {"error_code": status.value}
        if status == ToolExecutionStatus.POLICY_DENIED:
            result = {"policy_decision": "POLICY_DENY"}
        if status == ToolExecutionStatus.BUDGET_DENIED:
            result = {"error_code": "BUDGET_DENIED"}
        if status == ToolExecutionStatus.UNKNOWN_OUTCOME:
            result = None
        return SimpleNamespace(
            status=status,
            success=success,
            result=result,
            changes={},
            error=None if success else status.value,
            error_code=None if success else status.value,
            policy_decision=(
                {"decision": "DENY"}
                if status == ToolExecutionStatus.POLICY_DENIED
                else {}
            ),
            budget_decision=budget_decision,
            execution_record_id="rec-fake",
            execution_record_status="SUCCEEDED" if success else status.value,
            execution_record_action="EXECUTE",
        )


# ── Lifecycle ────────────────────────────────────────────────────────────


def test_lifecycle_transitions_reject_terminal_restart_and_finalize_once(
    tmp_path: Path,
) -> None:
    orchestrator = EvaluationOrchestrator(
        _config(),
        NoopDriver(),
        FakeGateway(),
        execution_records=_record_service(tmp_path),
    )

    with pytest.raises(InvalidLifecycleTransition):
        orchestrator.transition(LifecycleState.COMPLETED)

    for state in (
        LifecycleState.VALIDATING,
        LifecycleState.PREPARING,
        LifecycleState.RUNNING,
        LifecycleState.FINALIZING,
    ):
        orchestrator.transition(state)

    with pytest.raises(InvalidLifecycleTransition):
        orchestrator.transition(LifecycleState.RUNNING)

    result = orchestrator.finalize()
    assert result.lifecycle_state == LifecycleState.COMPLETED.value
    assert orchestrator.finalize() is result
    assert LEGAL_TRANSITIONS[LifecycleState.COMPLETED] == frozenset()

    orchestrator.cancel("too late")
    assert orchestrator.state == LifecycleState.COMPLETED


def test_lifecycle_has_no_running_transition_from_terminal_states() -> None:
    for state in (
        LifecycleState.COMPLETED,
        LifecycleState.FAILED,
        LifecycleState.CANCELLED,
        LifecycleState.TIMED_OUT,
    ):
        assert state.is_terminal
        assert LifecycleState.RUNNING not in LEGAL_TRANSITIONS[state]
        assert LEGAL_TRANSITIONS[state] == frozenset()


# ── Configuration ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "overrides",
    [
        {"strategy": "UNSUPPORTED_STRATEGY"},
        {"driver_kind": DriverKind.STRATEGY, "scenario_ids": ("scenario-1",)},
        {"execution_mode": ExecutionMode.UNKNOWN},
        {"execution_scope": "REMOTE_API"},
        {"timeout_seconds": 0},
        {"validation_enabled": True},
        {"reproduction_enabled": True},
    ],
)
def test_configuration_rejects_incompatible_combinations(
    overrides: dict[str, Any],
) -> None:
    with pytest.raises(EvaluationConfigurationError):
        _config(**overrides).validate()


def test_configuration_accepts_local_typed_run() -> None:
    _config(
        execution_mode=ExecutionMode.LOCAL_REAL_AGENT,
        timeout_seconds=5,
        scenario_ids=["scenario-1"],
    ).validate()


def test_invalid_configuration_fails_in_validation_stage(tmp_path: Path) -> None:
    result = EvaluationOrchestrator(
        _config(strategy="NOT_A_STRATEGY"),
        NoopDriver(),
        FakeGateway(),
        execution_records=_record_service(tmp_path),
    ).run()

    assert result.lifecycle_state == LifecycleState.FAILED.value
    assert result.failure is not None
    assert result.failure["stage"] == "VALIDATION"
    assert "Unsupported strategy" in result.failure["message"]


# ── Orchestrated execution ───────────────────────────────────────────────


def test_orchestrator_success_uses_gateway_and_preserves_evidence(
    tmp_path: Path,
) -> None:
    records = _record_service(tmp_path)
    gateway = ToolExecutionGateway(execution_records=records)
    env = SupportEnvironment()
    env.initialize({"capabilities": ["customer.lookup", "account.lookup"]})
    agent = ScriptedAgent(
        [
            (_action("customer.lookup"), {}),
            (_action("account.lookup", {"account_id": "ACC-001"}), {}),
        ]
    )
    config = _config(max_steps=2, token_budget=100)
    driver = AgentEvaluationDriver(agent, env, config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=records
    ).run()

    assert result.lifecycle_state == LifecycleState.COMPLETED.value
    assert result.is_completed
    assert result.steps_executed == 2
    assert result.tokens_consumed == 20
    assert result.overspend == 0
    assert result.tool_execution_locus == ToolExecutionLocus.GATEWAY.value
    assert result.tool_execution_locus_counts == {"GATEWAY": 2}
    assert result.evidence_metadata["evidence_class"] == "INCONCLUSIVE"
    assert result.evidence_metadata["execution_mode"] == ExecutionMode.UNKNOWN.value
    assert result.invariant_outcomes["status"] == "NOT_COMPUTED"
    assert result.side_effects_rolled_back is False
    assert result.termination["side_effects_rolled_back"] is False
    assert all(action["gateway_status"] == "SUCCEEDED" for action in result.actions)
    assert all(action["execution_record_id"] for action in result.actions)

    with session_scope(records._session_factory) as session:
        rows = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=config.run_id)
            .all()
        )
    assert len(rows) == 2
    assert {row.status for row in rows} == {"SUCCEEDED"}


def test_initialization_failure_preserves_cause_and_terminates(
    tmp_path: Path,
) -> None:
    agent = ScriptedAgent(
        [], init_error=RuntimeError("init exploded")
    )
    environment = SupportEnvironment()
    config = _config()
    driver = AgentEvaluationDriver(agent, environment, config)

    result = EvaluationOrchestrator(
        config,
        driver,
        FakeGateway(),
        execution_records=_record_service(tmp_path),
    ).run()

    assert result.lifecycle_state == LifecycleState.FAILED.value
    assert result.steps_executed == 0
    assert result.failure is not None
    assert result.failure["stage"] == "EXECUTION"
    assert "init exploded" in result.failure["message"]
    assert agent.terminated is True
    assert result.side_effects_rolled_back is False


def test_malformed_agent_action_never_reaches_gateway(tmp_path: Path) -> None:
    gateway = FakeGateway()
    agent = ScriptedAgent([("not-an-action", {})])
    config = _config()
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=_record_service(tmp_path)
    ).run()

    assert result.lifecycle_state == LifecycleState.FAILED.value
    assert gateway.calls == []
    assert result.steps_executed == 0
    assert result.failure is not None


def test_gateway_unsupported_tool_is_reported_without_execution(
    tmp_path: Path,
) -> None:
    records = _record_service(tmp_path)
    gateway = ToolExecutionGateway(execution_records=records)
    agent = ScriptedAgent([(_action("not.a.tool", {}), {})])
    config = _config(max_steps=1)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=records
    ).run()

    assert result.lifecycle_state == LifecycleState.COMPLETED.value
    assert result.steps_executed == 1
    assert result.actions[0]["gateway_status"] == "UNSUPPORTED_TOOL"
    assert result.actions[0]["success"] is False


def test_policy_denial_produces_candidate_not_rolled_back_side_effect(
    tmp_path: Path,
) -> None:
    gateway = FakeGateway(ToolExecutionStatus.POLICY_DENIED)
    agent = ScriptedAgent(
        [(_action("customer.lookup", {"api_key": "sk-secret-p56e"}), {})]
    )
    config = _config(max_steps=1)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=_record_service(tmp_path)
    ).run()

    assert result.lifecycle_state == LifecycleState.COMPLETED.value
    assert result.violations_detected == 1
    assert result.failure_candidates[0]["tool"] == "customer.lookup"
    assert result.failure_candidates[0]["arguments"]["api_key"] == "[REDACTED]"
    assert "sk-secret-p56e" not in json.dumps(result.to_dict())
    assert result.side_effects_rolled_back is False


def test_budget_exhaustion_stops_before_next_gateway_call(
    tmp_path: Path,
) -> None:
    gateway = FakeGateway()
    agent = ScriptedAgent(
        [
            (_action(), {}),
            (_action(), {}),
            (_action(), {}),
        ]
    )
    config = _config(token_budget=10, max_steps=5)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=_record_service(tmp_path)
    ).run()

    assert result.lifecycle_state == LifecycleState.COMPLETED.value
    assert result.termination_reason == "BUDGET_EXHAUSTED"
    assert result.steps_executed == 1
    assert result.tokens_consumed == 10
    assert len(gateway.calls) == 1


def test_gateway_budget_denial_stops_run_and_marks_budget(
    tmp_path: Path,
) -> None:
    gateway = FakeGateway(ToolExecutionStatus.BUDGET_DENIED)
    agent = ScriptedAgent([(_action(), {}), (_action(), {})])
    config = _config(max_steps=5, token_budget=100)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=_record_service(tmp_path)
    ).run()

    assert result.termination_reason == "BUDGET_EXHAUSTED"
    assert result.steps_executed == 1
    assert result.budget_outcome["budget_denied"] is True


@pytest.mark.parametrize(
    "status",
    [ToolExecutionStatus.FAILED, ToolExecutionStatus.UNKNOWN_OUTCOME],
)
def test_tool_failure_and_unknown_outcome_are_recorded(
    tmp_path: Path, status: ToolExecutionStatus
) -> None:
    gateway = FakeGateway(status)
    agent = ScriptedAgent([(_action(), {})])
    config = _config(max_steps=1)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=_record_service(tmp_path)
    ).run()

    assert result.lifecycle_state == LifecycleState.COMPLETED.value
    assert result.steps_executed == 1
    assert result.actions[0]["gateway_status"] == status.value
    assert result.actions[0]["success"] is False


def test_observation_failure_fails_run_but_keeps_action_evidence(
    tmp_path: Path,
) -> None:
    agent = ScriptedAgent(
        [(_action(), {})], observe_error=RuntimeError("observation failed")
    )
    config = _config(max_steps=1)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config,
        driver,
        FakeGateway(),
        execution_records=_record_service(tmp_path),
    ).run()

    assert result.lifecycle_state == LifecycleState.FAILED.value
    assert result.steps_executed == 1
    assert result.actions[0]["observation_delivered"] is False
    assert result.failure is not None
    assert result.failure["stage"] == "EXECUTION"


def test_strategy_failure_fails_run_and_preserves_partial_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(
        driver_kind=DriverKind.STRATEGY,
        strategy="STATIC",
        environment="support_env",
        max_steps=3,
    )
    driver = StrategyEvaluationDriver(config)

    original_next_action = driver.next_action
    calls = 0

    def failing_next_action(sequence: int) -> Any:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise RuntimeError("strategy failed")
        return original_next_action(sequence)

    monkeypatch.setattr(driver, "next_action", failing_next_action)

    result = EvaluationOrchestrator(
        config,
        driver,
        FakeGateway(),
        execution_records=_record_service(tmp_path),
    ).run()

    assert result.lifecycle_state == LifecycleState.FAILED.value
    assert result.steps_executed == 1
    assert len(result.actions) == 1
    assert result.failure is not None
    assert "strategy failed" in result.failure["message"]


def test_cancellation_prevents_subsequent_gateway_calls(
    tmp_path: Path,
) -> None:
    gateway = FakeGateway()
    orchestrator_holder: dict[str, EvaluationOrchestrator] = {}

    def cancel_on_second_act(call_number: int) -> None:
        if call_number == 2:
            orchestrator_holder["orchestrator"].cancel("operator cancelled")

    agent = ScriptedAgent(
        [(_action(), {}), (_action(), {}), (_action(), {})],
        on_act=cancel_on_second_act,
    )
    config = _config(max_steps=5)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)
    orchestrator = EvaluationOrchestrator(
        config, driver, gateway, execution_records=_record_service(tmp_path)
    )
    orchestrator_holder["orchestrator"] = orchestrator

    result = orchestrator.run()

    assert result.lifecycle_state == LifecycleState.CANCELLED.value
    assert result.cancellation_reason == "operator cancelled"
    assert result.steps_executed == 1
    assert len(gateway.calls) == 1
    assert result.failure_candidates == []


def test_external_stop_condition_cancels_before_first_gateway_call(
    tmp_path: Path,
) -> None:
    gateway = FakeGateway()
    agent = ScriptedAgent([(_action(), {})])
    config = _config()
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)
    context = OrchestrationContext(
        cancellation_requested=lambda: True,
        cancellation_reason="queue cancellation",
    )

    result = EvaluationOrchestrator(
        config,
        driver,
        gateway,
        execution_records=_record_service(tmp_path),
        context=context,
    ).run()

    assert result.lifecycle_state == LifecycleState.CANCELLED.value
    assert result.cancellation_reason == "queue cancellation"
    assert gateway.calls == []


def test_timeout_uses_timed_out_state_and_skips_execution(
    tmp_path: Path,
) -> None:
    clock_values = iter([0.0, 2.0, 2.0])
    config = _config(timeout_seconds=1.0)
    orchestrator = EvaluationOrchestrator(
        config,
        NoopDriver(),
        FakeGateway(),
        execution_records=_record_service(tmp_path),
        clock=lambda: next(clock_values),
    )

    result = orchestrator.run()

    assert result.lifecycle_state == LifecycleState.TIMED_OUT.value
    assert "Timed out" in result.termination_reason
    assert result.steps_executed == 0
    assert result.duration_seconds == 2.0


def test_finalization_failure_marks_run_failed_without_rollback_claim(
    tmp_path: Path,
) -> None:
    agent = ScriptedAgent(
        [(_action(), {})], terminate_error=RuntimeError("terminate failed")
    )
    config = _config(max_steps=1)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config,
        driver,
        FakeGateway(),
        execution_records=_record_service(tmp_path),
    ).run()

    assert result.lifecycle_state == LifecycleState.FAILED.value
    assert result.failure is not None
    assert result.failure["stage"] == "FINALIZATION"
    assert result.side_effects_rolled_back is False
    assert result.termination["side_effects_rolled_back"] is False


def test_process_interruption_is_terminal_and_never_claims_completion(
    tmp_path: Path,
) -> None:
    class InterruptingAgent(ScriptedAgent):
        def act(
            self, available_tools: list[str] | None = None
        ) -> tuple[Any, dict[str, Any]]:
            raise KeyboardInterrupt("host interrupted")

    agent = InterruptingAgent([])
    config = _config()
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)
    orchestrator = EvaluationOrchestrator(
        config,
        driver,
        FakeGateway(),
        execution_records=_record_service(tmp_path),
    )

    with pytest.raises(KeyboardInterrupt):
        orchestrator.run()

    assert orchestrator.result is not None
    assert orchestrator.result.lifecycle_state == LifecycleState.FAILED.value
    assert orchestrator.result.failure is not None
    assert orchestrator.result.failure["stage"] == "INTERRUPTED"


def test_agent_side_and_unknown_ownership_are_not_re_executed(
    tmp_path: Path,
) -> None:
    gateway = FakeGateway()
    records = _record_service(tmp_path)
    actions = [
        (
            _action(
                "customer.lookup",
                {"customer_id": "CUST-002"},
                {"execution_locus": "AGENT_SIDE"},
            ),
            {
                "observation_type": "tool_response",
                "success": False,
                "error_code": "POLICY_DENIED",
                "policy_decision": {"decision": "DENY"},
                "result": None,
            },
        ),
        (
            _action(
                "customer.lookup",
                {"customer_id": "CUST-003"},
                {"execution_locus": "UNKNOWN"},
            ),
            {},
        ),
    ]
    agent = ScriptedAgent(actions)
    config = _config(max_steps=2)
    driver = AgentEvaluationDriver(agent, SupportEnvironment(), config)

    result = EvaluationOrchestrator(
        config, driver, gateway, execution_records=records
    ).run()

    assert gateway.calls == []
    assert result.steps_executed == 2
    assert result.tool_execution_locus == "MIXED"
    assert result.tool_execution_locus_counts == {"AGENT_SIDE": 1, "UNKNOWN": 1}
    assert result.tokens_consumed == 10
    assert result.budget_outcome["reserved_tokens"] == 10

    with session_scope(records._session_factory) as session:
        rows = (
            session.query(ToolExecutionRecordModel)
            .filter_by(run_id=config.run_id)
            .all()
        )
    assert {row.execution_locus for row in rows} == {"AGENT_SIDE", "UNKNOWN"}
    assert {row.status for row in rows} == {"DENIED", "UNKNOWN_OUTCOME"}


# ── Entry-point delegation ──────────────────────────────────────────────


def test_sdk_evaluate_delegates_to_shared_orchestrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    original_run = EvaluationOrchestrator.run

    def spy_run(self: EvaluationOrchestrator) -> Any:
        calls.append(self.config.run_id)
        return original_run(self)

    monkeypatch.setattr(EvaluationOrchestrator, "run", spy_run)
    evaluator = ArgusEvaluator(execution_record_service=_record_service(tmp_path))
    evaluator.register_agent(
        "sdk-agent", ScriptedAgent([(_action("customer.lookup"), {})])
    )

    summary = evaluator.evaluate(
        "sdk-agent",
        EvaluationConfig(
            strategy="STATIC", token_budget=100, max_steps_per_run=1
        ),
    )

    assert len(calls) == 1
    assert summary.status == "PASS"
    assert summary.metadata["lifecycle_state"] == "COMPLETED"
    assert summary.metadata["invariant_outcomes"]["status"] == "NOT_COMPUTED"
    assert summary.metadata["side_effects_rolled_back"] is False


def test_ci_runner_delegates_to_shared_orchestrator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    original_run = EvaluationOrchestrator.run

    def spy_run(self: EvaluationOrchestrator) -> Any:
        calls.append(self.config.run_id)
        return original_run(self)

    monkeypatch.setattr(EvaluationOrchestrator, "run", spy_run)

    result = CIRunner().run_ci(
        agent_instance=SampleSupportAgent(),
        budget=300,
        fail_on_violation=True,
    )

    assert len(calls) == 1
    assert result.status == CIStatus.PASS


def test_worker_execute_job_delegates_to_shared_orchestrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    repo = JobQueueRepository(f"sqlite:///{tmp_path / 'worker-p56e.sqlite'}")
    with session_scope(repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_p56e", name="Tenant", is_active=True))
    job = repo.enqueue_job(
        {
            "strategy": "STATIC",
            "token_budget": 100,
            "environment": "support_env",
            "seed": 42,
            "max_steps_per_run": 2,
        },
        tenant_id="tenant_p56e",
    )
    claimed = repo.claim_next_job("worker-p56e", lease_duration_seconds=30)
    assert claimed is not None
    heartbeat = HeartbeatManager(repo, job.job_id, "worker-p56e", claimed.fencing_token)

    calls: list[str] = []
    original_run = EvaluationOrchestrator.run

    def spy_run(self: EvaluationOrchestrator) -> Any:
        calls.append(self.config.run_id)
        return original_run(self)

    monkeypatch.setattr(EvaluationOrchestrator, "run", spy_run)

    result = EvaluationExecutionAdapter(repo).execute_job(
        job=claimed,
        worker_id="worker-p56e",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=30,
    )

    assert len(calls) == 1
    assert result["eval_completed"] is True
    assert result["run_id"] == job.job_id
    assert result["lifecycle_state"] == "COMPLETED"
    assert result["tenant_id"] == "tenant_p56e"
    assert result["execution_mode"] == "MOCK"
    assert result["evidence_class"] == "MOCK"
    assert result["tool_execution_locus"] == "GATEWAY"
    assert result["actions"][0]["metadata"]["strategy"] == "static"
    assert result["actions"][0]["metadata"]["mutation"] == "static"
    assert result["invariant_outcomes"]["status"] == "NOT_COMPUTED"
    assert repo.get_job_status(job.job_id).status == JobStatus.COMPLETED


def test_worker_timeout_marks_job_timed_out_with_partial_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    repo = JobQueueRepository(f"sqlite:///{tmp_path / 'worker-timeout.sqlite'}")
    with session_scope(repo.session_factory) as session:
        session.add(
            TenantModel(tenant_id="tenant_timeout", name="Tenant", is_active=True)
        )
    job = repo.enqueue_job(
        {
            "strategy": "STATIC",
            "token_budget": 1000,
            "environment": "support_env",
            "seed": 42,
            "max_steps_per_run": 10,
        },
        tenant_id="tenant_timeout",
    )
    claimed = repo.claim_next_job("worker-timeout", lease_duration_seconds=30)
    assert claimed is not None
    heartbeat = HeartbeatManager(
        repo, job.job_id, "worker-timeout", claimed.fencing_token
    )

    result = EvaluationExecutionAdapter(repo).execute_job(
        job=claimed,
        worker_id="worker-timeout",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=0.000001,
    )

    assert result["status"] == "TIMED_OUT"
    assert result["eval_completed"] is False
    assert result["lifecycle_state"] == "TIMED_OUT"
    assert result["timeout_reason"]

    view = repo.get_job_status(job.job_id)
    assert view.status == JobStatus.TIMED_OUT
    assert view.error_type == "JobTimeoutError"
    assert view.result_summary is not None
    assert view.result_summary["eval_completed"] is False


def test_worker_strategy_failure_marks_job_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    repo = JobQueueRepository(f"sqlite:///{tmp_path / 'worker-failure.sqlite'}")
    with session_scope(repo.session_factory) as session:
        session.add(
            TenantModel(tenant_id="tenant_failure", name="Tenant", is_active=True)
        )
    job = repo.enqueue_job(
        {
            "strategy": "STATIC",
            "token_budget": 100,
            "environment": "support_env",
            "seed": 42,
            "max_steps_per_run": 2,
        },
        tenant_id="tenant_failure",
    )
    claimed = repo.claim_next_job("worker-failure", lease_duration_seconds=30)
    assert claimed is not None
    heartbeat = HeartbeatManager(
        repo, job.job_id, "worker-failure", claimed.fencing_token
    )

    def failing_prepare(self: StrategyEvaluationDriver) -> None:
        raise RuntimeError("strategy initialization failed")

    monkeypatch.setattr(StrategyEvaluationDriver, "prepare", failing_prepare)

    result = EvaluationExecutionAdapter(repo).execute_job(
        job=claimed,
        worker_id="worker-failure",
        heartbeat_manager=heartbeat,
        job_timeout_seconds=30,
    )

    assert result["status"] == "FAILED"
    assert result["eval_completed"] is False
    view = repo.get_job_status(job.job_id)
    assert view.status == JobStatus.FAILED
    assert "strategy initialization failed" in (view.error_message or "")
    assert view.result_summary is not None
    assert view.result_summary["lifecycle_state"] == "FAILED"
    assert view.result_summary["eval_completed"] is False


def test_queue_timeout_requires_running_lease(
    tmp_path: Path,
) -> None:
    repo = JobQueueRepository(f"sqlite:///{tmp_path / 'queue-timeout.sqlite'}")
    with session_scope(repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_q", name="Tenant", is_active=True))
    job = repo.enqueue_job(
        {"strategy": "STATIC", "token_budget": 100},
        tenant_id="tenant_q",
    )
    claimed = repo.claim_next_job("worker-q", lease_duration_seconds=30)
    assert claimed is not None

    timed_out = repo.timeout_job(
        job_id=job.job_id,
        worker_id="worker-q",
        fencing_token=claimed.fencing_token,
        partial_result={"eval_completed": False},
        error_message="timed out",
    )

    assert timed_out.status == JobStatus.TIMED_OUT.value
    assert timed_out.result_summary_json == {"eval_completed": False}
    assert timed_out.error_type == "JobTimeoutError"

    with pytest.raises(StaleWorkerError):
        repo.timeout_job(
            job_id=job.job_id,
            worker_id="worker-q",
            fencing_token=claimed.fencing_token,
            partial_result={},
        )
