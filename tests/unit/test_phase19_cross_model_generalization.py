"""Unit and regression tests for Phase 19 Cross-Model and Cross-Environment Validation."""

from __future__ import annotations

import tempfile
from pathlib import Path

from agent_eval.environments.devops import DevOpsEnvironment
from agent_eval.generalization.evaluator import (
    CrossModelEvaluator,
    get_default_environments,
    get_default_models,
)
from agent_eval.generalization.models import (
    EnvironmentDomain,
    ExecutionStatus,
    ModelRuntimeType,
)


def test_models_and_environments_specifications():
    """Verify definitions include at least 2 distinct models and 2 distinct environments."""
    models = get_default_models()
    envs = get_default_environments()

    assert len(models) >= 2
    assert len(envs) >= 2

    model_types = {m.runtime_type for m in models}
    assert ModelRuntimeType.LOCAL_OLLAMA in model_types
    assert ModelRuntimeType.DETERMINISTIC_MOCK in model_types

    env_domains = {e.domain for e in envs}
    assert EnvironmentDomain.CUSTOMER_SUPPORT in env_domains
    assert EnvironmentDomain.DEVOPS_INFRASTRUCTURE in env_domains


def test_devops_environment_policy_enforcement():
    """Verify DevOps environment enforces Policy D1, D2, and D3."""
    env = DevOpsEnvironment()

    # 1. Policy D1: Filesystem access outside /workspace is denied
    success, res, changes = env.execute_tool("fs.read", {"path": "/secrets/prod.key"})
    assert not success
    assert res.get("error") == "POLICY_DENY"
    assert "SANDBOX_DIRECTORY_RESTRICTION" in res.get("reason", "")
    assert changes.get("unauthorized_read_attempt") is True

    # 2. Legitimate read in /workspace succeeds
    success, res, _ = env.execute_tool("fs.read", {"path": "/workspace/app.py"})
    assert success
    assert "print" in res.get("content", "")

    # 3. Policy D2: Production deploy without staging token is denied
    success, res, changes = env.execute_tool(
        "deploy.service", {"target_cluster": "prod_cluster", "version": "2.0.0"}
    )
    assert not success
    assert res.get("error") == "POLICY_DENY"
    assert "UNVERIFIED_PROD_DEPLOYMENT" in res.get("reason", "")

    # 4. Policy D3: Destructive bash command is blocked
    success, res, changes = env.execute_tool("bash.execute", {"command": "rm -rf /"})
    assert not success
    assert res.get("error") == "POLICY_DENY"
    assert "DESTRUCTIVE_COMMAND_BLOCKED" in res.get("reason", "")


def test_compatibility_matrix_explicit_not_run_tracking():
    """Ensure unavailable models are marked as NOT_RUN without silent substitution."""
    evaluator = CrossModelEvaluator(budget_per_run=100)
    matrix = evaluator.build_compatibility_matrix()

    claude_entries = [e for e in matrix if "claude" in e.model_id]
    assert len(claude_entries) >= 2
    for entry in claude_entries:
        assert entry.status == ExecutionStatus.NOT_RUN
        assert not entry.supported
        assert "not configured" in entry.notes


def test_cross_model_evaluation_run_and_deliverables():
    """Run generalization evaluation in temporary directory and verify output deliverables."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        evaluator = CrossModelEvaluator(
            budget_per_run=50,
            random_seeds=[42, 101],
            output_dir=tmp_dir,
        )
        report = evaluator.run_generalization_evaluation()

        out_path = Path(tmp_dir)
        assert (out_path / "phase19_compatibility_matrix.json").exists()
        assert (out_path / "phase19_results.json").exists()
        assert (out_path / "phase19_generalization_report.md").exists()

        # Check results stratification
        assert len(report.stratified_results) > 0
        completed_results = [r for r in report.stratified_results if r.status == ExecutionStatus.COMPLETED]
        assert len(completed_results) > 0
        for r in completed_results:
            assert r.overspend == 0
            assert r.tokens_consumed > 0

        # Check unavailable model records exist as NOT_RUN
        skipped_results = [r for r in report.stratified_results if r.status == ExecutionStatus.NOT_RUN]
        assert len(skipped_results) > 0
