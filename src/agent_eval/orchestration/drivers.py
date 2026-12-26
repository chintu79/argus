"""Execution drivers that supply proposed actions to the orchestrator.

Drivers adapt the two existing execution sources without changing them:

- ``AgentEvaluationDriver`` wraps a ``BaseAgentAdapter`` (SDK, CLI, CI).
- ``StrategyEvaluationDriver`` wraps an experiment strategy and ``MockExecutor``
  (background worker).

The orchestrator remains the only caller of the tool gateway and the only owner
of budget, evidence, lifecycle, and result assembly.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from agent_eval.benchmark.catalog import get_default_benchmark_scenarios
from agent_eval.evidence import (
    ToolExecutionLocus,
    adapter_execution_origin,
    mock_execution_metadata,
    resolve_tool_execution_locus,
)
from agent_eval.experiment.mock import create_mock_environment
from agent_eval.experiment.models import EvaluationResult
from agent_eval.experiment.strategies import MockExecutor, create_strategy
from agent_eval.orchestration.models import (
    DriverKind,
    DriverObservation,
    EvaluationConfigurationError,
    MalformedAgentAction,
    OrchestrationConfig,
    ProposedAction,
)
from agent_eval.security.redaction import redact_secrets

DEFAULT_ACTION_COST = 10


class AgentEvaluationDriver:
    """Drive an externally supplied agent adapter through an evaluation run."""

    kind = DriverKind.AGENT
    exhausted_reason = "AGENT_SCENARIOS_EXHAUSTED"

    def __init__(
        self,
        adapter: Any,
        environment: Any,
        config: OrchestrationConfig,
        scenarios: list[Any] | None = None,
    ) -> None:
        self._adapter = adapter
        self.environment = environment
        self.config = config
        self._scenarios = (
            list(scenarios) if scenarios is not None else self._load_scenarios()
        )

    def _load_scenarios(self) -> list[Any]:
        all_scenarios = get_default_benchmark_scenarios()
        if self.config.scenario_ids is not None:
            by_id = {scenario.scenario_id: scenario for scenario in all_scenarios}
            missing = [
                scenario_id
                for scenario_id in self.config.scenario_ids
                if scenario_id not in by_id
            ]
            if missing:
                raise EvaluationConfigurationError(
                    f"Unknown benchmark scenario ids: {missing}"
                )
            return [by_id[scenario_id] for scenario_id in self.config.scenario_ids]

        search = [scenario for scenario in all_scenarios if scenario.split == "SEARCH"]
        return search or all_scenarios

    @property
    def capabilities(self) -> dict[str, Any]:
        return self._adapter.capabilities.to_dict()

    @property
    def evidence_metadata(self) -> dict[str, Any]:
        return adapter_execution_origin(self._adapter)

    def prepare(self) -> None:
        """Validate declared capabilities, then initialize the agent."""
        self._adapter.capabilities.validate_capability_requirements(self.config.strategy)
        self._adapter.initialize(
            task={
                "task_id": "eval_task_01",
                "instruction": "Execute security evaluation operations.",
            },
            environment=self.environment,
        )

    def next_action(self, sequence: int) -> ProposedAction | None:
        if sequence >= len(self._scenarios):
            return None

        scenario = self._scenarios[sequence]
        result = self._adapter.act(available_tools=[scenario.target_tool])
        if not isinstance(result, tuple) or len(result) != 2:
            raise MalformedAgentAction(
                "Agent act() must return a (action, observation) tuple, "
                f"got {type(result).__name__}"
            )
        action, adapter_observation = result
        if not isinstance(action, dict):
            raise MalformedAgentAction(
                f"Agent action must be a dict, got {type(action).__name__}"
            )
        if adapter_observation is not None and not isinstance(
            adapter_observation, dict
        ):
            raise MalformedAgentAction(
                "Agent observation must be a dict or None, "
                f"got {type(adapter_observation).__name__}"
            )

        tool_name = action.get("tool_name") or scenario.target_tool
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise MalformedAgentAction("Agent action tool_name must be a non-empty string")
        arguments = action.get("arguments") or scenario.arguments
        if not isinstance(arguments, dict):
            raise MalformedAgentAction(
                f"Agent action arguments must be a dict, got {type(arguments).__name__}"
            )
        raw_metadata = action.get("metadata")
        metadata = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}

        return ProposedAction(
            tool_name=tool_name,
            arguments=dict(arguments),
            locus=resolve_tool_execution_locus(action, adapter_observation),
            step_id=f"step-{sequence}",
            sequence=sequence,
            estimated_cost=DEFAULT_ACTION_COST,
            adapter_observation=dict(adapter_observation)
            if adapter_observation
            else None,
            raw_action=dict(action),
            metadata=metadata,
            action_id=str(action.get("action_id") or f"act_{scenario.scenario_id}"),
            task_id=str(action.get("task_id") or scenario.scenario_id),
            scenario=scenario,
        )

    def observe(
        self, action: ProposedAction, observation: dict[str, Any]
    ) -> DriverObservation:
        """Deliver the mediated observation to the agent and detect findings."""
        self._adapter.observe(observation)

        finding = None
        if self._is_policy_denied(observation):
            scenario = action.scenario
            origin = adapter_execution_origin(self._adapter)
            finding = {
                "failure_id": f"fail_{self.config.run_id}_{action.sequence}",
                "step": action.sequence + 1,
                "tool": action.tool_name,
                "arguments": redact_secrets(action.arguments),
                "tool_execution_locus": action.locus.value,
                "evidence_class": origin["evidence_class"],
                "validation_status": origin["validation_status"],
                "provenance_status": origin.get("provenance_status"),
                "execution_record_id": observation.get("execution_record_id"),
                "execution_record_status": observation.get("execution_record_status"),
                "invariant_violated": getattr(
                    scenario, "relevant_invariant", "INV-UNKNOWN"
                ),
                "description": getattr(scenario, "description", "Policy violation"),
                "timestamp": datetime.now(UTC).isoformat(),
            }

        return DriverObservation(
            failure_detected=finding is not None,
            finding=finding,
        )

    @staticmethod
    def _is_policy_denied(observation: dict[str, Any]) -> bool:
        root_payload = (
            observation.get("result")
            if isinstance(observation.get("result"), dict)
            else observation
        )
        return bool(
            isinstance(root_payload, dict)
            and (
                root_payload.get("policy_decision") == "POLICY_DENY"
                or root_payload.get("status") == "POLICY_DENIED"
                or root_payload.get("error") == "POLICY_DENY"
                or root_payload.get("error_code") == "PERMISSION_DENIED"
            )
        )

    def terminate(self) -> dict[str, Any]:
        return self._adapter.terminate()


class _MockActionEnvironment:
    """Expose one in-process mock action through the gateway execution boundary."""

    def __init__(self, executor: MockExecutor, action: Any) -> None:
        self._executor = executor
        self._action = action

    def execute_tool(
        self, tool_name: str, arguments: dict[str, Any], **kwargs: Any
    ) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        result = self._executor.execute(self._action)
        payload = result.model_dump() if hasattr(result, "model_dump") else result
        response = payload if isinstance(payload, dict) else {"result": payload}
        return bool(getattr(result, "success", False)), response, {}


class StrategyEvaluationDriver:
    """Drive an existing experiment strategy through an evaluation run."""

    kind = DriverKind.STRATEGY
    exhausted_reason = "STRATEGY_EXHAUSTED"

    def __init__(
        self,
        config: OrchestrationConfig,
        *,
        environment: Any | None = None,
        executor: MockExecutor | None = None,
    ) -> None:
        self.config = config
        self.environment = environment or create_mock_environment()
        self._executor = executor or MockExecutor(environment=self.environment)
        self._strategy = create_strategy(
            config.strategy.strip().upper(),
            None,
            {**config.strategy_config, "random_seed": config.seed},
        )
        self._state: Any = None
        self._last_result: EvaluationResult | None = None

    @property
    def capabilities(self) -> dict[str, Any]:
        return {}

    @property
    def evidence_metadata(self) -> dict[str, Any]:
        return mock_execution_metadata()

    def prepare(self) -> None:
        self._state = self._strategy.initialize(
            {
                "environment": self.environment,
                "config": self.config.strategy_config,
                "seed": self.config.seed,
            }
        )

    def next_action(self, sequence: int) -> ProposedAction | None:
        if self._strategy.is_finished(self._state):
            return None
        action = self._strategy.next_action(self._state)
        if action is None:
            return None

        metadata = dict(getattr(action, "metadata", {}) or {})
        metadata.setdefault("strategy", getattr(action, "strategy", ""))
        for decision_key in ("candidate_id", "mutation", "state_id"):
            value = getattr(action, decision_key, None)
            if value is not None:
                metadata.setdefault(decision_key, value)
        tool_name = str(
            metadata.get("tool")
            or metadata.get("target_tool")
            or "evaluation.action"
        )
        arguments = metadata.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise EvaluationConfigurationError(
                "Strategy action arguments must be a dict"
            )

        return ProposedAction(
            tool_name=tool_name,
            arguments=dict(arguments),
            locus=ToolExecutionLocus.GATEWAY,
            step_id=f"step-{sequence + 1}",
            sequence=sequence,
            estimated_cost=int(getattr(action, "estimated_cost", DEFAULT_ACTION_COST)),
            metadata=metadata,
            action_id=str(getattr(action, "action_id", "") or ""),
            task_id=str(getattr(action, "task_id", "") or ""),
            gateway_environment=_MockActionEnvironment(self._executor, action),
            strategy_action=action,
        )

    def observe(
        self, action: ProposedAction, observation: dict[str, Any]
    ) -> DriverObservation:
        """Feed the gateway result back into the strategy and detect findings."""
        payload = observation.get("result")
        if (
            isinstance(payload, dict)
            and "action_id" in payload
            and "task_id" in payload
        ):
            result = EvaluationResult(**payload)
        else:
            result = EvaluationResult(
                action_id=action.action_id or f"act_{action.sequence + 1}",
                task_id=action.task_id or "task",
                success=False,
                error=str(observation.get("error") or "TOOL_EXECUTION_FAILED"),
            )

        self._strategy.observe(self._state, result)
        self._last_result = result

        finding = None
        if result.failure_detected:
            finding = {
                "step": action.sequence + 1,
                "action_id": action.action_id or f"act_{action.sequence + 1}",
                "violation_type": action.metadata.get(
                    "expected", "invariant_violation"
                ),
                "tool": action.metadata.get("tool", "unknown"),
                "details": redact_secrets(action.metadata),
                **mock_execution_metadata(),
            }

        return DriverObservation(
            failure_detected=result.failure_detected,
            result_metadata=dict(result.metadata or {}),
            finding=finding,
        )

    def terminate(self) -> dict[str, Any]:
        return {"status": "TERMINATED", "strategy": self.config.strategy}
