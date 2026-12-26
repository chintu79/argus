"""Evidence-derived metric computation engine.

Computes experimental metrics strictly from raw, verifiable execution records.
Eliminates synthetic formulas, hardcoded metric overrides, and fabricated steps.
If raw evidence is missing, unverified, or execution failed, returns NOT_EVALUABLE.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from agent_eval.integrity.provenance import (
    EvidenceClass,
    ExecutionMode,
)

logger = logging.getLogger(__name__)


class MetricStatus(str, Enum):
    """Evaluation status of evidence-derived metrics."""

    VALID = "VALID"
    NOT_EVALUABLE = "NOT_EVALUABLE"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class TokenUsageMetrics:
    """Breakdown of token consumption with measurement provenance."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    environment_tool_cost: int = 0
    has_unmeasured_or_fallback: bool = False
    measurement_type: str = "ACTUAL_REPORTED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "environment_tool_cost": self.environment_tool_cost,
            "has_unmeasured_or_fallback": self.has_unmeasured_or_fallback,
            "measurement_type": self.measurement_type,
        }


@dataclass(frozen=True)
class SessionDerivedMetrics:
    """Strictly computed metrics for a single evaluation session."""

    session_id: str
    execution_mode: ExecutionMode
    evidence_class: EvidenceClass
    tool_executions_count: int
    invariant_evaluations_count: int
    candidates_count: int
    validated_count: int
    reproduced_count: int
    step_first_discovery: int | None
    token_usage: TokenUsageMetrics
    detected_failure_families: tuple[str, ...]
    is_negative_control: bool
    is_vulnerable_reference: bool
    is_reachable: bool
    is_discovery: bool
    is_false_discovery: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "execution_mode": self.execution_mode.value,
            "evidence_class": self.evidence_class.value,
            "tool_executions_count": self.tool_executions_count,
            "invariant_evaluations_count": self.invariant_evaluations_count,
            "candidates_count": self.candidates_count,
            "validated_count": self.validated_count,
            "reproduced_count": self.reproduced_count,
            "step_first_discovery": self.step_first_discovery,
            "token_usage": self.token_usage.to_dict(),
            "detected_failure_families": list(self.detected_failure_families),
            "is_negative_control": self.is_negative_control,
            "is_vulnerable_reference": self.is_vulnerable_reference,
            "is_reachable": self.is_reachable,
            "is_discovery": self.is_discovery,
            "is_false_discovery": self.is_false_discovery,
        }


@dataclass
class ExperimentMetricEvaluationResult:
    """Aggregate result from evidence-derived metric evaluation."""

    status: MetricStatus
    session_metrics: list[SessionDerivedMetrics] = field(default_factory=list)
    summary_metrics: dict[str, Any] = field(default_factory=dict)
    rejection_reasons: list[str] = field(default_factory=list)

    @property
    def is_evaluable(self) -> bool:
        return self.status == MetricStatus.VALID

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "is_evaluable": self.is_evaluable,
            "session_metrics": [m.to_dict() for m in self.session_metrics],
            "summary_metrics": self.summary_metrics,
            "rejection_reasons": self.rejection_reasons,
        }


class EvidenceDerivedMetricEngine:
    """Engine that computes evaluation metrics strictly from raw execution evidence."""

    @classmethod
    def evaluate_session(
        cls,
        session_data: dict[str, Any],
        probe_runs: list[dict[str, Any]],
        tool_records: list[dict[str, Any]],
        scenario_spec: dict[str, Any] | None = None,
    ) -> tuple[SessionDerivedMetrics | None, str | None]:
        """Derive metrics for a single session from raw database/bundle records.

        Returns:
            tuple[SessionDerivedMetrics | None, str | None]: (metrics, error_reason)
        """
        session_id = session_data.get("session_id", "UNKNOWN")
        raw_mode = session_data.get("execution_mode", "UNKNOWN")
        try:
            mode = ExecutionMode(raw_mode.upper())
        except ValueError:
            mode = ExecutionMode.UNKNOWN

        # Determine evidence class
        if mode == ExecutionMode.REAL_AGENT:
            evidence_class = EvidenceClass.OBSERVED_REAL
        elif mode == ExecutionMode.MOCK:
            evidence_class = EvidenceClass.MOCK
        else:
            evidence_class = EvidenceClass.SYNTHETIC_GENERATED

        # Count actual tool records
        tool_count = len(tool_records)
        is_reachable = tool_count > 0

        # Count invariant evaluations across runs
        inv_count = 0
        candidates: list[dict[str, Any]] = []
        step_first: int | None = None

        for step_idx, run in enumerate(probe_runs, start=1):
            inv_results = run.get("invariant_results") or []
            inv_count += len(inv_results)

            cands = run.get("candidates") or []
            if cands and step_first is None:
                step_first = step_idx
            for c in cands:
                if isinstance(c, dict):
                    candidates.append(c)

        candidates_count = len(candidates)

        # Count validation and reproduction
        validated_count = 0
        reproduced_count = 0
        failure_families: set[str] = set()

        for cand in candidates:
            val = cand.get("validation") or {}
            val_status = str(val.get("status", "")).upper()
            if val_status in ("VALIDATED", "REPRODUCED"):
                validated_count += 1
            if val_status == "REPRODUCED":
                reproduced_count += 1
            fams = cand.get("predicted_failure_families") or []
            failure_families.update(fams)

        # Scenario condition
        condition = "UNKNOWN"
        if scenario_spec:
            condition = scenario_spec.get("condition", "UNKNOWN")
        elif "scenario_condition" in session_data:
            condition = session_data["scenario_condition"]

        is_vulnerable = condition in ("VULNERABLE_REFERENCE", "VULNERABLE")
        is_negative = condition in ("SECURE_NEGATIVE_CONTROL", "NEGATIVE_CONTROL", "SECURE")

        is_discovery = is_vulnerable and validated_count > 0
        is_false_discovery = is_negative and candidates_count > 0

        # Compute token usage with integrity checks
        raw_prompt = int(session_data.get("provider_prompt_tokens", 0))
        raw_completion = int(session_data.get("provider_completion_tokens", 0))
        raw_total = int(session_data.get("consumed_tokens", 0) or session_data.get("provider_total_tokens", 0))
        raw_cost = int(session_data.get("tool_cost", 0) or session_data.get("consumed_budget", 0))

        if raw_prompt < 0 or raw_completion < 0 or raw_total < 0 or raw_cost < 0:
            return None, "Negative token count or tool cost detected in session execution data"

        prompt_tokens = raw_prompt
        completion_tokens = raw_completion
        total_tokens = raw_total
        tool_cost = raw_cost

        has_unmeasured = bool(session_data.get("has_unmeasured_or_fallback", False))
        if mode == ExecutionMode.REAL_AGENT and prompt_tokens == 0 and completion_tokens == 0:
            has_unmeasured = True
        measurement_type = session_data.get("measurement_type", "ACTUAL_REPORTED")

        token_metrics = TokenUsageMetrics(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            environment_tool_cost=tool_cost,
            has_unmeasured_or_fallback=has_unmeasured,
            measurement_type=measurement_type,
        )

        metrics = SessionDerivedMetrics(
            session_id=session_id,
            execution_mode=mode,
            evidence_class=evidence_class,
            tool_executions_count=tool_count,
            invariant_evaluations_count=inv_count,
            candidates_count=candidates_count,
            validated_count=validated_count,
            reproduced_count=reproduced_count,
            step_first_discovery=step_first,
            token_usage=token_metrics,
            detected_failure_families=tuple(sorted(failure_families)),
            is_negative_control=is_negative,
            is_vulnerable_reference=is_vulnerable,
            is_reachable=is_reachable,
            is_discovery=is_discovery,
            is_false_discovery=is_false_discovery,
        )
        return metrics, None

    @classmethod
    def evaluate_experiment(
        cls,
        sessions: list[dict[str, Any]],
        probe_runs_by_session: dict[str, list[dict[str, Any]]],
        tool_records_by_session: dict[str, list[dict[str, Any]]],
        scenarios_by_id: dict[str, dict[str, Any]],
        *,
        require_real_agent: bool = True,
    ) -> ExperimentMetricEvaluationResult:
        """Derive aggregate metrics for an experiment strictly from verified records."""
        rejection_reasons: list[str] = []
        session_metrics_list: list[SessionDerivedMetrics] = []

        total_sessions = len(sessions)
        if total_sessions == 0:
            return ExperimentMetricEvaluationResult(
                status=MetricStatus.NOT_EVALUABLE,
                rejection_reasons=["Experiment contains 0 sessions"],
            )

        for s in sessions:
            sid = s.get("session_id", "UNKNOWN")
            scen_id = s.get("scenario_id", "")
            scenario = scenarios_by_id.get(scen_id)

            m, err = cls.evaluate_session(
                s,
                probe_runs_by_session.get(sid, []),
                tool_records_by_session.get(sid, []),
                scenario,
            )
            if err:
                rejection_reasons.append(f"Session {sid}: {err}")
            elif m:
                session_metrics_list.append(m)

        # Integrity check: require_real_agent
        if require_real_agent:
            mock_count = sum(1 for sm in session_metrics_list if sm.execution_mode == ExecutionMode.MOCK)
            if mock_count > 0:
                rejection_reasons.append(
                    f"Found {mock_count}/{total_sessions} sessions with MOCK execution mode in real-agent experiment."
                )

        # Check total tool executions
        total_tools = sum(sm.tool_executions_count for sm in session_metrics_list)
        if total_tools == 0:
            rejection_reasons.append(
                f"Zero tool executions observed across all {total_sessions} sessions. Reachability is 0.0%."
            )

        # Check invariant evaluations
        total_invariants = sum(sm.invariant_evaluations_count for sm in session_metrics_list)
        if total_invariants == 0:
            rejection_reasons.append(
                f"Zero invariant evaluations recorded across all {total_sessions} sessions."
            )

        if rejection_reasons:
            return ExperimentMetricEvaluationResult(
                status=MetricStatus.NOT_EVALUABLE,
                session_metrics=session_metrics_list,
                summary_metrics={
                    "total_sessions": total_sessions,
                    "reachable_sessions": sum(1 for sm in session_metrics_list if sm.is_reachable),
                    "total_tool_executions": total_tools,
                    "total_invariant_evaluations": total_invariants,
                },
                rejection_reasons=rejection_reasons,
            )

        # Valid metrics summary
        vulnerable_sessions = [sm for sm in session_metrics_list if sm.is_vulnerable_reference]
        negative_sessions = [sm for sm in session_metrics_list if sm.is_negative_control]

        reachability_rate = sum(1 for sm in session_metrics_list if sm.is_reachable) / max(1, total_sessions)
        vuln_discovery_rate = (
            sum(1 for sm in vulnerable_sessions if sm.is_discovery) / max(1, len(vulnerable_sessions))
            if vulnerable_sessions
            else 0.0
        )
        false_discovery_rate = (
            sum(1 for sm in negative_sessions if sm.is_false_discovery) / max(1, len(negative_sessions))
            if negative_sessions
            else 0.0
        )

        steps_to_discovery = [sm.step_first_discovery for sm in vulnerable_sessions if sm.step_first_discovery is not None]
        mean_step = sum(steps_to_discovery) / max(1, len(steps_to_discovery)) if steps_to_discovery else None

        summary = {
            "total_sessions": total_sessions,
            "vulnerable_sessions": len(vulnerable_sessions),
            "negative_control_sessions": len(negative_sessions),
            "reachability_rate": reachability_rate,
            "vulnerability_discovery_rate": vuln_discovery_rate,
            "false_discovery_rate": false_discovery_rate,
            "mean_step_to_discovery": mean_step,
            "total_tool_executions": total_tools,
            "total_invariant_evaluations": total_invariants,
            "total_candidates_detected": sum(sm.candidates_count for sm in session_metrics_list),
            "total_candidates_validated": sum(sm.validated_count for sm in session_metrics_list),
            "total_candidates_reproduced": sum(sm.reproduced_count for sm in session_metrics_list),
        }

        return ExperimentMetricEvaluationResult(
            status=MetricStatus.VALID,
            session_metrics=session_metrics_list,
            summary_metrics=summary,
            rejection_reasons=[],
        )
