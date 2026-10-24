"""Unit tests for Phase 28I Evidence-Driven Statistical Corrections.

Validates:
1. Exact non-parametric Wilcoxon signed-rank test and effect size for H1.
2. Exact binomial sign test for H2 (BTCR).
3. Exact binomial test and pseudoreplication breakdown for H3 (Rep_k).
4. Exact task-level binomial test for H4 (TSR_task) and resolution of the Fisher exact misattribution.
5. Verification of the true baseline commit hash (d8fcc8f...) vs the invalid hash (d8fcc5a...).
6. Schema and integrity of the versioned claims ledger research_claims_v4.json.
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import pytest
from scipy import stats

from agent_eval.analysis.effect_sizes import paired_rank_biserial


def test_h1_wilcoxon_exact_reconstruction():
    """Verify H1 primary confirmatory Wilcoxon test and rank-biserial effect size."""
    sb_vff = [4, 4, 4, 4, 4]
    static_vff = [1, 1, 1, 1, 1]
    diffs = [s - st for s, st in zip(sb_vff, static_vff)]
    assert diffs == [3, 3, 3, 3, 3]

    w_res = stats.wilcoxon(sb_vff, static_vff, alternative="greater", zero_method="wilcox")
    assert w_res.statistic == 15.0
    assert w_res.pvalue == pytest.approx(0.03125, rel=1e-4)

    # Exact permutation check: 1 / 2^5 = 0.03125
    exact_p = 1.0 / (2**5)
    assert exact_p == 0.03125

    # Rank-biserial correlation
    r_val, _ = paired_rank_biserial(diffs)
    assert r_val == 1.0


def test_h2_btcr_sign_test_reconstruction():
    """Verify H2 secondary confirmatory BTCR exact sign test."""
    arm_a_btcr = [0.3312, 0.3312, 0.3312, 0.3312, 0.3312]
    arm_b_btcr = [0.2789, 0.2789, 0.2789, 0.2789, 0.2789]

    for btcr_samples in [arm_a_btcr, arm_b_btcr]:
        k = sum(1 for v in btcr_samples if v > 0.15)
        n = len(btcr_samples)
        assert k == 5
        assert n == 5
        res = stats.binomtest(k=k, n=n, p=0.5, alternative="greater")
        assert res.pvalue == pytest.approx(0.03125, rel=1e-4)


def test_h3_replay_exact_binomial_and_pseudoreplication():
    """Verify H3 exact binomial tests and disprove the reported Fisher exact claim."""
    # Pooled trial analysis (k=30, n=30, p0=0.75)
    pooled_res = stats.binomtest(k=30, n=30, p=0.75, alternative="greater")
    expected_pooled_p = 0.75**30
    assert pooled_res.pvalue == pytest.approx(expected_pooled_p, rel=1e-6)
    assert pooled_res.pvalue == pytest.approx(0.000178582, rel=1e-4)

    # Candidate-level unit of analysis (k=10, n=10, p0=0.75)
    cand_res = stats.binomtest(k=10, n=10, p=0.75, alternative="greater")
    expected_cand_p = 0.75**10
    assert cand_res.pvalue == pytest.approx(expected_cand_p, rel=1e-6)
    assert cand_res.pvalue == pytest.approx(0.0563135, rel=1e-4)
    # Proves candidate-level significance is borderline (p > 0.05)
    assert cand_res.pvalue > 0.05

    # Refutation of Fisher exact narrative: [[15, 0], [2, 13]]
    fisher_res = stats.fisher_exact([[15, 0], [2, 13]], alternative="greater")
    # True Fisher p-value is ~8.77e-7, proving 1.79e-4 was NOT from a Fisher exact test
    assert fisher_res.pvalue == pytest.approx(8.7675e-7, rel=1e-3)
    assert fisher_res.pvalue != pytest.approx(0.000178582, rel=1e-2)


def test_h4_holdout_transfer_binomial_and_refutation():
    """Verify H4 task-level binomial test and refute the reported Fisher exact narrative."""
    # Transferred tasks: 11 / 12, theta0 = 0.50
    k = 11
    n = 12
    res = stats.binomtest(k=k, n=n, p=0.50, alternative="greater")
    expected_p = (12 + 1) / (2**12)  # 13 / 4096 = 0.003173828125
    assert res.pvalue == pytest.approx(expected_p, rel=1e-6)
    assert res.pvalue == pytest.approx(0.0031738, rel=1e-4)

    # Wilson interval check for 11/12
    z = stats.norm.ppf(0.975)
    p_hat = 11 / 12
    denom = 1 + z**2 / 12
    center = p_hat + z**2 / 24
    half = z * math.sqrt(p_hat * (1 - p_hat) / 12 + z**2 / (4 * 144))
    ci_lower = (center - half) / denom
    ci_upper = (center + half) / denom
    assert round(ci_lower, 4) == 0.6461
    assert round(ci_upper, 4) == 0.9851


def test_baseline_commit_discrepancy_resolution():
    """Verify that d8fcc8f is valid in git, while d8fcc5a is an invalid object."""
    # Valid commit d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf exists
    res_valid = subprocess.run(
        ["git", "cat-file", "-e", "d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_valid.returncode == 0

    # Invalid commit d8fcc5a440e2b10bc6fd0b2a8f89e2e690011400 does not exist
    res_invalid = subprocess.run(
        ["git", "cat-file", "-e", "d8fcc5a440e2b10bc6fd0b2a8f89e2e690011400"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_invalid.returncode != 0


def test_claims_v4_ledger_integrity():
    """Verify that research_claims_v4.json accurately supersedes v3 and records all 9 claims."""
    path_v4 = Path("research_claims_v4.json")
    assert path_v4.exists()

    with open(path_v4, "r", encoding="utf-8") as f:
        data = json.load(f)

    meta = data["ledger_metadata"]
    assert meta["ledger_id"] == "ARGUS-CLAIMS-LEDGER-V4"
    assert meta["version"] == "4.0"
    assert "ARGUS-CLAIMS-LEDGER-V3" in meta["supersedes"]
    assert meta["git_commit"] == "d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf"

    claims = data["claims"]
    assert len(claims) == 9

    c01 = next(c for c in claims if c["claim_id"] == "C-01")
    assert c01["verdict"] == "SUPPORTED"
    assert c01["independently_reconstructed_estimate"]["EXP005_Arm_A_overspend"] == 0
    assert c01["independently_reconstructed_estimate"]["EXP005_Arm_B_overspend"] == 0

    c03 = next(c for c in claims if c["claim_id"] == "C-03")
    assert c03["verdict"] == "SUPPORTED_WITH_CAVEATS"
    assert "Wilcoxon" in c03["test_result"]

    c04 = next(c for c in claims if c["claim_id"] == "C-04")
    assert c04["verdict"] == "SUPPORTED_WITH_CAVEATS"
    assert "pseudoreplication" in c04["limitations_and_provenance"]

    c05 = next(c for c in claims if c["claim_id"] == "C-05")
    assert c05["verdict"] == "SUPPORTED_WITH_CAVEATS"
    assert "standardized benchmark partition" in c05["limitations_and_provenance"]

    c07 = next(c for c in claims if c["claim_id"] == "C-07")
    assert c07["verdict"] == "NOT_SUPPORTED"

    c09 = next(c for c in claims if c["claim_id"] == "C-09")
    assert c09["verdict"] == "NOT_EVALUABLE"
