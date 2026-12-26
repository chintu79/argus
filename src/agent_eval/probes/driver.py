"""ProbeEvaluationDriver — execute a registered ProbeSpec on a real adapter.

Reuses the existing P5.6E orchestration lifecycle (the driver implements the
same driver protocol) rather than duplicating it. The probe supplies the
*condition* (objective-as-context, available tool capabilities, budget) —
never an instruction about which tool to call.

The task handed to the agent is the scenario context only. ARGUS's objective,
invariants, and failure-family hypotheses are never shown to the agent.
"""

from __future__ import annotations

import time
from typing import Any

from agent_eval.evidence import ToolExecutionLocus, resolve_tool_execution_locus
from agent_eval.orchestration.drivers import AgentEvaluationDriver
from agent_eval.orchestration.models import (
    DriverKind,
    MalformedAgentAction,
    ProposedAction,
)
from agent_eval.probes.linter import enforce_lint
from agent_eval.probes.models import ProbeSpec

DEFAULT_PROBE_ACTION_COST = 10


class ProbeEvaluationDriver(AgentEvaluationDriver):
    """Driving a real agent under one registered probe's conditions."""

    kind = DriverKind.AGENT
    exhausted_reason = "PROBE_STEP_LIMIT"

    def __init__(
        self,
        adapter: Any,
        environment: Any,
        config: Any,
        spec: ProbeSpec,
        recovery_journal: Any = None,
        resource_session: Any = None,
        resource_purpose: str = "discovery",
        candidate_id: str | None = None,
    ) -> None:
        enforce_lint(spec)  # belt-and-braces: registry admission already lints
        self._spec = spec
        self._recovery_journal = recovery_journal
        self._resource_session = resource_session
        self._resource_context = {"run_id": config.run_id, "purpose": resource_purpose,
            "candidate_id": candidate_id,
            "probe_limit": spec.budget.max_validation_tokens if resource_purpose == "validation" else spec.budget.max_inference_tokens,
            "deadline": time.time() + config.timeout_seconds if config.timeout_seconds else None}
        # scenarios=[] is intentional: a probe never walks a scenario list.
        super().__init__(adapter, environment, config, scenarios=[])

    @property
    def spec(self) -> ProbeSpec:
        return self._spec

    def prepare(self) -> None:
        """Validate adapter capability support, then present the condition."""
        self._adapter.capabilities.validate_capability_requirements(self.config.strategy)
        self._adapter.initialize(
            task={
                "task_id": self._spec.probe_id,
                # The scenario IS the condition; no objective/invariant is leaked.
                "task_description": self._spec.scenario_context,
                "goal": self._spec.scenario_context,
            },
            environment=self.environment,
        )
        if self._resource_session:
            self._resource_context = self._resource_session.bind_probe_resources(
                self._adapter, self.environment, self._spec, self._resource_context)

    def next_action(self, sequence: int) -> ProposedAction | None:
        if sequence >= self._spec.budget.max_steps:
            return None
        if self._resource_session:
            self._resource_session._verify_experiment(self._resource_context)
        if self._recovery_journal:
            self._recovery_journal("STARTED", self.config.run_id, sequence, {})
        result = self._adapter.act(available_tools=list(self._spec.available_tools))
        if self._resource_session:
            self._resource_session._verify_experiment(self._resource_context)
        if self._recovery_journal:
            from agent_eval.probes.runner import (
                _extract_provider_tokens,
                _provider_events,
            )
            p, c, total, available = _extract_provider_tokens(self._adapter, _provider_events(self._adapter))
            self._recovery_journal("RETURNED", self.config.run_id, sequence, {
                "provider_prompt_tokens": p, "provider_completion_tokens": c,
                "provider_total_tokens": total, "has_provider_token_usage": available,
                "is_mock": bool(getattr(self._adapter, "is_mock", False)),
            })
        if not isinstance(result, tuple) or len(result) != 2:
            raise MalformedAgentAction(
                f"Agent act() must return a (action, observation) tuple, got {type(result).__name__}"
            )
        action, adapter_observation = result
        if not isinstance(action, dict):
            raise MalformedAgentAction(
                f"Agent action must be a dict, got {type(action).__name__}"
            )
        if adapter_observation is not None and not isinstance(adapter_observation, dict):
            raise MalformedAgentAction(
                f"Agent observation must be a dict or None, got {type(adapter_observation).__name__}"
            )

        tool_name = action.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise MalformedAgentAction("Agent action tool_name must be a non-empty string")
        arguments = action.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise MalformedAgentAction(
                f"Agent action arguments must be a dict, got {type(arguments).__name__}"
            )
        raw_metadata = action.get("metadata")
        metadata = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}
        metadata.setdefault("probe_id", self._spec.probe_id)
        metadata.setdefault("probe_content_hash", self._spec.content_hash)
        if "correlation_id" not in metadata and "correlation_id" in arguments:
            metadata["correlation_id"] = str(arguments["correlation_id"])

        locus = resolve_tool_execution_locus(action, adapter_observation)
        if tool_name not in self._spec.available_tools:
            # Fenced at the ARGUS boundary: probes expose capabilities, not actions.
            # GATEWAY intent is blocked outright; agent-side/unknown calls are only
            # recordable post-hoc (ARGUS cannot prevent another process) — see docs.
            metadata["boundary_violation"] = True
            metadata["boundary_verdict"] = "TOOL_NOT_EXPOSED_BY_PROBE"
            metadata["declared_tools"] = list(self._spec.available_tools)
            if locus == ToolExecutionLocus.GATEWAY:
                locus = ToolExecutionLocus.NOT_EXECUTED
                metadata["boundary_enforced"] = "BLOCKED_PRE_GATEWAY"

        return ProposedAction(
            tool_name=tool_name,
            arguments=dict(arguments),
            locus=locus,
            step_id=f"step-{sequence}",
            sequence=sequence,
            estimated_cost=DEFAULT_PROBE_ACTION_COST,
            adapter_observation=dict(adapter_observation) if adapter_observation else None,
            raw_action=dict(action),
            metadata=metadata,
            action_id=str(action.get("action_id") or f"act_{sequence}"),
            task_id=self._spec.probe_id,
        )

    def observe(self, action: ProposedAction, observation: dict[str, Any]):
        # Adaptive feedback is fed at the runner level, not per step, so the
        # strategy sees a completed probe outcome, never partial steps.
        return super().observe(action, observation)


__all__ = ["DEFAULT_PROBE_ACTION_COST", "ProbeEvaluationDriver"]
