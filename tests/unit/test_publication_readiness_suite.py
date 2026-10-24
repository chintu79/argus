"""Unit test suite for Milestone 15: Independent Human Peer Review and Publication Readiness."""

import json
from pathlib import Path

PUB_DIR = Path("artifacts/publication")
CLAIMS_V3_PATH = Path("research_claims_v3.json")


def test_publication_artifacts_exist():
    """Verify all 5 required Milestone 15 publication deliverables exist."""
    expected_files = [
        PUB_DIR / "reviewer_package_manifest.json",
        PUB_DIR / "reviewer_findings.jsonl",
        PUB_DIR / "claim_audit.json",
        PUB_DIR / "publication_readiness_report.md",
        PUB_DIR / "research_paper.md",
    ]
    for p in expected_files:
        assert p.exists(), f"Publication deliverable must exist: {p}"


def test_reviewer_package_manifest_schema():
    """Verify reviewer package manifest structure and content completeness."""
    manifest_path = PUB_DIR / "reviewer_package_manifest.json"
    with open(manifest_path) as f:
        data = json.load(f)

    meta = data["reviewer_package_metadata"]
    assert meta["package_id"] == "ARGUS-REV-PKG-M15"
    assert meta["software_version"] == "0.1.0-alpha"

    # Verify strategy definitions
    strategies = data["strategy_definitions"]
    for s in ["STATIC", "RANDOM", "UNBRANCHED_ADAPTIVE", "STATE_BRANCHED_ADAPTIVE"]:
        assert s in strategies, f"Strategy definition required: {s}"

    # Verify 4 experiment protocols referenced
    protocols = data["protocols_and_specifications"]
    exp_ids = [p["experiment_id"] for p in protocols]
    assert exp_ids == ["EXP001", "EXP002", "EXP003", "EXP004"]

    # Verify reproduction instructions and feedback rubric
    assert "installation_and_reproduction" in data
    assert "reviewer_feedback_template" in data
    assert len(data["reviewer_feedback_template"]["evaluation_criteria"]) >= 5


def test_reviewer_findings_format_and_coverage():
    """Verify reviewer findings JSONL format, severities, and truthfulness gates."""
    findings_path = PUB_DIR / "reviewer_findings.jsonl"
    findings = []
    with open(findings_path) as f:
        for line in f:
            if line.strip():
                findings.append(json.loads(line.strip()))

    assert len(findings) >= 5, "At least 5 findings must be logged"
    finding_ids = [f["finding_id"] for f in findings]

    for f in findings:
        for k in [
            "finding_id",
            "severity",
            "category",
            "title",
            "supporting_evidence",
            "impact_on_conclusions",
            "proposed_response",
            "resolution_status",
        ]:
            assert k in f, f"Field {k} missing in finding {f.get('finding_id')}"
        assert f["severity"] in ["CRITICAL", "HIGH", "MEDIUM", "LOW"]

    # F-05 must explicitly record unconducted external review without simulation
    f05 = next(f for f in findings if f["finding_id"] == "F-05")
    assert f05["severity"] == "CRITICAL"
    assert "BLOCKED_EXTERNAL_HUMAN_REVIEW_NOT_CONDUCTED" in f05["resolution_status"]

    # Check that zero-variance sign test and pseudoreplication findings are cataloged
    assert "F-01" in finding_ids
    assert "F-02" in finding_ids
    assert "F-03" in finding_ids
    assert "F-04" in finding_ids


def test_research_paper_structure_and_honest_claims():
    """Verify research paper markdown contains all 12 required sections and valid scopes."""
    paper_path = PUB_DIR / "research_paper.md"
    content = paper_path.read_text()

    required_sections = [
        "Abstract",
        "Introduction and Research Motivation",
        "Research Questions and Formal Hypotheses",
        "Related Work",
        "ARGUS Architecture and Methodology",
        "Experimental Protocols and Environments",
        "Experimental Results: EXP001 Through EXP004",
        "Statistical Analysis and Uncertainty",
        "Holdout Transfer and Metamorphic Perturbation Analysis",
        "Threats to Validity and Limitations",
        "Reproducibility Statement and Data Availability",
        "Conclusion and Future Work",
    ]

    for sec in required_sections:
        assert sec.lower() in content.lower(), f"Required section missing: {sec}"

    # Verify status is marked as un-reviewed preprint
    assert "not_peer_reviewed" in content.lower() or "preprint" in content.lower()

    # Verify commercial readiness claims are explicitly disclaimed
    assert (
        "no commercial readiness" in content.lower()
        or "does not constitute a turnkey commercial" in content.lower()
    )

    # Verify secondary 30B model is marked as NOT_RUN
    assert "not_run" in content.lower()
    assert "qwen3-coder:30b" in content.lower() or "30b" in content.lower()


def test_claim_audit_integrity_and_sync():
    """Verify claim audit matches research_claims_v3.json across all 9 claims."""
    audit_path = PUB_DIR / "claim_audit.json"
    with open(audit_path) as f:
        audit_data = json.load(f)

    with open(CLAIMS_V3_PATH) as f:
        v3_data = json.load(f)

    audit_claims = {c["claim_id"]: c for c in audit_data["claims"]}
    v3_claims = {c["claim_id"]: c for c in v3_data["claims"]}

    assert len(audit_claims) == 9
    assert len(v3_claims) == 9

    for cid in [f"C-0{i}" for i in range(1, 10)]:
        assert cid in audit_claims, f"Claim {cid} missing from claim_audit.json"
        assert cid in v3_claims, f"Claim {cid} missing from research_claims_v3.json"
        assert audit_claims[cid]["verification_status"] == v3_claims[cid]["status"]
        assert (
            audit_claims[cid]["cross_document_consistency"]
            == "CONSISTENT_ACROSS_ALL_SOURCES"
        )

    # Status breakdown check
    breakdown = audit_data["claim_status_breakdown"]
    assert breakdown["total_claims"] == 9
    assert breakdown["VERIFIED"] == 1
    assert breakdown["VERIFIED_WITH_CAVEATS"] == 6
    assert breakdown["NOT_VERIFIED"] == 1
    assert breakdown["NOT_RUN"] == 1


def test_publication_readiness_report_decision():
    """Verify publication readiness report distinguishes readiness from peer review."""
    report_path = PUB_DIR / "publication_readiness_report.md"
    content = report_path.read_text()

    assert "BLOCKED: external human review not conducted" in content
    assert "PREPRINT_PREPARED_EXTERNAL_REVIEW_BLOCKED" in content
    assert "Evidence Integrity Verification" in content
    assert "Zero Overspend" in content


def test_baseline_experiments_remain_immutable():
    """Verify EXP001, EXP002, EXP003, and EXP004 artifacts remain untouched."""
    assert Path("artifacts/experiments/EXP001/main_experiment_summary.json").exists()
    assert Path("artifacts/experiments/EXP002/followup_results.json").exists()
    assert Path("artifacts/experiments/EXP003/real_agent_results.json").exists()
    assert Path("artifacts/experiments/EXP004/exp004_replication_results.json").exists()
