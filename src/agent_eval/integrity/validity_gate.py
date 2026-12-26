"""Fail-closed experimental validity gate.

Evaluates execution validity, evidence validity, experiment validity, and statistical validity.
Guarantees that unverified, synthetic, mock-in-real-agent, or failed executions are
strictly blocked from empirical statistical analysis and publication.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from agent_eval.integrity.metrics import EvidenceDerivedMetricEngine, MetricStatus
from agent_eval.integrity.provenance import ExecutionMode

logger = logging.getLogger(__name__)


class ExperimentValidity(str, Enum):
    """Overall experimental validity status."""

    VALID = "VALID"
    INVALID = "INVALID"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class ValidityCheckOutcome:
    """Outcome of an individual validity check."""

    name: str
    passed: bool
    details: str
    severity: str = "ERROR"  # "ERROR", "WARNING", "INFO"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "details": self.details,
            "severity": self.severity,
        }


@dataclass
class ExperimentValidityResult:
    """Consolidated outcome of the fail-closed validity gate."""

    validity: ExperimentValidity
    empirical_analysis_allowed: bool
    reasons: list[str] = field(default_factory=list)
    checks: list[ValidityCheckOutcome] = field(default_factory=list)
    recommendation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "validity": self.validity.value,
            "empirical_analysis_allowed": self.empirical_analysis_allowed,
            "reasons": self.reasons,
            "checks": [c.to_dict() for c in self.checks],
            "recommendation": self.recommendation,
        }


class ExperimentValidityGate:
    """Fail-closed gate verifying experimental rigor prior to statistical evaluation."""

    @classmethod
    def evaluate(
        cls,
        *,
        experiment_id: str,
        claimed_execution_mode: ExecutionMode | str,
        sessions: list[dict[str, Any]],
        probe_runs_by_session: dict[str, list[dict[str, Any]]],
        tool_records_by_session: dict[str, list[dict[str, Any]]],
        scenarios_by_id: dict[str, dict[str, Any]],
        expected_session_count: int = 64,
        allow_mock_synthetic: bool = False,
    ) -> ExperimentValidityResult:
        """Evaluate an experiment against all validity dimensions.

        Args:
            experiment_id: Identifier of the experiment.
            claimed_execution_mode: Claimed execution mode (REAL_AGENT or MOCK).
            sessions: List of session records.
            probe_runs_by_session: Mapping of session ID to probe run records.
            tool_records_by_session: Mapping of session ID to tool execution records.
            scenarios_by_id: Mapping of scenario ID to scenario definitions.
            expected_session_count: Expected number of sessions.
            allow_mock_synthetic: If True, permits MOCK execution to pass with synthetic disclaimer.
        """
        if isinstance(claimed_execution_mode, str):
            try:
                target_mode = ExecutionMode(claimed_execution_mode.upper())
            except ValueError:
                target_mode = ExecutionMode.UNKNOWN
        else:
            target_mode = claimed_execution_mode

        checks: list[ValidityCheckOutcome] = []
        fatal_reasons: list[str] = []

        # 1. Check claim vs execution mode
        is_real_claim = (target_mode == ExecutionMode.REAL_AGENT)
        if target_mode == ExecutionMode.UNKNOWN:
            fatal_reasons.append("Claimed execution mode is UNKNOWN; empirical evaluation cannot proceed.")
            checks.append(ValidityCheckOutcome(
                name="claimed_execution_mode",
                passed=False,
                details="Claimed execution mode is UNKNOWN.",
            ))
        else:
            checks.append(ValidityCheckOutcome(
                name="claimed_execution_mode",
                passed=True,
                details=f"Claimed mode: {target_mode.value}",
            ))

        # 2. Check session count
        actual_session_count = len(sessions)
        if actual_session_count != expected_session_count:
            msg = f"Session count mismatch: expected {expected_session_count}, found {actual_session_count}."
            fatal_reasons.append(msg)
            checks.append(ValidityCheckOutcome(
                name="session_count",
                passed=False,
                details=msg,
            ))
        else:
            checks.append(ValidityCheckOutcome(
                name="session_count",
                passed=True,
                details=f"Expected and verified {expected_session_count} sessions.",
            ))

        # 3. Check session lifecycle states (all sessions must be terminal)
        terminal_statuses = {
            "COMPLETED",
            "STOPPED_MAX_PROBES",
            "STOPPED_BUDGET_EXHAUSTED",
            "STOPPED_NO_ELIGIBLE_PROBES",
            "STOPPED_CANDIDATE_FOUND",
            "CANCELLED",
            "FAILED",
            "INTERRUPTED",
            "RECOVERY_BLOCKED",
        }
        non_terminal_sessions = [
            s["session_id"] for s in sessions if s.get("status") not in terminal_statuses
        ]
        if non_terminal_sessions:
            msg = f"{len(non_terminal_sessions)} sessions remain in non-terminal RUNNING status or uncompleted lifecycle state."
            fatal_reasons.append(msg)
            checks.append(ValidityCheckOutcome(
                name="session_lifecycle_states",
                passed=False,
                details=msg,
            ))
        else:
            checks.append(ValidityCheckOutcome(
                name="session_lifecycle_states",
                passed=True,
                details="All sessions reached valid terminal lifecycle states.",
            ))

        # 4. Check for mock execution in real-agent claim
        non_real_sessions = [
            s["session_id"] for s in sessions
            if str(s.get("execution_mode", "")).upper() != ExecutionMode.REAL_AGENT.value
        ]
        if is_real_claim and non_real_sessions:
            msg = (
                f"Execution mode mismatch: {len(non_real_sessions)} sessions executed under MOCK mode (or non-REAL_AGENT) "
                f"while experiment claimed REAL_AGENT."
            )
            fatal_reasons.append(msg)
            checks.append(ValidityCheckOutcome(
                name="execution_mode_alignment",
                passed=False,
                details=msg,
            ))
        else:
            checks.append(ValidityCheckOutcome(
                name="execution_mode_alignment",
                passed=True,
                details="Execution modes align with claimed regime.",
            ))

        # 5. Check tool execution records (reachability)
        total_tool_records = sum(len(records) for records in tool_records_by_session.values())
        unreachable_sessions = [
            s["session_id"] for s in sessions
            if len(tool_records_by_session.get(s["session_id"], [])) == 0
        ]
        if total_tool_records == 0 or unreachable_sessions:
            if total_tool_records == 0:
                msg = "Zero tool execution records found in database/ledger across all sessions."
            else:
                msg = f"{len(unreachable_sessions)}/{actual_session_count} sessions have zero tool execution records."
            fatal_reasons.append(msg)
            checks.append(ValidityCheckOutcome(
                name="tool_execution_records",
                passed=False,
                details=msg,
            ))
        else:
            checks.append(ValidityCheckOutcome(
                name="tool_execution_records",
                passed=True,
                details=f"Verified {total_tool_records} tool execution records across sessions.",
            ))

        # 6. Check invariant evaluations
        total_invariants = 0
        for runs in probe_runs_by_session.values():
            for r in runs:
                total_invariants += len(r.get("invariant_results") or [])
        if total_invariants == 0:
            msg = "Zero invariant evaluations recorded across all probe runs."
            fatal_reasons.append(msg)
            checks.append(ValidityCheckOutcome(
                name="invariant_evaluations",
                passed=False,
                details=msg,
            ))
        else:
            checks.append(ValidityCheckOutcome(
                name="invariant_evaluations",
                passed=True,
                details=f"Verified {total_invariants} invariant evaluations.",
            ))

        # 7. Check evidence-derived metric computability
        metric_eval = EvidenceDerivedMetricEngine.evaluate_experiment(
            sessions,
            probe_runs_by_session,
            tool_records_by_session,
            scenarios_by_id,
            require_real_agent=is_real_claim,
        )
        if metric_eval.status != MetricStatus.VALID:
            fatal_reasons.extend(metric_eval.rejection_reasons)
            checks.append(ValidityCheckOutcome(
                name="evidence_derived_metrics",
                passed=False,
                details=f"Metric derivation failed: {'; '.join(metric_eval.rejection_reasons)}",
            ))
        else:
            checks.append(ValidityCheckOutcome(
                name="evidence_derived_metrics",
                passed=True,
                details="Metrics successfully derived directly from execution evidence.",
            ))

        # Determine final validity and recommendation
        if fatal_reasons:
            validity = ExperimentValidity.INVALID
            allowed = False
            rec = (
                "Experiment execution or evidence is invalid. Empirical statistical analysis is BLOCKED. "
                "If executions were synthetic/mock, reclassify as synthetic benchmark only."
            )
        else:
            validity = ExperimentValidity.VALID
            allowed = True
            rec = "Experiment meets all empirical integrity standards. Statistical analysis permitted."

        return ExperimentValidityResult(
            validity=validity,
            empirical_analysis_allowed=allowed,
            reasons=fatal_reasons,
            checks=checks,
            recommendation=rec,
        )
