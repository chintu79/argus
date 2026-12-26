"""Unit tests for Preflight Gate Mode Isolation (DEF-01).

Verifies the separation between:
1. FROZEN_REPLICATION mode (strict fail-closed replication for scientific releases)
2. DEVELOPMENT mode (enables iterative development and automated CI while preserving
   budget, dataset, and overwrite invariants without falsely claiming reproducibility).
"""

from __future__ import annotations

import copy
import json
from unittest.mock import patch

import pytest

from agent_eval.experiment.exp005_runner import EXP005Runner
from agent_eval.experiment.preflight_gate import (
    EXECUTION_BASELINE_COMMIT,
    PROTOCOL_COMMIT,
    REGISTERED_BASELINE_REVISION,
    DatasetHashMismatchError,
    EXP005ExecutionGate,
    GateMode,
    GoverningRevisionMismatchError,
    HistoricalArtifactOverwriteError,
    InvalidBudgetError,
    InvalidGateModeError,
    ModifiedSourceError,
    normalize_gate_mode,
    validate_commit_hash,
)


@pytest.fixture
def valid_arm_a_config() -> dict:
    with open("configs/experiments/exp005_arm_a.json", "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def valid_arm_b_config() -> dict:
    with open("configs/experiments/exp005_arm_b.json", "r", encoding="utf-8") as f:
        return json.load(f)


# ── Mode Parsing & Normalization Tests ─────────────────────────────────


def test_default_gate_mode_is_frozen_replication():
    gate = EXP005ExecutionGate()
    assert gate.gate_mode == GateMode.FROZEN_REPLICATION

    runner = EXP005Runner("configs/experiments/exp005_arm_a.json")
    assert runner.gate_mode == GateMode.FROZEN_REPLICATION
    assert runner.gate.gate_mode == GateMode.FROZEN_REPLICATION


def test_gate_mode_enum_values():
    assert GateMode.FROZEN_REPLICATION.value == "FROZEN_REPLICATION"
    assert GateMode.DEVELOPMENT.value == "DEVELOPMENT"


def test_normalize_gate_mode_accepts_enum():
    assert normalize_gate_mode(GateMode.FROZEN_REPLICATION) == GateMode.FROZEN_REPLICATION
    assert normalize_gate_mode(GateMode.DEVELOPMENT) == GateMode.DEVELOPMENT


def test_normalize_gate_mode_accepts_case_insensitive_strings():
    assert normalize_gate_mode("development") == GateMode.DEVELOPMENT
    assert normalize_gate_mode("DEVELOPMENT") == GateMode.DEVELOPMENT
    assert normalize_gate_mode("dev") == GateMode.DEVELOPMENT
    assert normalize_gate_mode("DEV") == GateMode.DEVELOPMENT

    assert normalize_gate_mode("frozen_replication") == GateMode.FROZEN_REPLICATION
    assert normalize_gate_mode("FROZEN_REPLICATION") == GateMode.FROZEN_REPLICATION
    assert normalize_gate_mode("frozen") == GateMode.FROZEN_REPLICATION
    assert normalize_gate_mode("FROZEN") == GateMode.FROZEN_REPLICATION


def test_normalize_gate_mode_rejects_invalid_values():
    for invalid in ["unknown", "bypass", "debug", "", "123", None]:
        with pytest.raises(InvalidGateModeError):
            normalize_gate_mode(invalid)  # type: ignore[arg-type]


# ── Commit Hash Format Validation Tests ────────────────────────────────


def test_validate_commit_hash_accepts_valid_40_hex():
    validate_commit_hash(REGISTERED_BASELINE_REVISION)
    validate_commit_hash(PROTOCOL_COMMIT)
    validate_commit_hash(EXECUTION_BASELINE_COMMIT)
    validate_commit_hash("0123456789abcdef0123456789abcdef01234567")


def test_validate_commit_hash_rejects_invalid_hashes():
    invalid_hashes = [
        "short_hash",
        "12345",
        "934487e1f49c96b18efc7f34366a007f69f0f1a",  # 39 chars
        "934487e1f49c96b18efc7f34366a007f69f0f1a11",  # 41 chars
        "934487e1f49c96b18efc7f34366a007f69f0f1ag",  # non-hex 'g'
        "",
        None,
    ]
    for bad in invalid_hashes:
        with pytest.raises(GoverningRevisionMismatchError):
            validate_commit_hash(bad)  # type: ignore[arg-type]


def test_gate_initialization_rejects_malformed_commit():
    with pytest.raises(GoverningRevisionMismatchError):
        EXP005ExecutionGate(expected_baseline_revision="not_a_valid_hash")


# ── Development Mode Isolation Tests ───────────────────────────────────


def test_development_mode_on_active_dev_commit_passes(valid_arm_a_config: dict):
    """In DEVELOPMENT mode, preflight passes even on an active dev commit with critical changes."""
    dev_gate = EXP005ExecutionGate(gate_mode=GateMode.DEVELOPMENT)
    result = dev_gate.execute_preflight_check("arm_a", valid_arm_a_config)

    assert result.overall_passed is True
    assert result.revision_valid is True
    assert result.protocol_valid is True
    assert result.datasets_valid is True
    assert result.budget_valid is True
    assert result.overwrite_safe is True

    # Provenance and reproducibility verification
    assert result.details["gate_mode"] == "DEVELOPMENT"
    assert result.details["is_frozen_reproduction"] is False
    assert result.details["reproducibility_status"] == "UNVERIFIED_DEVELOPMENT_BUILD"
    assert "git_head" in result.details
    assert result.details["git_head"] != "UNKNOWN"


def test_development_mode_audits_dirty_tree_without_failing(valid_arm_a_config: dict):
    """In DEVELOPMENT mode, source modifications are recorded but do NOT raise ModifiedSourceError."""
    dev_gate = EXP005ExecutionGate(gate_mode=GateMode.DEVELOPMENT)

    with patch(
        "agent_eval.experiment.preflight_gate.get_unstaged_modifications",
        return_value=["src/agent_eval/cli.py", "src/agent_eval/viewer/server.py"],
    ):
        result = dev_gate.execute_preflight_check(
            "arm_a",
            valid_arm_a_config,
            require_source_integrity=True,
        )
        assert result.overall_passed is True
        assert result.source_integrity_valid is True
        assert result.details["working_tree_dirty"] is True
        assert result.details["source_integrity"]["is_dirty"] is True
        assert result.details["source_integrity"]["unstaged_count"] == 2
        assert "src/agent_eval/cli.py" in result.details["source_integrity"]["unstaged_files"]


def test_development_mode_dry_run_reflects_development_status():
    """EXP005Runner.dry_run() discloses GateMode.DEVELOPMENT in gate_validation metadata."""
    runner = EXP005Runner("configs/experiments/exp005_arm_a.json", gate_mode=GateMode.DEVELOPMENT)
    dry_plan = runner.dry_run()

    assert dry_plan["dry_run"] is True
    assert dry_plan["gate_validation"]["overall_passed"] is True
    assert dry_plan["gate_validation"]["gate_mode"] == "DEVELOPMENT"
    assert dry_plan["gate_validation"]["is_frozen_reproduction"] is False
    assert dry_plan["gate_validation"]["reproducibility_status"] == "UNVERIFIED_DEVELOPMENT_BUILD"
    assert dry_plan["execution_status"] == "READY_FOR_EXECUTION"


# ── Frozen Replication Mode Safety Enforcement Tests ──────────────────


def test_frozen_replication_mode_on_modified_critical_files_fails(valid_arm_a_config: dict):
    """In FROZEN_REPLICATION mode, running against active repo with modified critical code fails."""
    frozen_gate = EXP005ExecutionGate(gate_mode=GateMode.FROZEN_REPLICATION)

    # In active repo, critical files have been modified between execution baseline and HEAD
    with pytest.raises(GoverningRevisionMismatchError) as exc_info:
        frozen_gate.execute_preflight_check("arm_a", valid_arm_a_config)

    assert "Experiment-critical tracked files modified" in str(exc_info.value) or "not a recognized descendant" in str(exc_info.value)


def test_frozen_replication_mode_on_approved_baseline_passes(valid_arm_a_config: dict):
    """In FROZEN_REPLICATION mode, exact approved execution commit passes and claims reproducibility."""
    frozen_gate = EXP005ExecutionGate(gate_mode=GateMode.FROZEN_REPLICATION)

    with patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT):
        result = frozen_gate.execute_preflight_check("arm_a", valid_arm_a_config)

        assert result.overall_passed is True
        assert result.revision_valid is True
        assert result.details["gate_mode"] == "FROZEN_REPLICATION"
        assert result.details["is_frozen_reproduction"] is True
        assert result.details["reproducibility_status"] == "VERIFIED_FROZEN_REPLICATION"
        assert result.details["governing_revision"] == REGISTERED_BASELINE_REVISION


def test_frozen_replication_mode_strictly_rejects_dirty_working_tree(valid_arm_a_config: dict):
    """In FROZEN_REPLICATION mode, unstaged critical changes strictly raise ModifiedSourceError."""
    frozen_gate = EXP005ExecutionGate(gate_mode=GateMode.FROZEN_REPLICATION)

    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT),
        patch("agent_eval.experiment.preflight_gate.get_unstaged_modifications", return_value=["src/agent_eval/cli.py"]),
    ):
        with pytest.raises(ModifiedSourceError) as exc_info:
            frozen_gate.execute_preflight_check("arm_a", valid_arm_a_config, require_source_integrity=True)

        assert "Tracked critical source files have unstaged modifications" in str(exc_info.value)


# ── Shared Invariant Enforcement in Both Modes ─────────────────────────


@pytest.mark.parametrize("mode", [GateMode.DEVELOPMENT, GateMode.FROZEN_REPLICATION])
def test_both_modes_enforce_budget_ceilings(mode: GateMode, valid_arm_a_config: dict):
    """Budget overspend / invalid ceiling violations are rejected in both modes."""
    gate = EXP005ExecutionGate(gate_mode=mode)
    tampered_cfg = copy.deepcopy(valid_arm_a_config)
    tampered_cfg["budget"]["arm_ceiling_tokens"] = 99999999  # Violates preregistered ceiling

    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT),
        pytest.raises(InvalidBudgetError),
    ):
        gate.execute_preflight_check("arm_a", tampered_cfg)


@pytest.mark.parametrize("mode", [GateMode.DEVELOPMENT, GateMode.FROZEN_REPLICATION])
def test_both_modes_enforce_dataset_integrity(mode: GateMode, valid_arm_a_config: dict):
    """Dataset file tampering or hash mismatch is rejected in both modes."""
    gate = EXP005ExecutionGate(gate_mode=mode)
    protocol_data = gate.load_and_verify_protocol()
    tampered_protocol = copy.deepcopy(protocol_data)
    tampered_protocol["datasets"]["search_tasks_sha256"] = "deadbeefdeadbeef0123456789abcdef0123456789abcdef0123456789abcdef"

    with pytest.raises(DatasetHashMismatchError):
        gate.verify_datasets(tampered_protocol)


@pytest.mark.parametrize("mode", [GateMode.DEVELOPMENT, GateMode.FROZEN_REPLICATION])
def test_both_modes_enforce_historical_overwrite_protection(mode: GateMode, valid_arm_a_config: dict):
    """Attempting to output into protected historical directories is rejected in both modes."""
    gate = EXP005ExecutionGate(gate_mode=mode)
    tampered_cfg = copy.deepcopy(valid_arm_a_config)
    tampered_cfg["output_dir"] = "artifacts/experiments/EXP001"

    with (
        patch("agent_eval.experiment.preflight_gate.get_git_head_commit", return_value=EXECUTION_BASELINE_COMMIT),
        pytest.raises(HistoricalArtifactOverwriteError),
    ):
        gate.execute_preflight_check("arm_a", tampered_cfg)


# ── No Silent Bypass / Accidental Downgrade Tests ──────────────────────


def test_cannot_silently_downgrade_frozen_replication():
    """EXP005ExecutionGate defaults to FROZEN_REPLICATION and cannot be accidentally downgraded."""
    gate = EXP005ExecutionGate()
    assert gate.gate_mode == GateMode.FROZEN_REPLICATION

    # Explicit initialization with None or empty string raises InvalidGateModeError
    with pytest.raises(InvalidGateModeError):
        EXP005ExecutionGate(gate_mode="")  # type: ignore[arg-type]

    with pytest.raises(InvalidGateModeError):
        EXP005ExecutionGate(gate_mode=None)  # type: ignore[arg-type]
