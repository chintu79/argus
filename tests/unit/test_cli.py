"""Unit tests for agent-eval unified CLI."""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from agent_eval.cli import cli


def test_cli_help() -> None:
    """Test CLI root help command."""
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "Budget-Constrained Adaptive Security Evaluation CLI." in result.output
    assert "db" in result.output
    assert "experiment" in result.output
    assert "audit" in result.output


def test_db_lifecycle(tmp_path: Path, monkeypatch) -> None:
    """Test db init, db status, and db reset commands on an isolated SQLite database."""
    runner = CliRunner()
    db_file = tmp_path / "test.sqlite"
    url = f"sqlite:///{db_file}"
    from agent_eval.probes.persistence import SessionPersistenceService
    from agent_eval.security.auth import generate_api_key
    from agent_eval.storage.database import immediate_session_scope
    from agent_eval.storage.models import APICredentialModel
    auth_url = f"sqlite:///{tmp_path}/auth.sqlite"
    auth = SessionPersistenceService.from_database_url(auth_url)
    key, prefix, digest = generate_api_key()
    with immediate_session_scope(auth._session_factory) as db:
        db.add(APICredentialModel(credential_id="cli-admin", tenant_id="default_tenant", role="ADMIN",
                                  name="Lifecycle fixture", key_prefix=prefix, key_hash=digest))
    monkeypatch.setenv("ARGUS_AUTH_DATABASE_URL", auth_url)
    monkeypatch.setenv("ARGUS_API_KEY", key)
    monkeypatch.setenv("ARGUS_CLI_ADMIN_PRINCIPALS", "cli-admin")

    # 1. db status before init
    result = runner.invoke(cli, ["db", "status", "--url", url])
    assert result.exit_code == 0
    assert "File Exists: False" in result.output

    # 2. db init
    result = runner.invoke(cli, ["db", "init", "--url", url])
    assert result.exit_code == 0
    assert "Database initialized successfully" in result.output
    from agent_eval.storage.database import Base

    assert f"{len(Base.metadata.tables)} tables created" in result.output
    assert db_file.exists()

    # 3. db status after init
    result = runner.invoke(cli, ["db", "status", "--url", url])
    assert result.exit_code == 0
    assert "File Exists: True" in result.output
    assert "Existing Tables" in result.output
    assert "schema_migrations" in result.output
    assert "checkpoints" in result.output
    assert "evaluation_jobs" in result.output
    assert "tenants" in result.output
    assert "api_credentials" in result.output
    assert "audit_events" in result.output
    assert "executions" in result.output
    assert "validated_failures" in result.output

    # 4. db reset
    result = runner.invoke(cli, ["db", "reset", "--url", url, "--yes"])
    assert result.exit_code == 0
    assert "Database reset successfully" in result.output
    assert db_file.exists()


def test_audit_help() -> None:
    """Test audit subcommand group help."""
    runner = CliRunner()
    result = runner.invoke(cli, ["audit", "--help"])
    assert result.exit_code == 0
    assert "Audit and validation commands" in result.output
    assert "inspect" in result.output
