"""Unit tests for ARGUS F6.18 Experiment Readiness Gate."""

from __future__ import annotations

from agent_eval.integrity.readiness_gate import (
    CheckStatus,
    ExperimentReadinessGate,
    ReadinessReport,
    ReadinessStatus,
)


def test_readiness_gate_evaluates_successfully():
    """Readiness gate evaluates current platform as READY with execution disabled."""
    report = ExperimentReadinessGate.evaluate()
    assert isinstance(report, ReadinessReport)
    assert report.milestone == "F6.18"
    assert report.readiness == ReadinessStatus.READY
    assert report.experiment_execution_allowed is False
    assert report.preregistration_fingerprint is not None
    assert report.readiness_fingerprint is not None
    assert len(report.readiness_fingerprint) == 64
    assert len(report.reasons) == 0


def test_readiness_gate_fails_closed_on_missing_preregistration(tmp_path):
    """Missing preregistration file fails closed."""
    fake_path = tmp_path / "nonexistent_prereg.json"
    report = ExperimentReadinessGate.evaluate(preregistration_path=fake_path)
    assert report.readiness == ReadinessStatus.NOT_READY
    assert report.experiment_execution_allowed is False
    assert report.checks["preregistration"] == CheckStatus.FAIL
    assert any("PREREGISTRATION_CONFIG_MISSING" in r for r in report.reasons)


def test_readiness_gate_fails_closed_on_corrupted_preregistration(tmp_path):
    """Corrupted preregistration JSON fails closed."""
    corrupted_path = tmp_path / "corrupted_prereg.json"
    corrupted_path.write_text("{malformed_json: true", encoding="utf-8")
    report = ExperimentReadinessGate.evaluate(preregistration_path=corrupted_path)
    assert report.readiness == ReadinessStatus.NOT_READY
    assert report.checks["preregistration"] == CheckStatus.FAIL
    assert any("PREREGISTRATION_INVALID_JSON" in r for r in report.reasons)


def test_readiness_gate_fails_on_live_connection_prohibition():
    """Live connection requirement cannot pass during F6.18."""
    report = ExperimentReadinessGate.evaluate(require_live_connection=True)
    assert report.readiness == ReadinessStatus.NOT_READY
    assert report.experiment_execution_allowed is False
    assert report.checks["agent_qualification"] == CheckStatus.FAIL
    assert report.checks["scenario_reachability"] == CheckStatus.FAIL
    assert any("LIVE_CONNECTION_REQUIRED_BUT_PROHIBITED_IN_F618" in r for r in report.reasons)


def test_readiness_fingerprint_is_deterministic():
    """Readiness report fingerprint is strictly reproducible."""
    report1 = ExperimentReadinessGate.evaluate()
    report2 = ExperimentReadinessGate.evaluate()
    assert report1.readiness_fingerprint == report2.readiness_fingerprint
    assert report1.preregistration_fingerprint == report2.preregistration_fingerprint
