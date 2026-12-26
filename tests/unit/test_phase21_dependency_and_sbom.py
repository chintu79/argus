"""Unit tests for ARGUS CycloneDX SBOM generation and dependency vulnerability auditing."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from agent_eval.cli import cli
from agent_eval.security.sbom import (
    generate_cyclonedx_sbom,
    run_dependency_security_audit,
)


class TestCycloneDXSBOM:
    """Test CycloneDX v1.5 SBOM generator."""

    def test_generate_cyclonedx_sbom_structure(self) -> None:
        sbom = generate_cyclonedx_sbom()

        assert sbom["bomFormat"] == "CycloneDX"
        assert sbom["specVersion"] == "1.5"
        assert sbom["serialNumber"].startswith("urn:uuid:")
        assert "metadata" in sbom
        assert sbom["metadata"]["component"]["name"] == "agent-eval"

        components = sbom["components"]
        assert len(components) >= 5

        comp_names = {c["name"] for c in components}
        assert "pydantic" in comp_names
        assert "click" in comp_names

        for comp in components:
            assert "name" in comp
            assert "version" in comp
            assert "type" in comp
            assert comp["scope"] == "required"

    def test_export_sbom_to_file(self, tmp_path: Path) -> None:
        out_file = tmp_path / "sbom.json"
        sbom = generate_cyclonedx_sbom(output_path=out_file)

        assert out_file.exists()
        with open(out_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        assert data["bomFormat"] == "CycloneDX"
        assert len(data["components"]) == len(sbom["components"])


class TestDependencySecurityAudit:
    """Test dependency vulnerability scanner and advisory reporter."""

    def test_run_dependency_security_audit_pass(self) -> None:
        report = run_dependency_security_audit()

        assert report["status"] == "PASS"
        assert report["overall_status"] == "PASS"
        assert report["vulnerabilities_detected"] == 0
        assert report["total_packages_scanned"] >= 5
        assert "summary" in report


class TestSecurityCLICommands:
    """Test security CLI command group."""

    def test_cli_security_sbom(self, tmp_path: Path) -> None:
        runner = CliRunner()
        out_file = tmp_path / "cli_sbom.json"
        result = runner.invoke(cli, ["security", "sbom", "--output", str(out_file)])

        assert result.exit_code == 0
        assert out_file.exists()
        assert "SBOM successfully exported" in result.output

    def test_cli_security_audit_dependencies(self) -> None:
        runner = CliRunner()
        result = runner.invoke(cli, ["security", "audit-dependencies"])

        assert result.exit_code == 0
        assert "Status:          PASS" in result.output
        assert "Vulnerabilities: 0" in result.output

    def test_cli_security_verify_integrity(self, tmp_path: Path, monkeypatch) -> None:
        runner = CliRunner()
        test_dir = tmp_path / "artifacts"
        monkeypatch.setenv("ARGUS_ARTIFACT_ROOT", str(test_dir))
        test_dir.mkdir()
        (test_dir / "valid.json").write_text('{"status": "ok"}', encoding="utf-8")

        result = runner.invoke(cli, ["security", "verify-integrity", "--artifact-dir", str(test_dir)])
        assert result.exit_code == 0
        assert "Status:            PASSED" in result.output
