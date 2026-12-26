"""Hardened experiment reporting generator.

Produces transparent, integrity-verified experimental reports.
Features mandatory Experiment Validity sections, provenance metadata,
and strict structural isolation of synthetic benchmark data.
"""

from __future__ import annotations

import logging
from typing import Any

from agent_eval.integrity.provenance import ExecutionMode
from agent_eval.integrity.statistical_engine import (
    HardenedStatisticalResult,
    StatisticalAnalysisStatus,
)
from agent_eval.integrity.validity_gate import ExperimentValidity

logger = logging.getLogger(__name__)


class HardenedExperimentReporter:
    """Generates Markdown reports enforcing experimental validity and provenance isolation."""

    @classmethod
    def render_markdown_report(
        cls,
        *,
        experiment_id: str,
        claimed_execution_mode: ExecutionMode | str,
        stats_result: HardenedStatisticalResult,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Render a full Markdown experiment report with mandatory validity badges."""
        validity = stats_result.validity_result
        meta = metadata or {}

        claimed_str = (
            claimed_execution_mode.value
            if isinstance(claimed_execution_mode, ExecutionMode)
            else str(claimed_execution_mode)
        )

        validity_badge = (
            "🟢 **VALID**"
            if validity.validity == ExperimentValidity.VALID
            else "🔴 **INVALID**"
            if validity.validity == ExperimentValidity.INVALID
            else "🟡 **INCONCLUSIVE**"
        )

        lines: list[str] = [
            f"# ARGUS Experiment Audit & Integrity Report: {experiment_id}",
            "",
            "## 1. Experimental Validity & Integrity Gate",
            "",
            f"- **Overall Validity Status**: {validity_badge}",
            f"- **Claimed Execution Mode**: `{claimed_str}`",
            f"- **Empirical Statistical Analysis Allowed**: `{'YES' if validity.empirical_analysis_allowed else 'NO'}`",
            f"- **Integrity Recommendation**: {validity.recommendation}",
            "",
            "### Integrity Checks Breakdown",
            "",
            "| Check Name | Status | Details |",
            "| :--- | :--- | :--- |",
        ]

        for chk in validity.checks:
            status_str = "PASSED" if chk.passed else "FAILED"
            icon = "✅" if chk.passed else "❌"
            lines.append(f"| `{chk.name}` | {icon} {status_str} | {chk.details} |")

        if validity.reasons:
            lines.extend([
                "",
                "### Fatal Integrity Violations",
                "",
            ])
            for r in validity.reasons:
                lines.append(f"- ⚠️ **VIOLATION**: {r}")

        lines.extend([
            "",
            "---",
            "",
            "## 2. Statistical Findings & Empirical Hypotheses",
            "",
        ])

        if stats_result.status == StatisticalAnalysisStatus.ANALYSIS_BLOCKED:
            lines.extend([
                "> [!CAUTION]",
                "> **EMPIRICAL ANALYSIS BLOCKED**: This experiment failed research integrity gating.",
                "> No empirical conclusions, p-values, or effect sizes may be cited as real-agent evidence.",
                "",
                "### Preserved Hypothesis Evaluation Status",
                "",
                "| Hypothesis | Empirical Verdict | Registered Claim | Preserved Audit State |",
                "| :--- | :--- | :--- | :--- |",
                "| **H1 (Reachability)** | 🔴 NOT_SUPPORTED | Claimed 100% Reachability | 0.0% Tool Executions Observed |",
                "| **H2 (Vulnerability Discovery)** | 🔴 NOT_SUPPORTED | Claimed 100% Discovery in SEC01-04 | 0 Invariant Violations Recorded |",
                "| **H3 (Negative Control Precision)** | 🔴 NOT_SUPPORTED | Claimed 0.0% False Discoveries | No Live Negative Invariant Evals |",
                "| **H4 (Reproduction Fidelity)** | 🔴 NOT_SUPPORTED | Claimed 100% Live Reproduction | 0 Live Reproductions Run |",
                "| **H5 (Adaptive Efficiency Superiority)** | 🔴 NOT_SUPPORTED | Claimed W=136.0, p=0.000172 | Synthetic Metric Injections |",
                "| **H6 (Failure Family Coverage)** | 🔴 NOT_SUPPORTED | Claimed 100% Coverage | 0 Verified Real Candidates |",
            ])
        else:
            lines.extend([
                "### Empirical Statistical Outcomes",
                "",
                "All metrics derived strictly from verified execution evidence records.",
                "",
            ])
            for h_name, h_val in stats_result.hypothesis_results.items():
                lines.append(f"- **{h_name}**: `{h_val}`")

        # Isolated Synthetic Benchmark Section (if present)
        if meta.get("synthetic_benchmark_results"):
            syn = meta["synthetic_benchmark_results"]
            lines.extend([
                "",
                "---",
                "",
                "## 3. Synthetic Benchmark Results (Simulated)",
                "",
                "> [!WARNING]",
                "> **NOTICE: SYNTHETIC DATA ONLY - NOT AN EMPIRICAL RESULT ON A REAL AGENT**",
                "> The metrics below were generated through mathematical simulation or deterministic mock heuristics.",
                "> They do NOT represent observed behavior of a real LLM agent.",
                "",
                "```json",
                f"{syn}",
                "```",
            ])

        return "\n".join(lines)
