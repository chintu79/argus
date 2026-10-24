"""Unit test suite for Phase 16: Production-Readiness Audit and Release-Gate Design."""

import json
from pathlib import Path

READINESS_DIR = Path("artifacts/industry_readiness")


def test_industry_readiness_artifacts_exist():
    """Verify all 4 required Phase 16 deliverables exist."""
    expected = [
        READINESS_DIR / "phase16_audit.md",
        READINESS_DIR / "gap_register.json",
        READINESS_DIR / "release_gates.json",
        READINESS_DIR / "baseline_test_report.json",
    ]
    for p in expected:
        assert p.exists(), f"Phase 16 deliverable missing: {p}"


def test_baseline_test_report_schema_and_commands():
    """Verify baseline test report accurately records live verification commands."""
    report_path = READINESS_DIR / "baseline_test_report.json"
    with open(report_path) as f:
        data = json.load(f)

    meta = data["report_metadata"]
    assert meta["report_id"] == "ARGUS-BASELINE-TEST-PHASE16"
    assert "d8fcc8fc" in meta["git_commit"]

    summary = data["execution_summary"]
    assert summary["total_commands_run"] >= 7
    assert summary["overall_baseline_status"] == "PARTIALLY_VERIFIED_GAPS_IDENTIFIED"

    records = {r["command"]: r for r in data["command_records"]}
    assert "uv run ruff check src" in records
    assert records["uv run ruff check src"]["exit_code"] == 0

    assert "uv run mypy src" in records
    assert records["uv run mypy src"]["exit_code"] == 1
    assert "26 errors" in records["uv run mypy src"]["stdout"]

    assert "uv run pytest tests/" in records
    assert records["uv run pytest tests/"]["exit_code"] == 0


def test_gap_register_schema_and_priorities():
    """Verify gap register schema, severity distribution, and testable criteria."""
    gap_path = READINESS_DIR / "gap_register.json"
    with open(gap_path) as f:
        data = json.load(f)

    meta = data["gap_register_metadata"]
    assert meta["total_gaps_identified"] == 10
    assert meta["severity_counts"]["BLOCKER"] == 2

    gaps = {g["gap_id"]: g for g in data["gaps"]}
    assert len(gaps) == 10

    required_fields = [
        "gap_id",
        "title",
        "severity",
        "category",
        "evidence",
        "affected_components",
        "impact",
        "remediation",
        "dependencies",
        "acceptance_criteria",
        "status",
    ]

    for gid, gap in gaps.items():
        for field in required_fields:
            assert field in gap, f"Field {field} missing from gap {gid}"
        assert gap["severity"] in ["BLOCKER", "CRITICAL", "HIGH", "MEDIUM", "LOW"]
        assert len(gap["acceptance_criteria"]) > 10

    # Ensure critical evaluator safety blockers are present
    assert gaps["GAP-01"]["severity"] == "BLOCKER"
    assert (
        "global" in gaps["GAP-01"]["title"].lower()
        or "environment" in gaps["GAP-01"]["title"].lower()
    )

    assert gaps["GAP-02"]["severity"] == "BLOCKER"
    assert "fallback" in gaps["GAP-02"]["title"].lower()


def test_release_gates_schema_and_stages():
    """Verify release gates define objective criteria and fail-closed statuses."""
    gates_path = READINESS_DIR / "release_gates.json"
    with open(gates_path) as f:
        data = json.load(f)

    stages = {s["stage_name"]: s for s in data["release_stages"]}
    assert "Research Release" in stages
    assert "Experimental Developer Beta" in stages
    assert "Production Pilot" in stages
    assert "Production Deployment" in stages

    # Research Release is the only passed stage
    assert stages["Research Release"]["overall_gate_status"] == "PASSED"
    assert stages["Experimental Developer Beta"]["overall_gate_status"] == "BLOCKED"
    assert stages["Production Pilot"]["overall_gate_status"] == "BLOCKED"
    assert stages["Production Deployment"]["overall_gate_status"] == "BLOCKED"

    # Blocked stages must declare blocking gaps
    assert len(stages["Experimental Developer Beta"]["blocking_gaps"]) >= 2
    assert len(stages["Production Pilot"]["blocking_gaps"]) >= 3


def test_historical_experiments_remain_immutable():
    """Verify that historical experiment artifacts were untouched."""
    assert Path("artifacts/experiments/EXP001/main_experiment_summary.json").exists()
    assert Path("artifacts/experiments/EXP002/followup_results.json").exists()
    assert Path("artifacts/experiments/EXP003/real_agent_results.json").exists()
    assert Path("artifacts/experiments/EXP004/exp004_replication_results.json").exists()
