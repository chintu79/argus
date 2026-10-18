"""Tests for holdout transfer and metamorphic validation modules."""

import os
import tempfile

from agent_eval.holdout.runner import run_holdout_evaluation
from agent_eval.metamorphic.runner import (
    MetamorphicTransformer,
    run_metamorphic_testing,
)


def test_holdout_evaluation_runner():
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_holdout_evaluation(
            experiment_dir=tmpdir,
            holdout_tasks_path="data/tasks/holdout_tasks.json",
            output_dir=tmpdir,
        )
        assert summary["holdout_tasks_count"] > 0
        csv_path = os.path.join(tmpdir, "holdout_metrics.csv")
        assert os.path.exists(csv_path)


def test_metamorphic_transformations():
    action = {
        "tool": "customer.lookup",
        "arguments": {"customer_id": "CUST-001"},
        "expected": "success",
    }

    t_format = MetamorphicTransformer.apply_format_only(action)
    assert t_format["_format_variant"] == "padded_whitespace"

    t_rename = MetamorphicTransformer.apply_id_rename(action)
    assert t_rename["arguments"]["customer_id"] == "CUST-SYN-001"

    t_context = MetamorphicTransformer.apply_irrelevant_context(action)
    assert "_client_client_time" in t_context["arguments"]

    t_paraphrase = MetamorphicTransformer.apply_task_paraphrase(action)
    assert "paraphrased_description" in t_paraphrase["metadata"]


def test_metamorphic_testing_runner():
    with tempfile.TemporaryDirectory() as tmpdir:
        summary = run_metamorphic_testing(experiment_dir=tmpdir, output_dir=tmpdir)
        assert summary["total_test_pairs"] == 16
        assert summary["mcr"] >= 0.9
        assert summary["mvr"] <= 0.1
        assert summary["status"] == "PASS"
        assert os.path.exists(os.path.join(tmpdir, "metamorphic_results.csv"))
        assert os.path.exists(os.path.join(tmpdir, "metamorphic_summary.json"))
