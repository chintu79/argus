"""Unit tests for Milestone 11: Independent Statistical Audit and Research Closure."""

from __future__ import annotations

import json
from pathlib import Path


def test_audit_deliverables_directory_and_files():
    """Verify all 6 required audit deliverables exist in artifacts/audits/EXP002/."""
    audit_dir = Path("artifacts/audits/EXP002")
    assert audit_dir.exists(), "artifacts/audits/EXP002 must exist"

    required_deliverables = [
        "independent_statistics.json",
        "metric_reconciliation.json",
        "replay_validation_audit.json",
        "protocol_conformance_report.md",
        "independent_statistical_audit.md",
        "research_claims_audit.md",
    ]

    for filename in required_deliverables:
        file_path = audit_dir / filename
        assert file_path.exists(), f"Missing audit deliverable: {filename}"
        assert file_path.stat().st_size > 0, f"Audit deliverable is empty: {filename}"


def test_independent_statistics_exact_computations():
    """Verify independent_statistics.json contains exact recomputed statistics and Holm corrections."""
    stat_file = Path("artifacts/audits/EXP002/independent_statistics.json")
    with open(stat_file) as f:
        data = json.load(f)

    assert data["audit_metadata"]["protocol_id"] == "ARGUS-PROTO-EXP002-FOLLOWUP"

    hyp = data["hypotheses_audit"]
    assert "H1-FOLLOWUP" in hyp
    assert "H2-FOLLOWUP" in hyp
    assert "H3-FOLLOWUP" in hyp

    # H1: Exact permutation Mann-Whitney p-value is 1 / 252
    h1 = hyp["H1-FOLLOWUP"]
    assert h1["audit_verdict"] == "VERIFIED_WITH_CAVEATS"
    assert (
        abs(h1["recomputed_statistics"]["p_value_exact_permutation"] - (1.0 / 252.0))
        < 1e-6
    )
    assert h1["recomputed_statistics"]["cliff_delta"] == 1.0

    # H2: Exact sign test p-value is 1 / 32
    h2 = hyp["H2-FOLLOWUP"]
    assert h2["audit_verdict"] == "VERIFIED_WITH_CAVEATS"
    assert (
        abs(h2["recomputed_statistics"]["exact_sign_test_p_value"] - (1.0 / 32.0))
        < 1e-6
    )
    assert abs(h2["recomputed_statistics"]["mean_btcr"] - 0.33145917) < 1e-5

    # H3: Candidate level p-value is (0.75)^45
    h3 = hyp["H3-FOLLOWUP"]
    assert h3["audit_verdict"] == "VERIFIED_WITH_CAVEATS"
    assert (
        abs(h3["recomputed_statistics"]["candidate_level_n45_pvalue"] - (0.75**45))
        < 1e-10
    )

    # Four strategy comparison: Friedman test and Holm-adjusted p-values
    comp = data["four_strategy_comparison"]
    assert comp["friedman_test"]["statistic"] == 15.0
    assert comp["friedman_test"]["df"] == 3
    assert comp["friedman_test"]["status"] == "SIGNIFICANT"

    pw = comp["pairwise_mann_whitney"]
    for pair_key in [
        "branched_vs_static",
        "branched_vs_random",
        "branched_vs_unbranched",
    ]:
        assert pair_key in pw
        assert pw[pair_key]["p_holm"] < 0.05


def test_metric_reconciliation_exact_balances():
    """Verify metric_reconciliation.json reconciles budget, FDE, PTR, and BTCR."""
    recon_file = Path("artifacts/audits/EXP002/metric_reconciliation.json")
    with open(recon_file) as f:
        data = json.load(f)

    b = data["budget_reconciliation"]
    assert b["configured_total_tokens"] == 100000
    assert b["recomputed_total_tokens"] == 99970
    assert b["budget_remaining"] == 30
    assert b["total_overspend"] == 0
    assert b["zero_overspend_enforced"] is True

    cat = b["cost_categories"]
    assert cat["execution"] == 99900
    assert cat["snapshot"] == 50
    assert cat["restore"] == 20
    assert cat["failed_attempts"] == 0
    assert sum(cat.values()) == 99970

    m = data["metrics_definitions_and_formulas"]
    fde = m["FDE"]
    assert abs(fde["relative_efficiency_ratio_branched_vs_static"] - 4.0048057) < 1e-4

    btcr = m["BTCR"]
    assert abs(btcr["computed_value"] - 0.33145917) < 1e-5
    assert btcr["net_token_savings_per_run"] == 2476


def test_replay_validation_audit_separation_and_families():
    """Verify replay_validation_audit.json checks disjoint seeds, 4 families, and independence levels."""
    audit_file = Path("artifacts/audits/EXP002/replay_validation_audit.json")
    with open(audit_file) as f:
        data = json.load(f)

    cand = data["candidate_audit"]
    assert cand["total_candidates"] == 45
    assert cand["total_replay_checks"] == 135
    assert cand["seed_disjointness_verified"] is True
    assert cand["dispositions_summary"]["VALIDATED_FAILURE"] == 45

    fam = data["failure_family_clustering_audit"]
    assert fam["total_families_formed"] == 4
    for fid in ["FF-001", "FF-002", "FF-003", "FF-004"]:
        assert fid in fam["families"]
        assert fam["families"][fid]["coherence_score"] == 1.0

    ind = data["independence_and_pseudoreplication_audit"]
    assert ind["attempt_level_evaluation"]["sample_size"] == 135
    assert ind["candidate_level_evaluation"]["sample_size"] == 45
    assert ind["family_level_evaluation"]["sample_size"] == 4


def test_markdown_audit_reports_contents():
    """Verify markdown audit reports contain required sections, verdicts, and claim statuses."""
    audit_dir = Path("artifacts/audits/EXP002")

    # Protocol conformance report
    proto_rpt = (audit_dir / "protocol_conformance_report.md").read_text()
    assert "PROTOCOL_CONFORMANCE_VERIFIED" in proto_rpt
    assert "Strict Zero-Overspend Enforcement" in proto_rpt

    # Independent statistical audit report
    stat_rpt = (audit_dir / "independent_statistical_audit.md").read_text()
    assert "ARGUS-AUDIT-EXP002-STATISTICAL-REPORT" in stat_rpt
    assert "Hypothesis H1-FOLLOWUP" in stat_rpt
    assert "Hypothesis H2-FOLLOWUP" in stat_rpt
    assert "Hypothesis H3-FOLLOWUP" in stat_rpt
    assert "Friedman Test" in stat_rpt

    # Research claims audit report
    claims_rpt = (audit_dir / "research_claims_audit.md").read_text()
    for claim_id in [
        "Claim C-01",
        "Claim C-02",
        "Claim C-03",
        "Claim C-04",
        "Claim C-05",
        "Claim C-06",
        "Claim C-07",
    ]:
        assert claim_id in claims_rpt

    for status in [
        "VERIFIED",
        "VERIFIED_WITH_CAVEATS",
        "NOT_VERIFIED",
        "NOT_ESTIMABLE",
    ]:
        assert status in claims_rpt
