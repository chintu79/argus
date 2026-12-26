"""Unit tests for the ARGUS Judge Demonstration Console and testing agent frontend."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.viewer.judge_console import generate_judge_console_html
from agent_eval.website.server import WebsiteRequestHandler, export_static_website


def test_generate_judge_console_html_structure_and_components() -> None:
    """Verify that the generated judge console HTML contains all required testing agent views."""
    html_content = generate_judge_console_html()

    # Brand and Header
    assert "ARGUS Testing Agent" in html_content
    assert "Judge Console" in html_content
    assert "Executive Handout" in html_content
    assert "theme-toggle" in html_content

    # Interactive Stepper & Controls
    assert "Run Evaluation" in html_content
    assert "Step Next" in html_content
    assert "Reset" in html_content
    assert "Target AI Agent" in html_content
    assert "DeterministicMockAgent" in html_content
    assert "STATE_BRANCHED_ADAPTIVE" in html_content

    # SVG State Branching Tree
    assert 'id="branch-svg"' in html_content
    assert 'id="node-root"' in html_content
    assert 'id="node-snap"' in html_content
    assert 'id="node-b1"' in html_content
    assert 'id="node-b2"' in html_content
    assert "State-Branching Lineage" in html_content

    # Authoritative Budget Ledger
    assert "Authoritative Budget Ledger" in html_content
    assert "zero overspend" in html_content
    assert "budget-progress-fill" in html_content
    assert "Tokens Consumed:" in html_content
    assert "Hard Ceiling:" in html_content

    # Replay Verification Matrix
    assert "Independent Oracle Replay" in html_content
    assert "Seeds 101 to 103" in html_content
    assert "Candidate ID" in html_content
    assert "replay-tbody" in html_content

    # Scorecard KPIs
    assert "Validated Failure Families (VFF)" in html_content
    assert "Branching Cost Reduction (BTCR)" in html_content
    assert "Prefix Transfer Ratio (PTR)" in html_content
    assert "Budget Overspend" in html_content

    # Script & Simulation Engine
    assert "DEMO_STEPS" in html_content
    assert "stepEvaluation" in html_content
    assert "runFullEvaluation" in html_content
    assert "resetEvaluation" in html_content
    assert "toggleTheme" in html_content


def test_cli_judge_export(tmp_path: Path) -> None:
    """Verify 'argus judge --export <path>' exports a valid self-contained HTML file."""
    runner = CliRunner()
    export_target = tmp_path / "exported_judge.html"
    result = runner.invoke(
        cli,
        [
            "judge",
            "--export",
            str(export_target),
        ],
    )

    assert result.exit_code == 0
    assert "ARGUS judge demonstration console exported to:" in result.output
    assert export_target.exists()
    content = export_target.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in content
    assert "ARGUS Testing Agent" in content
    assert "Judge Console" in content


def test_cli_view_export_judge(tmp_path: Path) -> None:
    """Verify 'argus view --export-judge <path>' option."""
    runner = CliRunner()
    export_target = tmp_path / "view_exported_judge.html"
    result = runner.invoke(
        cli,
        [
            "view",
            "--export-judge",
            str(export_target),
        ],
    )

    assert result.exit_code == 0
    assert "Interactive judge console exported successfully to:" in result.output
    assert export_target.exists()
    content = export_target.read_text(encoding="utf-8")
    assert "ARGUS Testing Agent" in content


def test_website_server_judge_and_handout_routes(tmp_path: Path) -> None:
    """Verify WebsiteRequestHandler serves /judge and /handout routes."""
    handler = WebsiteRequestHandler.__new__(WebsiteRequestHandler)
    handler.experiment_dir = Path("artifacts/experiments/EXP001")
    handler.rfile = io.BytesIO()
    handler.wfile = io.BytesIO()
    handler.requestline = "GET /judge HTTP/1.1"
    handler.request_version = "HTTP/1.1"
    handler.command = "GET"
    handler.close_connection = True

    # Test /judge route
    handler.path = "/judge"
    handler.send_response = MagicMock()
    handler.send_header = MagicMock()
    handler.end_headers = MagicMock()
    handler.do_GET()

    handler.send_response.assert_called_with(200)

    # Test /testing-agent route
    handler.send_response.reset_mock()
    handler.path = "/testing-agent"
    handler.do_GET()
    handler.send_response.assert_called_with(200)

    # Test /handout route
    handler.send_response.reset_mock()
    handler.path = "/handout"
    handler.do_GET()
    handler.send_response.assert_called_with(200)


def test_export_static_website_includes_judge_html(tmp_path: Path) -> None:
    """Verify export_static_website generates both index.html and judge.html."""
    out_dir = tmp_path / "static_docs"
    export_static_website(target_dir=out_dir, experiment_dir="artifacts/experiments/EXP001")

    assert (out_dir / "index.html").exists()
    assert (out_dir / "judge.html").exists()

    judge_content = (out_dir / "judge.html").read_text(encoding="utf-8")
    assert "ARGUS Testing Agent" in judge_content
    assert "Judge Console" in judge_content
