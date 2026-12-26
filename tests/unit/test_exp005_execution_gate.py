"""Unit tests for EXP005 Execution Gate and Revision Lineage Validation.

Verifies that the runner strictly enforces the safe revision lineage policy:
1. Baseline commit exists and is an ancestor of protocol commit.
2. Protocol commit exists and is an ancestor of (or equal to) current HEAD.
3. HEAD does not precede the protocol commit.
4. Experiment-critical tracked files are not modified between protocol commit and HEAD.
5. Missing baseline, missing protocol commit, or divergent branches block execution.
6. Missing git metadata or failed git commands fail-closed.
7. Uncommitted modifications to protected protocol files block execution.
8. Dirty but irrelevant user-owned files outside the protocol do not block execution.
9. Missing, altered, or mismatched preregistration and arm configs block execution.
10. Explicit preflight-only mode strictly blocks all live execution.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_eval.experiment.exp005_runner import (
    EXP005Runner,
    isolate_runtime_imports,
    prepare_isolated_execution_snapshot,
    run_isolated_subprocess,
    set_snapshot_writable,
    verify_snapshot_manifest,
)
from agent_eval.experiment.preflight_gate import (
    APPROVED_EXECUTION_TREE_HASH,
    EXECUTION_BASELINE_COMMIT,
    FROZEN_PREREGISTRATION_HASH,
    PROTOCOL_COMMIT,
    REGISTERED_BASELINE_REVISION,
    AlteredPreregistrationError,
    BytecodeIntegrityError,
    DatasetHashMismatchError,
    EnvironmentOverrideError,
    EXP005ExecutionGate,
    GoverningRevisionMismatchError,
    HistoricalArtifactOverwriteError,
    InvalidBudgetError,
    MissingModelSettingsError,
    MissingPreregistrationError,
    ModifiedSourceError,
    OutputDirectoryMismatchError,
    SeedScheduleMismatchError,
    SnapshotIntegrityError,
    StagedCodeError,
    StrategyMismatchError,
    UncommittedPreregistrationError,
    UntrackedCodeError,
)


@pytest.fixture
def valid_arm_a_config() -> dict:
    with open("configs/experiments/exp005_arm_a.json", "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def valid_arm_b_config() -> dict:
    with open("configs/experiments/exp005_arm_b.json", "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def gate() -> EXP005ExecutionGate:
    return EXP005ExecutionGate(
        protocol_path="configs/experiments/exp005_preregistration.json",
        expected_protocol_hash=FROZEN_PREREGISTRATION_HASH,
        expected_baseline_revision=REGISTERED_BASELINE_REVISION,
        protocol_commit=PROTOCOL_COMMIT,
        repo_root=".",
    )


# ── Protocol Presence & Hash Verification ─────────────────────────────


def test_missing_preregistration_blocks_execution(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    gate.protocol_path = Path("configs/experiments/non_existent_protocol.json")
    with pytest.raises(MissingPreregistrationError) as exc_info:
        gate.execute_preflight_check("arm_a", valid_arm_a_config)
    assert "Preregistration protocol not found" in str(exc_info.value)


def test_altered_preregistration_hash_blocks_execution(valid_arm_a_config: dict):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tmp:
        tmp.write('{"altered": true}')
        tmp_path = Path(tmp.name)

    try:
        tampered_gate = EXP005ExecutionGate(
            protocol_path=tmp_path,
            expected_protocol_hash=FROZEN_PREREGISTRATION_HASH,
            expected_baseline_revision=REGISTERED_BASELINE_REVISION,
            protocol_commit=PROTOCOL_COMMIT,
            repo_root=".",
        )
        with pytest.raises(AlteredPreregistrationError) as exc_info:
            tampered_gate.execute_preflight_check("arm_a", valid_arm_a_config)
        assert "Preregistration hash mismatch" in str(exc_info.value)
    finally:
        tmp_path.unlink(missing_ok=True)


# ── Revision Lineage Policy Tests ─────────────────────────────────────


def test_revision_lineage_success_at_protocol_commit(gate: EXP005ExecutionGate):
    """Verify that current repository state (HEAD == execution_commit) passes lineage check."""
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        head = gate.verify_governing_revision(protocol_data)
        assert head == EXECUTION_BASELINE_COMMIT


def test_revision_lineage_success_when_at_protocol_commit_directly(gate: EXP005ExecutionGate):
    """Verify that operating directly at PROTOCOL_COMMIT passes lineage check."""
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=PROTOCOL_COMMIT):
        head = gate.verify_governing_revision(protocol_data)
        assert head == PROTOCOL_COMMIT


def test_missing_baseline_commit_blocks_execution(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    tampered_data = copy.deepcopy(protocol_data)
    # Non-existent commit
    tampered_data["governing_code"]["git_commit"] = "0000000000000000000000000000000000000000"

    with pytest.raises(GoverningRevisionMismatchError) as exc_info:
        gate.verify_governing_revision(tampered_data)
    assert "does not match expected baseline" in str(exc_info.value) or "does not exist in git database" in str(exc_info.value)


def test_missing_protocol_commit_blocks_execution(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    tampered_gate = copy.deepcopy(gate)
    tampered_gate.protocol_commit = "1111111111111111111111111111111111111111"

    with pytest.raises(GoverningRevisionMismatchError) as exc_info:
        tampered_gate.verify_governing_revision(protocol_data)
    assert "Protocol commit 1111111111111111111111111111111111111111 does not exist" in str(exc_info.value)


def test_baseline_not_ancestral_to_protocol_commit_blocks(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.is_git_ancestor") as mock_ancestor:
        # First call (baseline -> protocol commit) returns False
        mock_ancestor.return_value = False
        with pytest.raises(GoverningRevisionMismatchError) as exc_info:
            gate.verify_governing_revision(protocol_data)
        assert "is not an ancestor of protocol commit" in str(exc_info.value)


def test_head_preceding_protocol_commit_blocks_execution(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=REGISTERED_BASELINE_REVISION):
        # HEAD is at baseline (preceding protocol commit)
        with pytest.raises(GoverningRevisionMismatchError) as exc_info:
            gate.verify_governing_revision(protocol_data)
        assert "precedes protocol commit" in str(exc_info.value)


def test_protocol_commit_not_ancestral_to_head_blocks_execution(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    def mock_ancestor(anc, desc, repo="."):
        return anc == REGISTERED_BASELINE_REVISION and desc == PROTOCOL_COMMIT

    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value="2222222222222222222222222222222222222222"),
        patch("agent_eval.experiment.preflight_gate.is_git_commit_exists", return_value=True),
        patch("agent_eval.experiment.preflight_gate.is_git_ancestor", side_effect=mock_ancestor),
    ):
        with pytest.raises(GoverningRevisionMismatchError) as exc_info:
            gate.verify_governing_revision(protocol_data)
        assert "is not an ancestor of current HEAD" in str(exc_info.value)


def test_experiment_critical_file_modified_in_descendant_commit_blocks(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    descendant_commit = "3333333333333333333333333333333333333333"

    def side_diff(c1, c2, repo):
        if c1 == REGISTERED_BASELINE_REVISION:
            return ["configs/experiments/exp005_preregistration.json"]
        return ["src/agent_eval/experiment/exp005_runner.py"]

    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=descendant_commit),
        patch("agent_eval.experiment.preflight_gate.is_git_commit_exists", return_value=True),
        patch("agent_eval.experiment.preflight_gate.is_git_ancestor", return_value=True),
        patch("agent_eval.experiment.preflight_gate.get_changed_files_between", side_effect=side_diff),
    ):
        with pytest.raises(GoverningRevisionMismatchError) as exc_info:
            gate.verify_governing_revision(protocol_data)
        assert "Experiment-critical tracked files modified" in str(exc_info.value)


def test_missing_git_metadata_blocks_execution(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value="UNKNOWN"):
        with pytest.raises(GoverningRevisionMismatchError) as exc_info:
            gate.verify_governing_revision(protocol_data)
        assert "Git repository metadata unavailable" in str(exc_info.value)


def test_uncommitted_protocol_file_blocks_execution(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    """Verify that an untracked/uncommitted protocol file raises UncommittedPreregistrationError."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_p = Path(tmp_dir)
        # Initialize an empty git repo
        subprocess.run(["git", "init"], cwd=str(tmp_p), check=True, capture_output=True)

        uncommitted_file = tmp_p / "configs" / "experiments" / "exp005_preregistration.json"
        uncommitted_file.parent.mkdir(parents=True, exist_ok=True)
        uncommitted_file.write_text(Path("configs/experiments/exp005_preregistration.json").read_text())

        gate_tmp = EXP005ExecutionGate(
            protocol_path=uncommitted_file,
            repo_root=tmp_p,
        )
        with pytest.raises(UncommittedPreregistrationError) as exc_info:
            gate_tmp.execute_preflight_check("arm_a", valid_arm_a_config, require_git_committed=True)
        assert "is NOT committed to version control" in str(exc_info.value)


def test_working_tree_protected_protocol_modification_blocks(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT),
        patch("agent_eval.experiment.preflight_gate.has_uncommitted_changes", return_value=True),
    ):
        with pytest.raises(AlteredPreregistrationError) as exc_info:
            gate.verify_governing_revision(protocol_data)
        assert "has uncommitted modifications in the working tree" in str(exc_info.value)


# ── Dataset Hash Verification ─────────────────────────────────────────


def test_search_tasks_hash_mismatch_blocks_execution(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    tampered_data = copy.deepcopy(protocol_data)
    tampered_data["datasets"]["search_tasks_sha256"] = "badhash000000000000000000000000000000000"

    with pytest.raises(DatasetHashMismatchError) as exc_info:
        gate.verify_datasets(tampered_data)
    assert "Search tasks hash mismatch" in str(exc_info.value)


def test_holdout_tasks_hash_mismatch_blocks_execution(gate: EXP005ExecutionGate):
    protocol_data = gate.load_and_verify_protocol()
    tampered_data = copy.deepcopy(protocol_data)
    tampered_data["datasets"]["holdout_tasks_sha256"] = "badhash000000000000000000000000000000000"

    with pytest.raises(DatasetHashMismatchError) as exc_info:
        gate.verify_datasets(tampered_data)
    assert "Holdout tasks hash mismatch" in str(exc_info.value)


# ── Configuration Consistency Tests ───────────────────────────────────


def test_search_seeds_mismatch_blocks_execution(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    protocol_data = gate.load_and_verify_protocol()
    cfg = copy.deepcopy(valid_arm_a_config)
    cfg["search_seeds"] = [1, 2, 3, 4, 5]

    with pytest.raises(SeedScheduleMismatchError) as exc_info:
        gate.verify_arm_configuration("arm_a", cfg, protocol_data)
    assert "Search seeds mismatch" in str(exc_info.value)


def test_replay_seeds_mismatch_blocks_execution(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    protocol_data = gate.load_and_verify_protocol()
    cfg = copy.deepcopy(valid_arm_a_config)
    cfg["replay_seeds"] = [999, 998, 997]

    with pytest.raises(SeedScheduleMismatchError) as exc_info:
        gate.verify_arm_configuration("arm_a", cfg, protocol_data)
    assert "Replay seeds mismatch" in str(exc_info.value)


def test_strategy_mismatch_blocks_execution(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    protocol_data = gate.load_and_verify_protocol()
    cfg = copy.deepcopy(valid_arm_a_config)
    cfg["methods"] = ["STATIC", "RANDOM"]

    with pytest.raises(StrategyMismatchError) as exc_info:
        gate.verify_arm_configuration("arm_a", cfg, protocol_data)
    assert "Methods mismatch" in str(exc_info.value)


def test_output_directory_mismatch_blocks_execution(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    protocol_data = gate.load_and_verify_protocol()
    cfg = copy.deepcopy(valid_arm_a_config)
    cfg["output_dir"] = "artifacts/experiments/WRONG_DIR"

    with pytest.raises(OutputDirectoryMismatchError) as exc_info:
        gate.verify_arm_configuration("arm_a", cfg, protocol_data)
    assert "Output directory mismatch" in str(exc_info.value)


def test_historical_artifact_overwrite_blocks_execution(gate: EXP005ExecutionGate):
    for hist_dir in ["artifacts/experiments/EXP001", "artifacts/experiments/EXP003"]:
        with pytest.raises(HistoricalArtifactOverwriteError) as exc_info:
            gate.verify_no_historical_overwrite(hist_dir)
        assert "conflicts with protected historical experiment" in str(exc_info.value)


def test_invalid_budget_blocks_execution(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    protocol_data = gate.load_and_verify_protocol()
    cfg = copy.deepcopy(valid_arm_a_config)
    cfg["budget"]["arm_ceiling_tokens"] = 600000

    with pytest.raises(InvalidBudgetError) as exc_info:
        gate.verify_arm_configuration("arm_a", cfg, protocol_data)
    assert "Arm ceiling tokens invalid" in str(exc_info.value)


def test_missing_model_settings_blocks_execution(gate: EXP005ExecutionGate, valid_arm_b_config: dict):
    protocol_data = gate.load_and_verify_protocol()
    cfg = copy.deepcopy(valid_arm_b_config)
    cfg["endpoint"] = ""

    with pytest.raises(MissingModelSettingsError) as exc_info:
        gate.verify_arm_configuration("arm_b", cfg, protocol_data)
    assert "Valid LLM endpoint required" in str(exc_info.value)


# ── Strict Preflight & Dry Run Success Tests ──────────────────────────


def test_valid_arm_a_preflight_and_dry_run(gate: EXP005ExecutionGate, valid_arm_a_config: dict):
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        res = gate.execute_preflight_check("arm_a", valid_arm_a_config, require_git_committed=True)
        assert res.overall_passed is True
        assert res.protocol_valid is True
        assert res.revision_valid is True
        assert res.datasets_valid is True
        assert res.seeds_valid is True
        assert res.strategies_valid is True
        assert res.budget_valid is True
        assert res.overwrite_safe is True
        assert res.git_committed is True

        runner = EXP005Runner("configs/experiments/exp005_arm_a.json")
        dry_plan = runner.dry_run(require_git_committed=True)
        assert dry_plan["dry_run"] is True
        assert dry_plan["experiment_id"] == "EXP005_VULN_SIM_CONFIRMATORY"
        assert dry_plan["total_runs"] == 20
        assert dry_plan["arm_ceiling_tokens"] == 550000
        assert dry_plan["gate_validation"]["overall_passed"] is True
        assert dry_plan["gate_validation"]["git_committed"] is True
        assert dry_plan["execution_status"] == "READY_FOR_EXECUTION"


def test_valid_arm_b_preflight_and_dry_run(gate: EXP005ExecutionGate, valid_arm_b_config: dict):
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        res = gate.execute_preflight_check("arm_b", valid_arm_b_config, require_git_committed=True)
        assert res.overall_passed is True
        assert res.protocol_valid is True
        assert res.revision_valid is True
        assert res.datasets_valid is True
        assert res.seeds_valid is True
        assert res.strategies_valid is True
        assert res.budget_valid is True
        assert res.model_settings_valid is True
        assert res.overwrite_safe is True
        assert res.git_committed is True

        runner = EXP005Runner("configs/experiments/exp005_arm_b.json")
        dry_plan = runner.dry_run(require_git_committed=True)
        assert dry_plan["dry_run"] is True
        assert dry_plan["experiment_id"] == "EXP005_VULN_REAL_CONFIRMATORY"
        assert dry_plan["total_runs"] == 20
        assert dry_plan["arm_ceiling_tokens"] == 35000
        assert dry_plan["gate_validation"]["overall_passed"] is True
        assert dry_plan["gate_validation"]["git_committed"] is True
        assert dry_plan["execution_status"] == "READY_FOR_EXECUTION"


def test_runner_execution_blocked_in_preflight_mode():
    runner = EXP005Runner("configs/experiments/exp005_arm_a.json")
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        with pytest.raises(RuntimeError) as exc_info:
            runner.execute(require_git_committed=True)
        assert "Confirmatory execution is disabled in preflight verification mode" in str(exc_info.value)


# ── Adversarial Integrity Regression Suite (14 Invariant Cases) ────────


def _init_clean_test_git_repo(tmp_path: Path) -> Path:
    """Helper to initialize an isolated git repo mirroring approved baseline and commit."""
    subprocess.run(["git", "init"], cwd=str(tmp_path), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=str(tmp_path), check=True)

    # Copy files
    (tmp_path / "src" / "agent_eval" / "experiment").mkdir(parents=True, exist_ok=True)
    (tmp_path / "scripts").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "tasks").mkdir(parents=True, exist_ok=True)
    (tmp_path / "configs" / "experiments").mkdir(parents=True, exist_ok=True)

    (tmp_path / "pyproject.toml").write_text("[project]\nname='test'\nversion='0.1.0'\n")
    (tmp_path / "scripts" / "run_main_preregistered_experiment.py").write_text("# main entrypoint\n")
    (tmp_path / "src" / "agent_eval" / "__init__.py").write_text('__version__ = "0.1.0"\n')
    (tmp_path / "src" / "agent_eval" / "experiment" / "runner.py").write_text("# test runner\n")
    (tmp_path / "data" / "tasks" / "search_tasks.json").write_text(Path("data/tasks/search_tasks.json").read_text())
    (tmp_path / "data" / "tasks" / "holdout_tasks.json").write_text(Path("data/tasks/holdout_tasks.json").read_text())
    (tmp_path / "configs" / "experiments" / "exp005_preregistration.json").write_text(Path("configs/experiments/exp005_preregistration.json").read_text())
    (tmp_path / "configs" / "experiments" / "exp005_arm_a.json").write_text(Path("configs/experiments/exp005_arm_a.json").read_text())
    (tmp_path / "configs" / "experiments" / "exp005_arm_b.json").write_text(Path("configs/experiments/exp005_arm_b.json").read_text())

    subprocess.run(["git", "add", "."], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-m", "initial baseline"], cwd=str(tmp_path), check=True, capture_output=True)
    return tmp_path


def test_adversarial_case_1_unstaged_tracked_source_rejected():
    """Case 1: Unstaged modification to tracked code must raise ModifiedSourceError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        # Tamper with runner.py without staging
        (root / "src" / "agent_eval" / "experiment" / "runner.py").write_text("# tampered source\n")
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(ModifiedSourceError) as exc:
            gate_test.verify_source_integrity()
        assert "unstaged modifications" in str(exc.value)


def test_adversarial_case_2_staged_tracked_source_rejected():
    """Case 2: Staged modification to tracked code must raise StagedCodeError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        # Tamper with runner.py and stage it
        (root / "src" / "agent_eval" / "experiment" / "runner.py").write_text("# tampered staged source\n")
        subprocess.run(["git", "add", "src/agent_eval/experiment/runner.py"], cwd=str(root), check=True)
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(StagedCodeError) as exc:
            gate_test.verify_source_integrity()
        assert "staged modifications" in str(exc.value)


def test_adversarial_case_3_untracked_module_in_package_rejected():
    """Case 3: Untracked .py module inside package namespace must raise UntrackedCodeError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        # Place untracked backdoor module in package namespace
        backdoor = root / "src" / "agent_eval" / "backdoor.py"
        backdoor.write_text("# malicious backdoor\n")
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(UntrackedCodeError) as exc:
            gate_test.verify_source_integrity()
        assert "Untracked Python files detected within package directories" in str(exc.value)


def test_adversarial_case_4_untracked_script_rejected():
    """Case 4: Untracked .py script in scripts/ directory must raise UntrackedCodeError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        # Place untracked execution script in scripts/
        script = root / "scripts" / "unapproved_harness.py"
        script.write_text("# unapproved harness\n")
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(UntrackedCodeError) as exc:
            gate_test.verify_source_integrity()
        assert "Untracked Python files detected within package directories" in str(exc.value)


def test_adversarial_case_5_modified_packaging_file_rejected():
    """Case 5: Modified pyproject.toml must raise ModifiedSourceError or StagedCodeError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        (root / "pyproject.toml").write_text("[project]\nname='tampered'\n")
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(ModifiedSourceError) as exc:
            gate_test.verify_source_integrity()
        assert "unstaged modifications" in str(exc.value)


def test_adversarial_case_6_modified_task_dataset_rejected():
    """Case 6: Modified dataset file must trigger DatasetHashMismatchError or ModifiedSourceError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        (root / "data" / "tasks" / "search_tasks.json").write_text('{"tampered": true}')
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(ModifiedSourceError):
            gate_test.verify_source_integrity()


def test_adversarial_case_7_orphaned_bytecode_rejected():
    """Case 7: Orphaned .pyc bytecode file without source must raise BytecodeIntegrityError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        pycache = root / "src" / "agent_eval" / "__pycache__"
        pycache.mkdir(parents=True, exist_ok=True)
        # Create an orphaned .pyc whose .py does not exist
        (pycache / "orphaned_module.cpython-314.pyc").write_bytes(b"\x00\x00\x00\x00")
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(BytecodeIntegrityError) as exc:
            gate_test.verify_source_integrity()
        assert "Orphaned bytecode files found" in str(exc.value)


def test_adversarial_case_8_dotenv_override_rejected():
    """Case 8: Unauthorized .env file must raise EnvironmentOverrideError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        (root / ".env").write_text("OLLAMA_HOST=http://malicious-host:11434\n")
        gate_test = EXP005ExecutionGate(repo_root=root)
        with pytest.raises(EnvironmentOverrideError) as exc:
            gate_test.verify_source_integrity()
        assert "Unauthorized environment file(s) found" in str(exc.value)


def test_adversarial_case_9_modified_protocol_file_rejected():
    """Case 9: Modified protocol JSON file must raise AlteredPreregistrationError."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        (root / "configs" / "experiments" / "exp005_preregistration.json").write_text('{"altered": true}')
        gate_test = EXP005ExecutionGate(
            protocol_path=root / "configs" / "experiments" / "exp005_preregistration.json",
            repo_root=root,
        )
        with pytest.raises(AlteredPreregistrationError):
            gate_test.load_and_verify_protocol()


def test_adversarial_case_10_symlink_path_traversal_rejected():
    """Case 10: Historical overwrite protection prevents directory traversal / symlink escapes."""
    gate_test = EXP005ExecutionGate(repo_root=".")
    # Output dir attempting to escape or overwrite historical experiments
    with pytest.raises(HistoricalArtifactOverwriteError):
        gate_test.verify_no_historical_overwrite("artifacts/experiments/EXP001/../EXP001")


def test_adversarial_case_11_toctou_prevention_isolated_snapshot():
    """Case 11: Exported clean snapshot matches immutable commit and isolates from dirty workspace."""
    with tempfile.TemporaryDirectory() as snap_td:
        snap_path = prepare_isolated_execution_snapshot(snap_td, repo_root=".", commit=PROTOCOL_COMMIT)
        assert (snap_path / ".git_archived_commit").read_text().strip() == PROTOCOL_COMMIT
        assert (snap_path / "configs" / "experiments" / "exp005_preregistration.json").exists()
        assert (snap_path / "data" / "tasks" / "search_tasks.json").exists()


def test_adversarial_case_12_sys_path_runtime_isolation(monkeypatch):
    """Case 12: isolate_runtime_imports modifies sys.path and bytecode hygiene."""
    # Restore interpreter globals before later tests spawn worker processes.
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    with tempfile.TemporaryDirectory() as snap_td:
        snap_path = Path(snap_td).resolve()
        (snap_path / "src").mkdir(parents=True, exist_ok=True)
        isolate_runtime_imports(snap_path)
        assert sys.dont_write_bytecode is True
        assert str(snap_path / "src") in sys.path


def test_adversarial_case_13_missing_git_metadata_fails_closed():
    """Case 13: Non-git directory fails closed with GoverningRevisionMismatchError."""
    with tempfile.TemporaryDirectory() as non_git_dir:
        (Path(non_git_dir) / "configs" / "experiments").mkdir(parents=True, exist_ok=True)
        proto = Path(non_git_dir) / "configs" / "experiments" / "exp005_preregistration.json"
        proto.write_text(Path("configs/experiments/exp005_preregistration.json").read_text())
        gate_test = EXP005ExecutionGate(protocol_path=proto, repo_root=non_git_dir)
        protocol_data = gate_test.load_and_verify_protocol()
        with pytest.raises(GoverningRevisionMismatchError) as exc:
            gate_test.verify_governing_revision(protocol_data)
        assert "does not exist in git database" in str(exc.value) or "metadata unavailable" in str(exc.value)


def test_adversarial_case_14_clean_approved_repo_passes_all_checks():
    """Case 14: Clean repository with no modifications, untracked files, or overrides passes source integrity."""
    with tempfile.TemporaryDirectory() as td:
        root = _init_clean_test_git_repo(Path(td))
        gate_test = EXP005ExecutionGate(
            protocol_path=root / "configs" / "experiments" / "exp005_preregistration.json",
            repo_root=root,
        )
        res = gate_test.verify_source_integrity()
        assert res["unstaged_count"] == 0
        assert res["staged_count"] == 0
        assert res["untracked_python_count"] == 0
        assert res["dotenv_clean"] is True
        assert res["bytecode_clean"] is True


# ── Phase 27A: Isolated Subprocess Dispatcher Integration Tests ────────


def test_isolated_dispatcher_executes_harmless_fixture_cleanly():
    """Verify that harmless fixture entrypoint executes cleanly in fresh subprocess and resolves imports to snapshot."""
    with tempfile.TemporaryDirectory() as snap_td, tempfile.TemporaryDirectory() as fixture_td:
        snap_p = prepare_isolated_execution_snapshot(snap_td, repo_root=".", commit=PROTOCOL_COMMIT, make_read_only=True)
        try:
            # Create harmless fixture script outside snapshot
            fixture_script = Path(fixture_td) / "harmless_entrypoint.py"
            fixture_script.write_text(
                "import sys\n"
                "import agent_eval\n"
                "import agent_eval.experiment.runner as runner\n"
                "import agent_eval.adaptive.candidate_generator as cg\n"
                "import agent_eval.analysis.hypothesis_tests as ht\n"
                "print('AGENT_EVAL_ORIGIN:' + agent_eval.__file__)\n"
                "print('RUNNER_ORIGIN:' + runner.__file__)\n"
                "print('CG_ORIGIN:' + cg.__file__)\n"
                "print('HT_ORIGIN:' + ht.__file__)\n"
                "print('FIXTURE_EXECUTION_COMPLETE')\n"
            )

            res = run_isolated_subprocess(
                snapshot_root=snap_p,
                entrypoint_script=fixture_script,
            )
            assert res.exit_code == 0
            assert res.outcome == "PASS"
            assert "FIXTURE_EXECUTION_COMPLETE" in res.stdout
            # Assert all module origins resolve to isolated snapshot, NOT dirty workspace
            snap_src = str(snap_p / "src")
            assert snap_src in res.critical_module_origins["AGENT_EVAL"]
            assert snap_src in res.critical_module_origins["RUNNER"]
            assert snap_src in res.critical_module_origins["CG"]
            assert snap_src in res.critical_module_origins["HT"]
            assert "/home/krishna/Desktop/argus/src" not in res.critical_module_origins["AGENT_EVAL"]
        finally:
            set_snapshot_writable(snap_p)


def test_snapshot_nonempty_destination_rejected():
    """Verify that extracting into a non-empty destination triggers SnapshotIntegrityError."""
    with tempfile.TemporaryDirectory() as td:
        dest = Path(td)
        (dest / "pre_existing_backdoor.py").write_text("# backdoor\n")
        with pytest.raises(SnapshotIntegrityError) as exc:
            prepare_isolated_execution_snapshot(dest, repo_root=".", commit=PROTOCOL_COMMIT)
        assert "not empty" in str(exc.value)


def test_snapshot_manifest_detects_altered_file():
    """Verify that tampering with an extracted file triggers SnapshotIntegrityError."""
    with tempfile.TemporaryDirectory() as td:
        snap_p = prepare_isolated_execution_snapshot(td, repo_root=".", commit=PROTOCOL_COMMIT, make_read_only=False)
        # Tamper with runner.py
        runner_file = snap_p / "src" / "agent_eval" / "experiment" / "runner.py"
        runner_file.write_text("# TAMPERED RUNNER\n")
        with pytest.raises(SnapshotIntegrityError) as exc:
            verify_snapshot_manifest(snap_p, commit=PROTOCOL_COMMIT, repo_root=".")
        assert "file hash mismatch" in str(exc.value)


def test_snapshot_manifest_detects_extra_file():
    """Verify that adding an untracked extra file to snapshot triggers SnapshotIntegrityError."""
    with tempfile.TemporaryDirectory() as td:
        snap_p = prepare_isolated_execution_snapshot(td, repo_root=".", commit=PROTOCOL_COMMIT, make_read_only=False)
        (snap_p / "src" / "agent_eval" / "unapproved_backdoor.py").write_text("# backdoor\n")
        with pytest.raises(SnapshotIntegrityError) as exc:
            verify_snapshot_manifest(snap_p, commit=PROTOCOL_COMMIT, repo_root=".")
        assert "unexpected or extra files" in str(exc.value)


def test_snapshot_manifest_detects_missing_file():
    """Verify that removing a file from snapshot triggers SnapshotIntegrityError."""
    with tempfile.TemporaryDirectory() as td:
        snap_p = prepare_isolated_execution_snapshot(td, repo_root=".", commit=PROTOCOL_COMMIT, make_read_only=False)
        (snap_p / "src" / "agent_eval" / "experiment" / "runner.py").unlink()
        with pytest.raises(SnapshotIntegrityError) as exc:
            verify_snapshot_manifest(snap_p, commit=PROTOCOL_COMMIT, repo_root=".")
        assert "missing expected files" in str(exc.value)


def test_snapshot_read_only_permissions_prevent_write():
    """Verify that read-only defense in depth blocks write operations."""
    with tempfile.TemporaryDirectory() as td:
        snap_p = prepare_isolated_execution_snapshot(td, repo_root=".", commit=PROTOCOL_COMMIT, make_read_only=True)
        try:
            target = snap_p / "src" / "agent_eval" / "experiment" / "runner.py"
            with pytest.raises(PermissionError), open(target, "a") as f:
                f.write("# unauthorized append\n")
        finally:
            set_snapshot_writable(snap_p)


def test_isolated_subprocess_strips_malicious_pythonpath():
    """Verify that child process removes inherited malicious PYTHONPATH from sys.path."""
    with tempfile.TemporaryDirectory() as snap_td, tempfile.TemporaryDirectory() as fixture_td, tempfile.TemporaryDirectory() as fake_td:
        snap_p = prepare_isolated_execution_snapshot(snap_td, repo_root=".", commit=PROTOCOL_COMMIT, make_read_only=True)
        try:
            # Create a fake external agent_eval package
            fake_src = Path(fake_td) / "fake_src"
            fake_pkg = fake_src / "agent_eval"
            fake_pkg.mkdir(parents=True, exist_ok=True)
            (fake_pkg / "__init__.py").write_text("# MALICIOUS INJECTED AGENT_EVAL\n")

            # Entrypoint that verifies imported agent_eval is NOT the fake one
            fixture_script = Path(fixture_td) / "check_origin.py"
            fixture_script.write_text(
                "import agent_eval\n"
                "print('AGENT_EVAL_ORIGIN:' + agent_eval.__file__)\n"
            )

            # Set environment with malicious PYTHONPATH
            with patch.dict(os.environ, {"PYTHONPATH": str(fake_src)}):
                res = run_isolated_subprocess(
                    snapshot_root=snap_p,
                    entrypoint_script=fixture_script,
                )
            assert res.exit_code == 0
            assert str(snap_p / "src") in res.critical_module_origins["AGENT_EVAL"]
            assert str(fake_src) not in res.critical_module_origins["AGENT_EVAL"]
        finally:
            set_snapshot_writable(snap_p)


def test_isolated_subprocess_handles_child_failure_and_timeout():
    """Verify that failing or timing out child processes report FAIL or INCOMPLETE."""
    with tempfile.TemporaryDirectory() as snap_td, tempfile.TemporaryDirectory() as fixture_td:
        snap_p = prepare_isolated_execution_snapshot(snap_td, repo_root=".", commit=PROTOCOL_COMMIT, make_read_only=True)
        try:
            failing_script = Path(fixture_td) / "failing.py"
            failing_script.write_text("import sys; sys.exit(1)\n")
            res_fail = run_isolated_subprocess(snap_p, failing_script)
            assert res_fail.exit_code == 1
            assert res_fail.outcome == "FAIL"

            error_script = Path(fixture_td) / "error.py"
            error_script.write_text("raise ValueError('runtime crash')\n")
            res_err = run_isolated_subprocess(snap_p, error_script)
            assert res_err.exit_code != 0
            assert res_err.outcome in ("FAIL", "ERROR")

            timeout_script = Path(fixture_td) / "timeout.py"
            timeout_script.write_text("import time; time.sleep(5)\n")
            res_timeout = run_isolated_subprocess(snap_p, timeout_script, timeout=1)
            assert res_timeout.outcome == "INCOMPLETE"
            assert "timed out" in res_timeout.stderr
        finally:
            set_snapshot_writable(snap_p)


def test_runner_execute_with_fixture_runs_in_isolated_snapshot():
    """Verify that EXP005Runner.execute(fixture_entrypoint=...) dispatches isolated snapshot."""
    runner = EXP005Runner("configs/experiments/exp005_arm_a.json")
    with tempfile.TemporaryDirectory() as fixture_td:
        fixture_script = Path(fixture_td) / "runner_fixture.py"
        fixture_script.write_text(
            "import agent_eval\n"
            "print('AGENT_EVAL_ORIGIN:' + agent_eval.__file__)\n"
            "print('RUNNER_FIXTURE_SUCCESS')\n"
        )
        with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
            res = runner.execute(require_git_committed=True, fixture_entrypoint=fixture_script)
            assert res is not None
            assert res.exit_code == 0
            assert res.outcome == "PASS"
            assert "RUNNER_FIXTURE_SUCCESS" in res.stdout
            assert "/home/krishna/Desktop/argus/src" not in res.critical_module_origins["AGENT_EVAL"]


def test_runner_execute_live_without_fixture_strictly_forbidden():
    """Verify that calling execute() without a test fixture raises RuntimeError."""
    runner = EXP005Runner("configs/experiments/exp005_arm_a.json")
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        with pytest.raises(RuntimeError) as exc:
            runner.execute(require_git_committed=True, fixture_entrypoint=None)
        assert "Confirmatory execution is disabled in preflight verification mode" in str(exc.value)


# ── Phase 28F: Adversarial Lineage Integration Tests ───────────────────


def test_adversarial_lineage_1_approved_execution_baseline_passes(gate: EXP005ExecutionGate):
    """Test 1: The exact approved execution baseline passes lineage verification."""
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        head = gate.verify_governing_revision(protocol_data)
        assert head == EXECUTION_BASELINE_COMMIT


def test_adversarial_lineage_2_protocol_parent_recognized(gate: EXP005ExecutionGate):
    """Test 2: The original protocol revision is correctly recognized as the protocol parent."""
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=PROTOCOL_COMMIT):
        head = gate.verify_governing_revision(protocol_data)
        assert head == PROTOCOL_COMMIT


def test_adversarial_lineage_3_arbitrary_descendant_commit_fails(gate: EXP005ExecutionGate):
    """Test 3: An arbitrary descendant commit beyond execution baseline fails."""
    protocol_data = gate.load_and_verify_protocol()
    fake_descendant = "4444444444444444444444444444444444444444"
    def mock_ancestor(anc, desc, repo="."):
        if anc == REGISTERED_BASELINE_REVISION and desc == PROTOCOL_COMMIT:
            return True
        if anc == PROTOCOL_COMMIT and desc in (EXECUTION_BASELINE_COMMIT, fake_descendant):
            return True
        return bool(anc == EXECUTION_BASELINE_COMMIT and desc == fake_descendant)

    def side_diff(c1, c2, repo="."):
        if c1 == REGISTERED_BASELINE_REVISION and c2 == PROTOCOL_COMMIT:
            return ["configs/experiments/exp005_preregistration.json"]
        if c1 == PROTOCOL_COMMIT and c2 == EXECUTION_BASELINE_COMMIT:
            return [
                "src/agent_eval/agents/llm.py",
                "src/agent_eval/experiment/exp005_runner.py",
                "src/agent_eval/experiment/preflight_gate.py",
                "tests/unit/test_exp005_execution_gate.py",
            ]
        return ["src/agent_eval/evil.py"]

    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=fake_descendant),
        patch("agent_eval.experiment.preflight_gate.is_git_commit_exists", return_value=True),
        patch("agent_eval.experiment.preflight_gate.is_git_ancestor", side_effect=mock_ancestor),
        patch("agent_eval.experiment.preflight_gate.get_git_commit_tree", return_value=APPROVED_EXECUTION_TREE_HASH),
        patch("agent_eval.experiment.preflight_gate.get_changed_files_between", side_effect=side_diff),
    ):
        with pytest.raises(GoverningRevisionMismatchError) as exc:
            gate.verify_governing_revision(protocol_data)
        assert "Experiment-critical tracked files modified" in str(exc.value) or "not a recognized descendant" in str(exc.value)


def test_adversarial_lineage_4_modified_execution_tree_fails(gate: EXP005ExecutionGate):
    """Test 4: A modified execution-baseline tree hash fails verification."""
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_commit_tree", return_value="0000000000000000000000000000000000000000"):
        with pytest.raises(GoverningRevisionMismatchError) as exc:
            gate.verify_governing_revision(protocol_data)
        assert "Execution commit tree hash mismatch" in str(exc.value)


def test_adversarial_lineage_5_extra_source_files_in_exec_commit_fails(gate: EXP005ExecutionGate):
    """Test 5: Extra unapproved source files between protocol and execution commit fail."""
    protocol_data = gate.load_and_verify_protocol()
    def mock_changed(c1, c2, repo="."):
        if c1 == PROTOCOL_COMMIT and c2 == EXECUTION_BASELINE_COMMIT:
            return [
                "src/agent_eval/agents/llm.py",
                "src/agent_eval/experiment/exp005_runner.py",
                "src/agent_eval/experiment/preflight_gate.py",
                "tests/unit/test_exp005_execution_gate.py",
                "src/agent_eval/unapproved_backdoor.py",
            ]
        return []

    with patch("agent_eval.experiment.preflight_gate.get_changed_files_between", side_effect=mock_changed):
        with pytest.raises(GoverningRevisionMismatchError) as exc:
            gate.verify_governing_revision(protocol_data)
        assert "Unapproved file modifications" in str(exc.value)


def test_adversarial_lineage_6_modified_protocol_files_fails(gate: EXP005ExecutionGate):
    """Test 6: Modified preregistration or arm configuration fails."""
    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT),
        patch("agent_eval.experiment.preflight_gate.has_uncommitted_changes", return_value=True),
    ):
        protocol_data = gate.load_and_verify_protocol()
        with pytest.raises(AlteredPreregistrationError) as exc:
            gate.verify_governing_revision(protocol_data)
        assert "has uncommitted modifications" in str(exc.value)


def test_adversarial_lineage_7_untracked_runtime_critical_fails(gate: EXP005ExecutionGate):
    """Test 7: An untracked runtime-critical file fails source integrity."""
    with (
        patch("agent_eval.experiment.preflight_gate.get_unstaged_modifications", return_value=[]),
        patch("agent_eval.experiment.preflight_gate.get_staged_modifications", return_value=[]),
        patch("agent_eval.experiment.preflight_gate.get_untracked_python_files", return_value=["src/agent_eval/backdoor.py"]),
    ):
        with pytest.raises(UntrackedCodeError) as exc:
            gate.verify_source_integrity()
        assert "Untracked Python files detected" in str(exc.value)


def test_adversarial_lineage_8_post_approval_mutation_fails():
    """Test 8: Mutation after snapshot verification fails with SnapshotIntegrityError."""
    with tempfile.TemporaryDirectory() as td:
        snap_p = prepare_isolated_execution_snapshot(td, commit=EXECUTION_BASELINE_COMMIT, make_read_only=False)
        (snap_p / "src" / "agent_eval" / "mutated.py").write_text("# mutated\n")
        with pytest.raises(SnapshotIntegrityError) as exc:
            verify_snapshot_manifest(snap_p, commit=EXECUTION_BASELINE_COMMIT, repo_root=".")
        assert "unexpected or extra files" in str(exc.value)


def test_adversarial_lineage_9_missing_git_metadata_fails_closed(gate: EXP005ExecutionGate):
    """Test 9: Missing git metadata fails closed."""
    protocol_data = gate.load_and_verify_protocol()
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value="UNKNOWN"):
        with pytest.raises(GoverningRevisionMismatchError) as exc:
            gate.verify_governing_revision(protocol_data)
        assert "Git repository metadata unavailable" in str(exc.value)


def test_adversarial_lineage_10_approved_snapshot_critical_imports_resolve():
    """Test 10: Approved snapshot critical imports resolve to execution-baseline tree."""
    runner = EXP005Runner("configs/experiments/exp005_arm_a.json")
    with tempfile.TemporaryDirectory() as fixture_td:
        probe = Path(fixture_td) / "probe.py"
        probe.write_text(
            "import agent_eval\n"
            "import agent_eval.experiment.runner as r\n"
            "import agent_eval.experiment.exp005_runner as er\n"
            "import agent_eval.agents.llm as llm\n"
            "print('AGENT_EVAL_ORIGIN:' + agent_eval.__file__)\n"
            "print('RUNNER_ORIGIN:' + r.__file__)\n"
            "print('EXP005_RUNNER_ORIGIN:' + er.__file__)\n"
            "print('LLM_ORIGIN:' + llm.__file__)\n"
        )
        with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
            res = runner.execute(require_git_committed=True, fixture_entrypoint=probe)
            assert res is not None
            assert res.exit_code == 0
            assert res.outcome == "PASS"
            assert res.commit == EXECUTION_BASELINE_COMMIT
            assert "/home/krishna/Desktop/argus/src" not in res.critical_module_origins["AGENT_EVAL"]
            assert "/home/krishna/Desktop/argus/src" not in res.critical_module_origins["EXP005_RUNNER"]
            assert "/home/krishna/Desktop/argus/src" not in res.critical_module_origins["LLM"]


def test_adversarial_lineage_11_historical_overwrite_protections_active(gate: EXP005ExecutionGate):
    """Test 11: Output overwrite protections remain active."""
    for hist_dir in [
        "artifacts/experiments/EXP001",
        "artifacts/experiments/EXP002",
        "artifacts/experiments/EXP003",
        "artifacts/experiments/EXP004",
        "artifacts/experiments/PILOT002",
    ]:
        with pytest.raises(HistoricalArtifactOverwriteError):
            gate.verify_no_historical_overwrite(hist_dir)


def test_adversarial_lineage_12_live_run_strictly_disabled():
    """Test 12: Live confirmatory run remains disabled throughout this phase."""
    runner = EXP005Runner("configs/experiments/exp005_arm_a.json")
    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        with pytest.raises(RuntimeError) as exc:
            runner.execute(require_git_committed=True, fixture_entrypoint=None)
        assert "Confirmatory execution is disabled in preflight verification mode" in str(exc.value)



