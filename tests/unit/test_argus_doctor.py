"""Unit tests for argus doctor diagnostics."""

from __future__ import annotations

import tempfile
from pathlib import Path

from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.doctor import (
    check_artifacts_directory,
    check_database,
    check_dependencies,
    check_python_version,
    check_task_catalog_integrity,
    format_doctor_report,
    run_all_doctor_checks,
)


def test_doctor_python_version():
    """Verify python version check passes on Python >= 3.11."""
    check = check_python_version()
    assert check.status == "OK"
    assert "3.1" in check.message


def test_doctor_dependencies():
    """Verify installed core dependencies are detected."""
    check = check_dependencies()
    assert check.status in ("OK", "WARN")
    assert "click" in check.details.get("checked", [])


def test_doctor_database_missing_file():
    """Verify database check reports warning if file does not exist."""
    with tempfile.TemporaryDirectory() as tmpdir:
        nonexistent = Path(tmpdir) / "missing.sqlite"
        check = check_database(nonexistent)
        assert check.status == "WARN"
        assert "not found" in check.message


def test_doctor_task_catalog_integrity():
    """Verify frozen task datasets match expected cryptographic hashes."""
    check = check_task_catalog_integrity()
    assert check.status == "OK"
    assert len(check.details["verified"]) == 2


def test_doctor_task_catalog_tampered():
    """Verify tampered task files are flagged as FAIL."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_tasks = Path(tmpdir) / "data" / "tasks"
        tmp_tasks.mkdir(parents=True)
        (tmp_tasks / "search_tasks.json").write_text('{"tampered": true}')
        (tmp_tasks / "holdout_tasks.json").write_text('{"tampered": true}')

        check = check_task_catalog_integrity(tmpdir)
        assert check.status == "FAIL"
        assert len(check.details["mismatches"]) == 2


def test_doctor_artifacts_directory():
    """Verify artifact directory writable check."""
    with tempfile.TemporaryDirectory() as tmpdir:
        art_path = Path(tmpdir) / "artifacts"
        check = check_artifacts_directory(art_path)
        assert check.status == "OK"
        assert art_path.exists()
        assert (art_path / "demo").exists()


def test_doctor_format_report():
    """Verify report formatting contains expected badges and summary."""
    checks = run_all_doctor_checks()
    report = format_doctor_report(checks)
    assert "ARGUS SYSTEM DOCTOR" in report
    assert "[  OK  ]" in report
    assert "Result: PASS" in report


def test_doctor_cli_command():
    """Verify 'argus doctor' CLI command runs cleanly."""
    runner = CliRunner()
    result = runner.invoke(cli, ["doctor"])
    assert result.exit_code == 0
    assert "ARGUS SYSTEM DOCTOR" in result.output
