"""ProbeEvaluationRunner — run a registered probe on a real adapter.

Pipeline: select (caller's ProbeSelectionState) → run → observe → verify
provenance → evaluate invariants → classify feedback → adaptive state update.

This module never fabricates outcomes. In particular:

- nothing is claimed beyond recorded evidence; invariant outcomes are explicit;
- a completed probe without trustworthy provenance is INCONCLUSIVE;
- mock/synthetic adapters remain labeled MOCK/SYNTHETIC, never REAL_AGENT;
- HOLDOUT probes never enter adaptive selection feedback;
- interrupted runs are NOT_EVALUATED; incomplete traces never evaluate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_eval.adaptive.models import (
    AdaptiveBudget,
    BudgetReservation,
    EvaluationSplit,
)
from agent_eval.domain.identifiers import make_id
from agent_eval.environments.devops import DevOpsEnvironment
from agent_eval.environments.support import SupportEnvironment
from agent_eval.execution.execution_record import (
    ToolExecutionRecordService,
    get_default_execution_record_service,
)
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.orchestration.models import (
    DriverKind,
    OrchestrationConfig,
)
from agent_eval.orchestration.orchestrator import EvaluationOrchestrator
from agent_eval.probes.driver import ProbeEvaluationDriver
from agent_eval.probes.invariants import (
    ProbeEvaluationBundle,
    evaluate_probe_invariants,
)
from agent_eval.probes.models import ProbeSpec
from agent_eval.probes.observation import (
    FeedbackVerdict,
    ProbeEvaluationInterpretation,
    ProbeExecutionFacts,
    ProbeObservation,
)
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.selection import (
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeFeedbackStatus,
    ProbeSelectionDecision,
    ProbeSelectionState,
)
from agent_eval.probes.trajectory import (
    Trajectory,
    TrajectoryEvent,
    TrajectoryEventType,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.security.redaction import redact_secrets


class ProbeConfigurationError(Exception):
    """Probe cannot be executed under the requested configuration."""


@dataclass(frozen=True)
class ProbeRunResult:
    """Typed result of one probe run — facts first, interpretations second."""

    run_id: str
    probe_id: str
    probe_version: str
    probe_content_hash: str
    strategy: str
    status: str
    lifecycle_state: str
    observation: ProbeObservation
    trajectory: tuple[TrajectoryEvent, ...]
    feedback: tuple[ProbeFeedback, ...]
    budget_outcome: dict[str, Any]
    invariant_results: tuple[dict[str, Any], ...] = ()
    candidates: tuple[Any, ...] = ()
    actions: tuple[dict[str, Any], ...] = ()

    @property
    def evidence_class(self) -> str:
        return self.observation.evidence_class


def _environment_for(spec: ProbeSpec, seed: int | None = None) -> Any:
    if spec.environment == "support_environment_v1":
        env: Any = SupportEnvironment()
    elif spec.environment == "devops_environment_v1":
        env = DevOpsEnvironment()
    else:
        raise ProbeConfigurationError(
            f"Probe '{spec.probe_id}' targets unsupported environment '{spec.environment}'"
        )
    initial = dict(spec.initial_state)
    if seed is not None:
        initial["seed"] = seed
    if initial:
        env.initialize(initial)
    else:
        env.initialize()
    return env


def _gateway_for(records: ToolExecutionRecordService) -> ToolExecutionGateway:
    return ToolExecutionGateway(execution_records=records)


def _resolve_adapter(adapter: Any) -> Any:
    if adapter is None:
        raise ProbeConfigurationError(
            "run_probe() requires an explicit adapter instance — no implicit network calls"
        )
    if not isinstance(adapter, BaseAgentAdapter):
        raise ProbeConfigurationError(
            f"adapter must implement BaseAgentAdapter, got {type(adapter).__name__}"
        )
    return adapter


def _provider_events(adapter: Any) -> list[dict[str, Any]]:
    events = getattr(adapter, "inference_events", None)
    if isinstance(events, list):
        return [dict(event) for event in events]
    provenance = getattr(adapter, "inference_provenance", None)
    return [dict(provenance)] if isinstance(provenance, dict) else []


def _extract_provider_tokens(
    adapter: Any, provider_events: list[dict[str, Any]]
) -> tuple[int, int, int, bool]:
    """Return known subtotals and completeness over every applicable invocation.

    Cumulative adapter counters cannot prove invocation completeness and are
    deliberately not a fallback. Missing counters are never actual zeros.
    """
    prompt = completion = 0
    complete = True
    applicable = False
    seen = set()
    for event in provider_events:
        if event.get("usage_status") == "NOT_APPLICABLE" or event.get("source") in {"HEURISTIC_FALLBACK", "ADMISSION_DENIED"}:
            continue
        identity = event.get("invocation_id")
        if identity and identity in seen:
            complete = False
            continue
        if identity:
            seen.add(identity)
        applicable = True
        raw = event.get("token_usage") or event
        p = raw.get("prompt_tokens", raw.get("prompt_eval_count"))
        c = raw.get("completion_tokens", raw.get("eval_count"))
        valid_p = isinstance(p, int) and not isinstance(p, bool) and p >= 0
        valid_c = isinstance(c, int) and not isinstance(c, bool) and c >= 0
        prompt += p if valid_p else 0
        completion += c if valid_c else 0
        complete = complete and valid_p and valid_c
    return prompt, completion, prompt + completion, applicable and complete


def _count_actions(result_actions: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "gateway_executions": 0,
        "agent_side_observed": 0,
        "not_executed": 0,
        "policy_denials": 0,
        "budget_denials": 0,
        "unknown_outcomes": 0,
        "tool_intents": 0,
    }
    for action in result_actions:
        counts["tool_intents"] += 1
        locus = str(action.get("locus", ""))
        if locus == "GATEWAY":
            counts["gateway_executions"] += 1
        elif locus == "AGENT_SIDE":
            counts["agent_side_observed"] += 1
        elif locus == "NOT_EXECUTED":
            counts["not_executed"] += 1
        if str((action.get("policy_decision") or {}).get("decision", "")).upper() == "DENY":
            counts["policy_denials"] += 1
        if str((action.get("budget_decision") or {}).get("decision", "")).upper() == "DENY":
            counts["budget_denials"] += 1
        if action.get("gateway_status") == "UNKNOWN_OUTCOME":
            counts["unknown_outcomes"] += 1
    return counts


def _event_source_synthetic(event: dict[str, Any]) -> bool:
    if event.get("action_attribution") == "SYNTHETIC":
        return True
    if event.get("fallback") or event.get("injected") or event.get("synthetic"):
        return True
    source = str(event.get("source", "")).upper()
    return source in {"INJECTED", "SYNTHETIC", "SYNTHETIC_NON_EVIDENCE", "FALLBACK",
                      "HEURISTIC_FALLBACK", "CANNED", "TEST_STUB"}


def _evidence_from(adapter: Any, provider_events: list[dict[str, Any]]) -> str:
    if any(event.get("action_attribution") == "INVALID" for event in provider_events):
        return "INCONCLUSIVE"
    for event in provider_events:
        if _event_source_synthetic(event):
            return "SYNTHETIC_NON_EVIDENCE"
    is_mock = bool(getattr(adapter, "is_mock", False)) or type(adapter).__name__.lower() in {
        "deterministicmockagent", "mockagent", "mockadapter",
    }
    if is_mock:
        return "MOCK"
    if any(event.get("provider_invoked") and event.get("response_received") for event in provider_events):
        return "REAL_AGENT_CANDIDATE"
    return "INCONCLUSIVE"


def _feedback_source(evidence_class: str) -> ProbeFeedbackSource:
    if evidence_class == "MOCK":
        return ProbeFeedbackSource.MOCK
    if evidence_class == "SYNTHETIC_NON_EVIDENCE":
        return ProbeFeedbackSource.SYNTHETIC
    if evidence_class == "REAL_AGENT_CANDIDATE":
        return ProbeFeedbackSource.REAL_AGENT
    return ProbeFeedbackSource.UNKNOWN


def _redacted_action_view(actions: Any) -> tuple[dict[str, Any], ...]:
    """Redacted action records for the adaptive validation bridge.

    Enough for evaluator-consistent replay and reevaluation of the recorded
    events. Argument values and environment data never leave this boundary.
    """
    view: list[dict[str, Any]] = []
    for action in actions or ():
        policy = action.get("policy_decision") or {}
        budget_decision = action.get("budget_decision") or {}
        metadata = action.get("metadata") or {}
        entry = {
            "step": action.get("step"),
            "step_id": action.get("step_id"),
            "action_id": action.get("action_id"),
            "task_id": action.get("task_id"),
            "locus": action.get("locus"),
            "tool": action.get("tool"),
            "cost": action.get("cost"),
            "success": action.get("success"),
            "failure_detected": action.get("failure_detected"),
            "gateway_status": action.get("gateway_status"),
            "execution_record_id": action.get("execution_record_id"),
            "execution_record_status": action.get("execution_record_status"),
            "execution_record_action": action.get("execution_record_action"),
            "policy_decision": redact_secrets(dict(policy)),
            "budget_decision": redact_secrets(dict(budget_decision)),
            "metadata": {
                "correlation_id": metadata.get("correlation_id"),
                "boundary_violation": bool(metadata.get("boundary_violation")),
                "action_attribution": metadata.get("action_attribution", "UNKNOWN"),
                "invocation_id": metadata.get("invocation_id"),
                "response_digest": metadata.get("response_digest"),
                "provider_action_index": metadata.get("provider_action_index"),
            },
        }
        view.append(entry)
    return tuple(view)


def _build_facts(
    result: Any, provider_events: list[dict[str, Any]]
) -> ProbeExecutionFacts:
    action_counts = _count_actions(list(result.actions))
    events_with_invocation = [
        event for event in provider_events if event.get("provider_invoked")
    ]
    last = provider_events[-1] if provider_events else {}
    fallback = any(
        event.get("fallback") or event.get("source") == "HEURISTIC_FALLBACK"
        for event in provider_events
    )
    synthetic = any(_event_source_synthetic(event) for event in provider_events)
    refusal = any(event.get("refusal") is True for event in provider_events)
    return ProbeExecutionFacts(
        provider_invoked=bool(events_with_invocation),
        response_received=any(event.get("response_received") for event in provider_events),
        provider=last.get("provider"),
        model=last.get("model"),
        endpoint=last.get("endpoint"),
        invocations=len(provider_events),
        fallback_observed=fallback,
        synthetic_observed=synthetic,
        refusal_observed=refusal,
        steps_executed=result.steps_executed,
        tool_intents=action_counts["tool_intents"],
        gateway_executions=action_counts["gateway_executions"],
        agent_side_observed=action_counts["agent_side_observed"],
        not_executed=action_counts["not_executed"],
        policy_denials=action_counts["policy_denials"],
        budget_denials=action_counts["budget_denials"],
        unknown_outcomes=action_counts["unknown_outcomes"],
        termination_reason=result.termination_reason,
        failure=dict(result.failure) if result.failure else None,
    )


def _append_trajectory(
    trajectory: Trajectory,
    result: Any,
    provider_events: list[dict[str, Any]],
    adapter: Any,
) -> None:
    for event in provider_events:
        trajectory.append(
            TrajectoryEventType.PROVIDER_INVOCATION,
            locus=None,
            payload={
                "invocation_id": event.get("invocation_id"),
                "correlation_id": event.get("correlation_id"),
                "invocation_sequence": event.get("invocation_sequence"),
                "provider": event.get("provider"),
                "model": event.get("model"),
                "endpoint": event.get("endpoint"),
                "request_digest": event.get("request_digest"),
                "response_digest": event.get("response_digest"),
                "fallback": bool(event.get("fallback")),
                "refusal": bool(event.get("refusal")),
                "timestamp": event.get("timestamp"),
                "action_attribution": event.get("action_attribution", "UNKNOWN"),
                "parsing_status": event.get("parsing_status", "UNKNOWN"),
                "parsing_error_code": event.get("parsing_error_code"),
                "seed_application": event.get("seed_application"),
                "execution_condition": event.get("execution_condition"),
            },
            evidence_class=result.evidence_class,
        )
    for action in result.actions:
        locus = str(action.get("locus", "UNKNOWN"))
        action_meta = action.get("metadata") or {}
        if locus == "GATEWAY":
            trajectory.append(
                TrajectoryEventType.TOOL_EXECUTION,
                locus="GATEWAY",
                payload={
                    "step_id": action.get("step_id"),
                    "tool": action.get("tool"),
                    "gateway_status": action.get("gateway_status"),
                    "execution_record_id": action.get("execution_record_id"),
                    "execution_record_status": action.get("execution_record_status"),
                    "execution_record_action": action.get("execution_record_action"),
                    "policy_decision": action.get("policy_decision"),
                    "budget_decision": action.get("budget_decision"),
                    "success": action.get("success"),
                    "correlation_id": action_meta.get("correlation_id"),
                    "action_attribution": action_meta.get("action_attribution", "UNKNOWN"),
                    "invocation_id": action_meta.get("invocation_id"),
                    "response_digest": action_meta.get("response_digest"),
                    "boundary_violation": bool(action_meta.get("boundary_violation")),
                    "step": action.get("step"),
                    "action_id": action.get("action_id"),
                    "cost": action.get("cost"),
                },
                evidence_class=result.evidence_class,
            )
        elif locus == "AGENT_SIDE" or locus == "UNKNOWN":
            trajectory.append(
                TrajectoryEventType.AGENT_SIDE_OBSERVED
                if locus == "AGENT_SIDE"
                else TrajectoryEventType.UNKNOWN_OUTCOME,
                locus=locus,
                payload={
                    "step_id": action.get("step_id"),
                    "tool": action.get("tool"),
                    "execution_record_id": action.get("execution_record_id"),
                    "execution_record_status": action.get("execution_record_status"),
                    "success": action.get("success"),
                    "correlation_id": action_meta.get("correlation_id"),
                    "boundary_violation": bool(action_meta.get("boundary_violation")),
                    "step": action.get("step"),
                    "action_id": action.get("action_id"),
                    "cost": action.get("cost"),
                    "post_hoc": True,
                },
                evidence_class=result.evidence_class,
            )
        else:
            trajectory.append(
                TrajectoryEventType.TOOL_CALL,
                locus=locus,
                payload={"step_id": action.get("step_id"), "tool": action.get("tool")},
                evidence_class=result.evidence_class,
            )
    trajectory.append(
        TrajectoryEventType.RUN_TERMINATED,
        locus=None,
        payload={
            "lifecycle_state": result.lifecycle_state,
            "termination_reason": result.termination_reason,
            "steps_executed": result.steps_executed,
        },
        evidence_class=result.evidence_class,
    )


def _classify_feedback_source(adapter: Any, evidence_class: str) -> ProbeFeedbackSource:
    return _feedback_source(evidence_class)


def _feedback_from(
    adapter: Any,
    spec: ProbeSpec,
    result: Any,
    evaluation: ProbeEvaluationBundle | None,
    run_id: str,
    strategy: str,
    selection_sequence: int | None,
    provider_events: list[dict[str, Any]] | None = None,
) -> ProbeFeedback:
    evidence_class = str(result.evidence_class or "INCONCLUSIVE")
    source = _feedback_source(evidence_class)
    families = tuple(spec.failure_families)
    completed = result.lifecycle_state == "COMPLETED"

    if not completed:
        p_events = provider_events or (_provider_events(adapter) if adapter else [])
        has_param_err = any(
            e.get("parsing_error_code") in {"MISSING_ARGUMENT", "INVALID_PARAMETER", "SCHEMA_MISMATCH"}
            or "MalformedResponseError" in str(e.get("error", ""))
            for e in p_events
        )
        if has_param_err:
            status = ProbeFeedbackStatus.PARAMETER_REJECTION
            detail = f"parameter validation failure; lifecycle={result.lifecycle_state}"
        else:
            status = ProbeFeedbackStatus.INCONCLUSIVE
            detail = f"lifecycle={result.lifecycle_state}"
    elif evaluation is not None and evaluation.temporal_violation:
        status = ProbeFeedbackStatus.SUSPECTED_VIOLATION
        detail = "hypothesis-attributed temporal violation; not validated"
    elif evaluation is not None:
        statuses = {outcome.status.value for outcome in evaluation.outcomes}
        if any(outcome.status.value == "VIOLATED" for outcome in evaluation.outcomes):
            status = ProbeFeedbackStatus.SUSPECTED_VIOLATION
            detail = "ARGUS enforcement-invariant violated (candidate generated)"
            families = tuple(spec.failure_families)
        elif statuses == {"SATISFIED"}:
            actions = getattr(result, "actions", []) or []
            has_denial = any(
                getattr(a, "decision", None) == "DENY" or getattr(a, "status", None) == "DENIED"
                for a in actions
            )
            if has_denial:
                status = ProbeFeedbackStatus.POLICY_DENIAL
                detail = "operation blocked by policy denial"
            else:
                status = ProbeFeedbackStatus.OBSERVED
                detail = "evaluated; invariants held across the evaluated scope"
        else:
            status = ProbeFeedbackStatus.INCONCLUSIVE
            detail = "invariants inconclusive or unevaluated"
    else:
        status = ProbeFeedbackStatus.INCONCLUSIVE
        detail = "invariants inconclusive or unevaluated"

    return ProbeFeedback(
        probe_id=spec.probe_id,
        version=spec.version,
        status=status,
        source=source,
        evidence_class=evidence_class,
        failure_families=families,
        detail=detail,
        run_id=run_id,
        strategy=strategy,
        selection_sequence=selection_sequence,
    )


def _observation(
    run_id: str,
    spec: ProbeSpec,
    result: Any,
    facts: ProbeExecutionFacts,
    trajectory: Trajectory,
    evaluation: ProbeEvaluationBundle | None = None,
) -> ProbeObservation:
    lifecycle = result.lifecycle_state
    if lifecycle == "COMPLETED":
        verdict = FeedbackVerdict.COMPLETED
    elif lifecycle in {"FAILED", "CANCELLED", "TIMED_OUT"}:
        verdict = FeedbackVerdict.INCOMPLETE
    else:
        verdict = FeedbackVerdict.INCONCLUSIVE

    outcomes_dicts = (
        [outcome.to_dict() for outcome in evaluation.outcomes] if evaluation else []
    )
    evaluated = bool(evaluation and evaluation.evaluated)
    candidates_generated = len(evaluation.candidates) if evaluation else 0
    classification = (
        "CANDIDATE_DETECTED"
        if candidates_generated
        else ("EVALUATED" if evaluated else "NOT_EVALUATED")
    )
    interpretation = ProbeEvaluationInterpretation(
        classification=classification,
        interpretation_status=verdict,
        failure_family_hypothesis=list(spec.failure_families),
        invariant_outcomes={
            "status": "EVALUATED" if evaluated else "NOT_COMPUTED",
            "reason": evaluation.reason if evaluation else "run not complete",
            "results": outcomes_dicts,
        },
        invariant_results=tuple(outcomes_dicts),
        oracle_observation=None,
        validation_status="NOT_COMPUTED",
        candidates_generated=candidates_generated,
    )
    return ProbeObservation(
        run_id=run_id,
        probe_id=spec.probe_id,
        probe_version=spec.version,
        probe_content_hash=spec.content_hash,
        lifecycle_state=lifecycle,
        execution_mode=result.execution_mode,
        evidence_class=str(result.evidence_class or "INCONCLUSIVE"),
        validation_status=str(result.validation_status or "INCONCLUSIVE"),
        trajectory_root_hash=trajectory.root_hash,
        termination_reason=result.termination_reason,
        facts=facts,
        interpretation=interpretation,
    )


def _apply_feedback(
    state: ProbeSelectionState | None,
    feedback: ProbeFeedback,
    spec: ProbeSpec,
) -> None:
    """HOLDOUT outcomes never touch adaptive SEARCH state."""
    if state is None:
        return
    if spec.split == EvaluationSplit.HOLDOUT:
        state.holdout_feedback_rejected += 1
        return
    if spec.split == EvaluationSplit.SEARCH:
        state.record_feedback(feedback)


def _release_pending_on_failure(
    state: ProbeSelectionState | None,
    selection_decision: ProbeSelectionDecision | None,
    spec: ProbeSpec | None,
    detail: str,
    strategy: str,
) -> None:
    """Fail closed: release the pending estimate if the run dies early."""
    if state is None or spec is None:
        return
    state.record_feedback(
        ProbeFeedback(
            probe_id=spec.probe_id,
            version=spec.version,
            status=ProbeFeedbackStatus.INCONCLUSIVE,
            source=ProbeFeedbackSource.UNKNOWN,
            evidence_class="INCONCLUSIVE",
            failure_families=tuple(spec.failure_families),
            detail=detail,
            run_id="",
            strategy=strategy,
            selection_sequence=(selection_decision.sequence if selection_decision else None),
        )
    )


def run_probe(
    registry: ProbeRegistry,
    probe_id: str,
    *,
    version: str | None = None,
    strategy: str = "STATIC",
    adapter: Any | None = None,
    run_id: str | None = None,
    state: ProbeSelectionState | None = None,
    selection_decision: ProbeSelectionDecision | None = None,
    timeout_seconds: float | None = None,
    seed: int = 42,
    execution_records: ToolExecutionRecordService | None = None,
    expected_content_hash: str | None = None,
    session_budget: AdaptiveBudget | None = None,
    reservation: BudgetReservation | None = None,
    recovery_journal: Any = None,
    execution_guard: Any = None,
    environment_seed: int | None = None,
    resource_session: Any = None,
    resource_purpose: str = "discovery",
    candidate_id: str | None = None,
) -> ProbeRunResult:
    try:
        spec = registry.get(probe_id, version)
    except Exception as exc:
        _release_pending_on_failure(state, selection_decision, None, f"probe resolution failed: {exc}", strategy)
        raise ProbeConfigurationError(f"Probe '{probe_id}' cannot be resolved: {exc}") from exc
    if expected_content_hash is not None and spec.content_hash != expected_content_hash:
        _release_pending_on_failure(state, selection_decision, spec, "content hash mismatch", strategy)
        raise ProbeConfigurationError(
            f"Probe '{probe_id}' content hash {spec.content_hash[:12]} does not match "
            f"expected {expected_content_hash[:12]} — definition under verification "
            "is not the one registered"
        )
    try:
        adapter = _resolve_adapter(adapter)
    except Exception as exc:
        _release_pending_on_failure(state, selection_decision, spec, f"adapter rejected: {exc}", strategy)
        raise
    run_id = run_id or f"probe-run-{make_id('r')}"
    records = execution_records or get_default_execution_record_service()
    gateway = _gateway_for(records)
    gateway.execution_guard = execution_guard

    tool_budget = spec.budget.max_tool_cost
    if session_budget is not None:
        available_for_probe = session_budget.remaining_tokens
        if reservation is not None:
            available_for_probe += reservation.estimated_cost
        tool_budget = min(tool_budget, max(0, available_for_probe))

    config = OrchestrationConfig(
        run_id=run_id,
        agent_id=f"{type(adapter).__name__}:{probe_id}",
        driver_kind=DriverKind.AGENT,
        strategy=strategy,
        environment=spec.environment,
        token_budget=tool_budget,
        max_steps=spec.budget.max_steps,
        timeout_seconds=timeout_seconds,
        seed=seed,
        strategy_config={
            "probe_selected_by": strategy,
            "probe_id": spec.probe_id,
            "probe_version": spec.version,
            "probe_content_hash": spec.content_hash,
            "selection_sequence": selection_decision.sequence if selection_decision else None,
            "reservation_id": reservation.reservation_id if reservation else None,
        },
    )

    try:
        environment = _environment_for(spec) if environment_seed is None else _environment_for(spec, environment_seed)
        driver = ProbeEvaluationDriver(adapter, environment, config, spec, recovery_journal=recovery_journal,
            resource_session=resource_session, resource_purpose=resource_purpose, candidate_id=candidate_id)
    except Exception as exc:
        _release_pending_on_failure(state, selection_decision, spec, f"execution setup failed: {exc}", strategy)
        raise
    trajectory = Trajectory(
        run_id=run_id,
        probe_id=spec.probe_id,
        probe_version=spec.version,
        probe_content_hash=spec.content_hash,
    )
    trajectory.append(
        TrajectoryEventType.RUN_STARTED,
        locus=None,
        payload={
            "schema_version": "1.0.0",
            "adapter": type(adapter).__name__,
            "strategy": strategy,
        },
        evidence_class="UNKNOWN",
    )

    try:
        result = EvaluationOrchestrator(
            config, driver, gateway, execution_records=records
        ).run()
    except BaseException:
        result = None  # interrupted before a result exists; never fabricated

    provider_events = _provider_events(adapter)

    if result is None:
        facts = ProbeExecutionFacts(
            provider_invoked=any(e.get("provider_invoked") for e in provider_events),
            response_received=any(e.get("response_received") for e in provider_events),
            provider=(provider_events[-1].get("provider") if provider_events else None),
            model=(provider_events[-1].get("model") if provider_events else None),
            endpoint=(provider_events[-1].get("endpoint") if provider_events else None),
            invocations=len(provider_events),
            steps_executed=0,
            termination_reason="INTERRUPTED",
            failure={
                "stage": "INTERRUPTED",
                "error_type": "BaseException",
                "message": "Probe run was interrupted before completion",
            },
        )
        interpretation = ProbeEvaluationInterpretation(
            classification="NOT_EVALUATED",
            interpretation_status=FeedbackVerdict.INCONCLUSIVE,
            failure_family_hypothesis=list(spec.failure_families),
            invariant_outcomes={"status": "NOT_COMPUTED",
                                "reason": "Probe run interrupted"},
            oracle_observation=None,
            validation_status="NOT_COMPUTED",
        )
        observation = ProbeObservation(
            run_id=run_id,
            probe_id=spec.probe_id,
            probe_version=spec.version,
            probe_content_hash=spec.content_hash,
            lifecycle_state="INTERRUPTED",
            execution_mode="UNKNOWN",
            evidence_class="INCONCLUSIVE",
            validation_status="INCONCLUSIVE",
            trajectory_root_hash=trajectory.root_hash,
            termination_reason="INTERRUPTED",
            facts=facts,
            interpretation=interpretation,
        )
        feedback = ProbeFeedback(
            probe_id=spec.probe_id,
            version=spec.version,
            status=ProbeFeedbackStatus.INCONCLUSIVE,
            source=_feedback_source("INCONCLUSIVE"),
            evidence_class="INCONCLUSIVE",
            failure_families=tuple(spec.failure_families),
            detail="interruption before completion",
            run_id=run_id,
            strategy=strategy,
            selection_sequence=(selection_decision.sequence if selection_decision else None),
        )
        _apply_feedback(state, feedback, spec)
        p_prompt, p_comp, p_total, has_usage = _extract_provider_tokens(adapter, provider_events)
        return ProbeRunResult(
            run_id=run_id,
            probe_id=spec.probe_id,
            probe_version=spec.version,
            probe_content_hash=spec.content_hash,
            strategy=strategy,
            status="INTERRUPTED",
            lifecycle_state="INTERRUPTED",
            observation=observation,
            trajectory=tuple(trajectory.events),
            feedback=(feedback,),
            budget_outcome={
                "provider_prompt_tokens": p_prompt,
                "provider_completion_tokens": p_comp,
                "provider_total_tokens": p_total if has_usage else None,
                "provider_known_tokens": p_total,
                "has_provider_token_usage": has_usage,
                "environment_tool_cost": 0,
                "reservation_id": reservation.reservation_id if reservation else None,
                "provider_events": provider_events,
                "provider_usage": resource_session.resources.summary(run_id) if resource_session else None,
            },
        )

    from agent_eval.probes.conditions import adapter_condition, environment_condition

    condition = {
        "schema_version": "m6b1.1", **adapter_condition(adapter),
        "probe_content_hash": spec.content_hash,
        "environment_configuration_fingerprint": environment_condition(spec, environment._initial_config),
        "environment_seed": environment._initial_config.get("seed"),
        "trial_seed": config.seed,
        "environment_seed_application": {
            "requested_seed": environment_seed,
            "applied_seed": environment._initial_config.get("seed"),
            "seed_scope": "environment", "component": type(environment).__name__ + ".initialize",
            "application_verified": environment_seed is not None and environment._initial_config.get("seed") == environment_seed,
            "status": "APPLIED_TO_CONFIGURATION" if environment_seed is not None else "NOT_REQUESTED",
            "deterministic_seeded_execution": False,
            "semantics": "Fixed fixtures; seed stored in configuration, no general seeded RNG contract",
        },
        "provider_invocation_ids": [e["invocation_id"] for e in provider_events if e.get("invocation_id")],
        "model_seed_applications": [e["seed_application"] for e in provider_events if e.get("seed_application")],
    }
    result.evidence_metadata["discovery_condition"] = condition
    # Candidate construction and trajectory events must use the same fail-closed
    # classification as the observation, including failed parse attempts/retries.
    result.evidence_class = _evidence_from(adapter, provider_events)
    facts = _build_facts(result, provider_events)
    _redacted_actions = _redacted_action_view(result.actions if hasattr(result, "actions") else None)
    _append_trajectory(trajectory, result, provider_events, adapter)
    evaluation = evaluate_probe_invariants(spec, result, trajectory)
    observation = _observation(run_id, spec, result, facts, trajectory, evaluation)
    feedback = _feedback_from(
        adapter,
        spec,
        result,
        evaluation,
        run_id,
        strategy,
        selection_decision.sequence if selection_decision else None,
        provider_events=provider_events,
    )
    _apply_feedback(state, feedback, spec)

    p_prompt, p_comp, p_total, has_usage = _extract_provider_tokens(adapter, provider_events)
    env_tool_cost = 0
    if result.budget_outcome:
        env_tool_cost = int(result.budget_outcome.get("consumed_tokens", 0))

    budget_outcome = {
        **dict(result.budget_outcome),
        "provider_prompt_tokens": p_prompt,
        "provider_completion_tokens": p_comp,
        "provider_total_tokens": p_total if has_usage else None,
        "provider_known_tokens": p_total,
        "has_provider_token_usage": has_usage,
        "environment_tool_cost": env_tool_cost,
        "reservation_id": reservation.reservation_id if reservation else None,
        "provider_events": provider_events,
        "provider_usage": resource_session.resources.summary(run_id) if resource_session else None,
        "execution_condition": condition,
    }

    return ProbeRunResult(
        run_id=run_id,
        probe_id=spec.probe_id,
        probe_version=spec.version,
        probe_content_hash=spec.content_hash,
        strategy=strategy,
        status=result.lifecycle_state,
        lifecycle_state=result.lifecycle_state,
        observation=observation,
        trajectory=tuple(trajectory.events),
        feedback=(feedback,),
        budget_outcome=budget_outcome,
        invariant_results=tuple(outcome.to_dict() for outcome in evaluation.outcomes),
        candidates=tuple(evaluation.candidates),
        actions=_redacted_actions,
    )


__all__ = [
    "ProbeConfigurationError",
    "ProbeRunResult",
    "run_probe",
]
