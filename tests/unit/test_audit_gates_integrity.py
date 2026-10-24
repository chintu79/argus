"""Unit tests for research audit gates and release decision integrity.

Verifies that:
1. Missing ground truth or failing fixtures blocks release (never silent PASS).
2. Missing or erroneous statistical analysis blocks release.
3. Unverified claims or absent live-evidence blocks release.
4. CLI inspect truthfully reports status breakdowns and blocks release on incomplete experiments.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from agent_eval.audit.audit import run_full_audit
from agent_eval.audit.cli.commands import inspect


def test_missing_ground_truth_blocks_release():
    """Verify that empty or missing ground-truth data blocks release decision."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_MOCK"
        exp_dir.mkdir(parents=True)
        analysis_dir = exp_dir / "analysis"
        analysis_dir.mkdir(parents=True)

        # Run audit on empty experiment directory
        result = run_full_audit(
            experiment_id="EXP_MOCK",
            analysis_dir=str(analysis_dir),
            experiment_dir=str(exp_dir),
            config_path=str(exp_dir / "config.json"),
        )

        assert result["release_decision"] == "BLOCKED"
        assert len(result["blocking_issues"]) > 0
        # Ground truth should have failed or reported missing fixtures
        gt_status = result["component_status"].get("ground_truth", {})
        assert gt_status.get("passed", 0) == 0


def test_missing_statistical_analysis_blocks_release():
    """Verify that a missing or invalid analysis directory produces blocking status."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_MOCK"
        exp_dir.mkdir(parents=True)
        # Non-existent analysis directory
        non_existent_analysis = str(exp_dir / "non_existent_analysis")

        result = run_full_audit(
            experiment_id="EXP_MOCK",
            analysis_dir=non_existent_analysis,
            experiment_dir=str(exp_dir),
            config_path=str(exp_dir / "config.json"),
        )

        assert result["release_decision"] == "BLOCKED"
        stat_audit = result.get("statistical_audit", {})
        assert stat_audit.get("pass") is not True or "error" in stat_audit
        assert any(
            "Statistical audit failed" in issue or "error" in issue
            for issue in result["blocking_issues"]
        )


def test_claims_audit_without_verified_evidence_blocks_release():
    """Verify that claims audit without verified empirical claims blocks release."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_MOCK"
        exp_dir.mkdir(parents=True)
        analysis_dir = exp_dir / "analysis"
        analysis_dir.mkdir(parents=True)

        result = run_full_audit(
            experiment_id="EXP_MOCK",
            analysis_dir=str(analysis_dir),
            experiment_dir=str(exp_dir),
            config_path=str(exp_dir / "config.json"),
        )

        assert result["release_decision"] == "BLOCKED"
        assert any("Claims audit" in issue for issue in result["blocking_issues"])


def test_cli_inspect_truthful_output_and_blocking_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that 'argus audit inspect' CLI command accurately outputs blocking status."""
    monkeypatch.chdir(tmp_path)
    exp_id = "TEST_CLI"
    runner = CliRunner()
    cwd_exp = tmp_path / "artifacts" / "experiments" / exp_id
    cwd_exp.mkdir(parents=True)
    (cwd_exp / "summary.json").write_text(json.dumps({"experiment_id": exp_id}))

    cli_result = runner.invoke(inspect, ["-e", exp_id])
    assert cli_result.exit_code == 0
    assert "Release decision: BLOCKED" in cli_result.output
    assert "No analysis directory found" in cli_result.output
