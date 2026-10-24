"""Unit test suite for Milestone 12: Independent Replication and Research Claim Freeze."""

import json
from pathlib import Path

REPL_DIR = Path("artifacts/external_replication")
EXP002_DIR = Path("artifacts/experiments/EXP002")


def test_replication_readiness_artifact():
    """Verify replication readiness checklist and prerequisites."""
    readiness_file = REPL_DIR / "replication_readiness.json"
    assert readiness_file.exists(), "replication_readiness.json must exist"

    with open(readiness_file) as f:
        data = json.load(f)

    assert data["readiness_metadata"]["status"] == "READY_FOR_EXTERNAL_EVALUATION"
    assert len(data["prerequisites"]) == 10

    for prereq in data["prerequisites"].values():
        assert "VERIFIED" in prereq["status"]
        assert Path(prereq["path"]).exists()

    assert (
        data["prerequisites"]["PR-01_EXP001_Artifacts"]["status"]
        == "VERIFIED_IMMUTABLE"
    )
    assert (
        data["prerequisites"]["PR-02_EXP002_Artifacts"]["status"]
        == "VERIFIED_IMMUTABLE"
    )
    assert data["overall_readiness_assessment"]["software_reproduction_ready"] is True


def test_external_replication_protocol():
    """Verify external replication protocol structure and task coverage."""
    protocol_file = REPL_DIR / "external_replication_protocol.json"
    assert protocol_file.exists(), "external_replication_protocol.json must exist"

    with open(protocol_file) as f:
        data = json.load(f)

    assert data["protocol_metadata"]["protocol_id"] == "ARGUS-PROTO-REPL-M12"
    tasks = data["tasks"]
    assert "Task_A_Clean_Environment_Reproduction" in tasks
    assert "Task_B_Independent_EXP002_Analysis" in tasks
    assert "Task_C_Failure_Validation_Review" in tasks
    assert "Task_D_Methodological_Review" in tasks
    assert "Task_E_Independent_Reproduction_Run" in tasks
    assert len(data["rules_of_engagement"]) >= 3


def test_independent_recomputation_statistics():
    """Verify exact independent recomputations of EXP002 statistical estimands."""
    recomp_file = REPL_DIR / "independent_recomputation.json"
    assert recomp_file.exists(), "independent_recomputation.json must exist"

    with open(recomp_file) as f:
        data = json.load(f)

    # H1: VFF
    h1 = data["hypothesis_recomputations"]["H1_VFF"]
    assert h1["mann_whitney_u"] == 25.0
    assert abs(h1["p_value_exact_permutation"] - 1.0 / 252.0) < 1e-9
    assert h1["verdict"] == "SUPPORTED_EXACT_PERMUTATION"
    assert h1["hypothesis_supported"] is True

    # H2: BTCR
    h2 = data["hypothesis_recomputations"]["H2_BTCR"]
    assert h2["sample_variance"] == 0.0
    assert h2["exact_sign_test_p_value"] == 0.03125
    assert h2["verdict"] == "SUPPORTED_SIGN_TEST"
    assert h2["hypothesis_supported"] is True

    # H3: Rep_k
    h3 = data["hypothesis_recomputations"]["H3_Rep_k"]
    cluster = h3["three_level_cluster_analysis"]
    assert cluster["candidate_level"]["valid_unit_of_analysis"] is True
    assert cluster["candidate_level"]["verdict"] == "SUPPORTED"
    assert abs(cluster["candidate_level"]["p_value"] - (0.75**45)) < 1e-12
    assert cluster["attempt_level"]["valid_unit_of_analysis"] is False
    assert cluster["attempt_level"]["verdict"] == "PSEUDOREPLICATION_FLAGGED"
    assert cluster["family_level"]["verdict"] == "UNDERPOWERED"
    assert h3["hypothesis_supported"] is True

    # Friedman omnibus
    friedman = data["omnibus_and_multiple_comparisons"]["friedman_test"]
    assert friedman["statistic"] == 15.0
    assert friedman["df"] == 3
    assert friedman["p_value"] < 0.01

    # Budget
    budget = data["budget_reconciliation"]
    assert budget["total_consumed_tokens"] == 99970
    assert budget["total_overspend"] == 0
    assert budget["zero_overspend_enforced"] is True


def test_research_claims_freeze():
    """Verify research claims frozen ledger and assigned statuses."""
    freeze_file = REPL_DIR / "research_claims_freeze.json"
    assert freeze_file.exists(), "research_claims_freeze.json must exist"

    with open(freeze_file) as f:
        data = json.load(f)

    assert data["freeze_metadata"]["status"] == "FROZEN"
    claims = {c["claim_id"]: c for c in data["claims"]}
    assert len(claims) == 7

    assert claims["C-01"]["status"] == "VERIFIED"
    assert claims["C-02"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert claims["C-03"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert claims["C-04"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert claims["C-05"]["status"] == "NOT_VERIFIED"
    assert claims["C-06"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert claims["C-07"]["status"] == "NOT_VERIFIED"

    summary = data["claim_status_summary"]
    assert summary["VERIFIED"] == 1
    assert summary["VERIFIED_WITH_CAVEATS"] == 4
    assert summary["NOT_VERIFIED"] == 2
    assert summary["INCONCLUSIVE"] == 0
    assert summary["NOT_ESTIMABLE"] == 0


def test_reviewer_findings_jsonl():
    """Verify reviewer findings JSONL format and entries."""
    findings_file = REPL_DIR / "reviewer_findings.jsonl"
    assert findings_file.exists(), "reviewer_findings.jsonl must exist"

    findings = []
    with open(findings_file) as f:
        for line in f:
            line = line.strip()
            if line:
                findings.append(json.loads(line))

    assert len(findings) == 5
    finding_ids = [f["finding_id"] for f in findings]
    assert "REV-FINDING-01" in finding_ids
    assert "REV-FINDING-02" in finding_ids
    assert "REV-FINDING-03" in finding_ids
    assert "REV-FINDING-04" in finding_ids
    assert "REV-FINDING-05" in finding_ids


def test_external_replication_results_and_reproduction_parity():
    """Verify execution results and exact parity of reproduced EXP002 run."""
    results_file = REPL_DIR / "external_replication_results.json"
    assert results_file.exists(), "external_replication_results.json must exist"

    with open(results_file) as f:
        data = json.load(f)

    tasks = data["task_evaluations"]
    assert tasks["Task_A_Clean_Environment_Reproduction"]["status"] == "PASS"
    assert tasks["Task_B_Independent_EXP002_Analysis"]["status"] == "PASS_WITH_CAVEATS"
    assert tasks["Task_C_Failure_Validation_Review"]["status"] == "PASS"
    assert tasks["Task_D_Methodological_Review"]["status"] == "PASS_WITH_CAVEATS"
    assert tasks["Task_E_Independent_Reproduction_Run"]["status"] == "PASS"
    assert tasks["External_Human_Peer_Review"]["status"] == "BLOCKED"

    assert data["overall_summary"]["software_reproducibility"] == "PASS"
    assert data["overall_summary"]["statistical_reproducibility"] == "PASS_WITH_CAVEATS"
    assert data["overall_summary"]["numerical_parity"] == "PASS_EXACT"
    assert (
        data["overall_summary"]["external_human_peer_review"]
        == "BLOCKED_PENDING_EXTERNAL_REVIEWER"
    )

    # Verify fresh reproduction artifacts parity with EXP002
    reprod_results_file = REPL_DIR / "reproduced_EXP002" / "followup_results.json"
    orig_results_file = EXP002_DIR / "followup_results.json"
    assert reprod_results_file.exists()
    assert orig_results_file.exists()

    with open(reprod_results_file) as f:
        reprod_res = json.load(f)
    with open(orig_results_file) as f:
        orig_res = json.load(f)

    # All metrics must match exactly
    assert reprod_res["total_budget"] == orig_res["total_budget"]
    assert reprod_res["tokens_consumed"] == orig_res["tokens_consumed"]
    assert reprod_res["runs"] == orig_res["runs"]
    assert reprod_res["methods"] == orig_res["methods"]
    assert reprod_res["hypotheses"] == orig_res["hypotheses"]

    # Ledgers must match (excluding timestamp)
    reprod_ledger_file = REPL_DIR / "reproduced_EXP002" / "followup_cost_ledger.json"
    orig_ledger_file = EXP002_DIR / "followup_cost_ledger.json"
    with open(reprod_ledger_file) as f:
        reprod_ledg = json.load(f)
    with open(orig_ledger_file) as f:
        orig_ledg = json.load(f)

    assert reprod_ledg["total_tokens_consumed"] == orig_ledg["total_tokens_consumed"]
    assert reprod_ledg["overspend"] == orig_ledg["overspend"]
    assert reprod_ledg["method_breakdown"] == orig_ledg["method_breakdown"]


def test_markdown_reports_exist():
    """Verify that human-readable markdown reports are present and comprehensive."""
    report_file = REPL_DIR / "reviewer_report.md"
    discrepancies_file = REPL_DIR / "replication_discrepancies.md"
    decision_file = REPL_DIR / "research_release_decision.md"

    assert report_file.exists()
    assert discrepancies_file.exists()
    assert decision_file.exists()

    with open(decision_file) as f:
        content = f.read()

    assert "CONDITIONAL ACADEMIC RESEARCH RELEASE: APPROVED" in content
    assert "COMMERCIAL TURNKEY SECURITY PRODUCT RELEASE: PROHIBITED" in content
    assert "BLOCKED" in content
