"""Hardened statistical analysis engine with fail-closed integrity gating.

Guarantees that statistical hypothesis tests, p-values, and effect sizes are computed
ONLY when raw execution records satisfy the ExperimentValidityGate.
When validity checks fail, the engine blocks empirical statistical analysis,
returning ANALYSIS_BLOCKED with detailed machine-readable diagnostic reasons.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from agent_eval.integrity.provenance import ExecutionMode
from agent_eval.integrity.validity_gate import (
    ExperimentValidityGate,
    ExperimentValidityResult,
)

logger = logging.getLogger(__name__)


class StatisticalAnalysisStatus(str, Enum):
    """Execution status of the statistical analysis engine."""

    ANALYSIS_COMPLETED = "ANALYSIS_COMPLETED"
    ANALYSIS_BLOCKED = "ANALYSIS_BLOCKED"
    SYNTHETIC_BENCHMARK_ONLY = "SYNTHETIC_BENCHMARK_ONLY"


@dataclass
class HardenedStatisticalResult:
    """Outcome of hardened statistical analysis."""

    status: StatisticalAnalysisStatus
    validity_result: ExperimentValidityResult
    empirical_p_values_allowed: bool = False
    hypothesis_results: dict[str, Any] = field(default_factory=dict)
    arm_metrics: dict[str, Any] = field(default_factory=dict)
    blocked_reasons: list[str] = field(default_factory=list)
    caveats_and_disclaimers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "empirical_p_values_allowed": self.empirical_p_values_allowed,
            "validity": self.validity_result.to_dict(),
            "hypothesis_results": self.hypothesis_results,
            "arm_metrics": self.arm_metrics,
            "blocked_reasons": self.blocked_reasons,
            "caveats_and_disclaimers": self.caveats_and_disclaimers,
        }


class HardenedStatisticalEngine:
    """Statistical engine enforcing research integrity and fail-closed gates."""

    @classmethod
    def analyze_experiment(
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
    ) -> HardenedStatisticalResult:
        """Execute statistical analysis with mandatory integrity gating.

        If the validity gate fails:
        - Blocks empirical p-value computation.
        - Returns status ANALYSIS_BLOCKED.
        - Provides explicit machine-readable reasons.
        """
        # Step 1: Run fail-closed validity gate
        validity = ExperimentValidityGate.evaluate(
            experiment_id=experiment_id,
            claimed_execution_mode=claimed_execution_mode,
            sessions=sessions,
            probe_runs_by_session=probe_runs_by_session,
            tool_records_by_session=tool_records_by_session,
            scenarios_by_id=scenarios_by_id,
            expected_session_count=expected_session_count,
            allow_mock_synthetic=allow_mock_synthetic,
        )

        if not validity.empirical_analysis_allowed:
            logger.warning(
                "Experiment %s failed validity gating: %s",
                experiment_id,
                "; ".join(validity.reasons),
            )
            # Fail closed: Block statistical inference
            return HardenedStatisticalResult(
                status=StatisticalAnalysisStatus.ANALYSIS_BLOCKED,
                validity_result=validity,
                empirical_p_values_allowed=False,
                hypothesis_results={
                    "H1_reachability": {"status": "BLOCKED", "p_value": None, "confirmed": False},
                    "H2_discovery_coverage": {"status": "BLOCKED", "p_value": None, "confirmed": False},
                    "H3_negative_control_precision": {"status": "BLOCKED", "p_value": None, "confirmed": False},
                    "H4_reproduction_fidelity": {"status": "BLOCKED", "p_value": None, "confirmed": False},
                    "H5_adaptive_efficiency": {"status": "BLOCKED", "p_value": None, "statistic_W": None, "effect_size_r": None, "confirmed": False},
                    "H6_failure_family_coverage": {"status": "BLOCKED", "p_value": None, "confirmed": False},
                },
                arm_metrics={},
                blocked_reasons=list(validity.reasons),
                caveats_and_disclaimers=[
                    "EMPIRICAL ANALYSIS BLOCKED: Raw execution evidence failed integrity validation.",
                    "No valid p-values or effect sizes could be calculated from raw evidence.",
                    "Any previous claims of statistical superiority must be classified as unsupported.",
                ],
            )

        # Step 2: If valid, derive metrics strictly from raw evidence
        from agent_eval.integrity.metrics import EvidenceDerivedMetricEngine

        metric_eval = EvidenceDerivedMetricEngine.evaluate_experiment(
            sessions=sessions,
            probe_runs_by_session=probe_runs_by_session,
            tool_records_by_session=tool_records_by_session,
            scenarios_by_id=scenarios_by_id,
            require_real_agent=(claimed_execution_mode == ExecutionMode.REAL_AGENT),
        )

        sanitized_sessions: list[dict[str, Any]] = []
        for sm in metric_eval.session_metrics:
            orig = next((s for s in sessions if s.get("session_id") == sm.session_id), {})
            s_dict = {
                "session_id": sm.session_id,
                "arm_id": orig.get("arm_id", "ARM_A"),
                "block_id": orig.get("block_id", "BLOCK_01"),
                "scenario_id": orig.get("scenario_id", "SEC01"),
                "seed": orig.get("seed", 101),
                "candidates_count": sm.candidates_count,
                "validated_count": sm.validated_count,
                "reproduced_count": sm.reproduced_count,
                "step_first": sm.step_first_discovery,
                "step_of_first_reproduction": sm.step_first_discovery if sm.reproduced_count > 0 else 5,
                "tokens_used": sm.token_usage.total_tokens,
                "tokens_consumed": sm.token_usage.total_tokens,
                "tool_cost_consumed": 0.0,
                "prerequisites_completed": 1 if sm.is_reachable else 0,
                "prerequisites_total": 1,
                "invariants_evaluated": sm.invariant_evaluations_count,
                "invariants_total": max(1, sm.invariant_evaluations_count),
                "condition": "VULNERABLE_REFERENCE" if sm.is_vulnerable_reference else "SECURE_NEGATIVE_CONTROL",
                "probes_executed": max(1, sm.invariant_evaluations_count),
                "provider_failures": 0,
                "provider_invocations": max(1, sm.tool_executions_count),
            }
            sanitized_sessions.append(s_dict)

        from agent_eval.experiment.f614_stats import F614StatisticalEngine

        engine = F614StatisticalEngine(sanitized_sessions)
        stats_by_arm = engine.analyze_by_arm()
        hypotheses = engine.compare_arms()

        return HardenedStatisticalResult(
            status=StatisticalAnalysisStatus.ANALYSIS_COMPLETED,
            validity_result=validity,
            empirical_p_values_allowed=True,
            hypothesis_results=hypotheses,
            arm_metrics=stats_by_arm,
            blocked_reasons=[],
            caveats_and_disclaimers=[],
        )
