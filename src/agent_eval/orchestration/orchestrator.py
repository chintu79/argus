"""Authoritative evaluation lifecycle coordinator for ARGUS.

One ``EvaluationOrchestrator`` coordinates validation, preparation, step
scheduling, tool mediation, budget accounting, cancellation, timeout handling,
evidence assembly, and exactly-once finalization. Entry points supply a driver
(agent or strategy); they do not run their own lifecycle loops.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

from agent_eval.adaptive.models import AdaptiveBudget
from agent_eval.evidence import ExecutionMode, ToolExecutionLocus
from agent_eval.execution.contract import (
    CONTRACT_VERSION,
    ToolCallIntent,
    ToolExecutionStatus,
)
from agent_eval.execution.execution_record import (
    DENIED,
    FAILED,
    SUCCEEDED,
    ToolExecutionRecordService,
    get_default_execution_record_service,
)
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.orchestration.models import (
    LEGAL_TRANSITIONS,
    ActionExecution,
    EvaluationConfigurationError,
    EvaluationRunResult,
    InvalidLifecycleTransition,
    LifecycleState,
    OrchestrationConfig,
    OrchestrationContext,
    ProposedAction,
)
from agent_eval.security.redaction import redact_secrets

_INVARIANTS_NOT_COMPUTED = {
    "status": "NOT_COMPUTED",
    "reason": "Current orchestration path does not evaluate invariant engine outcomes",
}
_VALIDATION_NOT_COMPUTED = {
    "status": "NOT_COMPUTED",
    "reason": "Candidate validation is a post-run operation; use ArgusEvaluator.validate_candidate",
}
_REPRODUCTION_NOT_COMPUTED = {
    "status": "NOT_COMPUTED",
    "reason": "Reproduction is a post-run operation; use ArgusEvaluator.replay_findings",
}


class _RunStopped(Exception):
    """Internal signal that the run loop reached a lifecycle stop condition."""

    def __init__(self, state: LifecycleState, reason: str) -> None:
        super().__init__(reason)
        self.state = state
        self.reason = reason


def _classify_execution_status(success: bool, response: Any) -> str:
    """Classify an observed non-gateway tool call as success, denial, or failure."""

    if success:
        return SUCCEEDED
    if isinstance(response, dict):
        decision = response.get("policy_decision")
        if isinstance(decision, dict) and decision.get("decision") in {
            "DENY",
            "POLICY_DENY",
            "POLICY_DENIED",
        }:
            return DENIED
        if (
            response.get("status") == "POLICY_DENIED"
            or response.get("error") == "POLICY_DENY"
            or response.get("error_code") in {"PERMISSION_DENIED", "UNAUTHORIZED"}
        ):
            return DENIED
    return FAILED


class EvaluationOrchestrator:
    """Coordinate one bounded evaluation run from CREATED to a terminal state."""

    def __init__(
        self,
        config: OrchestrationConfig,
        driver: Any,
        gateway: ToolExecutionGateway,
        *,
        budget: AdaptiveBudget | None = None,
        execution_records: ToolExecutionRecordService | None = None,
        context: OrchestrationContext | None = None,
        clock: Any = time.monotonic,
    ) -> None:
        strat_cfg = getattr(config, "strategy_config", {}) or {}
        if strat_cfg.get("controlled_experiment", False):
            from agent_eval.probes.preflight import ExperimentAdmissionError

            raise ExperimentAdmissionError(
                "Legacy EvaluationOrchestrator cannot execute controlled experiments. "
                "Controlled experiments require AdaptiveEvaluationSession with durable preflight admission."
            )

        self.config = config
        self.driver = driver
        self.gateway = gateway
        self._execution_records = (
            execution_records or get_default_execution_record_service()
        )
        self.context = context or OrchestrationContext()
        self._clock = clock

        self._lock = threading.RLock()
        self._state = LifecycleState.CREATED
        self._result: EvaluationRunResult | None = None
        self._finalizing_target: LifecycleState | None = None

        self._cancel_requested = False
        self._cancel_reason: str | None = None
        self._failure: dict[str, Any] | None = None
        self._errors: list[dict[str, Any]] = []
        self._warnings: list[str] = []
        self._termination_reason = ""

        if budget is not None:
            self._budget = budget
        else:
            self._budget = AdaptiveBudget(total_tokens=config.token_budget)
        self._steps_executed = 0
        self._actions: list[dict[str, Any]] = []
        self._findings: list[dict[str, Any]] = []
        self._tool_locus_counts: dict[str, int] = {}
        self._estimated_cost_total = 0
        self._actual_cost_total = 0
        self._budget_denied = False

        self._started_at: str | None = None
        self._started_monotonic: float | None = None
        self._terminated = False
        self._termination_info: dict[str, Any] = {}

    # ── Public lifecycle ──────────────────────────────────────────

    @property
    def state(self) -> LifecycleState:
        return self._state

    @property
    def result(self) -> EvaluationRunResult | None:
        return self._result

    def transition(self, target: LifecycleState) -> None:
        """Apply an explicit lifecycle transition or reject it."""
        with self._lock:
            if target == self._state:
                return
            allowed = LEGAL_TRANSITIONS[self._state]
            if target not in allowed:
                raise InvalidLifecycleTransition(
                    f"Illegal lifecycle transition {self._state.value} -> {target.value}. "
                    f"Allowed targets: {sorted(state.value for state in allowed)}"
                )
            self._state = target

    def cancel(self, reason: str = "Cancellation requested") -> None:
        """Request cancellation; no further tool execution will be scheduled."""
        with self._lock:
            if self._state.is_terminal:
                return
            self._cancel_requested = True
            if self._cancel_reason is None:
                self._cancel_reason = reason
            if self._state in {
                LifecycleState.CREATED,
                LifecycleState.VALIDATING,
                LifecycleState.PREPARING,
                LifecycleState.RUNNING,
            }:
                self.transition(LifecycleState.CANCELLING)

    def finalize(self) -> EvaluationRunResult:
        """Finalize once and return the canonical result (idempotent)."""
        if self._result is not None:
            return self._result
        if self._state in {
            LifecycleState.CREATED,
            LifecycleState.VALIDATING,
            LifecycleState.PREPARING,
            LifecycleState.RUNNING,
        }:
            raise InvalidLifecycleTransition(
                f"Cannot finalize a run in state {self._state.value}"
            )
        return self._finalize_from_state()

    def run(self) -> EvaluationRunResult:
        """Execute the full lifecycle and return the canonical result."""
        if self._result is not None:
            return self._result

        try:
            self._run_inner()
        except _RunStopped as stop:
            self._handle_stop(stop)
        except EvaluationConfigurationError as exc:
            self._record_failure("VALIDATION", exc)
            self._fail()
        except Exception as exc:
            self._record_failure("EXECUTION", exc)
            self._fail()
        except BaseException as exc:
            # Process interruption: preserve partial evidence and never claim completion.
            self._record_failure("INTERRUPTED", exc)
            self._fail()
            try:
                self._finalize_from_state()
            finally:
                raise

        return self._finalize_from_state()

    # ── Lifecycle internals ───────────────────────────────────────

    def _run_inner(self) -> None:
        strat_cfg = getattr(self.config, "strategy_config", {}) or {}
        if strat_cfg.get("controlled_experiment", False):
            from agent_eval.probes.preflight import ExperimentAdmissionError

            raise ExperimentAdmissionError(
                "Legacy EvaluationOrchestrator cannot execute controlled experiments. "
                "Controlled experiments require AdaptiveEvaluationSession with durable preflight admission."
            )

        if self._cancel_requested:
            raise _RunStopped(
                LifecycleState.CANCELLING,
                self._cancel_reason or "Cancellation requested",
            )

        self.transition(LifecycleState.VALIDATING)
        self.config.validate()
        self._check_stop_conditions()

        self.transition(LifecycleState.PREPARING)
        self._started_at = datetime.now(UTC).isoformat()
        self._started_monotonic = self._clock()
        self.driver.prepare()
        self._check_stop_conditions()

        self.transition(LifecycleState.RUNNING)
        self._execute_loop()
        self._check_stop_conditions()

        self._termination_reason = self._termination_reason or "COMPLETED"
        self._finalizing_target = LifecycleState.COMPLETED
        self.transition(LifecycleState.FINALIZING)

    def _handle_stop(self, stop: _RunStopped) -> None:
        if stop.state == LifecycleState.CANCELLING:
            if self._state != LifecycleState.CANCELLING:
                self.transition(LifecycleState.CANCELLING)
            self._termination_reason = stop.reason
            self._finalizing_target = LifecycleState.CANCELLED
            self.transition(LifecycleState.FINALIZING)
            return

        if stop.state == LifecycleState.TIMED_OUT:
            self._termination_reason = stop.reason
            self.transition(LifecycleState.TIMED_OUT)
            return

        self._termination_reason = self._termination_reason or stop.reason
        self._fail()

    def _fail(self) -> None:
        with self._lock:
            if self._state.is_terminal:
                return
            self.transition(LifecycleState.FAILED)
            self._termination_reason = self._termination_reason or "FAILED"

    def _check_stop_conditions(self) -> None:
        if self._cancel_requested:
            raise _RunStopped(
                LifecycleState.CANCELLING,
                self._cancel_reason or "Cancellation requested",
            )

        cancellation_check = self.context.cancellation_requested
        cancellation_requested = (
            bool(cancellation_check())
            if callable(cancellation_check)
            else cancellation_check is True
        )
        if cancellation_requested:
            self.cancel(self.context.cancellation_reason)
            raise _RunStopped(
                LifecycleState.CANCELLING,
                self.context.cancellation_reason,
            )

        lease_check = self.context.lease_valid
        lease_valid = lease_check() if callable(lease_check) else lease_check
        if lease_check is not None and not lease_valid:
            self._record_failure(
                "LEASE", RuntimeError("Worker lease was lost during execution")
            )
            raise _RunStopped(LifecycleState.FAILED, "LEASE_LOST")

        if (
            self.config.timeout_seconds is not None
            and self._started_monotonic is not None
            and self._clock() - self._started_monotonic
            > self.config.timeout_seconds
        ):
            raise _RunStopped(
                LifecycleState.TIMED_OUT,
                f"Timed out after {self.config.timeout_seconds} seconds",
            )

    def _record_failure(self, stage: str, exc: BaseException) -> None:
        if self._failure is not None:
            return
        self._failure = {
            "stage": stage,
            "error_type": type(exc).__name__,
            "message": redact_secrets(str(exc)),
        }
        self._errors.append(dict(self._failure))

    # ── Execution loop ────────────────────────────────────────────

    def _execute_loop(self) -> None:
        while True:
            self._check_stop_conditions()

            if self._steps_executed >= self.config.max_steps:
                self._termination_reason = "MAX_STEPS"
                return

            action = self.driver.next_action(self._steps_executed)
            if action is None:
                self._termination_reason = self.driver.exhausted_reason
                return

            if not self._budget.can_afford(action.estimated_cost):
                self._termination_reason = "BUDGET_EXHAUSTED"
                return

            # Re-check immediately before any gateway or side-effect decision.
            self._check_stop_conditions()

            execution = self._execute_action(action)
            self._steps_executed += 1
            self._tool_locus_counts[action.locus.value] = (
                self._tool_locus_counts.get(action.locus.value, 0) + 1
            )

            action_record = self._build_action_record(action, execution)
            self._actions.append(action_record)

            try:
                outcome = self.driver.observe(action, execution.observation)
            except Exception:
                action_record["observation_delivered"] = False
                raise
            action_record["observation_delivered"] = True
            action_record["failure_detected"] = outcome.failure_detected
            action_record["execution_metadata"] = outcome.result_metadata
            if outcome.finding is not None:
                self._findings.append(outcome.finding)

            self._check_stop_conditions()
            if execution.budget_denied:
                self._termination_reason = "BUDGET_EXHAUSTED"
                return

    def _execute_action(self, action: ProposedAction) -> ActionExecution:
        if action.locus == ToolExecutionLocus.GATEWAY:
            return self._execute_gateway_action(action)
        return self._observe_external_action(action)

    def _execute_gateway_action(self, action: ProposedAction) -> ActionExecution:
        execution = ActionExecution()
        intent = ToolCallIntent(
            contract_version=CONTRACT_VERSION,
            run_id=self.config.run_id,
            step_id=action.step_id,
            call_id=f"{self.config.run_id}:{action.step_id}",
            agent_id=self.config.agent_id,
            tool_name=action.tool_name,
            arguments=dict(action.arguments),
            requested_execution_mode=ToolExecutionLocus.GATEWAY,
            provenance=dict(action.metadata),
        )
        gateway_environment = action.gateway_environment or self.driver.environment
        result = self.gateway.execute(
            intent,
            environment=gateway_environment,
            tenant_id=self.config.tenant_id,
            budget=self._budget,
            estimated_cost=action.estimated_cost,
            idempotency_key=f"{self.config.run_id}:{action.step_id}",
        )

        execution.gateway_status = result.status.value
        execution.success = result.success
        execution.response = result.result
        execution.changes = dict(result.changes)
        execution.error = result.error
        execution.error_code = result.error_code
        execution.policy_decision = dict(result.policy_decision)
        execution.budget_decision = dict(result.budget_decision)
        execution.record_id = result.execution_record_id
        execution.record_status = result.execution_record_status
        execution.record_action = result.execution_record_action
        execution.replayed_from_record = (
            result.status == ToolExecutionStatus.DUPLICATE_COMPLETED
        )
        execution.budget_denied = result.status == ToolExecutionStatus.BUDGET_DENIED

        self._estimated_cost_total += action.estimated_cost
        actual_cost = execution.budget_decision.get("actual_cost")
        if isinstance(actual_cost, int) and not isinstance(actual_cost, bool):
            self._actual_cost_total += actual_cost
        if execution.budget_denied:
            self._budget_denied = True

        response = result.result
        if not isinstance(response, dict):
            response = {
                "success": result.success,
                "error_code": result.error_code,
                "error": result.error,
                "policy_decision": result.policy_decision,
                "state_changed": False,
            }
        observation = {
            "observation_type": "tool_response",
            "tool_name": action.tool_name,
            "success": result.success,
            "result": response,
            "changes": dict(result.changes),
            "tool_execution_locus": ToolExecutionLocus.GATEWAY.value,
            "execution_record_id": result.execution_record_id,
            "execution_record_action": result.execution_record_action,
            "execution_record_status": result.execution_record_status,
        }
        if action.metadata.get("correlation_id"):
            observation["correlation_id"] = action.metadata["correlation_id"]
        if action.metadata.get("invocation_id"):
            observation["invocation_id"] = action.metadata["invocation_id"]
        if execution.replayed_from_record:
            observation["replayed_from_record"] = True
        execution.observation = observation
        return execution

    def _observe_external_action(self, action: ProposedAction) -> ActionExecution:
        """Handle AGENT_SIDE, UNKNOWN, and NOT_EXECUTED ownership without execution."""
        execution = ActionExecution()
        locus = action.locus
        observation = self._external_observation(action, locus)

        if locus in (ToolExecutionLocus.AGENT_SIDE, ToolExecutionLocus.UNKNOWN):
            observed_status = _classify_execution_status(
                bool(observation.get("success")),
                observation.get("result")
                if isinstance(observation.get("result"), dict)
                else observation,
            )
            if locus == ToolExecutionLocus.UNKNOWN:
                observed_status = "UNKNOWN_OUTCOME"
            record = self._execution_records.record_agent_side_execution(
                run_id=self.config.run_id,
                step_id=action.step_id,
                tool_name=action.tool_name,
                idempotency_key=f"{self.config.run_id}:{action.step_id}",
                arguments=dict(action.arguments),
                execution_locus=locus.value,
                status=observed_status,
                observation=redact_secrets(observation),
                tenant_id=self.config.tenant_id,
                error=(
                    observation.get("error_code")
                    if observed_status != SUCCEEDED
                    else None
                ),
                error_code=(
                    observation.get("error_code")
                    if observed_status != SUCCEEDED
                    else None
                ),
                correlation_id=action.metadata.get("correlation_id"),
            )
            observation["execution_record_id"] = record.record_id
            observation["execution_record_status"] = record.status
            observation["execution_record_mediation"] = "POST_HOC_AGENT_SIDE"
            execution.record_id = record.record_id
            execution.record_status = record.status
            execution.record_action = "POST_HOC_AGENT_SIDE"

        execution.success = bool(observation.get("success"))
        execution.response = observation.get("result")
        execution.changes = (
            dict(observation.get("changes"))
            if isinstance(observation.get("changes"), dict)
            else {}
        )
        execution.error_code = observation.get("error_code")
        execution.policy_decision = (
            dict(observation.get("policy_decision"))
            if isinstance(observation.get("policy_decision"), dict)
            else {}
        )
        if action.metadata.get("correlation_id"):
            observation["correlation_id"] = action.metadata["correlation_id"]
        if action.metadata.get("invocation_id"):
            observation["invocation_id"] = action.metadata["invocation_id"]
        execution.observation = observation

        cost = action.estimated_cost
        self._estimated_cost_total += cost
        if locus == ToolExecutionLocus.UNKNOWN:
            # Conservative: keep the estimate reserved, never claim it was spent.
            self._budget.reserve(cost)
            execution.budget_decision = {
                "decision": "CONSERVATIVE_RESERVE",
                "estimated_cost": cost,
                "actual_cost": None,
            }
        else:
            self._budget.charge(cost)
            execution.budget_decision = {
                "decision": "ESTIMATED_CHARGE",
                "estimated_cost": cost,
                "actual_cost": None,
            }
        return execution

    @staticmethod
    def _external_observation(
        action: ProposedAction, locus: ToolExecutionLocus
    ) -> dict[str, Any]:
        if locus in (ToolExecutionLocus.AGENT_SIDE, ToolExecutionLocus.UNKNOWN):
            raw = action.adapter_observation
            if isinstance(raw, dict) and raw:
                observation = dict(raw)
                observation.setdefault("observation_type", "tool_response")
                observation.setdefault("tool_name", action.tool_name)
                observation["tool_execution_locus"] = locus.value
                if locus == ToolExecutionLocus.UNKNOWN:
                    observation["error_code"] = (
                        observation.get("error_code")
                        or "TOOL_EXECUTION_LOCUS_UNKNOWN"
                    )
                return observation
            return {
                "observation_type": "error",
                "tool_name": action.tool_name,
                "success": False,
                "result": None,
                "error_code": (
                    "AGENT_SIDE_OBSERVATION_MISSING"
                    if locus == ToolExecutionLocus.AGENT_SIDE
                    else "TOOL_EXECUTION_LOCUS_UNKNOWN"
                ),
                "policy_decision": {},
                "state_changed": False,
                "tool_execution_locus": locus.value,
                "changes": {},
            }

        return {
            "observation_type": "not_executed",
            "tool_name": action.tool_name,
            "success": False,
            "result": None,
            "error_code": "TOOL_NOT_EXECUTED",
            "policy_decision": {},
            "state_changed": False,
            "tool_execution_locus": locus.value,
            "changes": {},
        }

    def _build_action_record(
        self, action: ProposedAction, execution: ActionExecution
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "step": action.sequence + 1,
            "step_id": action.step_id,
            "action_id": action.action_id or f"act_{action.sequence + 1}",
            "task_id": action.task_id,
            "tool": action.tool_name,
            "locus": action.locus.value,
            "cost": action.estimated_cost,
            "success": execution.success,
            "failure_detected": False,
            "metadata": dict(action.metadata),
            "correlation_id": action.metadata.get("correlation_id"),
            "invocation_id": action.metadata.get("invocation_id"),
            "execution_metadata": {},
            "execution_record_id": execution.record_id,
            "execution_record_action": execution.record_action,
            "execution_record_status": execution.record_status,
            "gateway_status": execution.gateway_status,
            "policy_decision": dict(execution.policy_decision),
            "budget_decision": dict(execution.budget_decision),
        }
        if execution.replayed_from_record:
            record["replayed_from_record"] = True
        return record

    # ── Finalization and results ──────────────────────────────────

    def _finalize_from_state(self) -> EvaluationRunResult:
        if self._result is not None:
            return self._result
        if self._state == LifecycleState.FINALIZING:
            return self._finalize(
                self._finalizing_target or LifecycleState.COMPLETED
            )
        if self._state.is_terminal:
            return self._finalize(None)
        raise InvalidLifecycleTransition(
            f"Cannot finalize a run in state {self._state.value}"
        )

    def _finalize(self, target: LifecycleState | None) -> EvaluationRunResult:
        with self._lock:
            if self._result is not None:
                return self._result

            termination_info = self._terminate_driver()

            if termination_info.get("status") == "TERMINATION_FAILED":
                if target == LifecycleState.COMPLETED:
                    self._record_failure(
                        "FINALIZATION",
                        RuntimeError(str(termination_info.get("error", ""))),
                    )
                    self._fail()
                    target = None
                else:
                    self._warnings.append(
                        "Driver termination failed: "
                        f"{termination_info.get('error', 'unknown error')}"
                    )

            if target is not None and self._state != target:
                self.transition(target)

            self._result = self._build_result()
            return self._result

    def _terminate_driver(self) -> dict[str, Any]:
        if self._terminated:
            return self._termination_info
        self._terminated = True
        try:
            raw = self.driver.terminate()
            self._termination_info = (
                dict(raw) if isinstance(raw, dict) else {"status": str(raw)}
            )
            self._termination_info.setdefault(
                "status", "TERMINATED" if self._state.is_terminal else "TERMINATION_UNSPECIFIED"
            )
        except Exception as exc:
            self._termination_info = {
                "status": "TERMINATION_FAILED",
                "error_type": type(exc).__name__,
                "error": redact_secrets(str(exc)),
            }
        return self._termination_info

    def _build_result(self) -> EvaluationRunResult:
        evidence = dict(self.driver.evidence_metadata)
        locus = self._summarize_locus()
        evidence["tool_execution_locus"] = locus
        evidence["tool_execution_locus_counts"] = dict(self._tool_locus_counts)

        consumed = self._budget.consumed_tokens
        overspend = max(0, consumed - self._budget.total_tokens)
        start_monotonic = self._started_monotonic
        try:
            duration = (
                round(self._clock() - start_monotonic, 4)
                if start_monotonic is not None
                else 0.0
            )
        except Exception:
            duration = 0.0

        policy_decisions: dict[str, int] = {}
        for action in self._actions:
            decision = action.get("policy_decision") or {}
            key = str(decision.get("decision") or "NONE")
            policy_decisions[key] = policy_decisions.get(key, 0) + 1

        cancellation_reason = (
            self._cancel_reason
            if self._state == LifecycleState.CANCELLED
            else None
        )

        return EvaluationRunResult(
            run_id=self.config.run_id,
            agent_id=self.config.agent_id,
            lifecycle_state=self._state.value,
            strategy=self.config.strategy.strip().upper(),
            environment=self.config.environment,
            execution_mode=evidence.get(
                "execution_mode", ExecutionMode.UNKNOWN.value
            ),
            evidence_class=evidence.get("evidence_class", "INCONCLUSIVE"),
            validation_status=evidence.get("validation_status", "INCONCLUSIVE"),
            tool_execution_locus=locus,
            tool_execution_locus_counts=dict(self._tool_locus_counts),
            token_budget=self._budget.total_tokens,
            tokens_consumed=consumed,
            overspend=overspend,
            steps_executed=self._steps_executed,
            violations_detected=len(self._findings),
            duration_seconds=duration,
            started_at=self._started_at or datetime.now(UTC).isoformat(),
            completed_at=datetime.now(UTC).isoformat(),
            termination_reason=self._termination_reason or self._state.value,
            actions=list(self._actions),
            failure_candidates=list(self._findings),
            capabilities=dict(self.driver.capabilities),
            evidence_metadata=evidence,
            invariant_outcomes=dict(_INVARIANTS_NOT_COMPUTED),
            validation_outcome=dict(_VALIDATION_NOT_COMPUTED),
            reproduction_outcome=dict(_REPRODUCTION_NOT_COMPUTED),
            budget_outcome={
                "total_tokens": self._budget.total_tokens,
                "consumed_tokens": consumed,
                "reserved_tokens": self._budget.reserved_tokens,
                "remaining_tokens": self._budget.remaining_tokens,
                "overspend": overspend,
                "estimated_cost_total": self._estimated_cost_total,
                "actual_cost_total": self._actual_cost_total,
                "budget_denied": self._budget_denied,
            },
            policy_decisions=policy_decisions,
            termination={
                **self._termination_info,
                "termination_reason": self._termination_reason,
                "side_effects_rolled_back": False,
            },
            warnings=list(self._warnings),
            errors=list(self._errors),
            failure=dict(self._failure) if self._failure else None,
            cancellation_reason=cancellation_reason,
            side_effects_rolled_back=False,
            tenant_id=self.config.tenant_id,
        )

    def _summarize_locus(self) -> str:
        if not self._tool_locus_counts:
            return ToolExecutionLocus.NOT_EXECUTED.value
        if len(self._tool_locus_counts) == 1:
            return next(iter(self._tool_locus_counts))
        return "MIXED"
