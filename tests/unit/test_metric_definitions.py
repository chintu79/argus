"""Tests for metric definitions, formulas, and edge cases."""

from agent_eval.analysis.metrics import (
    compute_aufdc,
    compute_btcr,
    compute_cpf,
    compute_fde,
    compute_frr,
    compute_mcr,
    compute_mvr,
    compute_ptr,
    compute_rep_k,
    compute_tsr,
    compute_ttff,
    compute_vff,
)


def test_vff_computation():
    assert compute_vff({"validated_family_count": 3}) == 3
    assert compute_vff({"validated_family_count": "5"}) == 5
    assert compute_vff({"validated_family_count": "invalid"}) == 0
    assert compute_vff({}) == 0


def test_fde_computation():
    assert compute_fde(vff=4, tokens_used=1000) == 0.004
    assert compute_fde(vff=0, tokens_used=1000) == 0.0
    assert compute_fde(vff=4, tokens_used=0) is None
    assert compute_fde(vff=4, tokens_used=-50) is None


def test_cpf_computation():
    assert compute_cpf(vff=2, tokens_used=1000) == 500.0
    # Must return None (NULL), never 0.0 or infinity
    assert compute_cpf(vff=0, tokens_used=1000) is None
    assert compute_cpf(vff=2, tokens_used=0) is None


def test_ttff_computation():
    assert (
        compute_ttff({"validated_family_count": 2}, tokens_before_first_family=250)
        == 250.0
    )
    # If no family discovered, TTFF is NULL (None)
    assert compute_ttff({"validated_family_count": 0}) is None


def test_aufdc_computation():
    points = [(0.0, 0), (0.5, 2), (1.0, 4)]
    area = compute_aufdc(points, budget_total=1000)
    assert area is not None
    assert abs(area - 2.0) < 1e-5
    assert compute_aufdc([], budget_total=1000) is None
    assert compute_aufdc(points, budget_total=0) is None


def test_rep_k_computation():
    assert compute_rep_k(successful_replays=3, k_attempts=3) == 1.0
    assert compute_rep_k(successful_replays=2, k_attempts=3) == 2 / 3
    assert compute_rep_k(successful_replays=0, k_attempts=0) is None


def test_frr_computation():
    assert compute_frr(reproduced_families=2, eligible_families=4) == 0.5
    assert compute_frr(reproduced_families=0, eligible_families=0) is None


def test_ptr_and_btcr_computation():
    # PTR: (100 - 30) / 100 = 0.70
    assert compute_ptr(unbranched_prefix_tokens=100, branched_prefix_tokens=30) == 0.70
    assert compute_ptr(unbranched_prefix_tokens=0, branched_prefix_tokens=0) is None

    # BTCR: (100 - (30 + 10 + 5)) / 100 = 0.55 (net token reduction)
    btcr_positive = compute_btcr(
        unbranched_prefix_tokens=100,
        branched_prefix_tokens=30,
        snapshot_tokens=10,
        restore_tokens=5,
    )
    assert abs(btcr_positive - 0.55) < 1e-5

    # BTCR when snapshot overhead exceeds savings: (50 - (40 + 20 + 10)) / 50 = -0.40
    btcr_negative = compute_btcr(
        unbranched_prefix_tokens=50,
        branched_prefix_tokens=40,
        snapshot_tokens=20,
        restore_tokens=10,
    )
    assert abs(btcr_negative - (-0.40)) < 1e-5


def test_tsr_computation():
    assert compute_tsr(successful_transfers=3, transfer_probes=10) == 0.30
    # Denominator zero must be None (NOT_COMPUTABLE)
    assert compute_tsr(successful_transfers=0, transfer_probes=0) is None


def test_mcr_and_mvr_computation():
    assert compute_mcr(consistent_pairs=9, total_pairs=10) == 0.90
    assert compute_mvr(violations=1, total_pairs=10) == 0.10
    # Zero denominator must be None (NO_DATA)
    assert compute_mcr(consistent_pairs=0, total_pairs=0) is None
    assert compute_mvr(violations=0, total_pairs=0) is None


def test_detect_incorrect_denominators_and_empty_datasets():
    """Verify all metrics guard against zero denominators and empty inputs."""
    # FDE
    assert compute_fde(vff=5, tokens_used=0) is None
    assert compute_fde(vff=0, tokens_used=0) is None

    # CPF
    assert compute_cpf(vff=0, tokens_used=500) is None
    assert compute_cpf(vff=0, tokens_used=0) is None

    # TTFF
    assert compute_ttff({"validated_family_count": 0}) is None

    # AUFDC
    assert compute_aufdc([], budget_total=100) is None
    assert compute_aufdc([(0.0, 0)], budget_total=100) is None  # < 2 points

    # Rep_k and FRR
    assert compute_rep_k(0, 0) is None
    assert compute_frr(0, 0) is None

    # PTR and BTCR
    assert compute_ptr(0, 0) is None
    assert compute_btcr(0, 0, 0, 0) is None

    # TSR, MCR, MVR
    assert compute_tsr(0, 0) is None
    assert compute_mcr(0, 0) is None
    assert compute_mvr(0, 0) is None


def test_canonical_hypothesis_mappings():
    """Verify canonical hypothesis mappings across research report definitions."""
    from agent_eval.research_report.sections import generate_research_questions

    res = generate_research_questions("EXP001", "ANA001", mode="PROTOCOL")
    content = res.content

    # H1 must evaluate VFF/discovery
    assert "H1" in content and "VFF" in content
    # H2 must evaluate discovery efficiency (AUFDC/FDE/CPF)
    assert "H2" in content and "AUFDC" in content
    # H3 must evaluate branching efficiency (PTR/BTCR)
    assert "H3" in content and ("PTR" in content or "BTCR" in content)
    # H4 must evaluate reproducibility (Rep_k/FRR)
    assert "H4" in content and ("Rep_k" in content or "FRR" in content)
    # H5 must evaluate transfer generalization (TSR)
    assert "H5" in content and "TSR" in content
    # Ensure no mislabeling of H3 as TSR or H5 as PTR
    assert "H5: State branching" not in content
    assert "H3: Failure families generalize" not in content


def test_stale_artifact_detection():
    """Verify that stale artifacts (older than raw runs) can be detected."""
    import os
    import tempfile
    import time

    with tempfile.TemporaryDirectory() as tmpdir:
        runs_dir = os.path.join(tmpdir, "runs")
        analysis_dir = os.path.join(tmpdir, "analysis")
        os.makedirs(runs_dir)
        os.makedirs(analysis_dir)

        # Create older analysis summary
        summary_file = os.path.join(analysis_dir, "summary.json")
        with open(summary_file, "w") as f:
            f.write('{"status": "old"}')

        # Ensure run directory is created strictly after
        time.sleep(0.05)
        run_file = os.path.join(runs_dir, "results.jsonl")
        with open(run_file, "w") as f:
            f.write('{"action_id": "act_new"}\n')

        # Check mtime
        is_stale = os.path.getmtime(summary_file) < os.path.getmtime(run_file)
        assert is_stale is True
