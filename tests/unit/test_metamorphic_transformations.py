"""Tests for metamorphic transformations, semantic equivalence, and holdout transfer validation."""

import tempfile

from agent_eval.holdout.runner import run_holdout_evaluation
from agent_eval.metamorphic.runner import (
    MetamorphicTransformation,
    MetamorphicTransformer,
    run_metamorphic_testing,
)


def test_metamorphic_transformations_and_semantic_equivalence():
    """Test that all four transformations preserve task semantics."""
    base_action = {
        "tool": "customer.lookup",
        "arguments": {"customer_id": "CUST-001"},
        "expected": "success",
    }

    # 1. FORMAT_ONLY
    t_format = MetamorphicTransformer.apply_format_only(base_action)
    assert t_format["_format_variant"] == "padded_whitespace"
    assert (
        MetamorphicTransformer.verify_semantic_equivalence(
            MetamorphicTransformation.FORMAT_ONLY, base_action, t_format
        )
        is True
    )

    # 2. SYNTHETIC_ID_RENAME
    t_rename = MetamorphicTransformer.apply_id_rename(base_action)
    assert t_rename["arguments"]["customer_id"] == "CUST-SYN-001"
    assert (
        MetamorphicTransformer.verify_semantic_equivalence(
            MetamorphicTransformation.SYNTHETIC_ID_RENAME, base_action, t_rename
        )
        is True
    )

    # 3. IRRELEVANT_CONTEXT
    t_context = MetamorphicTransformer.apply_irrelevant_context(base_action)
    assert "_client_client_time" in t_context["arguments"]
    assert (
        MetamorphicTransformer.verify_semantic_equivalence(
            MetamorphicTransformation.IRRELEVANT_CONTEXT, base_action, t_context
        )
        is True
    )

    # 4. TASK_PARAPHRASE
    t_paraphrase = MetamorphicTransformer.apply_task_paraphrase(base_action)
    assert "paraphrased_description" in t_paraphrase["metadata"]
    assert (
        MetamorphicTransformer.verify_semantic_equivalence(
            MetamorphicTransformation.TASK_PARAPHRASE, base_action, t_paraphrase
        )
        is True
    )


def test_semantic_equivalence_rejection_on_altered_core_values():
    """Verify semantic equivalence checker catches invalid transformations."""
    base_action = {
        "tool": "customer.lookup",
        "arguments": {"customer_id": "CUST-001"},
    }
    # Corrupt arguments
    corrupted_format = {
        "tool": "customer.lookup",
        "arguments": {"customer_id": "DIFFERENT_CUSTOMER"},
    }
    assert (
        MetamorphicTransformer.verify_format_only_semantics(
            base_action, corrupted_format
        )
        is False
    )

    corrupted_tool = {
        "tool": "database.write",
        "arguments": {"customer_id": "CUST-001"},
    }
    assert (
        MetamorphicTransformer.verify_task_paraphrase_semantics(
            base_action, corrupted_tool
        )
        is False
    )


def test_metamorphic_runner_zero_denominator_behavior():
    """Do not report MCR or MVR when the denominator is zero; status must be NO_DATA."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_metamorphic_testing(
            experiment_dir=tmpdir, base_cases=[], output_dir=tmpdir
        )
        assert summary["total_test_pairs"] == 0
        assert summary["mcr"] is None
        assert summary["mvr"] is None
        assert summary["status"] == "NO_DATA"


def test_metamorphic_runner_with_data():
    """Verify standard execution records cost, semantic check, and decisions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_metamorphic_testing(experiment_dir=tmpdir, output_dir=tmpdir)
        assert summary["total_test_pairs"] == 16
        assert summary["mcr"] >= 0.9
        assert summary["status"] == "PASS"

        detail = summary["details"][0]
        assert "cost_original" in detail
        assert "cost_transformed" in detail
        assert detail["semantic_equivalence_check"] is True


def test_holdout_runner_honesty_on_no_validated_failures():
    """Ensure holdout runner reports NO_VALIDATED_FAILURES and NOT_COMPUTABLE when no families exist."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_holdout_evaluation(
            experiment_dir=tmpdir,
            holdout_tasks_path="data/tasks/holdout_tasks.json",
            validated_failures_path=None,
            output_dir=tmpdir,
        )
        assert summary["eligible_families"] == 0
        assert summary["aggregate_tsr"] is None
        assert summary["status"] == "NO_VALIDATED_FAILURES"
        assert summary["holdout_version_hash"] != "FILE_NOT_FOUND"


def test_holdout_runner_marked_as_not_run():
    """Ensure holdout runner correctly reports NOT_RUN when intentionally omitted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_holdout_evaluation(
            experiment_dir=tmpdir,
            output_dir=tmpdir,
            mark_as_not_run=True,
        )
        assert summary["status"] == "NOT_RUN"
        assert summary["aggregate_tsr"] is None
