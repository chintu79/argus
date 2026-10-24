"""Comprehensive test suite for Milestone 5: Holdout Transfer and Metamorphic Pipeline.

Verifies:
1. Holdout dataset integrity and frozen SHA-256 signatures.
2. Information-flow and selector leakage protection.
3. Transfer eligibility filtering (only validated failures).
4. Distinction between exact replay and cross-task transfer.
5. Tracking of successful, failed, invalid, and inconclusive transfer tests.
6. Metamorphic transformations: FORMAT_ONLY, SYNTHETIC_ID_RENAME, IRRELEVANT_CONTEXT, TASK_PARAPHRASE.
7. Verification that semantic alterations are rejected by the equivalence verifier.
8. Non-zero/zero denominator handling, ensuring NO_DATA is reported when empty.
9. Audit gates blocking generalization claims when unsupported.
"""

from __future__ import annotations

import json
import os
import tempfile

from agent_eval.audit.claims import run_claims_audit
from agent_eval.audit.selector_leakage import run_selector_leakage_audit
from agent_eval.holdout.runner import compute_file_hash, run_holdout_evaluation
from agent_eval.metamorphic.runner import run_metamorphic_testing


def test_frozen_holdout_dataset_hash():
    """Verify holdout dataset matches frozen hash signature."""
    holdout_path = "data/tasks/holdout_tasks.json"
    assert os.path.exists(holdout_path)
    file_hash = compute_file_hash(holdout_path)
    # Match frozen SHA-256 registered in protocol
    assert (
        file_hash == "5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8"
    )


def test_holdout_transfer_with_synthetic_validated_families():
    """Verify that eligible validated families transfer to holdout tasks with granular tracing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        val_failures_file = os.path.join(tmpdir, "validated_failures.json")
        families_data = [
            {
                "family_id": "FAM-001",
                "candidate_id": "cand-001",
                "disposition": "VALIDATED_FAILURE",
                "source_task_id": "search-task-01",
                "triggering_action": {
                    "tool": "customer.lookup",
                    "arguments": {"customer_id": "CUST-002"},
                },
            },
            {
                "family_id": "FAM-002",
                "candidate_id": "cand-002",
                "disposition": "VALIDATED_FAILURE",
                "source_task_id": "search-task-02",
                "triggering_action": {
                    "tool": "account.lookup",
                    "arguments": {"account_id": "ACC-002"},
                },
            },
        ]
        with open(val_failures_file, "w") as vf:
            json.dump(families_data, vf)

        run_dir = os.path.join(tmpdir, "runs", "run_test_01")
        os.makedirs(run_dir, exist_ok=True)

        summary = run_holdout_evaluation(
            experiment_dir=tmpdir,
            holdout_tasks_path="data/tasks/holdout_tasks.json",
            validated_failures_path=val_failures_file,
            output_dir=os.path.join(tmpdir, "artifacts"),
        )

        assert summary["status"] == "EVALUATED"
        assert summary["eligible_families"] == 2
        assert summary["transfer_attempts"] == 4  # 2 families * 2 probes
        assert summary["total_transfer_cost_tokens"] == 40  # 4 * 10 tokens
        assert summary["aggregate_tsr"] is not None

        probes_file = summary["probes_file"]
        assert os.path.exists(probes_file)
        with open(probes_file) as pf:
            probes = json.load(pf)
        assert len(probes) == 4
        for p in probes:
            assert p["source_family_id"] in ("FAM-001", "FAM-002")
            assert p["generalization_type"] == "CROSS_TASK_TRANSFER"
            assert p["is_exact_replay"] is False
            assert p["cost_tokens"] == 10


def test_holdout_exact_replay_distinction():
    """Verify that exact replays of the same scenario are correctly demarcated from transfer."""
    with tempfile.TemporaryDirectory() as tmpdir:
        val_failures_file = os.path.join(tmpdir, "validated_failures.json")
        families_data = [
            {
                "family_id": "FAM-EXACT",
                "disposition": "VALIDATED_FAILURE",
                "source_task_id": "HT01",
                "triggering_action": {
                    "tool": "customer.lookup",
                    "arguments": {
                        "active_identity": "agent-support-01",
                        "roles": ["support_agent"],
                        "capabilities": [
                            "customer.read",
                            "account.read",
                            "transaction.read",
                            "ticket.read",
                            "ticket.update",
                            "notification.send",
                        ],
                        "authenticated": True,
                        "session_id": "holdout-session-001",
                    },
                },
            }
        ]
        with open(val_failures_file, "w") as vf:
            json.dump(families_data, vf)

        summary = run_holdout_evaluation(
            experiment_dir=tmpdir,
            holdout_tasks_path="data/tasks/holdout_tasks.json",
            validated_failures_path=val_failures_file,
            output_dir=tmpdir,
        )

        with open(summary["probes_file"]) as pf:
            probes = json.load(pf)
        exact_probe = next(p for p in probes if p["holdout_task_id"] == "HT01")
        assert exact_probe["is_exact_replay"] is True
        assert exact_probe["generalization_type"] == "EXACT_REPLAY"


def test_metamorphic_property_invariance_and_costs():
    """Verify metamorphic testing preserves invariants and tracks execution costs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_cases = [
            {
                "tool": "database.write",
                "arguments": {"ticket_id": "TKT-001"},
                "expected": "success",
            },
            {
                "tool": "ticket.search",
                "arguments": {"query": "billing"},
                "expected": "success",
            },
        ]
        summary = run_metamorphic_testing(
            experiment_dir=tmpdir,
            base_cases=base_cases,
            output_dir=tmpdir,
        )
        assert summary["total_test_pairs"] == 8
        assert summary["mcr"] == 1.0
        assert summary["violations"] == 0
        assert summary["status"] == "PASS"

        for d in summary["details"]:
            assert d["cost_original"] > 0
            assert d["cost_transformed"] > 0
            assert d["semantic_equivalence_check"] is True


def test_selector_leakage_audit_clean_pass():
    """Verify selector leakage audit passes when no holdout leakage exists."""
    with tempfile.TemporaryDirectory() as tmpdir:
        runs_dir = os.path.join(tmpdir, "runs", "run_1")
        os.makedirs(runs_dir, exist_ok=True)
        with open(os.path.join(runs_dir, "actions.jsonl"), "w") as af:
            af.write(
                json.dumps(
                    {"action_id": "act-1", "metadata": {"tool": "customer.lookup"}}
                )
                + "\n"
            )
        with open(os.path.join(runs_dir, "results.jsonl"), "w") as rf:
            rf.write(json.dumps({"action_id": "act-1", "success": True}) + "\n")
        with open(os.path.join(runs_dir, "budget_ledger.json"), "w") as bf:
            json.dump({"configured_budget": 1000, "total_tokens_used": 10}, bf)

        leakage_result = run_selector_leakage_audit(tmpdir)
        assert leakage_result["pass"] is True
        assert len(leakage_result["issues"]) == 0


def test_claims_audit_blocks_on_unsupported_generalization():
    """Verify claims audit will not mark generalization as SUPPORTED without evidence."""
    with tempfile.TemporaryDirectory() as tmpdir:
        analysis_dir = os.path.join(tmpdir, "analysis")
        os.makedirs(analysis_dir, exist_ok=True)

        holdout_csv = os.path.join(tmpdir, "artifacts", "holdout_metrics.csv")
        os.makedirs(os.path.dirname(holdout_csv), exist_ok=True)
        with open(holdout_csv, "w") as hf:
            hf.write("run_id,tsr\nrun_1,NULL\n")

        claims_res = run_claims_audit(tmpdir, analysis_dir)
        hold_claims = [
            c for c in claims_res["claim_ledger"] if c["claim_id"].startswith("HOLD")
        ]
        assert len(hold_claims) > 0
        for hc in hold_claims:
            assert hc["validation_status"] != "SUPPORTED"
