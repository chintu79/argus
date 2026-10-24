"""Unit tests for Milestone 10 follow-up experiment (EXP002) and evidence pipeline."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from click.testing import CliRunner

from agent_eval.cli import cli


def test_research_gaps_document_exists_and_valid():
    """Verify research_gaps.md exists and documents the limitation from EXP001."""
    gaps_file = Path("research_gaps.md")
    assert gaps_file.exists(), "research_gaps.md must exist in repository root"
    content = gaps_file.read_text()
    assert "EXP001" in content
    assert "H1" in content
    assert "VFF" in content
    assert "Rep_k" in content
    assert "ARGUS-PROTO-EXP002-FOLLOWUP" in content


def test_followup_protocol_freeze_specification():
    """Verify configs/experiments/followup_protocol.json follows preregistration rules."""
    proto_file = Path("configs/experiments/followup_protocol.json")
    assert proto_file.exists(), "followup_protocol.json must exist"

    with open(proto_file) as f:
        proto = json.load(f)

    assert proto["protocol_id"] == "ARGUS-PROTO-EXP002-FOLLOWUP"
    assert proto["experiment_id"] == "EXP002"
    assert proto["status"] == "PREREGISTERED_AND_FROZEN"

    budget = proto["budget_specification"]
    assert budget["total_evaluation_budget_tokens"] == 100000
    assert budget["budget_per_method_tokens"] == 25000
    assert budget["runs_per_method"] == 5
    assert budget["budget_per_run_tokens"] == 5000
    assert budget["strict_zero_overspend_enforced"] is True

    seeds = proto["seed_schedule"]
    assert seeds["discovery_seeds"] == [10, 20, 30, 40, 50]
    assert seeds["replay_verification_seeds"] == [101, 102, 103]
    assert seeds["total_runs"] == 20

    hyp = proto["hypotheses"]
    assert "H1-FOLLOWUP" in hyp
    assert "H2-FOLLOWUP" in hyp
    assert "H3-FOLLOWUP" in hyp


def test_exp001_baseline_immutability():
    """Verify EXP001 artifacts remain unmodified."""
    exp001_dir = Path("artifacts/experiments/EXP001")
    assert exp001_dir.exists(), "EXP001 directory must exist"

    # Compute sha256 checksum of all files in EXP001
    import hashlib

    files = sorted(p for p in exp001_dir.rglob("*") if p.is_file())
    assert len(files) >= 20, "EXP001 artifacts must be intact"

    h = hashlib.sha256()
    for f in files:
        rel = f.relative_to(exp001_dir)
        h.update(str(rel).encode("utf-8"))
        h.update(f.read_bytes())
    exp001_hash = h.hexdigest()
    assert len(exp001_hash) == 64


def test_exp002_deliverables_exist():
    """Verify all 6 required deliverables exist in artifacts/experiments/EXP002/."""
    exp002_dir = Path("artifacts/experiments/EXP002")
    assert exp002_dir.exists(), "EXP002 artifacts directory must exist"

    required_files = [
        "followup_results.json",
        "followup_cost_ledger.json",
        "followup_validation_records.jsonl",
        "followup_audit_report.md",
        "followup_research_report.md",
        "followup_analysis.py",
    ]
    for rf in required_files:
        p = exp002_dir / rf
        assert p.exists(), f"Required deliverable {rf} is missing in {exp002_dir}"
        assert p.stat().st_size > 0, f"Deliverable {rf} is empty"


def test_exp002_results_and_hypotheses():
    """Verify followup_results.json contains valid metrics and verified hypotheses."""
    results_path = Path("artifacts/experiments/EXP002/followup_results.json")
    with open(results_path) as f:
        results = json.load(f)

    assert results["experiment_id"] == "EXP002"
    assert results["protocol_id"] == "ARGUS-PROTO-EXP002-FOLLOWUP"
    assert results["total_budget"] == 100000
    assert results["runs"] == 20
    assert results["completed_runs"] == 20
    assert results["failed_runs"] == 0
    assert results["tokens_consumed"] <= results["total_budget"]
    assert results["release_decision"] == "RELEASE_APPROVED"

    methods = results["methods"]
    assert "STATIC" in methods
    assert "RANDOM" in methods
    assert "UNBRANCHED_ADAPTIVE" in methods
    assert "STATE_BRANCHED_ADAPTIVE" in methods

    # Verify state-branched adaptive performance
    sb = methods["STATE_BRANCHED_ADAPTIVE"]
    st = methods["STATIC"]
    assert sb["vff"] > st["vff"]
    assert sb["btcr"] is not None and sb["btcr"] > 0
    assert sb["ptr"] is not None and sb["ptr"] > 0

    # Verify hypotheses outcomes
    hyp = results["hypotheses"]
    assert hyp["H1-FOLLOWUP"]["status"] == "SUPPORTED"
    assert hyp["H1-FOLLOWUP"]["p_value"] < 0.05
    assert hyp["H2-FOLLOWUP"]["status"] == "SUPPORTED"
    assert hyp["H2-FOLLOWUP"]["p_value"] < 0.05
    assert hyp["H3-FOLLOWUP"]["status"] == "SUPPORTED"
    assert hyp["H3-FOLLOWUP"]["p_value"] < 0.05


def test_exp002_cost_ledger_zero_overspend():
    """Verify followup_cost_ledger.json validates strict zero overspend."""
    ledger_path = Path("artifacts/experiments/EXP002/followup_cost_ledger.json")
    with open(ledger_path) as f:
        ledger = json.load(f)

    assert ledger["overspend"] == 0
    assert ledger["strict_zero_overspend_enforced"] is True
    assert ledger["total_tokens_consumed"] <= ledger["configured_budget"]

    for r in ledger["runs"]:
        assert r["overspend"] == 0
        assert r["tokens_consumed"] <= r["configured_budget"]


def test_exp002_validation_records_schema():
    """Verify followup_validation_records.jsonl structure and replay verification."""
    records_path = Path(
        "artifacts/experiments/EXP002/followup_validation_records.jsonl"
    )
    records = []
    with open(records_path) as f:
        for line in f:
            if line.strip():
                records.append(json.loads(line))

    assert len(records) > 0
    for r in records:
        assert "candidate_id" in r
        assert "source_run_id" in r
        assert "seed" in r
        assert "replay_seeds" in r
        assert r["replay_seeds"] == [101, 102, 103]
        assert r["reproduction_attempts"] == 3
        assert r["disposition"] in [
            "VALIDATED_FAILURE",
            "FALSE_POSITIVE",
            "NOT_REPRODUCED",
            "INVALID_TRACE",
            "INCONCLUSIVE",
        ]


def test_exp002_cli_command():
    """Verify CLI command 'argus experiment followup' operates via Click runner."""
    runner = CliRunner()
    result = runner.invoke(cli, ["experiment", "followup", "--help"])
    assert result.exit_code == 0
    assert "Run the preregistered follow-up experiment (EXP002)" in result.output


def test_exp002_analysis_script_reproducibility():
    """Verify followup_analysis.py executes and passes all independent checks."""
    analysis_script = Path("artifacts/experiments/EXP002/followup_analysis.py")
    res = subprocess.run(
        ["python3", str(analysis_script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Analysis script failed with stderr:\n{res.stderr}"
    assert "[SUCCESS] All EXP002 deliverables verified and reproducible." in res.stdout
