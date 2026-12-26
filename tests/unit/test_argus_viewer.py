"""Unit tests for ARGUS terminal viewer and HTML generator."""

from __future__ import annotations

import tempfile
from pathlib import Path

from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.demo.runner import run_demo
from agent_eval.viewer.server import generate_html_report
from agent_eval.viewer.terminal import load_run_artifacts, render_terminal_summary


def test_viewer_load_artifacts_and_render_summary():
    """Verify viewer can parse run directory and render terminal output."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_demo(
            budget_tokens=250,
            seed=42,
            output_dir=tmpdir,
            max_steps=8,
        )
        run_dir = summary["artifact_dir"]

        data = load_run_artifacts(run_dir)
        assert len(data["actions"]) > 0
        assert len(data["results"]) > 0
        assert "configured_budget" in data["budget_ledger"]

        term_output = render_terminal_summary(run_dir)
        assert "ARGUS EXECUTION VIEWER" in term_output
        assert "Planned Budget:" in term_output
        assert "STATE BRANCHING & ISOLATION LINEAGE" in term_output
        assert "ACTION-BY-ACTION EXECUTION TRACE" in term_output
        assert "RESEARCH INTEGRITY & METHODOLOGICAL NOTICE" in term_output


def test_viewer_generate_html_report():
    """Verify HTML generation contains core sections and safe escaping."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_demo(
            budget_tokens=250,
            seed=42,
            output_dir=tmpdir,
            max_steps=8,
        )
        run_dir = summary["artifact_dir"]

        html = generate_html_report(run_dir)
        assert "<!DOCTYPE html>" in html
        assert "ARGUS Run Viewer" in html
        assert "Token Budget Usage" in html
        assert "State Branching &amp; Isolation Tree" in html
        assert "Action-by-Action Execution Trace" in html
        assert "Failure Validation &amp; Independent Replay" in html
        assert "Methodological Boundary Notice" in html


def test_viewer_cli_commands(monkeypatch):
    """Verify 'argus view' CLI command in terminal and HTML export modes."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("ARGUS_ARTIFACT_ROOT", tmpdir)
        summary = run_demo(
            budget_tokens=200,
            seed=7,
            output_dir=tmpdir,
            max_steps=6,
        )
        run_dir = summary["artifact_dir"]

        runner = CliRunner()

        # Terminal inspection
        term_res = runner.invoke(cli, ["view", "--run-dir", run_dir, "--terminal"])
        assert term_res.exit_code == 0
        assert "ARGUS EXECUTION VIEWER" in term_res.output

        # HTML export
        export_path = Path(tmpdir) / "exported_report.html"
        html_res = runner.invoke(
            cli,
            ["view", "--run-dir", run_dir, "--export-html", str(export_path)],
        )
        assert html_res.exit_code == 0
        assert export_path.exists()
        assert export_path.stat().st_size > 1000


def test_viewer_server_functions_and_alias():
    """Verify run_viewer_server and start_viewer_server alias exist and handle HTTP requests."""
    import socket
    import threading
    import urllib.request
    from http.server import HTTPServer

    from agent_eval.viewer.server import (
        ViewerHTTPHandler,
        run_viewer_server,
        start_viewer_server,
    )

    assert start_viewer_server == run_viewer_server

    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_demo(budget_tokens=100, seed=1, output_dir=tmpdir, max_steps=2)
        ViewerHTTPHandler.target_dir = Path(summary["artifact_dir"])

        # Find free port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("", 0))
            free_port = s.getsockname()[1]

        httpd = HTTPServer(("127.0.0.1", free_port), ViewerHTTPHandler)
        thread = threading.Thread(target=httpd.serve_forever)
        thread.daemon = True
        thread.start()

        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}") as response:
                assert response.status == 200
                html = response.read().decode("utf-8")
                assert "ARGUS Run Viewer" in html
        finally:
            httpd.shutdown()
            httpd.server_close()
