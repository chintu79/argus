"""Unit tests for ARGUS external pilot evaluation and reproducibility suite."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.pilot.protocol import PILOT_TASKS, create_default_protocol
from agent_eval.pilot.runner import run_external_pilot


def test_pilot_protocol_creation_and_serialization(tmp_path: Path) -> None:
    """Verify default pilot protocol structure, reviewer profiles, and JSON serialization."""
    proto = create_default_protocol()
    assert proto.protocol_version == "1.0"
    assert proto.target_experiment_id == "EXP001"
    assert len(proto.tasks) == len(PILOT_TASKS)
    assert len(proto.reviewers) == 3

    # Check reviewer profiles
    roles = [r.role for r in proto.reviewers]
    assert "Systems & Reproducibility Evaluator" in roles
    assert "AI Security & Invariant Evaluator" in roles
    assert "External Academic Technical Reviewer" in roles

    # Check save and load
    proto_file = tmp_path / "protocol_test.json"
    proto.save(proto_file)
    assert proto_file.exists()

    loaded = json.loads(proto_file.read_text(encoding="utf-8"))
    assert loaded["git_commit"] == proto.git_commit
    assert loaded["software_version"] == "0.1.0-alpha"


def test_pilot_runner_generates_all_six_artifacts(tmp_path: Path) -> None:
    """Verify that run_external_pilot generates all 6 required Milestone 8 deliverables."""
    out_dir = tmp_path / "pilot_artifacts"
    results = run_external_pilot(output_dir=out_dir)

    assert (out_dir / "external_pilot_protocol.json").exists()
    assert (out_dir / "external_pilot_results.json").exists()
    assert (out_dir / "reviewer_task_records.jsonl").exists()
    assert (out_dir / "reproducibility_comparison.json").exists()
    assert (out_dir / "issues_and_remediation.md").exists()
    assert (out_dir / "external_pilot_report.md").exists()

    # Check results summary
    assert results["tasks_summary"]["total_attempted"] == 5
    assert results["tasks_summary"]["completed_successfully"] == 5
    assert results["reproducibility"]["identical_reproduction"] is True
    assert (
        results["final_milestone_status"]
        == "BLOCKED: external evaluation not conducted"
    )


def test_reproducibility_exact_match(tmp_path: Path) -> None:
    """Verify that reproducibility_comparison.json records zero discrepancy across all primary metrics."""
    out_dir = tmp_path / "repro_test"
    run_external_pilot(output_dir=out_dir)

    repro_file = out_dir / "reproducibility_comparison.json"
    assert repro_file.exists()
    data = json.loads(repro_file.read_text(encoding="utf-8"))

    comp = data["comparison"]
    assert comp["tokens_consumed"]["match"] is True
    assert comp["tokens_consumed"]["absolute_diff"] == 0.0
    assert comp["completed_runs"]["match"] is True
    assert comp["prefix_token_ratio_ptr"]["match"] is True
    assert comp["prefix_token_ratio_ptr"]["absolute_diff"] < 0.0001
    assert comp["branching_cost_reduction_btcr"]["match"] is True
    assert comp["branching_cost_reduction_btcr"]["absolute_diff"] < 0.0001
    assert comp["hypothesis_H1_status"]["match"] is True
    assert comp["hypothesis_H2_status"]["match"] is True
    assert comp["release_decision"]["match"] is True
    assert data["all_metrics_reproduced_identically"] is True


def test_external_pilot_cli_command(tmp_path: Path) -> None:
    """Verify 'argus pilot run --output-dir <dir>' CLI command execution."""
    runner = CliRunner()
    cli_out = tmp_path / "cli_pilot_out"
    result = runner.invoke(cli, ["pilot", "run", "--output-dir", str(cli_out)])

    assert result.exit_code == 0
    assert "EXTERNAL PILOT EVALUATION COMPLETE" in result.output
    assert "EXACT MATCH (0.0 diff)" in result.output
    assert "BLOCKED: external evaluation not conducted" in result.output
    assert (cli_out / "external_pilot_report.md").exists()
