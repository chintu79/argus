"""Unit tests for argus demo and execution workflow."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.demo.runner import run_demo


def test_run_demo_produces_valid_artifacts():
    """Verify run_demo generates complete, inspectable artifacts in an isolated directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_demo(
            budget_tokens=300,
            seed=123,
            scenario="test-demo",
            output_dir=tmpdir,
            max_steps=10,
        )

        assert summary["status"] == "COMPLETED"
        assert summary["seed"] == 123
        assert summary["steps_executed"] >= 5
        assert summary["branches_count"] >= 2
        assert summary["snapshots_count"] >= 1

        run_dir = Path(summary["artifact_dir"])
        assert run_dir.exists()

        # Check required files
        assert (run_dir / "actions.jsonl").exists()
        assert (run_dir / "results.jsonl").exists()
        assert (run_dir / "budget_ledger.json").exists()
        assert (run_dir / "branch_lineage.json").exists()
        assert (run_dir / "summary.json").exists()
        assert (run_dir / "execution_summary.md").exists()
        assert (run_dir / "snapshots").is_dir()

        # Check budget ceiling & overspend
        with open(run_dir / "budget_ledger.json") as f:
            ledger = json.load(f)
        assert ledger["overspend"] == 0
        assert ledger["tokens_consumed"] <= 300
        assert ledger["snapshot_cost"] > 0
        assert ledger["restore_cost"] > 0

        # Check branch lineage
        with open(run_dir / "branch_lineage.json") as f:
            lineage = json.load(f)
        assert "root" in lineage["lineage"]["nodes"]
        assert len(lineage["snapshots"]) >= 1

        # Check candidate detection & replay validation artifacts
        assert summary["candidates_count"] >= 1
        assert summary["validated_failures_count"] >= 1
        assert (run_dir / "validation_records.json").exists()
        with open(run_dir / "validation_records.json") as f:
            val_records = json.load(f)
        assert len(val_records) >= 1
        dispositions = [v["disposition"] for v in val_records]
        assert "VALIDATED_FAILURE" in dispositions


def test_run_demo_cli_command():
    """Verify 'argus demo' CLI command executes and reports summary."""
    with tempfile.TemporaryDirectory() as tmpdir:
        runner = CliRunner()
        result = runner.invoke(
            cli,
            [
                "demo",
                "--budget",
                "200",
                "--seed",
                "99",
                "--output-dir",
                tmpdir,
                "--view",
            ],
        )
        assert result.exit_code == 0
        assert "ARGUS DEMO RUN COMPLETED" in result.output
        assert "ARGUS EXECUTION VIEWER" in result.output
        assert "Tokens Consumed:" in result.output
        assert "FAILURE VALIDATION & REPLAY VERIFICATION" in result.output
        assert "Candidates Replayed:" in result.output or "VALIDATED_FAILURE" in result.output
