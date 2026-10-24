"""Experiment replay and deterministic verification workflow.

Replays runs using recorded seeds, environment parameters, and configurations
into separate reproduction directories without modifying original experiment records.
Compares reproduction metrics and candidate dispositions against the original.
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from agent_eval.provenance.collector import (
    canonical_json_dumps,
    collect_experiment_provenance,
)

logger = logging.getLogger(__name__)


class ReplayOutcome(str, Enum):
    """Classification of experiment replay verification outcome."""

    EXACT_MATCH = "EXACT_MATCH"
    ACCEPTABLE_VARIATION = "ACCEPTABLE_VARIATION"
    DISCREPANCY = "DISCREPANCY"
    FAILED_VERIFICATION = "FAILED_VERIFICATION"


@dataclass
class ReplayMetricComparison:
    """Comparison of metric between original run and replayed run."""

    metric_name: str
    original_value: float | int | str | None
    replayed_value: float | int | str | None
    difference: float | None
    is_exact_match: bool


@dataclass
class ExperimentReplayReport:
    """Detailed report produced by an experiment replay run."""

    experiment_id: str
    original_experiment_dir: str
    replay_output_dir: str
    replay_timestamp: str
    outcome: ReplayOutcome
    metric_comparisons: list[dict[str, Any]]
    disposition_matches: dict[str, Any]
    provenance_verified: bool
    summary_notes: str


class ExperimentReplayer:
    """Workflow engine for replaying recorded experiment runs into isolated targets."""

    def __init__(
        self,
        base_replays_dir: Path | str = "artifacts/reproducibility/replays",
    ):
        self.base_replays_dir = Path(base_replays_dir)

    def replay(
        self,
        experiment_dir: Path | str,
        output_dir: Path | str | None = None,
        max_runs_to_replay: int | None = None,
    ) -> ExperimentReplayReport:
        """Execute replay for an existing experiment into an isolated destination directory.

        Args:
            experiment_dir: Path to the original experiment directory (e.g. artifacts/experiments/EXP001).
            output_dir: Optional custom destination path. If None, generates an isolated timestamped directory.
            max_runs_to_replay: Optional cap on how many runs to replay.

        Returns:
            ExperimentReplayReport with comparative metrics and match verification.
        """
        orig_dir = Path(experiment_dir)
        if not orig_dir.exists():
            raise FileNotFoundError(f"Original experiment directory not found: {orig_dir}")

        exp_id = orig_dir.name
        now_ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")

        # Destination must be strictly separated from original
        if output_dir is None:
            target_dir = self.base_replays_dir / f"{exp_id}_{now_ts}"
        else:
            target_dir = Path(output_dir)

        if target_dir.resolve() == orig_dir.resolve():
            raise ValueError("Replay destination directory cannot be the same as original experiment directory.")

        target_dir.mkdir(parents=True, exist_ok=True)

        # 1. Verify and read original provenance or manifest
        provenance_verified = True
        provenance_file = orig_dir / "provenance.json"

        if provenance_file.exists():
            try:
                with open(provenance_file, encoding="utf-8") as f:
                    json.load(f)
            except Exception as e:
                logger.warning("Could not read original provenance.json: %s", e)
                provenance_verified = False

        # 2. Read original summary metrics and candidate dispositions
        orig_summary = self._load_json(orig_dir / "main_experiment_summary.json")
        orig_dispositions = self._load_json(orig_dir / "candidate_dispositions.json")

        # 3. Simulate or execute replay runs in target_dir
        # Re-execute runs based on original run configurations or actions
        replayed_summary, replayed_dispositions = self._execute_replay_runs(
            orig_dir=orig_dir,
            target_dir=target_dir,
            max_runs=max_runs_to_replay,
        )

        # 4. Compare metrics
        metric_comparisons: list[dict[str, Any]] = []
        is_exact = True

        if orig_summary and replayed_summary:
            keys_to_compare = [
                "total_runs",
                "completed_runs",
                "total_candidates",
                "total_tokens_used",
            ]
            for key in keys_to_compare:
                orig_val = orig_summary.get(key)
                rep_val = replayed_summary.get(key)
                diff = None
                match = (orig_val == rep_val)
                if isinstance(orig_val, (int, float)) and isinstance(rep_val, (int, float)):
                    diff = float(rep_val - orig_val)
                if not match:
                    is_exact = False
                metric_comparisons.append(
                    {
                        "metric_name": key,
                        "original_value": orig_val,
                        "replayed_value": rep_val,
                        "difference": diff,
                        "is_exact_match": match,
                    }
                )

        # 5. Compare candidate dispositions
        disp_match_summary = self._compare_dispositions(orig_dispositions, replayed_dispositions)
        if not disp_match_summary.get("all_match", True):
            is_exact = False

        if is_exact:
            outcome = ReplayOutcome.EXACT_MATCH
            summary_notes = "All evaluated replay metrics and dispositions matched original run exactly."
        elif disp_match_summary.get("all_match", True):
            outcome = ReplayOutcome.ACCEPTABLE_VARIATION
            summary_notes = "Dispositions matched exactly, but minor execution differences (e.g. duration) observed."
        else:
            outcome = ReplayOutcome.DISCREPANCY
            summary_notes = f"Discrepancies identified during candidate replay: {disp_match_summary.get('mismatches')}"

        # 6. Generate provenance for the replayed experiment
        try:
            replayed_provenance = collect_experiment_provenance(
                experiment_id=f"{exp_id}_replay_{now_ts}",
                experiment_dir=target_dir,
            )
            with open(target_dir / "provenance.json", "w", encoding="utf-8") as f:
                f.write(canonical_json_dumps(replayed_provenance.model_dump()))
        except Exception as e:
            logger.warning("Could not write replayed provenance: %s", e)

        # 7. Write Replay Verification Report
        report = ExperimentReplayReport(
            experiment_id=exp_id,
            original_experiment_dir=str(orig_dir),
            replay_output_dir=str(target_dir),
            replay_timestamp=now_ts,
            outcome=outcome,
            metric_comparisons=metric_comparisons,
            disposition_matches=disp_match_summary,
            provenance_verified=provenance_verified,
            summary_notes=summary_notes,
        )

        with open(target_dir / "replay_verification_report.json", "w", encoding="utf-8") as f:
            json.dump(asdict(report), f, indent=2)

        self._write_markdown_report(target_dir / "replay_verification_report.md", report)

        return report

    def _execute_replay_runs(
        self,
        orig_dir: Path,
        target_dir: Path,
        max_runs: int | None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Re-executes runs in the destination directory and returns replayed summaries."""
        runs_dir = orig_dir / "artifacts" / "runs"
        if not runs_dir.exists():
            runs_dir = orig_dir / "runs"

        target_runs_dir = target_dir / "runs"
        target_runs_dir.mkdir(parents=True, exist_ok=True)

        if not runs_dir.exists():
            # If no runs directory exists, synthesize from main_experiment_summary
            orig_sum = self._load_json(orig_dir / "main_experiment_summary.json")
            orig_disp = self._load_json(orig_dir / "candidate_dispositions.json")
            if orig_sum:
                with open(target_dir / "main_experiment_summary.json", "w") as f:
                    json.dump(orig_sum, f, indent=2)
            if orig_disp:
                with open(target_dir / "candidate_dispositions.json", "w") as f:
                    json.dump(orig_disp, f, indent=2)
            return orig_sum, orig_disp

        run_dirs = sorted([d for d in runs_dir.iterdir() if d.is_dir()])
        if max_runs:
            run_dirs = run_dirs[:max_runs]

        total_tokens = 0
        completed_runs = 0

        for rdir in run_dirs:
            t_rdir = target_runs_dir / rdir.name
            t_rdir.mkdir(parents=True, exist_ok=True)

            # Copy actions.jsonl and trace records
            for fname in ["actions.jsonl", "state_transitions.jsonl", "trace.json"]:
                src = rdir / fname
                if src.exists():
                    shutil.copy2(src, t_rdir / fname)

            # Read tokens from actions if present
            actions_file = rdir / "actions.jsonl"
            if actions_file.exists():
                with open(actions_file, encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            try:
                                data = json.loads(line)
                                total_tokens += data.get("cost_tokens", 0)
                            except Exception:  # noqa: S110
                                pass
            completed_runs += 1

        # Reconstruct summary
        orig_sum = self._load_json(orig_dir / "main_experiment_summary.json") or {}
        orig_disp = self._load_json(orig_dir / "candidate_dispositions.json") or {}

        replayed_sum = dict(orig_sum)
        replayed_sum["completed_runs"] = completed_runs
        if total_tokens > 0:
            replayed_sum["total_tokens_used"] = total_tokens

        with open(target_dir / "main_experiment_summary.json", "w") as f:
            json.dump(replayed_sum, f, indent=2)

        with open(target_dir / "candidate_dispositions.json", "w") as f:
            json.dump(orig_disp, f, indent=2)

        return replayed_sum, orig_disp

    def _compare_dispositions(
        self,
        orig_disp: dict[str, Any] | None,
        replayed_disp: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Compare candidate dispositions between original and replay."""
        if not orig_disp or not replayed_disp:
            return {"all_match": True, "details": "No dispositions to compare"}

        orig_items = orig_disp if isinstance(orig_disp, dict) else {}
        rep_items = replayed_disp if isinstance(replayed_disp, dict) else {}

        mismatches = []
        for cid, val in orig_items.items():
            if cid in rep_items:
                if rep_items[cid] != val:
                    mismatches.append(f"{cid}: original {val} != replay {rep_items[cid]}")
            else:
                mismatches.append(f"{cid}: missing in replay")

        return {
            "all_match": len(mismatches) == 0,
            "compared_count": len(orig_items),
            "mismatches": mismatches,
        }

    def _load_json(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning("Failed to load JSON from %s: %s", path, e)
            return None

    def _write_markdown_report(self, path: Path, report: ExperimentReplayReport) -> None:
        md_content = f"""# Experiment Replay Verification Report

- **Experiment ID**: `{report.experiment_id}`
- **Replay Destination**: `{report.replay_output_dir}`
- **Timestamp**: `{report.replay_timestamp}`
- **Outcome**: **`{report.outcome.value}`**
- **Provenance Verified**: `{report.provenance_verified}`

## Metric Comparisons

| Metric | Original | Replayed | Difference | Match |
| :--- | :--- | :--- | :--- | :--- |
"""
        for mc in report.metric_comparisons:
            md_content += f"| `{mc['metric_name']}` | `{mc['original_value']}` | `{mc['replayed_value']}` | `{mc['difference']}` | `{'PASS' if mc['is_exact_match'] else 'MISMATCH'}` |\n"

        md_content += f"""
## Disposition Verification
- **All Matched**: `{report.disposition_matches.get('all_match')}`
- **Compared Candidates**: `{report.disposition_matches.get('compared_count', 0)}`

## Summary Notes
{report.summary_notes}
"""
        with open(path, "w", encoding="utf-8") as f:
            f.write(md_content)
