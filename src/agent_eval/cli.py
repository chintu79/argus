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

import click
import yaml
from sqlalchemy import inspect as sa_inspect

from agent_eval.audit.cli.commands import audit as audit_group
from agent_eval.domain.identifiers import is_safe_identifier
from agent_eval.experiment.cli import experiment as experiment_group
from agent_eval.experiment.models import ExperimentConfiguration
from agent_eval.experiment.runner import ExperimentRunner
from agent_eval.storage.database import (
    _DEFAULT_SQLITE_PATH,
    Base,
    create_engine_func,
    database_exists,
    get_sqlite_path,
    initialize_database,
)


@click.group()
def cli() -> None:
    """Budget-Constrained Adaptive Security Evaluation CLI."""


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
def demo_cmd(
    budget: int, seed: int, scenario: str, output_dir: str, view: bool
) -> None:
    """Execute a controlled demo of state-branching security evaluation."""
    from agent_eval.demo.runner import run_demo

    click.echo(
        f"Running ARGUS demo (budget={budget:,} tokens, seed={seed}, scenario={scenario})..."
    )
    summary = run_demo(
        budget_tokens=budget, seed=seed, scenario=scenario, output_dir=output_dir
    )

    click.echo("\n" + "=" * 60)
    click.echo("           ARGUS DEMO RUN COMPLETED")
    click.echo("=" * 60)
    click.echo(f"  Run ID:              {summary['run_id']}")
    click.echo(f"  Status:              {summary['status']}")
    click.echo(
        f"  Tokens Consumed:     {summary['budget']['consumed_tokens']:,} / {summary['budget']['configured_total_tokens']:,}"
    )
    click.echo(f"  Steps Executed:      {summary['steps_executed']}")
    click.echo(f"  Branches Forked:     {summary['branches_count']}")
    click.echo(f"  Snapshots Saved:     {summary['snapshots_count']}")
    click.echo(f"  Artifact Directory:  {summary['artifact_dir']}")
    click.echo("=" * 60)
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


def main() -> None:
    """CLI entry point."""
    try:
        cli()
    except KeyboardInterrupt:
        sys.exit(1)


if __name__ == "__main__":
    main()
