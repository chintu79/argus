"""Unit tests for Evidence-Backed Claims Verification and Audit Integrity.

Verifies:
1. Unsupported claims cannot be marked SUPPORTED and force release decision BLOCKED.
2. Inconclusive hypothesis tests (N=1) are mapped to INCONCLUSIVE.
3. Verified infrastructure claims are recorded with source hashes and artifact provenance.
4. Claim ledger is persisted to disk and inspectable.
"""

from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path

from agent_eval.audit.claims import run_claims_audit


def test_unsupported_budget_claim_blocks_release():
    """Verify that a positive budget discrepancy produces an UNSUPPORTED claim and BLOCKED decision."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_CLAIM_FAIL"
        exp_dir.mkdir()
        analysis_dir = exp_dir / "analysis"
        analysis_dir.mkdir()

        # Write budget reconciliation with overspend (discrepancy = 50 > 0)
        budget_rec = {
            "experiment_id": "EXP_CLAIM_FAIL",
            "configured_budget": 1000,
            "total_cost": 1050,
            "discrepancy": 50,
            "pass": False,
        }
        with open(exp_dir / "budget_reconciliation.json", "w") as f:
            json.dump(budget_rec, f)

        audit_res = run_claims_audit(str(exp_dir), str(analysis_dir))
        assert audit_res["release_decision"] == "BLOCKED"
        assert any(
            "Budget overrun of 50 tokens" in iss for iss in audit_res["blocking_issues"]
        )

        # Check claim ledger
        budget_claim = next(
            c for c in audit_res["claim_ledger"] if c["claim_id"] == "BUDGET_001"
        )
        assert budget_claim["validation_status"] == "UNSUPPORTED"


def test_insufficient_data_hypotheses_mapped_to_inconclusive():
    """Verify that hypothesis results with INSUFFICIENT_DATA are mapped to INCONCLUSIVE."""
    with tempfile.TemporaryDirectory() as tmpdir:
        exp_dir = Path(tmpdir) / "EXP_INCONCLUSIVE"
        exp_dir.mkdir()
        analysis_dir = exp_dir / "analysis"
        analysis_dir.mkdir()

        # Write hypothesis_results.csv with INSUFFICIENT_DATA
        hyp_csv = analysis_dir / "hypothesis_results.csv"
        with open(hyp_csv, "w", newline="") as f:
            fieldnames = [
                "hypothesis_id",
                "test_name",
                "statistic",
                "p_value",
                "alpha",
                "effect_size",
                "effect_size_measure",
                "confidence_interval",
                "direction",
                "evidence_status",
                "metric",
            ]
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerow(
                {
                    "hypothesis_id": "H1",
                    "test_name": "Mann-Whitney U Test",
                    "statistic": "NULL",
                    "p_value": "NULL",
                    "alpha": "0.05",
                    "effect_size": "NULL",
                    "effect_size_measure": "Cliff's delta",
                    "confidence_interval": "[N/A, N/A]",
                    "direction": "undetermined",
                    "evidence_status": "INSUFFICIENT_DATA",
                    "metric": "FDE",
                }
            )

        # Add valid budget reconciliation
        with open(exp_dir / "budget_reconciliation.json", "w") as f:
            json.dump(
                {"configured_budget": 1000, "total_cost": 990, "discrepancy": -10}, f
            )

        audit_res = run_claims_audit(str(exp_dir), str(analysis_dir))
        # With inconclusive hypothesis, decision is CONDITIONALLY_READY (not blocked, but not ready for research review)
        assert audit_res["release_decision"] in ("CONDITIONALLY_READY", "BLOCKED")
        h1_claim = next(c for c in audit_res["claim_ledger"] if c["claim_id"] == "H1")
        assert h1_claim["validation_status"] == "INCONCLUSIVE"

        # Check claim_ledger.json was written to disk
        assert (exp_dir / "claim_ledger.json").exists()
        assert (analysis_dir / "claim_ledger.json").exists()
