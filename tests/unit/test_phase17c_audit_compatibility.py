"""Unit and regression tests for Phase 17C: Audit Schema Compatibility and Static Quality.

Verifies:
- Explicit schema detection for EXP001 (LEGACY_CSV_V1), EXP002 (FOLLOWUP_JSON_V2),
  EXP003 (REAL_AGENT_JSON_V3), and EXP004 (REPLICATION_JSON_V4).
- Numerical consistency verification on cost ledgers and statistical findings.
- Distinguishing missing data, malformed artifacts, and incomplete runs.
- Prohibition of inferring PASS from missing analysis directories or empty metrics.
- Actionable error reporting on malformed or unsupported artifact layouts.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from agent_eval.audit.cli.commands import inspect
from agent_eval.audit.schemas import (
    ArtifactSchemaType,
    ExperimentStatus,
    detect_experiment_schema,
)
from agent_eval.audit.statistical_audit import run_statistical_audit


class TestAuditSchemaCompatibility:
    """Test suite for Phase 17C audit compatibility and schema detection."""

    def test_schema_detection_exp001_legacy_csv(self):
        """EXP001 is detected as LEGACY_CSV_V1 and passes structural validation."""
        exp_dir = Path("artifacts/experiments/EXP001")
        if not exp_dir.exists():
            pytest.skip("EXP001 not present")

        result = detect_experiment_schema(exp_dir)
        assert result.schema_type == ArtifactSchemaType.LEGACY_CSV_V1
        assert result.schema_version == "v1.0-csv"
        assert result.is_valid is True
        assert result.status == ExperimentStatus.PASSED
        assert len(result.missing_files) == 0
        assert result.metrics["total_runs"] == 20

    def test_schema_detection_exp002_followup_json(self):
        """EXP002 is detected as STRUCTURED_FOLLOWUP_JSON_V2 and passes validation."""
        exp_dir = Path("artifacts/experiments/EXP002")
        if not exp_dir.exists():
            pytest.skip("EXP002 not present")

        result = detect_experiment_schema(exp_dir)
        assert result.schema_type == ArtifactSchemaType.FOLLOWUP_JSON_V2
        assert result.schema_version == "v2.0-followup-json"
        assert result.is_valid is True
        assert result.status == ExperimentStatus.PASSED
        assert result.metrics["configured_budget"] == 100000
        assert result.metrics["total_cost"] == 99970.0
        assert result.metrics["discrepancy"] <= 0.0

    def test_schema_detection_exp003_real_agent_json(self):
        """EXP003 is detected as STRUCTURED_REAL_AGENT_JSON_V3 and passes validation."""
        exp_dir = Path("artifacts/experiments/EXP003")
        if not exp_dir.exists():
            pytest.skip("EXP003 not present")

        result = detect_experiment_schema(exp_dir)
        assert result.schema_type == ArtifactSchemaType.REAL_AGENT_JSON_V3
        assert result.schema_version == "v3.0-real-agent-json"
        assert result.is_valid is True
        assert result.status == ExperimentStatus.PASSED
        assert result.metrics["configured_budget"] == 20000
        assert result.metrics["total_cost"] == 20000.0
        assert result.metrics["discrepancy"] == 0.0

    def test_schema_detection_exp004_replication_json(self):
        """EXP004 is detected as STRUCTURED_REPLICATION_JSON_V4 and passes validation."""
        exp_dir = Path("artifacts/experiments/EXP004")
        if not exp_dir.exists():
            pytest.skip("EXP004 not present")

        result = detect_experiment_schema(exp_dir)
        assert result.schema_type == ArtifactSchemaType.REPLICATION_JSON_V4
        assert result.schema_version == "v4.0-replication-json"
        assert result.is_valid is True
        assert result.status == ExperimentStatus.PASSED
        assert result.metrics["configured_budget"] == 20000
        assert result.metrics["total_cost"] == 20000.0

    def test_missing_directory_fails_with_actionable_error(self, tmp_path: Path):
        """Non-existent experiment directory returns MISSING_DATA status with clear message."""
        non_existent = tmp_path / "artifacts" / "experiments" / "NON_EXISTENT_EXP"
        result = detect_experiment_schema(non_existent)
        assert result.is_valid is False
        assert result.status == ExperimentStatus.MISSING_DATA
        assert "not found" in result.details

    def test_malformed_json_ledger_fails_validation(self, tmp_path: Path):
        """Malformed JSON ledger is correctly detected with MALFORMED status."""
        exp_dir = tmp_path / "EXP_MALFORMED"
        exp_dir.mkdir(parents=True)
        # Create unparseable JSON file
        (exp_dir / "real_agent_cost_ledger.json").write_text("{ unparseable json content }")
        (exp_dir / "real_agent_results.json").write_text(json.dumps({"hypotheses": {}}))
        (exp_dir / "holdout_transfer_results.json").write_text(json.dumps({}))

        result = detect_experiment_schema(exp_dir)
        assert result.is_valid is False
        assert result.status == ExperimentStatus.MALFORMED
        assert any("Malformed" in err for err in result.validation_errors)

    def test_missing_analysis_dir_never_infers_pass_in_statistical_audit(self, tmp_path: Path):
        """Statistical audit strictly returns pass=False and MISSING_DATA when analysis directory is missing."""
        missing_dir = tmp_path / "nonexistent_analysis"
        stat_result = run_statistical_audit(str(missing_dir))
        assert stat_result["pass"] is False
        assert stat_result.get("status") == "MISSING_DATA"
        assert "No analysis directory found" in stat_result.get("error", "")

    def test_empty_analysis_dir_never_infers_pass_in_statistical_audit(self, tmp_path: Path):
        """Statistical audit strictly returns pass=False when analysis directory has no hypotheses."""
        empty_dir = tmp_path / "empty_analysis"
        empty_dir.mkdir()
        stat_result = run_statistical_audit(str(empty_dir))
        assert stat_result["pass"] is False
        assert "No statistical hypothesis findings found" in stat_result.get("error", "")

    def test_cli_inspect_exp001_exp002_exp003(self):
        """Audit inspect CLI command successfully executes across EXP001, EXP002, and EXP003."""
        runner = CliRunner()
        for exp in ["EXP001", "EXP002", "EXP003"]:
            cli_res = runner.invoke(inspect, ["-e", exp])
            assert cli_res.exit_code == 0
            assert f"Experiment: {exp}" in cli_res.output
            assert "Artifact schema:" in cli_res.output
            assert "Budget audit:" in cli_res.output
            assert "Pass: True" in cli_res.output

    def test_cli_inspect_missing_experiment_fails(self):
        """Audit inspect CLI command on missing experiment reports error and exits code 1."""
        runner = CliRunner()
        cli_res = runner.invoke(inspect, ["-e", "NON_EXISTENT_EXP_123"])
        assert cli_res.exit_code != 0
        assert "Experiment directory not found" in cli_res.output
