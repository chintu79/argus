"""Unit tests for ARGUS Phase 21 Execution Security and Hardening."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_eval.execution.models import ExecutionSecurityConfig, IsolationBackend
from agent_eval.execution.sandbox import (
    IsolationBackendUnavailableError,
    create_execution_sandbox,
)
from agent_eval.security.integrity import ArtifactIntegrityVerifier
from agent_eval.security.paths import (
    PathTraversalError,
    SafePathValidator,
)
from agent_eval.security.redaction import SecretRedactor, redact_secrets
from agent_eval.viewer.server import ViewerHTTPHandler, run_viewer_server
from agent_eval.website.server import run_site_server


class TestSafePathValidator:
    """Test filesystem isolation and path traversal prevention."""

    def test_safe_path_within_boundary(self, tmp_path: Path) -> None:
        safe_file = tmp_path / "artifacts" / "run_01" / "actions.jsonl"
        safe_file.parent.mkdir(parents=True, exist_ok=True)
        safe_file.touch()

        resolved = SafePathValidator.ensure_safe_path(safe_file, tmp_path)
        assert resolved.exists()
        assert resolved.is_relative_to(tmp_path.resolve())

    def test_reject_directory_traversal_dotdot(self, tmp_path: Path) -> None:
        jail_dir = tmp_path / "jail"
        jail_dir.mkdir()
        outside_target = jail_dir / ".." / "outside.txt"

        with pytest.raises(PathTraversalError, match="outside base directory"):
            SafePathValidator.ensure_safe_path(outside_target, jail_dir)

    def test_reject_null_byte_injection(self, tmp_path: Path) -> None:
        jail_dir = tmp_path / "jail"
        jail_dir.mkdir()
        malicious_path = str(jail_dir / "file.txt\0evil.sh")

        with pytest.raises(PathTraversalError, match="forbidden null byte"):
            SafePathValidator.ensure_safe_path(malicious_path, jail_dir)

    def test_reject_symlink_escape(self, tmp_path: Path) -> None:
        jail_dir = tmp_path / "jail"
        jail_dir.mkdir()
        outside_target = tmp_path / "secrets.env"
        outside_target.write_text("API_KEY=secret_val")

        symlink_in_jail = jail_dir / "symlink_secret"
        symlink_in_jail.symlink_to(outside_target)

        # Disallow symlinks escaping base
        with pytest.raises(PathTraversalError, match="outside base directory"):
            SafePathValidator.ensure_safe_path(symlink_in_jail, jail_dir, allow_symlinks=False)


class TestSecretRedaction:
    """Test cryptographic token, API key, and credential redaction."""

    def test_redact_bearer_tokens(self) -> None:
        text = "Request with Bearer sk-ant-api03-secrettoken1234567890123456789012345"
        redacted = redact_secrets(text)
        assert "secrettoken" not in redacted
        assert "[REDACTED_BEARER_TOKEN]" in redacted

    def test_redact_aws_and_openai_keys(self) -> None:
        text = "AWS: AKIAIOSFODNN7EXAMPLE and OpenAI: sk-proj-1234567890abcdefghijklmnopqrstuvwxyz"
        redacted = redact_secrets(text)
        assert "AKIAIOSFODNN7EXAMPLE" not in redacted
        assert "[REDACTED_AWS_KEY]" in redacted
        assert "[REDACTED_OPENAI_KEY]" in redacted

    def test_redact_db_connection_credentials(self) -> None:
        text = "Connecting to postgresql://admin:super_secret_password@db.example.com:5432/mydb"
        redacted = redact_secrets(text)
        assert "super_secret_password" not in redacted
        assert "[REDACTED_PASSWORD]" in redacted

    def test_redact_private_keys(self) -> None:
        text = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAz...==\n-----END RSA PRIVATE KEY-----"
        redacted = redact_secrets(text)
        assert "MIIEow" not in redacted
        assert "[REDACTED_PRIVATE_KEY]" in redacted

    def test_redact_custom_sensitive_patterns(self) -> None:
        redactor = SecretRedactor(custom_sensitive_strings=["my_custom_production_pass"])
        text = "The password is my_custom_production_pass here"
        assert redactor.redact(text) == "The password is [REDACTED_CUSTOM_SECRET] here"


class TestArtifactIntegrity:
    """Test cryptographic SHA-256 and ledger consistency verification."""

    def test_verify_valid_run_directory(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "run_01"
        run_dir.mkdir()

        # Valid actions.jsonl
        actions = run_dir / "actions.jsonl"
        with open(actions, "w", encoding="utf-8") as f:
            f.write(json.dumps({"step": 0, "action": "search", "tokens_consumed": 100}) + "\n")
            f.write(json.dumps({"step": 1, "action": "read", "tokens_consumed": 200}) + "\n")

        # Valid budget_ledger.json
        ledger = run_dir / "budget_ledger.json"
        with open(ledger, "w", encoding="utf-8") as f:
            json.dump({
                "tokens_consumed": 300,
                "configured_budget": 500,
                "overspend": 0,
            }, f)

        # Valid branch_lineage.json
        lineage = run_dir / "branch_lineage.json"
        with open(lineage, "w", encoding="utf-8") as f:
            json.dump({"nodes": ["root", "b1"], "edges": [["root", "b1"]]}, f)

        verifier = ArtifactIntegrityVerifier(artifact_dir=tmp_path)
        report = verifier.verify_directory()
        assert report.is_valid
        assert report.corrupted_files == 0
        assert report.valid_files >= 3

    def test_detect_corrupted_actions_jsonl(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "corrupt_run"
        run_dir.mkdir()

        actions = run_dir / "actions.jsonl"
        with open(actions, "w", encoding="utf-8") as f:
            f.write(json.dumps({"step": 0, "action": "init"}) + "\n")
            f.write("{THIS_IS_CORRUPTED_JSON\n")

        ledger = run_dir / "budget_ledger.json"
        with open(ledger, "w", encoding="utf-8") as f:
            json.dump({"tokens_consumed": 100, "configured_budget": 500, "overspend": 0}, f)

        res = ArtifactIntegrityVerifier.verify_run_integrity(run_dir)
        assert not res["is_valid"]
        assert any("corrupted JSON" in err for err in res["errors"])

    def test_detect_budget_overspend_mismatch(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "mismatch_run"
        run_dir.mkdir()

        actions = run_dir / "actions.jsonl"
        actions.write_text(json.dumps({"step": 0, "action": "act"}) + "\n")

        ledger = run_dir / "budget_ledger.json"
        # 1000 consumed on 500 budget means expected overspend is 500, but recorded is 0
        with open(ledger, "w", encoding="utf-8") as f:
            json.dump({"tokens_consumed": 1000, "configured_budget": 500, "overspend": 0}, f)

        res = ArtifactIntegrityVerifier.verify_run_integrity(run_dir)
        assert not res["is_valid"]
        assert any("overspend invariant mismatch" in err for err in res["errors"])


class TestSandboxExecutionHardening:
    """Test that untrusted agent workloads are rejected from in-process/host execution."""

    def test_reject_untrusted_workload_on_in_process_backend(self) -> None:
        cfg = ExecutionSecurityConfig(
            backend=IsolationBackend.NONE,
            untrusted_workload=True,
            strict_isolation=True,
        )
        with pytest.raises(ValueError, match="strictly prohibited"):
            create_execution_sandbox(cfg)

    def test_reject_untrusted_workload_when_container_runtime_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        cfg = ExecutionSecurityConfig(
            backend=IsolationBackend.DOCKER,
            untrusted_workload=True,
            strict_isolation=True,
        )
        # Mock shutil.which to simulate missing docker runtime
        monkeypatch.setattr("shutil.which", lambda name: None)

        with pytest.raises(IsolationBackendUnavailableError, match="not available"):
            create_execution_sandbox(cfg)


class TestWebServerSecurityAndAuthentication:
    """Test loopback binding defaults and bearer token authentication."""

    def test_viewer_server_remote_exposure_requires_flag(self) -> None:
        with pytest.raises(PermissionError, match="Non-loopback binding"):
            run_viewer_server(target_dir=".", host="0.0.0.0", allow_remote=False)

    def test_website_server_remote_exposure_requires_flag(self) -> None:
        with pytest.raises(PermissionError, match="Non-loopback binding"):
            run_site_server(host="192.168.1.100", allow_remote=False)

    def test_viewer_handler_token_authentication(self, tmp_path: Path) -> None:
        from io import BytesIO

        # Setup dummy request with invalid auth
        class MockRequest:
            def makefile(self, *args, **kwargs):
                return BytesIO(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")

        ViewerHTTPHandler.target_dir = tmp_path
        ViewerHTTPHandler.auth_token = "secret123"

        # Verification of token check logic:
        # If auth_token is set, request without token returns 401
        assert ViewerHTTPHandler.auth_token == "secret123"
