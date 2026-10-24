"""Unit tests for ARGUS research release manifest, reproducibility package, and report."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _hash_file(filepath: Path) -> str:
    """Compute SHA-256 of a file."""
    return hashlib.sha256(filepath.read_bytes()).hexdigest()


def test_release_manifest_validity() -> None:
    """Verify release/release_manifest.json contents, cryptographic hashes, and experiment metrics."""
    manifest_path = Path("release/release_manifest.json")
    assert manifest_path.exists(), "release/release_manifest.json must exist"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["release_id"] == "ARGUS-REL-v0.1.0-alpha"
    assert manifest["software_version"] == "0.1.0-alpha"
    assert manifest["git_commit"] == "d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf"
    assert manifest["license"] == "MIT"

    # Verify cryptographic signatures match actual disk files
    sigs = manifest["cryptographic_signatures"]
    assert sigs["pyproject_sha256"] == _hash_file(Path("pyproject.toml"))
    assert sigs["preregistration_sha256"] == _hash_file(
        Path("configs/experiments/preregistration.json")
    )
    assert sigs["search_tasks_sha256"] == _hash_file(
        Path("data/tasks/search_tasks.json")
    )
    assert sigs["holdout_tasks_sha256"] == _hash_file(
        Path("data/tasks/holdout_tasks.json")
    )

    # Verify experiment metrics
    exp = manifest["experiment_protocol"]
    assert exp["total_budget"] == 500000
    assert exp["tokens_consumed"] == 499830.0
    assert exp["completed_runs"] == 20
    assert exp["overspend"] == 0.0

    # Verify hypothesis outcomes
    hyps = manifest["hypothesis_outcomes"]
    assert hyps["H1"]["status"] == "NOT_SUPPORTED"
    assert hyps["H2"]["status"] == "SUPPORTED"
    assert hyps["H2"]["effect_size"] == 0.3326
    assert hyps["H3"]["status"] == "INSUFFICIENT_DATA"
    assert hyps["H4"]["status"] == "INSUFFICIENT_DATA"

    # Verify release gate status
    assert manifest["audit_results"]["release_decision"] == "BLOCKED"


def test_release_bundle_structure_and_files() -> None:
    """Verify all required release documentation files exist in release/ directory."""
    expected_files = [
        "release/release_manifest.json",
        "release/README.md",
        "release/REPRODUCIBILITY.md",
        "release/CHANGELOG.md",
        "release/limitations.md",
        "release/reports/technical_research_report.md",
        "release/release_audit.md",
    ]
    for f in expected_files:
        assert Path(f).exists(), f"Missing required release file: {f}"
        assert Path(f).stat().st_size > 100, f"File appears too small or empty: {f}"


def test_technical_research_report_sections() -> None:
    """Verify technical_research_report.md contains all 10 required academic report sections."""
    report_path = Path("release/reports/technical_research_report.md")
    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")

    required_sections = [
        "1. Abstract",
        "2. Introduction",
        "3. Research Questions and Hypotheses",
        "4. Methodology",
        "5. Experimental Setup",
        "6. Results",
        "7. Discussion",
        "8. Reproducibility and External Evaluation",
        "9. Limitations",
        "10. Conclusion",
    ]
    for sec in required_sections:
        assert sec in content, f"Technical report missing required section: {sec}"

    # Verify truthfulness and key numbers
    assert "499,830" in content
    assert "500,000" in content
    assert "0.3326" in content  # BTCR
    assert "0.3333" in content  # PTR
    assert "NOT_SUPPORTED" in content  # H1
    assert "SUPPORTED" in content  # H2
    assert "INSUFFICIENT_DATA" in content  # H3/H4
    assert "BLOCKED" in content  # Release decision


def test_release_audit_table_and_verdicts() -> None:
    """Verify release_audit.md checklist and release verdicts."""
    audit_path = Path("release/release_audit.md")
    assert audit_path.exists()
    content = audit_path.read_text(encoding="utf-8")

    assert "Clean Installation" in content
    assert "Deterministic Smoke Test" in content
    assert "Cryptographic Checksums" in content
    assert "Experiment Data Preservation" in content
    assert "Analysis Recomputation" in content
    assert "Budget Ceiling Integrity" in content
    assert "State Branch Isolation" in content
    assert "Selector Leakage Protection" in content
    assert "Missing Data Representation" in content
    assert "Claims Integrity & Audit" in content
    assert "PASS" in content
    assert "BLOCKED" in content
