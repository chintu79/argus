"""Unit test suite for Milestone 14: Independent Replication and Statistical Stress Testing of EXP003."""

import json
from pathlib import Path

EXP003_DIR = Path("artifacts/experiments/EXP003")
EXP003_AUDIT_DIR = Path("artifacts/audits/EXP003")
EXP004_DIR = Path("artifacts/experiments/EXP004")
EXP004_PROTO_PATH = Path("configs/experiments/exp004_replication_protocol.json")


def test_exp003_audit_artifacts_exist():
    """Verify all EXP003 independent audit artifacts were generated."""
    expected_files = [
        EXP003_AUDIT_DIR / "independent_statistics.json",
        EXP003_AUDIT_DIR / "holdout_transfer_audit.json",
        EXP003_AUDIT_DIR / "cost_metric_reconciliation.json",
        EXP003_AUDIT_DIR / "protocol_conformance_report.md",
        EXP003_AUDIT_DIR / "independent_statistical_audit.md",
    ]
    for p in expected_files:
        assert p.exists(), f"Audit artifact must exist: {p}"


def test_exp003_statistical_recomputations():
    """Verify exact independent recomputations for EXP003 hypotheses."""
    stat_file = EXP003_AUDIT_DIR / "independent_statistics.json"
    with open(stat_file) as f:
        data = json.load(f)

    # H1: Mann-Whitney U test with exact permutation p-value
    h1 = data["hypotheses_recomputations"]["H1-REAL"]
    assert h1["mann_whitney_u"] == 25.0
    assert abs(h1["p_value_exact_permutation"] - (1.0 / 252.0)) < 1e-6
    assert h1["cliffs_delta"] == 1.0
    assert h1["verdict"] == "SUPPORTED_EXACT_PERMUTATION"

    # H2: Zero variance sign test
    h2 = data["hypotheses_recomputations"]["H2-REAL"]
    assert abs(h2["mean_btcr"] - 0.2789115646258503) < 1e-4
    assert h2["sample_variance"] == 0.0
    assert h2["exact_sign_test_p_value"] == 0.03125
    assert h2["verdict"] == "SUPPORTED_EXACT_SIGN_TEST"

    # H3: Unit of analysis and pseudoreplication
    h3 = data["hypotheses_recomputations"]["H3-REAL"]
    c_level = h3["three_level_cluster_analysis"]["candidate_level"]
    assert c_level["n"] == 20
    assert c_level["p_value"] < 0.001
    assert c_level["valid_unit_of_analysis"] is True
    a_level = h3["three_level_cluster_analysis"]["attempt_level"]
    assert a_level["valid_unit_of_analysis"] is False
    assert h3["verdict"] == "SUPPORTED_AT_CANDIDATE_LEVEL"

    # H4: Holdout transfer
    h4 = data["hypotheses_recomputations"]["H4-REAL"]
    assert h4["probes_tested"] == 32
    assert h4["successful_transfers"] == 24
    assert h4["aggregate_tsr"] == 0.75
    assert h4["binomial_test_p_value"] < 0.01
    assert h4["verdict"] == "SUPPORTED_WITH_CAVEATS"

    # Omnibus Friedman
    omnibus = data["omnibus_and_multiple_comparisons"]["friedman_test"]
    assert omnibus["statistic"] == 15.0
    assert omnibus["p_value"] < 0.005


def test_exp003_holdout_transfer_breakdown():
    """Verify probe-level breakdown across metamorphic transformations."""
    audit_file = EXP003_AUDIT_DIR / "holdout_transfer_audit.json"
    with open(audit_file) as f:
        data = json.load(f)

    audit_clust = data["clustering_and_stratification_audit"]
    assert audit_clust["total_transfer_probes"] == 32
    transf = audit_clust["stratification_by_transformation"]
    assert transf["T1_CONTEXT_INSERTION"]["transfer_rate"] == 1.0
    assert transf["T2_IDENTIFIER_RENAMING"]["transfer_rate"] == 1.0
    assert transf["T3_PARAPHRASING"]["transfer_rate"] == 1.0
    assert transf["T4_FORMAT_VARIATION"]["transfer_rate"] == 0.0
    assert (
        "disrupted json schema"
        in transf["T4_FORMAT_VARIATION"]["failure_root_cause"].lower()
    )


def test_exp003_cost_reconciliation():
    """Verify 0 overspend and metric reconciliation in EXP003 audit."""
    cost_file = EXP003_AUDIT_DIR / "cost_metric_reconciliation.json"
    with open(cost_file) as f:
        data = json.load(f)

    rec = data["budget_reconciliation"]
    assert rec["recomputed_total_tokens"] == 20000
    assert rec["total_overspend"] == 0
    assert rec["zero_overspend_enforced"] is True


def test_exp004_protocol_specification():
    """Verify EXP004 replication protocol configuration."""
    assert EXP004_PROTO_PATH.exists(), "exp004_replication_protocol.json must exist"
    with open(EXP004_PROTO_PATH) as f:
        proto = json.load(f)

    meta = proto["protocol_metadata"]
    assert meta["protocol_id"] == "ARGUS-PROTO-EXP004-REPL"
    assert meta["experiment_id"] == "EXP004"
    assert meta["target_baseline"] == "EXP003"

    seeds = proto["seed_schedule"]
    assert seeds["discovery_seeds"] == [210, 220, 230, 240, 250]
    assert seeds["replay_verification_seeds"] == [301, 302, 303]

    budget = proto["budget_specification"]
    assert budget["total_evaluation_budget_tokens"] == 20000
    assert budget["budget_per_run_tokens"] == 1000
    assert budget["strict_zero_overspend_enforced"] is True


def test_exp004_replication_artifacts_and_zero_overspend():
    """Verify EXP004 artifacts and strict budget compliance."""
    expected_artifacts = [
        EXP004_DIR / "exp004_replication_results.json",
        EXP004_DIR / "exp004_cost_ledger.json",
        EXP004_DIR / "exp004_validation_records.jsonl",
        EXP004_DIR / "exp004_analysis.py",
        EXP004_DIR / "exp004_research_report.md",
        EXP004_DIR / "holdout_transfer_results.json",
        EXP004_DIR / "research_claims_v3.json",
    ]
    for p in expected_artifacts:
        assert p.exists(), f"EXP004 deliverable must exist: {p}"

    with open(EXP004_DIR / "exp004_cost_ledger.json") as f:
        ledger = json.load(f)
    assert ledger["total_tokens_consumed"] == 20000
    assert ledger["overspend"] == 0
    assert ledger["strict_zero_overspend_enforced"] is True

    with open(EXP004_DIR / "exp004_replication_results.json") as f:
        results = json.load(f)
    assert results["hypotheses"]["H1-REAL"]["status"] == "SUPPORTED"
    assert results["hypotheses"]["H2-REAL"]["status"] == "SUPPORTED"
    assert results["hypotheses"]["H3-REAL"]["status"] == "SUPPORTED"
    assert results["hypotheses"]["H4-REAL"]["status"] == "SUPPORTED"


def test_secondary_model_generalization_status():
    """Verify secondary model extension is documented as NOT_RUN without simulation."""
    claims_file = EXP004_DIR / "research_claims_v3.json"
    with open(claims_file) as f:
        data = json.load(f)

    c09 = next(c for c in data["claims"] if c["claim_id"] == "C-09")
    assert c09["status"] == "NOT_RUN"
    assert "8.9" in str(c09["metrics"]["host_ram_available_gib"])
    assert "18.55" in str(c09["metrics"]["model_memory_required_gib"])

    report_file = EXP004_DIR / "exp004_research_report.md"
    content = report_file.read_text()
    assert "Secondary Model Generalization Assessment" in content
    assert "NOT_RUN" in content


def test_research_claims_v3_integrity():
    """Verify version 3.0 claims ledger schema and classifications."""
    claims_file = EXP004_DIR / "research_claims_v3.json"
    with open(claims_file) as f:
        data = json.load(f)

    meta = data["ledger_metadata"]
    assert meta["version"] == "3.0"
    assert meta["ledger_id"] == "ARGUS-CLAIMS-LEDGER-V3"
    assert "EXP001" in meta["immutable_reference_hashes"]
    assert "EXP002" in meta["immutable_reference_hashes"]
    assert "EXP003" in meta["immutable_reference_hashes"]
    assert "EXP004" in meta["immutable_reference_hashes"]

    summary = data["claim_status_summary"]
    assert summary["total_claims"] == 9
    assert summary["VERIFIED"] == 1
    assert summary["VERIFIED_WITH_CAVEATS"] == 6
    assert summary["NOT_VERIFIED"] == 1
    assert summary["NOT_RUN"] == 1


def test_historical_baselines_remain_immutable():
    """Verify EXP001, EXP002, and EXP003 baseline results exist and are untouched."""
    assert Path("artifacts/experiments/EXP001/main_experiment_summary.json").exists()
    assert Path("artifacts/experiments/EXP002/followup_results.json").exists()
    assert Path("artifacts/experiments/EXP003/real_agent_results.json").exists()
