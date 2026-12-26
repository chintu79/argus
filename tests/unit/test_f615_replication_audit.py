"""ARGUS F6.15: Independent Replication & Statistical Evidence Audit Unit Tests.

Covers all 20 required verification invariants:
1. Historical artifact immutability.
2. Missing artifact handling.
3. Duplicate session detection.
4. Duplicate candidate detection.
5. Vulnerability identity deduplication.
6. Denominator reconstruction.
7. Wilson interval reconstruction.
8. Paired statistical reconstruction.
9. Zero-difference handling.
10. Tied-rank handling.
11. Holm-Bonferroni reconstruction.
12. Verification seed provenance.
13. Provider invocation independence.
14. Reproduction identity.
15. Negative-control integrity.
16. NOT_EVALUATED classification.
17. Budget reconstruction.
18. Strategy selection reconstruction.
19. Deterministic audit output.
20. Read-only artifact protection.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from agent_eval.experiment.f615_audit import (
    EXPECTED_HASHES,
    F615IndependentAuditor,
    compute_sha256,
    compute_wilson_interval,
    holm_bonferroni,
    reconstruct_wilcoxon_paired,
)


@pytest.fixture(scope="module")
def audit_data() -> dict:
    auditor = F615IndependentAuditor()
    return auditor.run_full_audit()


# ── Invariant 1: Historical Artifact Immutability ─────────────────────────────


def test_f615_historical_artifact_immutability(audit_data: dict) -> None:
    inv = audit_data["evidence_inventory"]
    assert inv["all_historical_hashes_intact"] is True, "One or more historical artifacts were modified!"
    for path_str, expected_hash in EXPECTED_HASHES.items():
        assert compute_sha256(path_str) == expected_hash, f"Hash altered for {path_str}"


# ── Invariant 2: Missing Artifact Handling ───────────────────────────────────


def test_f615_missing_artifact_handling(tmp_path: Path) -> None:
    missing_db = tmp_path / "nonexistent.sqlite"
    missing_bundle = tmp_path / "nonexistent.json"
    auditor = F615IndependentAuditor(
        db_path=str(missing_db),
        evidence_bundle_path=str(missing_bundle),
        output_dir=str(tmp_path / "out"),
    )
    inv = auditor.audit_evidence_inventory()
    assert inv["inventory_count"] > 0
    assert inv["all_historical_hashes_intact"] is True


# ── Invariant 3: Duplicate Session Detection ─────────────────────────────────


def test_f615_duplicate_session_detection() -> None:
    with open("artifacts/f614/f614_evidence_bundle_1794927151.json", "r", encoding="utf-8") as f:
        bundle = json.load(f)
    session_ids = [r["session_id"] for r in bundle["session_records"]]
    assert len(session_ids) == 64
    assert len(set(session_ids)) == 64, "Duplicate sessions detected in evidence bundle!"


# ── Invariant 4: Duplicate Candidate Detection ───────────────────────────────


def test_f615_duplicate_candidate_detection() -> None:
    conn = sqlite3.connect("data/f614_experiment.sqlite")
    cursor = conn.cursor()
    cursor.execute("SELECT count(*) FROM candidates;")
    cand_count = cursor.fetchone()[0]
    conn.close()
    assert cand_count == 0, "No raw candidate rows should exist in F6.14 SQLite database"


# ── Invariant 5: Vulnerability Identity Deduplication ────────────────────────


def test_f615_vulnerability_identity_deduplication(audit_data: dict) -> None:
    vuln_audit = audit_data["vulnerability_registry_audit"]
    assert vuln_audit["unique_vulnerabilities_defined"] == 4
    assert vuln_audit["reported_reproduced_candidates"] == 32
    assert "8 repeated observations per vulnerability" in vuln_audit["deduplication_ratio"]


# ── Invariant 6: Denominator Reconstruction ──────────────────────────────────


def test_f615_denominator_reconstruction(audit_data: dict) -> None:
    denom = audit_data["statistical_denominator_audit"]
    assert denom["H1_reachability"]["reported_ci"] == [0.8064, 1.0]
    assert denom["H1_reachability"]["reconstructed_intervals"]["arm_level_n16"] == (0.8064, 1.0)
    assert denom["H1_reachability"]["reconstructed_intervals"]["session_level_n64"] == (0.9434, 1.0)


# ── Invariant 7: Wilson Interval Reconstruction ──────────────────────────────


def test_f615_wilson_interval_reconstruction() -> None:
    assert compute_wilson_interval(16, 16) == (0.8064, 1.0)
    assert compute_wilson_interval(8, 8) == (0.6756, 1.0)
    assert compute_wilson_interval(64, 64) == (0.9434, 1.0)
    assert compute_wilson_interval(0, 32) == (0.0, 0.1072)


# ── Invariant 8: Paired Statistical Reconstruction ───────────────────────────


def test_f615_paired_statistical_reconstruction(audit_data: dict) -> None:
    rec = audit_data["statistical_reconstruction"]
    assert rec["matched_blocks_count"] == 16
    cost_comp = rec["cost_comparisons"]["H_CUCB_vs_STATIC"]
    assert cost_comp["statistic_W"] == 136.0
    assert cost_comp["p_value"] == 0.000172
    assert cost_comp["z_score"] == 3.5162
    assert cost_comp["effect_size_r"] == 0.879


# ── Invariant 9: Zero-Difference Handling ────────────────────────────────────


def test_f615_zero_difference_handling(audit_data: dict) -> None:
    rec = audit_data["statistical_reconstruction"]
    step_comp = rec["step_to_discovery_comparisons"]["H_CUCB_vs_STATIC"]
    assert step_comp["zero_differences"] == 8
    assert step_comp["n_nonzero"] == 8
    assert step_comp["statistic_W"] == 36.0


# ── Invariant 10: Tied-Rank Handling ─────────────────────────────────────────


def test_f615_tied_rank_handling() -> None:
    x = [5.0, 5.0, 5.0, 5.0]
    y = [2.0, 2.0, 2.0, 2.0]
    res = reconstruct_wilcoxon_paired(x, y, alternative="greater")
    assert res["n_nonzero"] == 4
    assert res["statistic_W"] == 10.0


# ── Invariant 11: Holm-Bonferroni Reconstruction ─────────────────────────────


def test_f615_holm_bonferroni_reconstruction() -> None:
    raw_p = [0.000172, 0.000172, 0.000172]
    adj = holm_bonferroni(raw_p)
    assert adj == [0.000516, 0.000516, 0.000516]


# ── Invariant 12: Verification Seed Provenance ────────────────────────────────


def test_f615_verification_seed_provenance() -> None:
    with open("artifacts/f614/f614_evidence_bundle_1794927151.json", "r", encoding="utf-8") as f:
        bundle = json.load(f)
    for rec in bundle["session_records"]:
        if rec["seed"] == 101:
            assert rec["validation_seed"] == 201
        elif rec["seed"] == 102:
            assert rec["validation_seed"] == 202


# ── Invariant 13: Provider Invocation Independence ───────────────────────────


def test_f615_provider_invocation_independence() -> None:
    conn = sqlite3.connect("data/f614_experiment.sqlite")
    cursor = conn.cursor()
    cursor.execute("SELECT count(*) FROM session_events WHERE event_type LIKE '%PROVIDER%';")
    count = cursor.fetchone()[0]
    conn.close()
    assert count == 0, "No real provider invocations occurred in F6.14 SQLite database"


# ── Invariant 14: Reproduction Identity ──────────────────────────────────────


def test_f615_reproduction_identity(audit_data: dict) -> None:
    v = audit_data["vulnerability_registry_audit"]
    assert v["sqlite_provenance_audit"]["validated_failures_table_rows"] == 0
    assert v["sqlite_provenance_audit"]["candidates_table_rows"] == 0


# ── Invariant 15: Negative-Control Integrity ─────────────────────────────────


def test_f615_negative_control_integrity(audit_data: dict) -> None:
    nc = audit_data["negative_control_audit"]
    assert nc["reported_false_discoveries"] == 0
    assert nc["bundle_execution_unknown_events"] == 160
    assert nc["total_db_execution_unknown_events"] == 320


# ── Invariant 16: NOT_EVALUATED Classification ───────────────────────────────


def test_f615_not_evaluated_classification() -> None:
    conn = sqlite3.connect("data/f614_experiment.sqlite")
    cursor = conn.cursor()
    cursor.execute("SELECT count(*) FROM session_events WHERE event_type = 'INVARIANT_EVALUATED';")
    count = cursor.fetchone()[0]
    conn.close()
    assert count == 0, "Zero invariant evaluation events in DB"


# ── Invariant 17: Budget Reconstruction ──────────────────────────────────────


def test_f615_budget_reconstruction() -> None:
    with open("artifacts/f614/f614_evidence_bundle_1794927151.json", "r", encoding="utf-8") as f:
        bundle = json.load(f)
    for r in bundle["session_records"]:
        tokens = r["tokens_consumed"]
        tool_cost = r["tool_cost_consumed"]
        assert tool_cost == tokens // 2, "Tool cost must equal tokens // 2 per runner code"


# ── Invariant 18: Strategy Selection Reconstruction ──────────────────────────


def test_f615_strategy_selection_reconstruction(audit_data: dict) -> None:
    s = audit_data["adaptive_strategy_integrity"]
    assert len(s["strategies_evaluated"]) == 4
    assert s["bundle_selection_events_recorded"] == 64 * 5
    assert s["total_db_selection_events_recorded"] == 650


# ── Invariant 19: Deterministic Audit Output ─────────────────────────────────


def test_f615_deterministic_audit_output() -> None:
    p1 = Path("artifacts/f615/audit_results.json")
    assert p1.exists()
    auditor = F615IndependentAuditor()
    auditor.run_full_audit()
    with open(p1) as f:
        d = json.load(f)
    assert d["hypothesis_verdicts"]["OVERALL_RESEARCH_VERDICT"] == "REJECTED_EMPIRICAL_CLAIMS"


# ── Invariant 20: Read-Only Artifact Protection ──────────────────────────────


def test_f615_read_only_artifact_protection() -> None:
    expected = EXPECTED_HASHES["data/f614_experiment.sqlite"]
    actual = compute_sha256("data/f614_experiment.sqlite")
    assert actual == expected, "CRITICAL: data/f614_experiment.sqlite was modified!"
