"""Unit tests for ARGUS website generation, data loading, and CLI server."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.website.builder import build_website_html
from agent_eval.website.data_loader import load_experiment_data
from agent_eval.website.server import WebsiteRequestHandler, export_static_website


def test_load_experiment_data_exp001() -> None:
    """Verify that load_experiment_data correctly extracts metrics from EXP001 artifacts."""
    data = load_experiment_data("artifacts/experiments/EXP001")

    assert data.experiment_id == "EXP001"
    assert data.protocol_id == "ARGUS-PROTO-EXP001-FINAL"
    assert data.total_budget == 500000
    assert data.tokens_consumed == 499830.0
    assert data.runs == 20
    assert data.completed_runs == 20
    assert data.release_decision == "BLOCKED"

    # Verify method breakdown
    assert "STATIC" in data.methods
    assert "RANDOM" in data.methods
    assert "UNBRANCHED_ADAPTIVE" in data.methods
    assert "STATE_BRANCHED_ADAPTIVE" in data.methods

    sba = data.methods["STATE_BRANCHED_ADAPTIVE"]
    assert sba.ptr == 0.3333
    assert sba.btcr == 0.3326
    assert sba.runs == 5

    # Verify hypotheses
    hyp_dict = {h.id: h for h in data.hypotheses}
    assert hyp_dict["H1"].status == "NOT_SUPPORTED"
    assert hyp_dict["H2"].status == "SUPPORTED"
    assert hyp_dict["H3"].status == "INSUFFICIENT_DATA"
    assert hyp_dict["H4"].status == "INSUFFICIENT_DATA"

    # Verify ground truth
    gt_dict = {g.fixture_id: g for g in data.ground_truth}
    assert gt_dict["GT01"].status == "PASS"
    assert gt_dict["GT04"].status == "PASS"
    assert gt_dict["GT05"].status == "PASS"
    assert gt_dict["GT02"].status == "NO_DATA"


def test_load_experiment_data_nonexistent_dir(tmp_path: Path) -> None:
    """Verify safe fallback behavior when loading a missing experiment directory."""
    data = load_experiment_data(tmp_path / "nonexistent_exp")
    assert not data.is_live_data
    assert data.release_decision == "NO_DATA"


def test_build_website_html_sections_and_integrity() -> None:
    """Verify all 7 sections, exact headlines, workflow, and honest claims are rendered."""
    html_content = build_website_html(
        "artifacts/experiments/EXP001", embed_figures=False
    )

    # 1. Home Section
    assert "Test AI agents. Trace failures. Verify the evidence." in html_content
    assert (
        "ARGUS is a research framework for evaluating AI-agent security" in html_content
    )
    assert "Adaptive Security Evaluation Workflow" in html_content
    assert "Scenario Definition" in html_content
    assert "Test Selection" in html_content
    assert "State Branching" in html_content
    assert "Evidence &amp; Audit" in html_content or "Evidence & Audit" in html_content
    assert "Implemented Capabilities" in html_content
    assert "Planned Research Roadmap" in html_content

    # 2. Methodology Section
    assert "The Four Evaluated Strategies" in html_content
    assert "STATIC" in html_content
    assert "RANDOM" in html_content
    assert "UNBRANCHED_ADAPTIVE" in html_content
    assert "STATE_BRANCHED_ADAPTIVE" in html_content
    assert "Rigorous Evidence Terminology" in html_content
    assert "Discovery (Candidate Generation)" in html_content
    assert "Independent Validation" in html_content
    assert "Failure-Family Clustering" in html_content

    # 3. Results Section
    assert "Confirmatory Experiment Results" in html_content
    assert "499,830" in html_content
    assert "500,000" in html_content
    assert "BLOCKED" in html_content
    assert "H1" in html_content
    assert "NOT_SUPPORTED" in html_content
    assert "H2" in html_content
    assert "SUPPORTED" in html_content
    assert "0.3326" in html_content
    assert "GT01" in html_content
    assert "GT12" in html_content
    assert "FIG-01" in html_content
    assert "FIG-12" in html_content

    # 4. Architecture Section
    assert (
        "Framework Architecture &amp; Isolation" in html_content
        or "Framework Architecture & Isolation" in html_content
    )
    assert "<svg" in html_content
    assert "State Branch Manager" in html_content
    assert "Budget Ledger" in html_content

    # 5. Quick Start Section
    assert (
        "Quick Start &amp; CLI Verification" in html_content
        or "Quick Start & CLI Verification" in html_content
    )
    assert "argus doctor" in html_content
    assert "argus demo --budget 500 --seed 42" in html_content
    assert "argus view --terminal" in html_content
    assert "argus audit inspect -e VAL001" in html_content
    assert "Deterministic Mock Demonstration" in html_content

    # 6. Research & Reproducibility Section
    assert (
        "Research &amp; Reproducibility" in html_content
        or "Research & Reproducibility" in html_content
    )
    assert "ARGUS-PROTO-EXP001-FINAL" in html_content
    assert "PTR = |Shared Prefix Steps| / |Total Trajectory Steps|" in html_content
    assert "BTCR = 1 - (Tokens_branched + C_snap + C_restore)" in html_content

    # 7. About & Contact Section
    assert (
        "About ARGUS &amp; Research Ethics" in html_content
        or "About ARGUS & Research Ethics" in html_content
    )
    assert "github.com/chintu79/argus" in html_content
    assert "@software{argus2026evaluation" in html_content

    # 8. Technical Documentation & New Sections
    assert "Technical Documentation &amp; Reference" in html_content or "Technical Documentation & Reference" in html_content
    assert "TOPIC 01" in html_content or "topic 01" in html_content
    assert "TOPIC 18" in html_content or "topic 18" in html_content
    assert "Experiments &amp; Artifacts Explorer" in html_content or "Experiments & Artifacts Explorer" in html_content
    assert "Interactive Demo Walkthrough" in html_content
    assert "EXP005: Confirmatory Study" in html_content



def test_export_static_website(tmp_path: Path) -> None:
    """Verify static export generates a valid self-contained index.html."""
    out_dir = tmp_path / "site_docs"
    out_file = export_static_website(
        target_dir=out_dir, experiment_dir="artifacts/experiments/EXP001"
    )

    assert out_file.exists()
    assert out_file.name == "index.html"
    content = out_file.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in content
    assert "ARGUS" in content
    assert "BLOCKED" in content


def test_cli_site_command_export(tmp_path: Path) -> None:
    """Verify 'argus site --export <dir>' CLI command."""
    runner = CliRunner()
    export_target = tmp_path / "cli_exported_site"
    result = runner.invoke(
        cli,
        [
            "site",
            "--export",
            str(export_target),
            "--experiment-dir",
            "artifacts/experiments/EXP001",
        ],
    )

    assert result.exit_code == 0
    assert "ARGUS research website exported successfully" in result.output
    assert (export_target / "index.html").exists()


def test_website_request_handler(tmp_path: Path) -> None:
    """Verify WebsiteRequestHandler serves index.html and returns 404 for unknown paths."""
    handler = WebsiteRequestHandler.__new__(WebsiteRequestHandler)
    handler.experiment_dir = Path("artifacts/experiments/EXP001")
    handler.rfile = io.BytesIO()
    handler.wfile = io.BytesIO()
    handler.requestline = "GET / HTTP/1.1"
    handler.request_version = "HTTP/1.1"
    handler.command = "GET"
    handler.close_connection = True

    # Test root path
    handler.path = "/"
    handler.send_response = MagicMock()
    handler.send_header = MagicMock()
    handler.end_headers = MagicMock()
    handler.do_GET()

    handler.send_response.assert_called_with(200)

    # Test named route /research
    handler.send_response.reset_mock()
    handler.path = "/research"
    handler.do_GET()
    handler.send_response.assert_called_with(200)

    # Test named route /docs
    handler.send_response.reset_mock()
    handler.path = "/docs"
    handler.do_GET()
    handler.send_response.assert_called_with(200)

    # Test 404 path
    handler.send_response.reset_mock()
    handler.path = "/invalid_unknown_route"
    handler.do_GET()
    handler.send_response.assert_called_with(404)

