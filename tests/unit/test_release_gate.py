"""Tests for audit release gate blocking semantics."""

import tempfile

from agent_eval.audit.audit import run_full_audit
from agent_eval.audit.claims import run_claims_audit
from agent_eval.audit.visual_audit import run_visual_audit


def test_empty_claims_ledger_blocks_release():
    with tempfile.TemporaryDirectory() as tmpdir:
        res = run_claims_audit(tmpdir, tmpdir)
        assert res["release_decision"] == "BLOCKED"
        assert any("No verified claims" in b for b in res["blocking_issues"])


def test_visual_audit_missing_figures_fails():
    with tempfile.TemporaryDirectory() as tmpdir:
        res = run_visual_audit(tmpdir)
        assert res["pass"] is False
        assert len(res["missing_figures"]) == 12


def test_run_full_audit_blocks_on_incomplete_experiment():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Empty experiment directory must be BLOCKED
        res = run_full_audit(
            experiment_id="TEST001",
            analysis_dir=tmpdir,
            experiment_dir=tmpdir,
            config_path=f"{tmpdir}/config.json",
        )
        assert res["release_decision"] == "BLOCKED"
        assert len(res["blocking_issues"]) > 0
        assert res["failed_checks"] > 0
