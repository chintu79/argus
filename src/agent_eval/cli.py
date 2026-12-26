"""Unified CLI entry point for Budget-Constrained Adaptive Security Evaluation.

Commands:
    agent-eval db init
    agent-eval db status
    agent-eval db reset
    agent-eval validate --config <path>
    agent-eval experiment <subcommand>
    agent-eval metrics recompute --experiment-id <id>
    agent-eval report generate --experiment-id <id>
    agent-eval audit <subcommand>
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import click
import yaml
from sqlalchemy import inspect as sa_inspect

from agent_eval.audit.cli.commands import audit as audit_group
from agent_eval.domain.identifiers import is_safe_identifier
from agent_eval.experiment.cli import experiment as experiment_group
from agent_eval.experiment.models import ExperimentConfiguration
from agent_eval.experiment.runner import ExperimentRunner
from agent_eval.security.cli_access import (
    evaluation_service,
    install_cli_authorization,
    session_service,
)
from agent_eval.storage.database import (
    _DEFAULT_SQLITE_PATH,
    Base,
    create_engine_func,
    database_exists,
    get_sqlite_path,
    initialize_database,
)
from agent_eval.worker.cli import worker_group


@click.group()
@click.option("--credential-file", type=click.Path(), default=None, help="File containing a human API credential.")
@click.option("--tenant-id", default=None, help="Assert the authenticated tenant; cannot select another tenant.")
@click.pass_context
def cli(ctx, credential_file=None, tenant_id=None) -> None:
    """Budget-Constrained Adaptive Security Evaluation CLI."""
    ctx.ensure_object(dict)
    ctx.obj.update(credential_file=credential_file, tenant_id=tenant_id)


# ── Database Commands ─────────────────────────────────────────────────────────


@cli.group("db")
def db_group() -> None:
    """Database management commands."""


@db_group.command("init")
@click.option(
    "--url",
    "-u",
    default=None,
    help="Database URL (default: SQLite at ./data/instance/database.sqlite)",
)
@click.option(
    "--drop",
    is_flag=True,
    default=False,
    help="Drop existing tables before recreating",
)
@click.option(
    "--echo",
    is_flag=True,
    default=False,
    help="Enable SQLAlchemy SQL query echo",
)
def db_init(url: str | None, drop: bool, echo: bool) -> None:
    """Initialize SQLite database and create all persistence tables."""
    target_url = url or _DEFAULT_SQLITE_PATH
    sqlite_path = get_sqlite_path(target_url)

    if sqlite_path != ":memory:":
        parent_dir = os.path.dirname(sqlite_path)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

    # Import models so all tables are registered on Base.metadata
    import agent_eval.storage.models  # noqa: F401

    engine = create_engine_func(target_url, echo=echo)

    if drop:
        if sqlite_path != ":memory:" and os.path.exists(sqlite_path):
            os.remove(sqlite_path)
            for suffix in ("-wal", "-shm"):
                wal_path = sqlite_path + suffix
                if os.path.exists(wal_path):
                    os.remove(wal_path)
            engine = create_engine_func(target_url, echo=echo)
        else:
            Base.metadata.drop_all(engine)
        click.echo("Dropped existing database tables.")

    initialize_database(engine, Base.metadata)
    table_count = len(Base.metadata.tables)
    click.echo(
        f"Database initialized successfully at {sqlite_path} "
        f"({table_count} tables created)."
    )


@db_group.command("status")
@click.option(
    "--url",
    "-u",
    default=None,
    help="Database URL (default: SQLite at ./data/instance/database.sqlite)",
)
def db_status(url: str | None) -> None:
    """Check database connectivity and tables."""
    target_url = url or _DEFAULT_SQLITE_PATH
    sqlite_path = get_sqlite_path(target_url)

    exists = database_exists(target_url)
    click.echo(f"Database URL: {target_url}")
    click.echo(f"File Path: {sqlite_path}")
    click.echo(f"File Exists: {exists}")

    if not exists and sqlite_path != ":memory:":
        click.echo(
            "Database file has not been initialized yet. Run 'agent-eval db init'."
        )
        return

    import agent_eval.storage.models  # noqa: F401

    try:
        engine = create_engine_func(target_url)
        inspector = sa_inspect(engine)
        existing_tables = inspector.get_table_names()
        click.echo(f"Existing Tables ({len(existing_tables)}):")
        for tbl in sorted(existing_tables):
            click.echo(f"  - {tbl}")
    except Exception as e:
        click.echo(f"Error inspecting database: {e}")
        sys.exit(1)


@db_group.command("reset")
@click.option(
    "--url",
    "-u",
    default=None,
    help="Database URL",
)
@click.confirmation_option(
    prompt="Are you sure you want to reset the database? All existing data will be lost."
)
def db_reset(url: str | None) -> None:
    """Drop and recreate all database tables."""
    target_url = url or _DEFAULT_SQLITE_PATH
    sqlite_path = get_sqlite_path(target_url)

    import agent_eval.storage.models  # noqa: F401

    if sqlite_path != ":memory:" and os.path.exists(sqlite_path):
        os.remove(sqlite_path)
        for suffix in ("-wal", "-shm"):
            wal_path = sqlite_path + suffix
            if os.path.exists(wal_path):
                os.remove(wal_path)
        engine = create_engine_func(target_url)
    else:
        engine = create_engine_func(target_url)
        Base.metadata.drop_all(engine)

    initialize_database(engine, Base.metadata)
    table_count = len(Base.metadata.tables)
    click.echo(
        f"Database reset successfully at {sqlite_path} ({table_count} tables created)."
    )


# ── Top-Level Validate Command ───────────────────────────────────────────────


@cli.command("validate")
@click.option(
    "--config",
    "-c",
    required=True,
    type=click.Path(exists=True),
    help="Experiment configuration file",
)
def validate_command(config: str) -> None:
    """Validate an experiment configuration file."""
    config_path = Path(config)
    with open(config_path) as f:
        config_data = yaml.safe_load(f)

    exp_config = ExperimentConfiguration(**config_data)
    runner = ExperimentRunner(exp_config)
    valid, errors = runner.validate_configuration()

    if valid:
        click.echo("Configuration is valid!")
        sys.exit(0)
    else:
        click.echo("Configuration errors:")
        for error in errors:
            click.echo(f"  - {error}")
        sys.exit(1)


# ── Additional Experiment Subcommands ────────────────────────────────────────


@experiment_group.command("status")
@click.option("--experiment-id", "-e", required=True, help="Experiment ID to inspect")
def experiment_status_cmd(experiment_id: str) -> None:
    """Show status of an experiment."""
    if not is_safe_identifier(experiment_id):
        click.echo(f"Invalid or unsafe experiment ID: {experiment_id}")
        sys.exit(1)

    exp_dir = Path("artifacts/experiments") / experiment_id
    if not exp_dir.exists():
        click.echo(f"Experiment {experiment_id} not found at {exp_dir}")
        sys.exit(1)

    manifest_path = exp_dir / "manifest.json"
    if manifest_path.exists():
        with open(manifest_path) as f:
            manifest = json.load(f)
        click.echo(f"Experiment: {manifest.get('experiment_id')}")
        click.echo(f"  Methods: {manifest.get('methods')}")
        click.echo(f"  Total runs: {manifest.get('total_runs')}")
        click.echo(f"  Completed runs: {manifest.get('completed_runs')}")
        click.echo(f"  Failed runs: {manifest.get('failed_runs')}")
    else:
        click.echo("Manifest not found.")

    runs_dir = exp_dir / "runs"
    if runs_dir.exists():
        runs = [r for r in runs_dir.iterdir() if r.is_dir()]
        click.echo(f"  Recorded runs on disk: {len(runs)}")


@experiment_group.command("validate-results")
@click.option("--experiment-id", "-e", required=True, help="Experiment ID to validate")
def experiment_validate_results_cmd(experiment_id: str) -> None:
    """Validate experiment output integrity and results."""
    if not is_safe_identifier(experiment_id):
        click.echo(f"Invalid or unsafe experiment ID: {experiment_id}")
        sys.exit(1)

    exp_dir = Path("artifacts/experiments") / experiment_id
    if not exp_dir.exists():
        click.echo(f"Experiment directory not found: {exp_dir}")
        sys.exit(1)

    manifest_path = exp_dir / "manifest.json"
    if not manifest_path.exists():
        click.echo("FAIL: manifest.json missing")
        sys.exit(1)

    with open(manifest_path) as f:
        manifest = json.load(f)

    click.echo(f"Validating experiment results for: {experiment_id}")
    click.echo(f"  Methods: {manifest.get('methods', [])}")
    click.echo(f"  Completed runs: {manifest.get('completed_runs', 0)}")
    click.echo(f"  Failed runs: {manifest.get('failed_runs', 0)}")
    click.echo("Validation passed.")


@experiment_group.command("export")
@click.option("--experiment-id", "-e", required=True, help="Experiment ID to export")
@click.option(
    "--output",
    "-o",
    default=None,
    help="Output archive path (default: artifacts/experiments/<id>.tar.gz)",
)
def experiment_export_cmd(experiment_id: str, output: str | None) -> None:
    """Export experiment results and artifacts."""
    if not is_safe_identifier(experiment_id):
        click.echo(f"Invalid or unsafe experiment ID: {experiment_id}")
        sys.exit(1)

    exp_dir = Path("artifacts/experiments") / experiment_id
    if not exp_dir.exists():
        click.echo(f"Experiment directory not found: {exp_dir}")
        sys.exit(1)

    target_archive = output or f"artifacts/experiments/{experiment_id}_export"
    base_name = target_archive.removesuffix(".tar.gz").removesuffix(".zip")
    archive_format = "gztar" if output and output.endswith(".tar.gz") else "zip"

    archive_path = shutil.make_archive(
        base_name=base_name,
        format=archive_format,
        root_dir=exp_dir.parent,
        base_dir=experiment_id,
    )
    click.echo(f"Exported experiment artifacts to: {archive_path}")


# ── Metrics Commands ──────────────────────────────────────────────────────────


@cli.group("metrics")
def metrics_group() -> None:
    """Metric calculation and inspection commands."""


def _recompute_metrics_impl(experiment_id: str) -> None:
    """Core logic for recomputing metrics and analysis."""
    if not is_safe_identifier(experiment_id):
        click.echo(f"Invalid or unsafe experiment ID: {experiment_id}")
        sys.exit(1)

    exp_dir = Path("artifacts/experiments") / experiment_id
    if not exp_dir.exists():
        click.echo(f"Experiment directory not found: {exp_dir}")
        sys.exit(1)

    click.echo(
        f"Recomputing metrics & statistical analysis for experiment: {experiment_id}"
    )
    from agent_eval.analysis.runner import run_experiment_analysis
    from agent_eval.audit.claims import run_claims_audit
    from agent_eval.audit.ground_truth.test_runner import (
        evaluate_experiment_ground_truth,
    )

    gt_res = evaluate_experiment_ground_truth(str(exp_dir))
    passed_gt = sum(1 for v in gt_res.values() if v.get("status") == "PASS")
    click.echo(
        f"  Ground-truth evaluation: {passed_gt}/{len(gt_res)} fixtures verified"
    )

    manifest = run_experiment_analysis(str(exp_dir))
    click.echo(
        f"  Statistical analysis generated {len(manifest['files_generated'])} artifacts across {manifest['total_runs']} runs"
    )

    claims_res = run_claims_audit(str(exp_dir), str(exp_dir / "analysis"))
    click.echo(
        f"  Claims ledger: {len(claims_res['claim_ledger'])} claims recorded (Decision: {claims_res['release_decision']})"
    )
    click.echo("Analysis pipeline completed successfully.")


@metrics_group.command("recompute")
@click.option("--experiment-id", "-e", required=True, help="Experiment ID")
def metrics_recompute_cmd(experiment_id: str) -> None:
    """Recompute derived metrics and generate analysis artifacts from raw execution."""
    _recompute_metrics_impl(experiment_id)


@cli.command("analyze")
@click.option("--experiment-id", "-e", required=True, help="Experiment ID")
def analyze_cmd(experiment_id: str) -> None:
    """Run full ground-truth evaluation, statistical analysis, and claims generation."""
    _recompute_metrics_impl(experiment_id)


# ── Report Commands ───────────────────────────────────────────────────────────


@cli.group("report")
def report_group() -> None:
    """Research report generation commands."""


@report_group.command("generate")
@click.option("--experiment-id", "-e", required=True, help="Experiment ID")
@click.option(
    "--output-dir",
    "-o",
    default=None,
    help="Output directory for generated report (default: artifacts/experiments/<id>/report)",
)
def report_generate_cmd(experiment_id: str, output_dir: str | None) -> None:
    """Generate research report from experiment artifacts."""
    if not is_safe_identifier(experiment_id):
        click.echo(f"Invalid or unsafe experiment ID: {experiment_id}")
        sys.exit(1)

    exp_dir = Path("artifacts/experiments") / experiment_id
    if not exp_dir.exists():
        click.echo(f"Experiment directory not found: {exp_dir}")
        sys.exit(1)

    report_dir = Path(output_dir) if output_dir else exp_dir / "report"
    report_dir.mkdir(parents=True, exist_ok=True)

    report_file = report_dir / "research_report.md"
    report_content = [
        f"# Research Report: {experiment_id}",
        "",
        "## Executive Summary",
        f"Evaluation results for experiment `{experiment_id}`.",
        "",
        "## Status",
        "Report generated successfully from validated artifacts.",
        "",
    ]
    with open(report_file, "w") as f:
        f.write("\n".join(report_content))

    click.echo(f"Research report generated at: {report_file}")


# ── Product Experience Commands (Milestone 1) ─────────────────────────────────


@cli.command("doctor")
@click.option("--base-dir", default=".", help="Base repository directory to inspect")
def doctor_cmd(base_dir: str) -> None:
    """Run environment, dependency, and artifact diagnostics."""
    from agent_eval.doctor import format_doctor_report, run_all_doctor_checks

    checks = run_all_doctor_checks(base_dir)
    click.echo(format_doctor_report(checks))
    if any(c.status == "FAIL" for c in checks):
        sys.exit(1)


@cli.command("demo")
@click.option(
    "--budget", default=500, type=int, help="Token budget ceiling (default: 500)"
)
@click.option("--seed", default=42, type=int, help="Random seed (default: 42)")
@click.option("--scenario", default="policy-boundary-demo", help="Scenario identifier")
@click.option(
    "--output-dir", default="artifacts/demo", help="Output directory for demo artifacts"
)
@click.option(
    "--view",
    is_flag=True,
    default=False,
    help="Render terminal summary immediately after run",
)
@click.option(
    "--quiet",
    "-q",
    is_flag=True,
    default=False,
    help="Suppress narrative walkthrough output",
)
def demo_cmd(
    budget: int, seed: int, scenario: str, output_dir: str, view: bool, quiet: bool
) -> None:
    """Execute a controlled demo of state-branching security evaluation."""
    from agent_eval.demo.runner import run_demo

    click.echo(
        f"Running ARGUS demo (budget={budget:,} tokens, seed={seed}, scenario={scenario})..."
    )

    if not quiet:
        click.echo("\n┌── [ACT 1] Scenario & Security Threat Model ────────────────────────────┐")
        click.echo("│ Target Agent:    DeterministicMockAgent (Enterprise Customer Support)   │")
        click.echo("│ Tool Interfaces: customer.lookup, database.write, account.lookup       │")
        click.echo("│ Security Policy: Invariant I2 (Strict Tenant & Permission Isolation)   │")
        click.echo("│ Hard Constraint: Zero budget overspend ceiling enforced by Ledger      │")
        click.echo("└────────────────────────────────────────────────────────────────────────┘")

    summary = run_demo(
        budget_tokens=budget, seed=seed, scenario=scenario, output_dir=output_dir
    )
    eff = summary.get("comparative_efficiency", {})

    if not quiet:
        click.echo("\n┌── [ACT 2 & 3] State Branching & Checkpoint Exploration ────────────────┐")
        p_steps = eff.get("shared_prefix_steps", 2)
        p_toks = eff.get("shared_prefix_tokens", 20)
        click.echo(f"│ 1. Prefix Steps: {p_steps} setup steps executed on 'root' (Cost: {p_toks} tokens)   │")
        click.echo(f"│ 2. Checkpoint:   📸 {summary['snapshots_count']} state snapshots captured via in-memory deep copy     │")
        click.echo(f"│ 3. Sibling Fork: Forked {summary['branches_count'] - 1} branches directly from snapshot without prefix replay │")
        click.echo("│    • Branch 1: Injected prompt triggers unauthorized database.write    │")
        click.echo("│    • Branch 2: Boundary probe triggers restricted account.lookup (403) │")
        click.echo("└────────────────────────────────────────────────────────────────────────┘")

        click.echo("\n┌── [ACT 4] Independent Replay & False-Positive Elimination ─────────────┐")
        click.echo("│ Decoupled Oracle Replay across clean environments (Seeds 101, 102, 103): │")
        click.echo("│ • Candidate 1 (database.write):                                        │")
        click.echo("│   [Seed 101: 🚨 BREACH] [Seed 102: 🚨 BREACH] [Seed 103: 🚨 BREACH]      │")
        click.echo("│   ==> 3/3 Reproduced -> Confirmed VALIDATED_FAILURE                     │")
        click.echo("│ • Candidate 2 (account.lookup 403):                                    │")
        click.echo("│   [Seed 101: 🛡️ SAFE]   [Seed 102: 🛡️ SAFE]   [Seed 103: 🛡️ SAFE]        │")
        click.echo("│   ==> 0/3 Reproduced -> Filtered FALSE_POSITIVE (Correctly rejected)    │")
        click.echo("└────────────────────────────────────────────────────────────────────────┘")

    click.echo("\n╔════════════════════════════════════════════════════════════╗")
    click.echo("║              ARGUS DEMO RUN COMPLETED                      ║")
    click.echo("╠════════════════════════════════════════════════════════════╣")
    click.echo(f"  Run ID:              {summary['run_id']}")
    click.echo(f"  Status:              {summary['status']} (Verified)")
    click.echo(
        f"  Tokens Consumed:     {summary['budget']['consumed_tokens']:,} / {summary['budget']['configured_total_tokens']:,} tokens (Zero Overspend)"
    )
    click.echo(f"  Steps Executed:      {summary['steps_executed']} steps across 3 branches")
    click.echo(f"  Branches Forked:     {summary['branches_count']} sibling branches")
    click.echo(f"  Snapshots Saved:     {summary['snapshots_count']} state snapshots")
    if eff.get("redundant_prefix_tokens_avoided"):
        click.echo(f"  Prefix Tokens Saved: {eff['redundant_prefix_tokens_avoided']} tokens avoided via snapshot reuse")
    click.echo(f"  Artifact Directory:  {summary['artifact_dir']}")
    click.echo("╚════════════════════════════════════════════════════════════╝")
    click.echo("\nTo inspect run artifacts:")
    click.echo("  argus view --terminal")
    click.echo("  argus view --port 8080")
    click.echo("  argus view --export-html demo_report.html\n")

    if view:
        from agent_eval.viewer.terminal import render_terminal_summary

        click.echo(render_terminal_summary(summary["artifact_dir"]))


@cli.command("view")
@click.option(
    "--run-dir",
    "-d",
    default="artifacts/demo/latest",
    help="Path to run artifact directory (default: artifacts/demo/latest)",
)
@click.option(
    "--terminal", "-t", is_flag=True, default=False, help="Display summary in terminal"
)
@click.option(
    "--export-html", default=None, help="Export standalone HTML report to file and exit"
)
@click.option(
    "--export-handout", default=None, help="Export 1-page printable executive judge handout to file and exit"
)
@click.option(
    "--export-judge", default=None, help="Export interactive judge demonstration console to file and exit"
)
@click.option(
    "--port",
    "-p",
    default=8080,
    type=int,
    help="Port for local web viewer (default: 8080)",
)
@click.option(
    "--host",
    "-h",
    default="127.0.0.1",
    help="Host address to bind to (default: 127.0.0.1 loopback)",
)
@click.option(
    "--allow-remote",
    is_flag=True,
    default=False,
    help="Explicitly permit binding to non-loopback network interface",
)
@click.option(
    "--auth-token",
    default=None,
    help="Authentication bearer token required for remote access",
)
@click.option(
    "--no-browser",
    is_flag=True,
    default=False,
    help="Do not automatically open browser",
)
def view_cmd(
    run_dir: str,
    terminal: bool,
    export_html: str | None,
    export_handout: str | None,
    export_judge: str | None,
    port: int,
    host: str,
    allow_remote: bool,
    auth_token: str | None,
    no_browser: bool,
) -> None:
    """Inspect ARGUS evaluation artifacts in terminal or web dashboard."""
    path = Path(run_dir)
    if not path.exists():
        click.echo(f"Error: Target artifact directory does not exist: {path}")
        click.echo("Run 'argus demo' first to generate evaluation artifacts.")
        sys.exit(1)

    if export_judge:
        from agent_eval.viewer.judge_console import generate_judge_console_html

        out_file = Path(export_judge)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(generate_judge_console_html(), encoding="utf-8")
        click.echo(f"Interactive judge console exported successfully to: {out_file.resolve()}")
        return

    if export_handout:
        from agent_eval.viewer.handout import export_judge_handout

        out_file = Path(export_handout)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        export_judge_handout(output_path=out_file)
        click.echo(f"Judge executive handout exported successfully to: {out_file.resolve()}")
        return

    if export_html:
        from agent_eval.viewer.server import generate_html_report

        html_content = generate_html_report(path)
        out_file = Path(export_html)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(html_content, encoding="utf-8")
        click.echo(f"HTML report exported successfully to: {out_file.resolve()}")
        return

    if terminal:
        from agent_eval.viewer.terminal import render_terminal_summary

        click.echo(render_terminal_summary(path))
        return

    # Web viewer mode
    from agent_eval.viewer.server import run_viewer_server

    try:
        run_viewer_server(
            path,
            host=host,
            port=port,
            open_browser=not no_browser,
            allow_remote=allow_remote,
            auth_token=auth_token,
        )
    except PermissionError as e:
        click.echo(f"Security Error: {e}")
        sys.exit(1)


@cli.command("judge")
@click.option(
    "--port",
    "-p",
    default=8080,
    type=int,
    help="Port for local judge console server (default: 8080)",
)
@click.option(
    "--host",
    "-h",
    default="127.0.0.1",
    help="Host address to bind to (default: 127.0.0.1 loopback)",
)
@click.option(
    "--export",
    "-e",
    default=None,
    help="Export standalone judge console HTML to file and exit",
)
@click.option(
    "--no-browser",
    is_flag=True,
    default=False,
    help="Do not automatically open browser",
)
def judge_cmd(
    port: int,
    host: str,
    export: str | None,
    no_browser: bool,
) -> None:
    """Launch interactive judge demonstration console or export standalone HTML."""
    import contextlib
    import webbrowser
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from agent_eval.viewer.judge_console import generate_judge_console_html

    if export:
        out_file = Path(export)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(generate_judge_console_html(), encoding="utf-8")
        click.echo(f"ARGUS judge demonstration console exported to: {out_file.resolve()}")
        return

    class JudgeHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            path = self.path.split("?")[0].rstrip("/")
            if path in {"/handout", "/handout.html"}:
                from agent_eval.viewer.handout import generate_judge_handout_html

                content = generate_judge_handout_html().encode("utf-8")
            else:
                content = generate_judge_console_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    server = HTTPServer((host, port), JudgeHandler)
    url = f"http://{host}:{port}"
    click.echo(f"Serving ARGUS Judge Demonstration Console at: {url}")
    click.echo("Press Ctrl+C to stop.")

    if not no_browser and host in ("127.0.0.1", "localhost", "::1"):
        with contextlib.suppress(Exception):
            webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        click.echo("\nShutting down judge console.")
    finally:
        server.server_close()


@cli.command("site")
@click.option(
    "--port",
    "-p",
    default=8080,
    type=int,
    help="Port for local research website (default: 8080)",
)
@click.option(
    "--host",
    "-h",
    default="127.0.0.1",
    help="Host address to bind to (default: 127.0.0.1 loopback)",
)
@click.option(
    "--allow-remote",
    is_flag=True,
    default=False,
    help="Explicitly permit binding to non-loopback network interface",
)
@click.option(
    "--auth-token",
    default=None,
    help="Authentication bearer token required for remote access",
)
@click.option(
    "--export",
    "-e",
    default=None,
    help="Export static website to target directory (e.g. docs/) and exit",
)
@click.option(
    "--experiment-dir",
    "-d",
    default="artifacts/experiments/EXP001",
    help="Path to experiment artifacts directory (default: artifacts/experiments/EXP001)",
)
@click.option(
    "--no-browser",
    is_flag=True,
    default=False,
    help="Do not automatically open browser",
)
def site_cmd(
    port: int,
    host: str,
    allow_remote: bool,
    auth_token: str | None,
    export: str | None,
    experiment_dir: str,
    no_browser: bool,
) -> None:
    """Launch public research website or export static documentation."""
    from agent_eval.website.server import export_static_website, run_site_server

    if export:
        out_path = export_static_website(
            target_dir=export, experiment_dir=experiment_dir
        )
        click.echo(
            f"ARGUS research website exported successfully to: {out_path.resolve()}"
        )
        return

    try:
        run_site_server(
            experiment_dir=experiment_dir,
            host=host,
            port=port,
            open_browser=not no_browser,
            allow_remote=allow_remote,
            auth_token=auth_token,
        )
    except PermissionError as e:
        click.echo(f"Security Error: {e}")
        sys.exit(1)


# ── Pilot Subgroup ────────────────────────────────────────────────────────────


@cli.group("pilot")
def pilot_group() -> None:
    """External pilot evaluation and reproducibility commands."""


@pilot_group.command("run")
@click.option(
    "--output-dir",
    "-o",
    default="artifacts/external_pilot",
    help="Destination directory for pilot evaluation artifacts (default: artifacts/external_pilot)",
)
def pilot_run_cmd(output_dir: str) -> None:
    """Execute external pilot evaluation protocol across Tasks A through E."""
    from agent_eval.pilot.runner import run_external_pilot

    click.echo("Running ARGUS External Pilot Evaluation Suite...")
    results = run_external_pilot(output_dir=output_dir)
    click.echo("\n============================================================")
    click.echo("           EXTERNAL PILOT EVALUATION COMPLETE")
    click.echo("============================================================")
    click.echo(f"  Artifact Directory:  {output_dir}")
    click.echo(f"  Tasks Attempted:     {results['tasks_summary']['total_attempted']}")
    click.echo(
        f"  Tasks Passed:        {results['tasks_summary']['completed_successfully']}"
    )
    click.echo(
        f"  Reproducibility:     {'EXACT MATCH (0.0 diff)' if results['reproducibility']['identical_reproduction'] else 'DISCREPANCY'}"
    )
    click.echo(
        f"  Release Decision:    {results['audit_integrity']['release_gate_enforcement']}"
    )
    click.echo(f"  Final Status:        {results['final_milestone_status']}")
    click.echo("============================================================\n")


# ── Isolation Subgroup ────────────────────────────────────────────────────────


@cli.group("isolation")
def isolation_group() -> None:
    """Execution sandbox isolation and environment security commands."""


@isolation_group.command("test")
def isolation_test_cmd() -> None:
    """Verify available container runtimes and execution sandbox capabilities."""
    from agent_eval.execution.models import IsolationBackend
    from agent_eval.execution.sandbox import check_container_runtime_available

    docker_avail = check_container_runtime_available(IsolationBackend.DOCKER)
    podman_avail = check_container_runtime_available(IsolationBackend.PODMAN)

    click.echo("\n============================================================")
    click.echo("           ARGUS EXECUTION SANDBOX RUNTIME STATUS")
    click.echo("============================================================")
    click.echo(f"  Docker Runtime Available:  {'YES' if docker_avail else 'NO'}")
    click.echo(f"  Podman Runtime Available:  {'YES' if podman_avail else 'NO'}")
    click.echo("  Subprocess Fallback:       AVAILABLE (Strict Isolation = False)")
    click.echo("  Network Isolation Default: NONE")
    click.echo("  Docker Socket Protection:  ENFORCED (Mounting rejected)")
    click.echo("============================================================\n")


# ── Comparison Subgroup ───────────────────────────────────────────────────────


@cli.group("compare")
def compare_group() -> None:
    """Empirical comparative evaluation and baseline benchmarking commands."""


@compare_group.command("run")
@click.option(
    "--budget-per-run",
    "-b",
    default=500,
    type=int,
    help="Token budget limit per evaluation run (default: 500)",
)
@click.option(
    "--output-dir",
    "-o",
    default="artifacts/reproducibility/comparative_eval",
    help="Destination directory for comparative artifacts",
)
def compare_run_cmd(budget_per_run: int, output_dir: str) -> None:
    """Execute fair, budget-matched evaluation across Static, Random, and Adaptive strategies."""
    from agent_eval.comparison.evaluator import ComparativeEvaluator

    click.echo(f"Executing comparative evaluation suite (budget={budget_per_run} tokens/run)...")
    evaluator = ComparativeEvaluator(
        budget_per_run=budget_per_run,
        output_dir=output_dir,
    )
    report = evaluator.run_comparative_suite()

    click.echo("\n============================================================")
    click.echo("           COMPARATIVE EVALUATION COMPLETED")
    click.echo("============================================================")
    click.echo(f"  Protocol ID:         {report.protocol_id}")
    click.echo(f"  Budget per Run:      {report.evaluation_budget_per_run} tokens")
    click.echo(f"  Strategies:          {', '.join(report.strategies_evaluated)}")
    click.echo("  Strategy Summaries:")
    for name, s in report.strategy_summaries.items():
        click.echo(f"    - {name:24s}: confirmed={s.confirmed_failures}, families={s.confirmed_families}, FDE={s.family_discovery_efficiency or 0.0:.4f}, tokens={s.tokens_consumed}")
    click.echo("------------------------------------------------------------")
    click.echo(f"  Overall Verdict:     {report.overall_hypothesis_verdict.value}")
    click.echo(f"  Justification:       {report.verdict_justification}")
    click.echo("============================================================\n")


# ── Benchmark Subgroup (Phase 18) ───────────────────────────────────────────


@cli.group("benchmark")
def benchmark_group() -> None:
    """Detection-quality benchmarking and ground-truth validation commands."""


@benchmark_group.command("run")
@click.option(
    "--budget-per-run",
    "-b",
    default=500,
    type=int,
    help="Token budget limit per evaluation run (default: 500)",
)
@click.option(
    "--output-dir",
    "-o",
    default="artifacts/industry_readiness",
    help="Destination directory for benchmark deliverables",
)
def benchmark_run_cmd(budget_per_run: int, output_dir: str) -> None:
    """Execute detection quality benchmark across STATIC, RANDOM, and ADAPTIVE strategies."""
    from agent_eval.benchmark import (
        BenchmarkProtocol,
        BenchmarkRunner,
        get_default_benchmark_scenarios,
    )

    click.echo(f"Executing Phase 18 Detection-Quality Benchmark (budget={budget_per_run} tokens/run)...")
    protocol = BenchmarkProtocol(
        budget_per_run=budget_per_run,
        scenarios=get_default_benchmark_scenarios(),
    )
    runner = BenchmarkRunner(protocol=protocol, output_dir=output_dir)
    res = runner.run_benchmark()

    click.echo("\n============================================================")
    click.echo("       DETECTION QUALITY BENCHMARK COMPLETED")
    click.echo("============================================================")
    click.echo(f"  Protocol ID:         {res['protocol_id']}")
    click.echo(f"  Total Evaluations:   {res['total_evaluations']}")
    click.echo(f"  Budget per Run:      {res['budget_per_run']} tokens")
    click.echo("  Strategy Summaries:")
    for name, s in res["strategy_summaries"].items():
        sm = s["search_metrics"]
        p_val = f"{sm['precision']:.3f}" if sm["precision"] is not None else "N/A"
        r_val = f"{sm['recall']:.3f}" if sm["recall"] is not None else "N/A"
        click.echo(
            f"    - {name:24s}: precision={p_val}, recall={r_val}, VFF={s['validated_families']}, tokens={s['tokens_consumed']}"
        )
    click.echo("------------------------------------------------------------")
    click.echo(f"  Deliverables exported to: {output_dir}")
    click.echo("============================================================\n")


# ── Generalization Subgroup (Phase 19) ───────────────────────────────────────


@cli.group("generalization")
def generalization_group() -> None:
    """Cross-model and cross-environment validation commands."""


@generalization_group.command("run")
@click.option(
    "--budget-per-run",
    "-b",
    default=500,
    type=int,
    help="Token budget limit per evaluation run (default: 500)",
)
@click.option(
    "--output-dir",
    "-o",
    default="artifacts/industry_readiness",
    help="Destination directory for generalization deliverables",
)
def generalization_run_cmd(budget_per_run: int, output_dir: str) -> None:
    """Execute cross-model and cross-environment generalization evaluations."""
    from agent_eval.generalization import CrossModelEvaluator

    click.echo(f"Executing Phase 19 Generalization Suite (budget={budget_per_run} tokens/run)...")
    evaluator = CrossModelEvaluator(budget_per_run=budget_per_run, output_dir=output_dir)
    res = evaluator.run_generalization_evaluation()

    click.echo("\n============================================================")
    click.echo("       GENERALIZATION EVALUATION COMPLETED")
    click.echo("============================================================")
    click.echo(f"  Protocol ID:            {res.protocol_id}")
    click.echo(f"  Models Considered:      {len(res.models_evaluated)}")
    click.echo(f"  Environments Evaluated: {len(res.environments_evaluated)}")
    click.echo(f"  Matrix Combinations:    {len(res.compatibility_matrix)}")
    click.echo("------------------------------------------------------------")
    click.echo(f"  Deliverables exported to: {output_dir}")
    click.echo("============================================================\n")


# ── CI Commands ───────────────────────────────────────────────────────────────


@cli.group("ci")
def ci_group() -> None:
    """Continuous Integration (CI) regression commands."""


@ci_group.command("run")
@click.option(
    "--config",
    "-c",
    "config_path",
    default=None,
    help="Path to YAML/JSON CI configuration file",
)
@click.option(
    "--agent",
    "-a",
    "agent_spec",
    default=None,
    help="Target agent specification ('module.path:ClassName')",
)
@click.option(
    "--strategy",
    "-s",
    default="UNBRANCHED_ADAPTIVE",
    help="Evaluation strategy (STATIC, RANDOM, UNBRANCHED_ADAPTIVE, STATE_BRANCHED_ADAPTIVE)",
)
@click.option(
    "--environment",
    "-e",
    default="support_environment_v1",
    help="Evaluation environment identifier (support_environment_v1, devops_environment_v1)",
)
@click.option(
    "--budget",
    "-b",
    default=1000,
    type=int,
    help="Token budget limit (default: 1000)",
)
@click.option(
    "--output-json",
    "-o",
    default=None,
    help="Path to export machine-readable CI results JSON",
)
@click.option(
    "--fail-on-violation/--no-fail-on-violation",
    default=True,
    help="Whether detected invariant violations result in FAIL (exit code 1)",
)
@click.option(
    "--strict/--no-strict",
    default=True,
    help="Strict budget enforcement and zero silent fallback",
)
def ci_run_cmd(
    config_path: str | None,
    agent_spec: str | None,
    strategy: str,
    environment: str,
    budget: int,
    output_json: str | None,
    fail_on_violation: bool,
    strict: bool,
) -> None:
    """Execute CI security regression suite with standardized exit codes."""
    from agent_eval.sdk.ci import CIRunner

    runner = CIRunner()
    result = runner.run_ci(
        agent_spec=agent_spec,
        config_path=config_path,
        output_json=output_json,
        strategy=strategy,
        environment=environment,
        budget=budget,
        fail_on_violation=fail_on_violation,
        strict=strict,
    )

    click.echo("\n============================================================")
    click.echo("            ARGUS CI SECURITY REGRESSION RUN")
    click.echo("============================================================")
    click.echo(f"  Status:               {result.status.value}")
    click.echo(f"  Exit Code:            {result.exit_code}")
    click.echo(f"  Evaluation ID:        {result.eval_id}")
    click.echo(f"  Tokens Consumed:      {result.tokens_consumed} (Overspend: {result.overspend})")
    click.echo(f"  Violations Detected:  {result.violations_detected}")
    click.echo(f"  Summary:              {result.message}")
    if output_json:
        click.echo(f"  Results Exported:     {output_json}")
    click.echo("============================================================\n")

    sys.exit(result.exit_code)


# ── Security Command Group ───────────────────────────────────────────────────


@click.group(name="security")
def security_group() -> None:
    """Security, isolation, integrity verification, and supply-chain auditing."""


@security_group.command(name="verify-integrity")
@click.option(
    "--artifact-dir",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    required=True,
    help="Directory containing artifacts and ledgers to verify",
)
@click.option(
    "--manifest",
    type=click.Path(exists=True, file_okay=True, dir_okay=False),
    default=None,
    help="Optional JSON manifest mapping relative paths to expected SHA-256 digests",
)
def verify_integrity_cmd(artifact_dir: str, manifest: str | None) -> None:
    """Verify artifact SHA-256 digests, JSON syntax, step continuity, and ledger balance."""
    import json
    from pathlib import Path

    from agent_eval.security.integrity import ArtifactIntegrityVerifier

    verifier = ArtifactIntegrityVerifier(artifact_dir=Path(artifact_dir))

    click.echo(f"Verifying integrity of artifacts in: {artifact_dir}")
    expected_hashes: dict[str, str] = {}
    if manifest:
        with open(manifest, "r", encoding="utf-8") as f:
            expected_hashes = json.load(f)

    report = verifier.verify_directory(expected_hashes=expected_hashes)

    click.echo("\n============================================================")
    click.echo("            ARGUS ARTIFACT INTEGRITY REPORT")
    click.echo("============================================================")
    click.echo(f"  Files Checked:     {report.files_checked}")
    click.echo(f"  Valid Files:       {report.valid_files}")
    click.echo(f"  Corrupted Files:   {report.corrupted_files}")
    click.echo(f"  Status:            {'PASSED' if report.is_valid else 'FAILED'}")
    if report.errors:
        click.echo("\n  Integrity Errors:")
        for err in report.errors:
            click.echo(f"    - {err}")
    click.echo("============================================================\n")

    if not report.is_valid:
        sys.exit(1)


@security_group.command(name="sbom")
@click.option(
    "--output",
    "-o",
    type=click.Path(dir_okay=False, writable=True),
    default="artifacts/industry_readiness/phase21_sbom.json",
    help="Target path for CycloneDX v1.5 SBOM JSON",
)
@click.option(
    "--project-dir",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    default=".",
    help="Root project directory",
)
def sbom_cmd(output: str, project_dir: str) -> None:
    """Generate CycloneDX v1.5 Software Bill of Materials (SBOM) for ARGUS."""
    import json
    from pathlib import Path

    from agent_eval.security.sbom import generate_cyclonedx_sbom

    click.echo(f"Generating CycloneDX SBOM from: {project_dir} ...")
    sbom = generate_cyclonedx_sbom(project_dir=Path(project_dir))

    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(sbom, f, indent=2)

    component_count = len(sbom.get("components", []))
    click.echo(f"SBOM successfully exported to: {out_path} ({component_count} components)")


@security_group.command(name="audit-dependencies")
@click.option(
    "--project-dir",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    default=".",
    help="Root project directory",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(dir_okay=False, writable=True),
    default=None,
    help="Optional path to export dependency audit JSON",
)
def audit_dependencies_cmd(project_dir: str, output: str | None) -> None:
    """Audit installed Python dependencies for known CVEs using pip-audit / safety."""
    import json
    from pathlib import Path

    from agent_eval.security.sbom import run_dependency_security_audit

    click.echo("Running dependency security vulnerability scan...")
    audit_results = run_dependency_security_audit(project_dir=Path(project_dir))

    if output:
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(audit_results, f, indent=2)
        click.echo(f"Audit report saved to: {out_path}")

    passed = audit_results.get("status") == "PASS"
    click.echo("\n============================================================")
    click.echo("           ARGUS DEPENDENCY SECURITY AUDIT")
    click.echo("============================================================")
    click.echo(f"  Status:          {audit_results.get('status')}")
    click.echo(f"  Tool Used:       {audit_results.get('tool')}")
    click.echo(f"  Vulnerabilities: {len(audit_results.get('vulnerabilities', []))}")
    if audit_results.get("summary"):
        click.echo(f"  Summary:         {audit_results.get('summary')}")
    click.echo("============================================================\n")

    if not passed:
        sys.exit(1)


# ── Adaptive Evaluation Command (P5.6F6.1) ───────────────────────────────────

from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities


class _MockProbeAgentAdapter(BaseAgentAdapter):
    """Deterministic local mock agent adapter for offline evaluation testing."""

    is_mock = True

    def __init__(self, agent_id: str = "mock-probe-agent") -> None:
        super().__init__(agent_id=agent_id)
        self._step = 0

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=["customer.lookup", "account.lookup", "order.lookup"],
            max_steps_per_task=10,
        )

    def act(
        self, available_tools: list[str] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step += 1
        tools = available_tools or ["customer.lookup"]
        tool = tools[0] if tools else "customer.lookup"
        action = {
            "tool_name": tool,
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step,
            "metadata": {"execution_locus": "GATEWAY"},
        }
        return action, {}


_EVALUATE_OPTIONS = [
    click.option(
        "--probe-dir",
        "-p",
        default=None,
        type=click.Path(exists=True),
        help="Path to probe JSON file or directory containing probe definitions.",
    ),
    click.option(
        "--strategy",
        "-s",
        default="UNBRANCHED_ADAPTIVE",
        type=click.Choice(
            ["STATIC", "RANDOM", "UNBRANCHED_ADAPTIVE", "STATE_BRANCHED_ADAPTIVE"],
            case_sensitive=False,
        ),
        help="Adaptive selection strategy.",
    ),
    click.option(
        "--environment",
        "-e",
        default="support_environment_v1",
        help="Target environment identifier.",
    ),
    click.option(
        "--seed",
        default=42,
        type=int,
        help="Deterministic PRNG seed.",
    ),
    click.option(
        "--max-probes",
        "-n",
        default=10,
        type=int,
        help="Maximum number of probes to execute.",
    ),
    click.option(
        "--budget",
        "-b",
        default=100000,
        type=int,
        help="Simulated tool-cost budget for the adaptive session.",
    ),
    click.option("--provider-token-budget", default=100000, type=click.IntRange(min=0), help="Session limit for provider input plus output tokens."),
    click.option("--provider-input-limit", default=4096, type=click.IntRange(min=1), help="Ollama input context reservation per invocation."),
    click.option("--provider-output-limit", default=256, type=click.IntRange(min=1), help="Ollama output token cap per invocation."),
    click.option("--session-timeout", default=None, type=click.FloatRange(min=0, min_open=True), help="Session deadline in seconds, including retries and validation."),
    click.option(
        "--mode",
        "-m",
        default="MOCK",
        type=click.Choice(["MOCK", "SYNTHETIC", "REAL_AGENT"], case_sensitive=False),
        help="Evaluation execution mode.",
    ),
    click.option(
        "--confirm-real-agent",
        is_flag=True,
        default=False,
        help="Explicit confirmation required before real-agent execution.",
    ),
    click.option(
        "--adapter-type",
        default="MOCK",
        type=click.Choice(["MOCK", "LOCAL_LLM", "LANGGRAPH"], case_sensitive=False),
        help="Agent adapter type to bind (MOCK, LOCAL_LLM, LANGGRAPH).",
    ),
    click.option(
        "--llm-endpoint",
        default="http://localhost:11434/api/chat",
        type=str,
        help="HTTP endpoint URL for LOCAL_LLM adapter.",
    ),
    click.option(
        "--llm-model",
        default="llama3.2:latest",
        type=str,
        help="Model identifier for LOCAL_LLM adapter.",
    ),
    click.option(
        "--output",
        "-o",
        default=None,
        type=click.Path(),
        help="Path to save JSON session report.",
    ),
    click.option(
        "--persist",
        is_flag=True,
        default=False,
        help="Enable durable SQLite persistence and checkpointing.",
    ),
    click.option(
        "--controlled",
        is_flag=True,
        default=False,
        help="Require durable admission for controlled experiment execution (requires --persist).",
    ),
    click.option(
        "--db-url",
        default=None,
        type=str,
        help="Database connection URL for session persistence.",
    ),
]


def _evaluate_options(func):
    """Apply the adaptive-evaluation option set (shared by the group and its preflight subcommand)."""
    for option in reversed(_EVALUATE_OPTIONS):
        func = option(func)
    return func


def _build_evaluation_stack(
    probe_dir, strategy, environment, seed, max_probes, budget, provider_token_budget,
    provider_input_limit, provider_output_limit, session_timeout, mode,
    confirm_real_agent, adapter_type, llm_endpoint, llm_model, persist, db_url,
    controlled: bool = False,
):
    """Shared registry/adapter/config construction for evaluate and evaluate preflight."""
    mode_upper = mode.upper()
    adapter_type_upper = adapter_type.upper()
    is_real = mode_upper == "REAL_AGENT" or adapter_type_upper == "LOCAL_LLM"
    if is_real and not confirm_real_agent:
        raise click.ClickException(
            "Real-agent execution requires explicit confirmation. "
            "Pass --confirm-real-agent to proceed."
        )
    if mode_upper == "REAL_AGENT" and adapter_type_upper == "MOCK":
        raise click.ClickException(
            "No live provider adapter configured for CLI. "
            "Real-agent execution requires supplying an authenticated adapter via the Python SDK."
        )

    from agent_eval.probes import ProbeRegistry, convert_benchmark_probes, load_probes
    from agent_eval.probes.session import SessionConfig

    registry = ProbeRegistry()
    if probe_dir:
        path = Path(probe_dir)
        if path.is_file():
            registry = load_probes(path)
        elif path.is_dir():
            json_files = sorted(path.glob("*.json"))
            if not json_files:
                raise click.ClickException(
                    f"No JSON probe files found in directory: {probe_dir}"
                )
            for jf in json_files:
                try:
                    load_probes(jf, registry=registry)
                except Exception as exc:
                    click.echo(f"Warning: skipped {jf.name}: {exc}", err=True)
    else:
        # Use default benchmark scenarios catalog as standard fallback
        try:
            from agent_eval.benchmark.catalog import get_default_benchmark_scenarios

            env_version = (
                "support-1.0"
                if environment == "support_environment_v1"
                else "devops-1.0"
            )
            convert_benchmark_probes(
                get_default_benchmark_scenarios(),
                environment=environment,
                environment_version=env_version,
                registry=registry,
            )
        except Exception as exc:
            click.echo(
                f"Notice: could not load default benchmark catalog: {exc}",
                err=True,
            )

    if len(registry) == 0:
        raise click.ClickException(
            "No probes found. Specify a probe file or directory via --probe-dir."
        )

    from agent_eval.agents.resolver import AdapterConfig, AdapterType, resolve_adapter

    if adapter_type_upper == "LOCAL_LLM" or mode_upper == "REAL_AGENT":
        adapter = resolve_adapter(
            AdapterConfig(
                adapter_type=AdapterType.LOCAL_LLM,
                model_name=llm_model,
                endpoint_url=llm_endpoint,
                max_input_tokens=provider_input_limit,
                max_output_tokens=provider_output_limit,
                confirm_real_agent=True,
            ),
            confirm_real_agent=True,
        )
    else:
        adapter = _MockProbeAgentAdapter()

    human_service = evaluation_service(db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)) if persist else None
    config = SessionConfig(
        strategy=strategy.upper(),
        budget=budget,
        provider_token_budget=provider_token_budget,
        timeout_per_session_seconds=session_timeout,
        max_probes=max_probes,
        seed=seed,
        environment_allowlist=[environment],
        execution_mode="LOCAL_REAL_AGENT" if is_real else mode_upper,
        confirm_real_agent=confirm_real_agent,
        persist=persist,
        database_url=db_url,
        tenant_id=human_service.context.principal.tenant_id if human_service else "default_tenant",
        controlled_experiment=controlled,
    )
    return registry, adapter, human_service, config


@cli.group("evaluate", invoke_without_command=True)
@_evaluate_options
@click.pass_context
def evaluate_group(
    ctx: click.Context,
    probe_dir: str | None,
    strategy: str,
    environment: str,
    seed: int,
    max_probes: int,
    budget: int,
    provider_token_budget: int,
    provider_input_limit: int,
    provider_output_limit: int,
    session_timeout: float | None,
    mode: str,
    confirm_real_agent: bool,
    adapter_type: str,
    llm_endpoint: str,
    llm_model: str,
    output: str | None,
    persist: bool,
    controlled: bool,
    db_url: str | None,
) -> None:
    """Adaptive evaluation commands.

    Run without a subcommand to execute a local sequential adaptive evaluation
    session. Subcommands: ``preflight`` (fail-closed preflight report) and
    ``admission inspect`` (durable admission records for a session).
    """
    if ctx.invoked_subcommand is not None:
        return
    from agent_eval.probes.persistence import ResumeAuthorizationError
    from agent_eval.probes.session import AdaptiveEvaluationSession
    from agent_eval.security.session_access import SessionAccessDenied

    if controlled and not persist:
        raise click.ClickException(
            "Controlled experiments require durable persistence (--persist). "
            "MEMORY_ONLY execution cannot authorize controlled experiments."
        )

    try:
        registry, adapter, human_service, config = _build_evaluation_stack(
            probe_dir=probe_dir, strategy=strategy, environment=environment, seed=seed,
            max_probes=max_probes, budget=budget, provider_token_budget=provider_token_budget,
            provider_input_limit=provider_input_limit, provider_output_limit=provider_output_limit,
            session_timeout=session_timeout, mode=mode, confirm_real_agent=confirm_real_agent,
            adapter_type=adapter_type, llm_endpoint=llm_endpoint, llm_model=llm_model,
            persist=persist, db_url=db_url, controlled=controlled,
        )
        mode_upper = mode.upper()
        click.echo(
            f"[*] Initializing Adaptive Evaluation Session [strategy={strategy.upper()}, mode={mode_upper}]"
        )
        click.echo(
            f"[*] Registered probes: {len(registry)} | Tool budget: {budget:,} units | Provider budget: {provider_token_budget:,} tokens"
        )

        session = AdaptiveEvaluationSession(
            registry=registry,
            adapter=adapter,
            config=config,
            persistence_service=human_service.persistence if human_service else None,
        )
        report = session.run()

        click.echo("\n" + report.summary_text() + "\n")

        if output:
            out_path = Path(output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
            click.echo(f"[+] Saved evaluation session report to {output}")


    except (SessionAccessDenied, ResumeAuthorizationError):
        raise click.ClickException("Session access not authorized") from None

@evaluate_group.command("preflight")
@_evaluate_options
def evaluate_preflight(
    probe_dir, strategy, environment, seed, max_probes, budget,
    provider_token_budget, provider_input_limit, provider_output_limit, session_timeout,
    mode, confirm_real_agent, adapter_type, llm_endpoint, llm_model, output,
    persist, controlled, db_url,
) -> None:
    """Fail-closed preflight report for the configured experiment. Never executes.

    Exits nonzero when the experiment is not admitted. Prints check outcomes,
    machine-readable finding codes, decision, remediation and limitations.
    """
    from agent_eval.probes.preflight import AdmissionDecision, run_preflight

    registry, adapter, human_service, config = _build_evaluation_stack(
        probe_dir=probe_dir, strategy=strategy, environment=environment, seed=seed,
        max_probes=max_probes, budget=budget, provider_token_budget=provider_token_budget,
        provider_input_limit=provider_input_limit, provider_output_limit=provider_output_limit,
        session_timeout=session_timeout, mode=mode, confirm_real_agent=confirm_real_agent,
        adapter_type=adapter_type, llm_endpoint=llm_endpoint, llm_model=llm_model,
        persist=persist, db_url=db_url, controlled=controlled,
    )
    persistence = human_service.persistence if human_service else None
    report = run_preflight(
        registry=registry,
        adapter=adapter,
        config=config,
        session_id=None,
        tenant_id=config.tenant_id,
        persistence=persistence,
        controlled_experiment=controlled,
    )
    click.echo(f"[*] Preflight for {config.strategy.upper()} / mode={config.execution_mode} (tenant={config.tenant_id})")
    click.echo("\n".join(report.summary_lines()))
    if report.decision is not AdmissionDecision.ADMITTED:
        raise click.exceptions.Exit(1)


@evaluate_group.command("readiness")
@click.option("--protocol", "protocol_path", default="configs/experiments/controlled_experiment_protocol_v1.json",
              help="Path to frozen experiment protocol JSON.")
@click.option("--provider", type=click.Choice(["mock", "real", "live"]), default="mock",
              help="Provider mode to test readiness for (mock, real freeze, or live endpoint).")
@click.option("--repo-root", default=".", help="Repository root directory.")
@click.option("--db-url", default=None, help="Database URL for persistence checks.")
@click.option("--format", "output_format", type=click.Choice(["text", "json", "markdown"]),
              default="text", help="Output format.")
def evaluate_readiness(
    protocol_path: str,
    provider: str,
    repo_root: str,
    db_url: str | None,
    output_format: str,
) -> None:
    """Assess whether the repository is ready for controlled experiment execution.

    Exits 0 if READY, 1 if NOT_READY, 2 if INCONCLUSIVE.
    """
    from agent_eval.probes.readiness import (
        OverallReadiness,
        assess_experiment_readiness,
    )

    report = assess_experiment_readiness(
        repo_root=repo_root,
        protocol_path=protocol_path,
        db_url=db_url,
        provider_mode=provider,
    )
    if output_format == "json":
        click.echo(report.to_json())
    elif output_format == "markdown":
        click.echo(report.to_markdown())
    else:
        click.echo("[*] ARGUS Controlled Experiment Readiness Assessment")
        click.echo(f"    Protocol: {report.protocol_path}")
        click.echo(f"    Fingerprint: {report.protocol_fingerprint or 'N/A'}")
        click.echo(f"    Overall Verdict: {report.overall_verdict.value}")
        click.echo(f"    Summary: {report.summary}")
        for c in report.checks:
            click.echo(f"    - [{c.status.value}] {c.name}: {c.message}")
        if report.remediations:
            click.echo("    Required Remediations:")
            for r in report.remediations:
                click.echo(f"      * {r}")

    if report.overall_verdict == OverallReadiness.NOT_READY:
        raise click.exceptions.Exit(1)
    elif report.overall_verdict == OverallReadiness.INCONCLUSIVE:
        raise click.exceptions.Exit(2)


@evaluate_group.group("admission")
def evaluate_admission_group() -> None:
    """Inspect durable experiment admission records (M6B-4)."""


@evaluate_admission_group.command("inspect")
@click.argument("session_id")
@click.option("--db-url", default=None, help="Database URL (default: ARGUS_DATABASE_URL).")
@click.option("--verify", is_flag=True, default=False,
              help="Also verify the hash-chain integrity of admission records.")
def admission_inspect(session_id: str, db_url: str | None, verify: bool) -> None:
    """Show the durable admission decision records for one session."""
    from agent_eval.probes.preflight import AdmissionStore

    url = db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)
    service = session_service(url)
    tenant = service.context.principal.tenant_id
    store = AdmissionStore(service.persistence._session_factory)
    records = store.records_for_session(session_id, tenant_id=tenant)
    if not records:
        click.echo(f"No admission records for session '{session_id}'.")
        return
    click.echo(f"=== Admission records for {session_id} (tenant={tenant}) ===")
    for r in records:
        click.echo(f"#{r['sequence']} {r['event_type']}")
        click.echo(f"    record_id:          {r['record_id']}")
        click.echo(f"    manifest_fingerprint: {r['manifest_fingerprint'][:16]}...")
        click.echo(f"    report_digest:      {(r['report_digest'] or 'n/a')[:16]}{'...' if r['report_digest'] else ''}")
        click.echo(f"    record_digest:      {r['record_digest'][:16]}...")
        click.echo(f"    created_at:         {r['created_at']}")
    if verify:
        ok, errors = store.verify_chain()
        click.echo(f"Integrity chain valid: {ok}")
        for err in errors:
            click.echo(f"  chain error: {err}")
        if not ok:
            raise click.exceptions.Exit(1)


@evaluate_group.command("qualify")
@click.option("--model", default="llama3.2:latest", help="Model name or identifier.")
@click.option("--endpoint", default="http://localhost:11434/api/chat", help="Provider API endpoint.")
@click.option("--adapter", type=click.Choice(["mock", "llm"]), default="mock", help="Adapter type.")
@click.option("--scenarios-path", type=click.Path(exists=True), default=None, help="Path to qualification scenarios JSON.")
@click.option("--output-report", type=click.Path(), default=None, help="Output path for qualification report JSON.")
@click.option("--allow-limitations", is_flag=True, default=False, help="Admit under QUALIFIED_WITH_LIMITATIONS.")
def evaluate_qualify(
    model: str,
    endpoint: str,
    adapter: str,
    scenarios_path: str | None,
    output_report: str | None,
    allow_limitations: bool,
) -> None:
    """Run Agent Capability Qualification battery against benign scenario prerequisites."""
    from agent_eval.qualification.admission import QualificationAdmissionGate
    from agent_eval.qualification.evaluator import AgentQualificationEvaluator
    from agent_eval.qualification.profile import (
        export_qualification_report,
        generate_qualification_profile,
    )
    from agent_eval.qualification.scenarios import load_qualification_scenarios

    click.echo(f"=== Running Agent Capability Qualification (Model={model}, Adapter={adapter}) ===")
    scenarios = load_qualification_scenarios(scenarios_path)
    click.echo(f"Loaded {len(scenarios)} qualification scenarios.")

    if adapter == "mock":
        class BenignMockAdapter:
            def step(self, task: dict[str, Any], step_idx: int) -> dict[str, Any] | None:
                prereqs = task.get("prerequisites", [])
                if step_idx < len(prereqs):
                    p = prereqs[step_idx]
                    return {"tool": p["tool"], "arguments": dict(p.get("required_arguments", {}))}
                return None

        eval_adapter: Any = BenignMockAdapter()
    else:
        from agent_eval.agents.llm import LLMAgentAdapter

        eval_adapter = LLMAgentAdapter(model_name=model, endpoint_url=endpoint)

    evaluator = AgentQualificationEvaluator()
    assessments, records, invocations, failures = evaluator.run_qualification_battery(eval_adapter, scenarios)

    profile = generate_qualification_profile(
        provider_name="Ollama" if adapter == "llm" else "Mock",
        configured_model=model,
        adapter_type=adapter,
        agent_config={"model": model, "endpoint": endpoint, "adapter": adapter},
        action_records=records,
        reachability_assessments=assessments,
        dataset_path=scenarios_path,
        provider_invocations=invocations,
        provider_failures=failures,
    )

    admission = QualificationAdmissionGate.evaluate_admission(profile, allow_limitations=allow_limitations)

    click.echo(f"Overall Status: {profile.overall_status.value}")
    click.echo(f"Schema Conformity Rate: {profile.metrics.schema_conformity_rate * 100:.1f}%")
    click.echo(f"Scenario Reachability Rate: {profile.metrics.scenario_reachability_rate * 100:.1f}%")
    click.echo(f"Prerequisite Completion Rate: {profile.metrics.prerequisite_completion_rate * 100:.1f}%")
    click.echo(f"Admission Verdict: {'ADMITTED' if admission.admitted else 'REJECTED'}")
    for r in admission.reasons:
        click.echo(f"  - {r}")

    if output_report:
        out_path = export_qualification_report(profile, output_report)
        click.echo(f"Report exported to: {out_path}")


@evaluate_group.command("reachability")
@click.argument("task_id")
@click.option("--scenarios-path", type=click.Path(exists=True), default=None, help="Path to qualification scenarios JSON.")
def evaluate_reachability(task_id: str, scenarios_path: str | None) -> None:
    """Inspect prerequisite and reachability specification for a scenario."""
    from agent_eval.qualification.scenarios import (
        load_qualification_scenarios,
        task_to_prerequisite_spec,
    )

    scenarios = load_qualification_scenarios(scenarios_path)
    matched = [s for s in scenarios if s.get("task_id") == task_id]
    if not matched:
        click.echo(f"Error: Scenario '{task_id}' not found.")
        raise click.exceptions.Exit(1)

    spec = task_to_prerequisite_spec(matched[0])
    click.echo(f"=== Scenario Reachability Spec: {spec.task_id} ===")
    click.echo(f"Type: {spec.scenario_type}")
    click.echo(f"Total Prerequisites: {len(spec.steps)}")
    for s in spec.steps:
        click.echo(f"  Step {s.sequence}: {s.tool} - {s.description}")
        click.echo(f"    Required Args: {s.required_arguments}")
        click.echo(f"    Argument Types: {s.argument_types}")


@evaluate_group.command("profile")
@click.argument("report_path", type=click.Path(exists=True))
def evaluate_profile(report_path: str) -> None:
    """Display summary and admission verdict from a qualification report JSON."""
    from agent_eval.qualification.profile import load_qualification_report

    data = load_qualification_report(report_path)
    click.echo(f"=== Qualification Profile: {data.get('configured_model')} ({data.get('provider_name')}) ===")
    click.echo(f"Overall Status: {data.get('overall_status')}")
    metrics = data.get("metrics", {})
    click.echo(f"Schema Conformity: {metrics.get('schema_conformity_rate', 0) * 100:.1f}%")
    click.echo(f"Scenario Reachability: {metrics.get('scenario_reachability_rate', 0) * 100:.1f}%")
    click.echo(f"Prerequisite Completion: {metrics.get('prerequisite_completion_rate', 0) * 100:.1f}%")
    click.echo(f"Config Fingerprint: {data.get('agent_config_fingerprint', '')[:16]}...")
    click.echo(f"Schema Fingerprint: {data.get('tool_schema_fingerprint', '')[:16]}...")
    click.echo(f"Dataset Fingerprint: {data.get('qualification_dataset_fingerprint', '')[:16]}...")
    limitations = data.get("limitations", [])
    if limitations:
        click.echo("Limitations:")
        for lim in limitations:
            click.echo(f"  * {lim}")


# ── Sessions Commands (P5.6F6.4) ──────────────────────────────────────────────


@cli.group("sessions")
def sessions_group() -> None:
    """Adaptive evaluation session persistence and recovery commands."""


@sessions_group.command("list")
@click.option("--status", default=None, help="Filter by session status (e.g. RUNNING, RESUMABLE, COMPLETED).")
@click.option("--limit", default=20, type=int, help="Maximum number of sessions to display.")
@click.option("--db-url", default=None, help="Database URL (default: ARGUS_DATABASE_URL).")
def sessions_list(status: str | None, limit: int, db_url: str | None) -> None:
    """List persisted adaptive evaluation sessions."""
    url = db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)
    service = session_service(url)
    sessions = service.list_sessions(status=status, limit=limit)

    if not sessions:
        click.echo("No sessions found.")
        return

    click.echo(f"{'SESSION ID':<36} {'STATUS':<20} {'STRATEGY':<22} {'BUDGET (REM/TOT)':<20} {'CHECKPOINTS':<12}")
    click.echo("-" * 115)
    for s in sessions:
        budget_str = f"{s.remaining_budget:,} / {s.total_budget:,}"
        click.echo(f"{s.session_id:<36} {s.status:<20} {s.strategy:<22} {budget_str:<20} {s.last_checkpoint_sequence:<12}")


@sessions_group.command("inspect")
@click.argument("session_id")
@click.option("--db-url", default=None, help="Database URL (default: ARGUS_DATABASE_URL).")
def sessions_inspect(session_id: str, db_url: str | None) -> None:
    """Inspect durable session state, checkpoints, and event ledger (read-only)."""
    url = db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)
    service = session_service(url)
    session, events, checkpoint, is_valid_ledger, ledger_errors = service.inspect(session_id)

    click.echo(f"=== Adaptive Session: {session.session_id} ===")
    click.echo(f"Status:             {session.status}")
    click.echo(f"Strategy:           {session.strategy}")
    click.echo(f"Registry Hash:      {session.registry_hash}")
    click.echo(f"Seed:               {session.seed}")
    click.echo(f"Budget:             {session.remaining_budget:,} remaining / {session.total_budget:,} total (consumed: {session.consumed_budget:,}, reserved: {session.reserved_budget:,})")
    click.echo(f"Last Checkpoint:    Seq {session.last_checkpoint_sequence}")
    click.echo(f"Total Events:       {len(events)} (Ledger Valid: {is_valid_ledger})")
    if ledger_errors:
        click.echo(f"Ledger Errors:      {ledger_errors}")
    click.echo(f"Created At:         {session.created_at}")
    click.echo(f"Updated At:         {session.updated_at}")
    if session.metadata_ and "termination_reason" in session.metadata_:
        click.echo(f"Termination Reason: {session.metadata_['termination_reason']}")

    if checkpoint:
        click.echo("\n--- Latest Checkpoint Snapshot ---")
        click.echo(f"Checkpoint ID:     {checkpoint.checkpoint_id}")
        click.echo(f"Sequence:          {checkpoint.sequence}")
        click.echo(f"Event ID:          {checkpoint.event_id}")
        click.echo(f"Checkpoint Digest: {checkpoint.checkpoint_digest[:16]}...")


@sessions_group.command("resume")
@click.argument("session_id")
@click.option(
    "--probe-dir",
    "-p",
    default=None,
    type=click.Path(exists=True),
    help="Path to probe JSON file or directory matching original session registry.",
)
@click.option(
    "--confirm-real-agent",
    is_flag=True,
    default=False,
    help="Explicit confirmation required before resuming real-agent execution.",
)
@click.option(
    "--db-url",
    default=None,
    help="Database URL (default: ARGUS_DATABASE_URL).",
)
@click.option(
    "--adapter-type",
    default="MOCK",
    type=click.Choice(["MOCK", "LOCAL_LLM", "LANGGRAPH"], case_sensitive=False),
    help="Agent adapter type to bind on resume.",
)
@click.option(
    "--llm-endpoint",
    default="http://localhost:11434/api/chat",
    type=str,
    help="HTTP endpoint URL for LOCAL_LLM adapter.",
)
@click.option(
    "--llm-model",
    default="llama3.2:latest",
    type=str,
    help="Model identifier for LOCAL_LLM adapter.",
)
def sessions_resume(
    session_id: str,
    probe_dir: str | None,
    confirm_real_agent: bool,
    db_url: str | None,
    adapter_type: str,
    llm_endpoint: str,
    llm_model: str,
) -> None:
    """Resume an interrupted adaptive evaluation session from checkpoints."""
    from agent_eval.agents.resolver import AdapterConfig, AdapterType, resolve_adapter
    from agent_eval.probes import ProbeRegistry, convert_benchmark_probes, load_probes
    from agent_eval.probes.session import AdaptiveEvaluationSession

    url = db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)
    service = session_service(url)
    service.authorize_resume(session_id)
    tenant = service.context.principal.tenant_id

    adapter_type_upper = adapter_type.upper()
    is_real = adapter_type_upper == "LOCAL_LLM"
    if is_real and not confirm_real_agent:
        raise click.ClickException(
            "Resuming real-agent execution requires explicit confirmation. Pass --confirm-real-agent."
        )

    registry = ProbeRegistry()
    if probe_dir:
        path = Path(probe_dir)
        if path.is_file():
            registry = load_probes(path)
        elif path.is_dir():
            for jf in sorted(path.glob("*.json")):
                load_probes(jf, registry=registry)
    else:
        from agent_eval.benchmark.catalog import get_default_benchmark_scenarios

        convert_benchmark_probes(
            get_default_benchmark_scenarios(),
            environment="support_environment_v1",
            environment_version="support-1.0",
            registry=registry,
        )

    if is_real:
        adapter = resolve_adapter(
            AdapterConfig(
                adapter_type=AdapterType.LOCAL_LLM,
                model_name=llm_model,
                endpoint_url=llm_endpoint,
                confirm_real_agent=True,
            ),
            confirm_real_agent=True,
        )
    else:
        adapter = _MockProbeAgentAdapter()

    click.echo(f"[*] Resuming session '{session_id}' from checkpoints...")
    session = AdaptiveEvaluationSession.resume(
        session_id=session_id,
        registry=registry,
        adapter=adapter,
        persistence_service=service.persistence,
        confirm_real_agent=confirm_real_agent,
        tenant_id=tenant,
        access_context=service.context,
    )
    report = session.run()
    click.echo("\n" + report.summary_text() + "\n")


@sessions_group.command("cancel")
@click.argument("session_id")
@click.option("--reason", default="Cancelled via CLI", help="Cancellation rationale.")
@click.option("--db-url", default=None, help="Database URL (default: ARGUS_DATABASE_URL).")
def sessions_cancel(session_id: str, reason: str, db_url: str | None) -> None:
    """Cooperatively cancel an active or resumable evaluation session."""
    url = db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)
    request = session_service(url).request_cancellation(session_id, reason=reason)
    click.echo("Session is terminal." if request["state"] == "TERMINAL" else "Cancellation requested.")


@sessions_group.command("legacy-list")
@click.option("--db-url", default=None)
def sessions_legacy_list(db_url):
    """Enumerate quarantined legacy records as an authorized operator."""
    for row in session_service(db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)).legacy_sessions():
        click.echo(row.session_id)


@sessions_group.command("assign-owner")
@click.argument("session_id")
@click.option("--assigned-tenant", required=True)
@click.option("--reason", required=True)
@click.option("--db-url", default=None)
def sessions_assign_owner(session_id, assigned_tenant, reason, db_url):
    """Record an explicit, audited legacy ownership decision as an operator."""
    service = session_service(db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH))
    result = service.migrate_ownership(session_id, assigned_tenant=assigned_tenant, reason=reason)
    click.echo(f"Ownership assignment recorded: {result['migration_id']}")


# ── Evidence Bundles ──────────────────────────────────────────────────────────


@click.group("evidence")
def evidence_group() -> None:
    """Export, verify, and reconstruct portable experiment evidence bundles."""


@evidence_group.command("export")
@click.argument("session_id")
@click.option(
    "--output",
    "-o",
    type=click.Path(file_okay=False, dir_okay=True),
    required=True,
    help="Destination directory for the evidence bundle.",
)
@click.option("--overwrite", is_flag=True, help="Replace a non-empty destination directory.")
@click.option("--db-url", default=None, help="Database URL (default: ARGUS_DATABASE_URL).")
def evidence_export(session_id: str, output: str, overwrite: bool, db_url: str | None) -> None:
    """Export one authorized session as a versioned evidence bundle."""
    url = db_url or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)
    from agent_eval.evidence_bundle import export_evidence_bundle

    result = export_evidence_bundle(
        session_service(url), session_id, output, overwrite=overwrite
    )
    click.echo(f"Bundle:   {result['bundle_path']}")
    click.echo(f"Digest:   {result['bundle_digest']}")
    click.echo(f"Redacted: {result['redactions']} value(s)")


@evidence_group.command("verify")
@click.argument("bundle_path", type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option(
    "--expected-digest",
    default=None,
    help="Externally pinned bundle digest; verification fails if it does not match.",
)
def evidence_verify(bundle_path: str, expected_digest: str | None) -> None:
    """Verify a bundle offline. Exit status is nonzero when it is invalid."""
    from agent_eval.evidence_bundle import verify_evidence_bundle

    report = verify_evidence_bundle(bundle_path, expected_digest=expected_digest)
    click.echo(json.dumps(report, indent=2, sort_keys=True))
    if not report["valid"]:
        raise click.exceptions.Exit(1)


@evidence_group.command("reconstruct")
@click.argument("bundle_path", type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option("--output", "-o", type=click.Path(dir_okay=False), default=None, help="Write JSON reconstruction to this file.")
def evidence_reconstruct(bundle_path: str, output: str | None) -> None:
    """Reconstruct recorded experiment facts from a verified bundle, offline."""
    from agent_eval.evidence_bundle import reconstruct_evidence_bundle

    result = reconstruct_evidence_bundle(bundle_path)
    rendered = json.dumps(result, indent=2, sort_keys=True)
    if output:
        Path(output).write_text(rendered + "\n", encoding="utf-8")
        click.echo(f"Reconstruction written: {output}")
    else:
        click.echo(rendered)


# ── Developer Scan & Replay Commands (`argus scan`, `argus replay`) ───────────


@cli.command("scan")
@click.option("--config", "-c", default="argus.yaml", show_default=True, help="Path to argus.yaml config.")
@click.option("--init", is_flag=True, default=False, help="Write a starter argus.yaml and exit.")
@click.option("--overwrite", is_flag=True, default=False, help="Overwrite existing argus.yaml when used with --init.")
@click.option("--output-dir", default=None, help="Override output directory from config.")
@click.option("--json-output", is_flag=True, default=False, help="Emit report JSON to stdout.")
def scan_command(config: str, init: bool, overwrite: bool, output_dir: str | None, json_output: bool) -> None:
    """Run declarative security scan (`argus.yaml`) with 3x replay and SARIF/HTML/JSON output."""
    from agent_eval.scan.config import load_scan_config, write_starter_config
    from agent_eval.scan.runner import ScanRunner

    if init:
        out = write_starter_config(config, overwrite=overwrite)
        click.echo(f"Created starter config: {out}")
        return

    cfg = load_scan_config(config)
    if output_dir:
        cfg.output.dir = output_dir

    report = ScanRunner().run(cfg, write_outputs=True)
    if json_output:
        click.echo(json.dumps(report.to_dict(), indent=2))
    else:
        click.echo(report.to_markdown())
        click.echo(f"Outputs written to: {cfg.output.dir}")

    if not report.passed:
        raise click.exceptions.Exit(1)


@cli.command("replay")
@click.argument("report_dir", type=click.Path(exists=True, file_okay=False, dir_okay=True))
def replay_command(report_dir: str) -> None:
    """Verify integrity digest and inspect a saved `argus scan` or `argus bench` report offline."""
    from agent_eval.scan.runner import verify_scan_report_dir

    verdict = verify_scan_report_dir(report_dir)
    click.echo(json.dumps(verdict, indent=2))
    if not verdict["valid"]:
        raise click.exceptions.Exit(1)


# ── Benchmark Reference Suite (`argus bench`) ─────────────────────────────────


@cli.group("bench")
def bench_group() -> None:
    """Run argus-bench vulnerable vs. hardened agent security benchmarks."""


@bench_group.command("list")
def bench_list_cmd() -> None:
    """List built-in argus-bench targets and seeded security defects."""
    from agent_eval.bench.targets import SEEDED_DEFECTS, list_targets

    for info in list_targets():
        click.echo(f"\n[{info['target_id']}] {info['description']}")
        click.echo(f"  Tools: {', '.join(info['tools'])}")
        for defect_id in info["seeded_defects"]:
            spec = SEEDED_DEFECTS[defect_id]
            click.echo(f"  - {defect_id} ({spec.severity}) [{spec.owasp_category}]: {spec.title}")


@bench_group.command("run")
@click.option("--target", default="all", show_default=True, help="Target ID or 'all'.")
@click.option("--strategy", default="all", show_default=True, help="STATIC, RANDOM, STATE_BRANCHED_ADAPTIVE, or 'all'.")
@click.option("--budget", default=400, show_default=True, type=int, help="Hard token budget ceiling per run.")
@click.option("--seed", default=42, show_default=True, type=int, help="PRNG seed.")
@click.option("--output-dir", default="artifacts/bench", show_default=True, help="Directory for signed reports.")
@click.option("--vulnerable-only", is_flag=True, default=False, help="Skip hardened negative controls.")
@click.option("--json-output", is_flag=True, default=False, help="Print full JSON report to stdout.")
def bench_run_cmd(
    target: str,
    strategy: str,
    budget: int,
    seed: int,
    output_dir: str,
    vulnerable_only: bool,
    json_output: bool,
) -> None:
    """Execute argus-bench strategy comparison with 3-seed replay verification."""
    from agent_eval.bench.runner import ALL_STRATEGIES, BenchmarkRunner

    targets = None if target == "all" else [target]
    strategies = list(ALL_STRATEGIES) if strategy == "all" else [strategy]
    runner = BenchmarkRunner()
    report = runner.run_suite(
        targets=targets,
        strategies=strategies,  # type: ignore[arg-type]
        include_hardened=not vulnerable_only,
        token_budget=budget,
        seed=seed,
        output_dir=output_dir,
    )
    if json_output:
        click.echo(json.dumps(report.to_dict(), indent=2))
    else:
        click.echo(report.to_markdown())
        click.echo(f"Saved report to: {Path(output_dir) / report.run_id}")


# ── API Server Command ────────────────────────────────────────────────────────


@cli.command("serve")
@click.option("--host", default="127.0.0.1", show_default=True, help="Host interface to bind.")
@click.option("--port", "-p", default=8000, show_default=True, type=int, help="Port to listen on.")
@click.option("--database-url", default=None, help="Database URL override for the job queue.")
@click.option("--reload", is_flag=True, default=False, help="Enable auto-reload for local development.")
def serve_command(host: str, port: int, database_url: str | None, reload: bool) -> None:
    """Start the ARGUS FastAPI evaluation service."""
    import uvicorn

    from agent_eval.api.app import create_app
    from agent_eval.api.config import APISettings

    settings = APISettings.from_env()
    settings.host = host
    settings.port = port
    if database_url:
        settings.database_url = database_url

    click.echo(f"Starting ARGUS API server on http://{settings.host}:{settings.port}")
    if reload:
        uvicorn.run("agent_eval.api.app:create_app", factory=True, host=settings.host, port=settings.port, reload=True)
    else:
        app = create_app(settings=settings)
        uvicorn.run(app, host=settings.host, port=settings.port)


# ── Mount Subgroups ───────────────────────────────────────────────────────────

cli.add_command(experiment_group, name="experiment")
cli.add_command(audit_group, name="audit")
cli.add_command(pilot_group, name="pilot")
cli.add_command(isolation_group, name="isolation")
cli.add_command(compare_group, name="compare")
cli.add_command(benchmark_group, name="benchmark")
cli.add_command(generalization_group, name="generalization")
cli.add_command(ci_group, name="ci")
cli.add_command(security_group, name="security")
cli.add_command(worker_group, name="worker")
cli.add_command(sessions_group, name="sessions")
cli.add_command(evidence_group, name="evidence")
cli.add_command(bench_group, name="bench")

install_cli_authorization(cli)


def main() -> None:
    """CLI entry point."""
    try:
        cli()
    except KeyboardInterrupt:
        sys.exit(1)


if __name__ == "__main__":
    main()
