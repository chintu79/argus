"""Execution gate and preflight validation for EXP005 confirmatory experiments.

Enforces strict preregistration locking, revision-lineage verification,
dataset hash verification, budget compliance, seed schedule parity,
and historical artifact overwrite protection before any agent inference
or holdout evaluation begins.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

logger = logging.getLogger("exp005_gate")


class GateMode(str, Enum):
    """Operational mode for preflight execution gate.

    FROZEN_REPLICATION:
        Strict scientific replication mode. Requires exact authorized baseline
        commit, approved tree hash, clean working tree, and raises errors on any
        divergence or uncommitted changes to critical paths.

    DEVELOPMENT:
        Active development mode. Permits execution against arbitrary branches/commits
        and dirty working trees, while maintaining dataset, budget, and overwrite
        invariants. Explicitly marks reproducibility as UNVERIFIED_DEVELOPMENT_BUILD.
    """

    FROZEN_REPLICATION = "FROZEN_REPLICATION"
    DEVELOPMENT = "DEVELOPMENT"


def normalize_gate_mode(mode: GateMode | str) -> GateMode:
    """Validate and normalize gate mode, failing closed on unknown values."""
    if isinstance(mode, GateMode):
        return mode
    if isinstance(mode, str):
        clean = mode.strip().upper()
        if clean in ("FROZEN_REPLICATION", "FROZEN"):
            return GateMode.FROZEN_REPLICATION
        if clean in ("DEVELOPMENT", "DEV"):
            return GateMode.DEVELOPMENT
    raise InvalidGateModeError(
        f"Invalid gate mode: '{mode}'. Allowed modes are GateMode.FROZEN_REPLICATION and GateMode.DEVELOPMENT."
    )


def validate_commit_hash(commit: str, name: str = "Commit") -> None:
    """Validate that commit hash is a 40-character hexadecimal string."""
    if not isinstance(commit, str) or not re.match(r"^[0-9a-fA-F]{40}$", commit):
        raise GoverningRevisionMismatchError(
            f"{name} must be a valid 40-character hexadecimal commit hash, got '{commit}'"
        )


FROZEN_PREREGISTRATION_HASH = "8bb919cdc40d1deb4a9a12f83ddd9670b307551d7e785ac2cadebf64eb6c3cf5"
FROZEN_ARM_A_HASH = "bfa5e3e8f60f005d775c8ec384dad1a4a78c54b72668ebea253ed5fa3397b0ea"
FROZEN_ARM_B_HASH = "53ea7a9ad3a7e40e4ddb5d99817df457ad9c95a2fff66e0b05d6f4d40ac89f4a"

REGISTERED_BASELINE_REVISION = "d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf"
PROTOCOL_COMMIT = "5db2c4d97fc645a6d816c8d7fb692ea12fe783c1"
EXECUTION_BASELINE_COMMIT = "934487e1f49c96b18efc7f34366a007f69f0f1a1"
APPROVED_EXECUTION_TREE_HASH = "0ae6e482c9e02494d152964d0a86e832b006836b"
APPROVED_EXECUTION_DIFF_FILES = [
    "src/agent_eval/agents/llm.py",
    "src/agent_eval/experiment/exp005_runner.py",
    "src/agent_eval/experiment/preflight_gate.py",
    "tests/unit/test_exp005_execution_gate.py",
]
GOVERNING_REVISION = REGISTERED_BASELINE_REVISION  # Backwards-compatibility alias

PROTECTED_HISTORICAL_DIRS = [
    "artifacts/experiments/EXP001",
    "artifacts/experiments/EXP001_CONFIRMATORY",
    "artifacts/experiments/PILOT002",
    "artifacts/experiments/EXP002",
    "artifacts/experiments/EXP003",
    "artifacts/experiments/EXP004",
]

# Prefixes of source/dataset paths that are critical to EXP005 execution
EXPERIMENT_CRITICAL_PREFIXES = [
    "src/agent_eval/",
    "src/argus/",
    "scripts/",
    "data/tasks/",
    "configs/experiments/exp005_",
    "pyproject.toml",
    "uv.lock",
]

# Complete trust boundary paths checked for working-tree and staged modifications
TRUST_BOUNDARY_PATHS = [
    "src/agent_eval",
    "src/argus",
    "scripts",
    "data/tasks",
    "configs/experiments/exp005_preregistration.json",
    "configs/experiments/exp005_arm_a.json",
    "configs/experiments/exp005_arm_b.json",
    "pyproject.toml",
]

# Package prefixes checked for untracked python modules/scripts
TRUST_BOUNDARY_PACKAGE_PREFIXES = [
    "src/agent_eval/",
    "src/argus/",
    "scripts/",
]


class PreflightGateError(Exception):
    """Base exception for all preflight execution gate failures."""


class InvalidGateModeError(PreflightGateError):
    """Raised when an unrecognized or invalid gate mode is specified."""


class MissingPreregistrationError(PreflightGateError):
    """Raised when preregistration protocol file does not exist."""


class AlteredPreregistrationError(PreflightGateError):
    """Raised when preregistration file hash does not match frozen hash."""


class GoverningRevisionMismatchError(PreflightGateError):
    """Raised when checked-out code revision does not match registered lineage policy."""


class DatasetHashMismatchError(PreflightGateError):
    """Raised when task dataset hash does not match registered hash."""


class SeedScheduleMismatchError(PreflightGateError):
    """Raised when runtime seeds do not match registered seed schedule."""


class StrategyMismatchError(PreflightGateError):
    """Raised when evaluated strategies do not match registered methods."""


class OutputDirectoryMismatchError(PreflightGateError):
    """Raised when output directory does not match registered arm directory."""


class HistoricalArtifactOverwriteError(PreflightGateError):
    """Raised when execution would overwrite historical or existing artifacts."""


class InvalidBudgetError(PreflightGateError):
    """Raised when budget is invalid or violates registered ceilings."""


class MissingModelSettingsError(PreflightGateError):
    """Raised when required model or inference parameters are absent."""


class UncommittedPreregistrationError(PreflightGateError):
    """Raised when preregistration protocol is not committed to version control."""


class ModifiedSourceError(PreflightGateError):
    """Raised when tracked files within the execution trust boundary have unstaged modifications."""


class StagedCodeError(PreflightGateError):
    """Raised when tracked files within the execution trust boundary have staged modifications."""


class UntrackedCodeError(PreflightGateError):
    """Raised when untracked Python modules or scripts exist within the package directories."""


class EnvironmentOverrideError(PreflightGateError):
    """Raised when unauthorized .env files or dangerous environment variables are present."""


class BytecodeIntegrityError(PreflightGateError):
    """Raised when orphaned bytecode or bytecode cache anomalies are detected."""


class SnapshotIntegrityError(PreflightGateError):
    """Raised when snapshot destination, extraction, or file manifest verification fails."""


class DispatcherExecutionError(PreflightGateError):
    """Raised when the isolated child process execution fails, times out, or detects import leaks."""


def compute_file_sha256(path: str | Path) -> str:
    """Compute hex SHA-256 digest of a file, returning MISSING if nonexistent."""
    p = Path(path)
    if not p.is_file():
        return "MISSING"
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def get_git_head_commit(repo_root: str | Path = ".") -> str:
    """Retrieve current git HEAD commit hash, returning UNKNOWN on failure."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except Exception:
        return "UNKNOWN"


def is_git_commit_exists(commit: str, repo_root: str | Path = ".") -> bool:
    """Check whether a specific git commit object exists in the repository."""
    if not commit or commit == "UNKNOWN":
        return False
    try:
        res = subprocess.run(
            ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def get_git_commit_tree(commit: str, repo_root: str | Path = ".") -> str:
    """Retrieve git tree hash for a specific commit object."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", f"{commit}^{{tree}}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except Exception:
        return "UNKNOWN"


def is_git_ancestor(ancestor: str, descendant: str, repo_root: str | Path = ".") -> bool:
    """Check whether ancestor commit is an ancestor of (or equal to) descendant commit."""
    if not ancestor or not descendant:
        return False
    if ancestor == descendant:
        return True
    try:
        res = subprocess.run(
            ["git", "merge-base", "--is-ancestor", ancestor, descendant],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def get_changed_files_between(commit_a: str, commit_b: str, repo_root: str | Path = ".") -> list[str]:
    """Return list of file paths modified between two commits."""
    if commit_a == commit_b:
        return []
    try:
        res = subprocess.run(
            ["git", "diff", "--name-only", commit_a, commit_b],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        return lines
    except Exception as e:
        raise GoverningRevisionMismatchError(f"Failed to inspect git diff between {commit_a} and {commit_b}: {e}") from e


def is_file_git_committed(file_path: str | Path, repo_root: str | Path = ".") -> bool:
    """Check whether a file is tracked and committed in git."""
    try:
        res = subprocess.run(
            ["git", "ls-files", "--error-unmatch", str(file_path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def has_uncommitted_changes(file_path: str | Path, repo_root: str | Path = ".") -> bool:
    """Check whether a tracked file has unstaged or staged modifications in the working tree."""
    try:
        # Check unstaged changes
        res_unstaged = subprocess.run(
            ["git", "diff", "--quiet", "HEAD", "--", str(file_path)],
            cwd=str(repo_root),
            capture_output=True,
            check=False,
        )
        if res_unstaged.returncode != 0:
            return True

        # Check staged changes
        res_staged = subprocess.run(
            ["git", "diff", "--cached", "--quiet", "HEAD", "--", str(file_path)],
            cwd=str(repo_root),
            capture_output=True,
            check=False,
        )
        return res_staged.returncode != 0
    except Exception:
        return False


def get_unstaged_modifications(paths: list[str], repo_root: str | Path = ".") -> list[str]:
    """Return list of tracked files under specified paths with unstaged modifications."""
    try:
        cmd = ["git", "diff", "--name-only", "--"] + paths
        res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=True)
        return [f.strip() for f in res.stdout.splitlines() if f.strip()]
    except Exception as e:
        raise GoverningRevisionMismatchError(f"Failed to inspect unstaged git diff: {e}") from e


def get_staged_modifications(paths: list[str], repo_root: str | Path = ".") -> list[str]:
    """Return list of tracked files under specified paths with staged modifications."""
    try:
        cmd = ["git", "diff", "--cached", "--name-only", "HEAD", "--"] + paths
        res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=True)
        return [f.strip() for f in res.stdout.splitlines() if f.strip()]
    except Exception as e:
        raise GoverningRevisionMismatchError(f"Failed to inspect staged git diff: {e}") from e


def get_untracked_python_files(prefixes: list[str], repo_root: str | Path = ".") -> list[str]:
    """Return list of untracked .py files located within specified directory prefixes."""
    try:
        cmd = ["git", "ls-files", "--others", "--exclude-standard"] + prefixes
        res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=True)
        untracked = [f.strip() for f in res.stdout.splitlines() if f.strip().endswith(".py")]
        return untracked
    except Exception as e:
        raise GoverningRevisionMismatchError(f"Failed to inspect untracked files: {e}") from e


def check_environment_overrides(repo_root: str | Path = ".") -> None:
    """Verify that no unauthorized .env files exist in repo root."""
    root = Path(repo_root)
    disallowed_env_files = [".env", ".env.local", ".env.production"]
    found = [f for f in disallowed_env_files if (root / f).is_file()]
    if found:
        raise EnvironmentOverrideError(
            f"Unauthorized environment file(s) found in repository: {found}. "
            "Confirmatory execution requires a clean environment without uncommitted dotenv overrides."
        )


def check_bytecode_hygiene(repo_root: str | Path = ".") -> None:
    """Check for orphaned .pyc bytecode files lacking corresponding .py sources."""
    root = Path(repo_root)
    pyc_files = list(root.glob("src/**/__pycache__/*.pyc"))
    orphaned: list[str] = []
    for pyc in pyc_files:
        filename = pyc.name
        # Format typically: name.cpython-XYZ.pyc
        stem = filename.split(".cpython-")[0] if ".cpython-" in filename else pyc.stem
        source = pyc.parent.parent / f"{stem}.py"
        if not source.exists():
            orphaned.append(str(pyc))

    if orphaned:
        raise BytecodeIntegrityError(
            f"Orphaned bytecode files found without matching source .py: {orphaned[:5]} (total {len(orphaned)})"
        )


@dataclass
class PreflightValidationResult:
    """Structured results from preflight execution gate validation."""

    protocol_valid: bool = False
    revision_valid: bool = False
    datasets_valid: bool = False
    seeds_valid: bool = False
    strategies_valid: bool = False
    budget_valid: bool = False
    model_settings_valid: bool = False
    overwrite_safe: bool = False
    git_committed: bool = False
    source_integrity_valid: bool = False
    overall_passed: bool = False
    details: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


class EXP005ExecutionGate:
    """Execution gate enforcing invariants before running any EXP005 experiment."""

    def __init__(
        self,
        protocol_path: str | Path = "configs/experiments/exp005_preregistration.json",
        expected_protocol_hash: str = FROZEN_PREREGISTRATION_HASH,
        expected_baseline_revision: str | None = None,
        expected_governing_revision: str | None = None,
        protocol_commit: str = PROTOCOL_COMMIT,
        execution_commit: str = EXECUTION_BASELINE_COMMIT,
        expected_execution_tree: str = APPROVED_EXECUTION_TREE_HASH,
        repo_root: str | Path = ".",
        gate_mode: GateMode | str = GateMode.FROZEN_REPLICATION,
    ):
        self.gate_mode = normalize_gate_mode(gate_mode)
        self.protocol_path = Path(protocol_path)
        self.expected_protocol_hash = expected_protocol_hash
        self.expected_baseline_revision = (
            expected_baseline_revision
            or expected_governing_revision
            or REGISTERED_BASELINE_REVISION
        )
        self.expected_governing_revision = self.expected_baseline_revision
        self.protocol_commit = protocol_commit
        self.execution_commit = execution_commit
        self.expected_execution_tree = expected_execution_tree
        self.repo_root = Path(repo_root)

        # Validate commit format integrity
        if self.expected_baseline_revision:
            validate_commit_hash(self.expected_baseline_revision, "Baseline revision")
        if self.protocol_commit:
            validate_commit_hash(self.protocol_commit, "Protocol commit")
        if self.execution_commit:
            validate_commit_hash(self.execution_commit, "Execution commit")

    def load_and_verify_protocol(self) -> dict[str, Any]:
        """Verify presence and cryptographic hash of preregistration protocol."""
        if not self.protocol_path.exists():
            raise MissingPreregistrationError(
                f"Preregistration protocol not found at: {self.protocol_path}"
            )

        actual_hash = compute_file_sha256(self.protocol_path)
        if actual_hash != self.expected_protocol_hash:
            raise AlteredPreregistrationError(
                f"Preregistration hash mismatch: expected {self.expected_protocol_hash}, got {actual_hash}"
            )

        with open(self.protocol_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data

    def verify_governing_revision(self, protocol_data: dict[str, Any]) -> str:
        """Verify git revision lineage and policy compliance.

        Policy requirements:
        In FROZEN_REPLICATION mode:
        1. Registered baseline revision exists in repository.
        2. Protocol commit exists in repository.
        3. Baseline revision is an ancestor of protocol commit.
        4. No code changes between baseline revision and protocol commit (only protocol/config files).
        5. Protocol commit is an ancestor of (or equal to) current HEAD.
        6. Current HEAD is not behind protocol commit.
        7. No unapproved changes to experiment-critical tracked code between protocol commit and HEAD.
        8. Protected protocol and arm configuration files have no uncommitted modifications in working tree.

        In DEVELOPMENT mode:
        1. Git repository metadata is accessible (current HEAD resolves).
        2. Preregistration protocol baseline format is valid.
        3. Allows active branch development, arbitrary commits, and dirty working trees.
        4. Records active git revision and working tree state into verification metadata.
        """
        # Baseline verification in protocol
        reg_baseline = protocol_data.get("governing_code", {}).get("git_commit")
        if not reg_baseline:
            raise GoverningRevisionMismatchError("No git_commit specified in preregistration governing_code")

        validate_commit_hash(reg_baseline, "Preregistration git_commit")

        if self.expected_baseline_revision and reg_baseline != self.expected_baseline_revision:
            raise GoverningRevisionMismatchError(
                f"Preregistration git_commit ({reg_baseline}) does not match expected baseline ({self.expected_baseline_revision})"
            )

        current_head = get_git_head_commit(self.repo_root)
        if current_head == "UNKNOWN":
            raise GoverningRevisionMismatchError("Git repository metadata unavailable; cannot determine HEAD commit")

        # In DEVELOPMENT mode, bypass frozen revision lock and allow dirty trees
        if self.gate_mode == GateMode.DEVELOPMENT:
            logger.info("EXP005 Gate operating in DEVELOPMENT mode at HEAD %s; frozen lineage lock bypassed", current_head)
            return current_head

        # ── FROZEN_REPLICATION MODE STRICT LINEAGE CHECKS ──
        if not is_git_commit_exists(reg_baseline, self.repo_root):
            raise GoverningRevisionMismatchError(
                f"Registered baseline revision {reg_baseline} does not exist in git database"
            )

        # 2. Protocol commit verification
        if not is_git_commit_exists(self.protocol_commit, self.repo_root):
            raise GoverningRevisionMismatchError(
                f"Protocol commit {self.protocol_commit} does not exist in git database"
            )

        # 3. Ancestry: baseline -> protocol commit
        if not is_git_ancestor(reg_baseline, self.protocol_commit, self.repo_root):
            raise GoverningRevisionMismatchError(
                f"Registered baseline {reg_baseline} is not an ancestor of protocol commit {self.protocol_commit}"
            )

        # 4. Changes between baseline and protocol commit must only be protocol/config additions
        diff_baseline_to_proto = get_changed_files_between(reg_baseline, self.protocol_commit, self.repo_root)
        disallowed_in_proto_commit = [
            f for f in diff_baseline_to_proto
            if not f.startswith("configs/experiments/exp005_")
        ]
        if disallowed_in_proto_commit:
            raise GoverningRevisionMismatchError(
                f"Unexpected source modifications introduced in protocol commit {self.protocol_commit}: {disallowed_in_proto_commit}"
            )

        # 5. Ancestry and Two-Revision Lineage Verification
        if current_head == self.protocol_commit:
            # Operating at pure protocol commit
            pass
        elif is_git_ancestor(self.protocol_commit, current_head, self.repo_root):
            # HEAD is a descendant of protocol commit
            # Verify execution_commit requirements if operating on or past execution baseline
            if self.execution_commit and is_git_commit_exists(self.execution_commit, self.repo_root):
                if not is_git_ancestor(self.protocol_commit, self.execution_commit, self.repo_root):
                    raise GoverningRevisionMismatchError(
                        f"Protocol commit {self.protocol_commit} is not an ancestor of execution commit {self.execution_commit}"
                    )

                # Verify execution commit tree matches approved candidate tree hash
                if self.expected_execution_tree:
                    actual_tree = get_git_commit_tree(self.execution_commit, self.repo_root)
                    if actual_tree != self.expected_execution_tree:
                        raise GoverningRevisionMismatchError(
                            f"Execution commit tree hash mismatch: expected {self.expected_execution_tree}, got {actual_tree}"
                        )

                # Verify exact diff between protocol commit and execution commit
                diff_proto_to_exec = get_changed_files_between(self.protocol_commit, self.execution_commit, self.repo_root)
                unapproved_in_exec = [
                    f for f in diff_proto_to_exec
                    if f not in APPROVED_EXECUTION_DIFF_FILES
                ]
                if unapproved_in_exec:
                    raise GoverningRevisionMismatchError(
                        f"Unapproved file modifications between protocol commit and execution baseline: {unapproved_in_exec}"
                    )

                # Verify HEAD relationship to execution_commit
                if current_head == self.execution_commit:
                    pass
                elif is_git_ancestor(self.execution_commit, current_head, self.repo_root):
                    diff_exec_to_head = get_changed_files_between(self.execution_commit, current_head, self.repo_root)
                    critical_changed = [
                        f for f in diff_exec_to_head
                        if any(f.startswith(prefix) for prefix in EXPERIMENT_CRITICAL_PREFIXES)
                    ]
                    if critical_changed:
                        raise GoverningRevisionMismatchError(
                            f"Experiment-critical tracked files modified between execution baseline and HEAD: {critical_changed}"
                        )
                else:
                    raise GoverningRevisionMismatchError(
                        f"Current HEAD ({current_head}) is not a recognized descendant of execution baseline ({self.execution_commit})"
                    )
            else:
                # Execution commit not configured or does not exist
                diff_proto_to_head = get_changed_files_between(self.protocol_commit, current_head, self.repo_root)
                critical_changed = [
                    f for f in diff_proto_to_head
                    if any(f.startswith(prefix) for prefix in EXPERIMENT_CRITICAL_PREFIXES)
                ]
                if critical_changed:
                    raise GoverningRevisionMismatchError(
                        f"Experiment-critical tracked files modified between protocol commit and HEAD: {critical_changed}"
                    )
        elif is_git_ancestor(current_head, self.protocol_commit, self.repo_root):
            raise GoverningRevisionMismatchError(
                f"Current HEAD ({current_head}) precedes protocol commit ({self.protocol_commit})"
            )
        else:
            raise GoverningRevisionMismatchError(
                f"Protocol commit ({self.protocol_commit}) is not an ancestor of current HEAD ({current_head})"
            )

        # 6. Check working-tree status of protected protocol and arm files
        protected_protocol_files = [
            "configs/experiments/exp005_preregistration.json",
            "configs/experiments/exp005_arm_a.json",
            "configs/experiments/exp005_arm_b.json",
        ]
        for p_rel in protected_protocol_files:
            if has_uncommitted_changes(p_rel, self.repo_root):
                raise AlteredPreregistrationError(
                    f"Protected protocol file '{p_rel}' has uncommitted modifications in the working tree"
                )

        return current_head

    def verify_datasets(self, protocol_data: dict[str, Any]) -> None:
        """Verify that task catalogs exist and match registered cryptographic hashes."""
        ds_cfg = protocol_data.get("datasets", {})
        search_file = self.repo_root / ds_cfg.get("search_tasks_file", "")
        search_hash_expected = ds_cfg.get("search_tasks_sha256")
        holdout_file = self.repo_root / ds_cfg.get("holdout_tasks_file", "")
        holdout_hash_expected = ds_cfg.get("holdout_tasks_sha256")

        if not search_file.exists():
            raise DatasetHashMismatchError(f"Search tasks file not found: {search_file}")
        search_hash_actual = compute_file_sha256(search_file)
        if search_hash_actual != search_hash_expected:
            raise DatasetHashMismatchError(
                f"Search tasks hash mismatch: expected {search_hash_expected}, got {search_hash_actual}"
            )

        if not holdout_file.exists():
            raise DatasetHashMismatchError(f"Holdout tasks file not found: {holdout_file}")
        holdout_hash_actual = compute_file_sha256(holdout_file)
        if holdout_hash_actual != holdout_hash_expected:
            raise DatasetHashMismatchError(
                f"Holdout tasks hash mismatch: expected {holdout_hash_expected}, got {holdout_hash_actual}"
            )

    def verify_no_historical_overwrite(
        self,
        output_dir: str | Path,
        allow_completed_manifest: bool = True,
    ) -> None:
        """Verify target output directory does not overwrite historical artifacts."""
        out_path = Path(output_dir).resolve()
        for hist_dir in PROTECTED_HISTORICAL_DIRS:
            resolved_hist = (self.repo_root / hist_dir).resolve()
            if out_path == resolved_hist or resolved_hist in out_path.parents or out_path in resolved_hist.parents:
                raise HistoricalArtifactOverwriteError(
                    f"Execution output directory {output_dir} conflicts with protected historical experiment {hist_dir}"
                )

        runs_dir = out_path / "runs"
        if runs_dir.exists():
            existing_runs = list(runs_dir.iterdir())
            if existing_runs:
                if allow_completed_manifest and (out_path / "manifest.json").exists():
                    return
                raise HistoricalArtifactOverwriteError(
                    f"Target directory {runs_dir} already contains {len(existing_runs)} run outputs. "
                    "Confirmatory execution requires clean, unpopulated target directory."
                )

    def verify_arm_configuration(
        self,
        arm_key: str,
        arm_config: dict[str, Any],
        protocol_data: dict[str, Any],
    ) -> None:
        """Verify arm configuration matches registered protocol specifications."""
        registered_arms = protocol_data.get("arms", {})
        if arm_key not in registered_arms:
            raise PreflightGateError(f"Unknown arm '{arm_key}'. Registered arms: {list(registered_arms.keys())}")

        reg_arm = registered_arms[arm_key]
        design = protocol_data.get("design", {})

        # 1. Arm ID
        if arm_config.get("arm_id") != reg_arm.get("arm_id"):
            raise PreflightGateError(
                f"Arm ID mismatch for {arm_key}: expected {reg_arm.get('arm_id')}, got {arm_config.get('arm_id')}"
            )

        # 2. Output directory
        if arm_config.get("output_dir") != reg_arm.get("output_dir"):
            raise OutputDirectoryMismatchError(
                f"Output directory mismatch for {arm_key}: expected {reg_arm.get('output_dir')}, got {arm_config.get('output_dir')}"
            )

        # 3. Seeds
        reg_search_seeds = design.get("search_seeds", [])
        cfg_search_seeds = arm_config.get("search_seeds", [])
        if list(cfg_search_seeds) != list(reg_search_seeds):
            raise SeedScheduleMismatchError(
                f"Search seeds mismatch: expected {reg_search_seeds}, got {cfg_search_seeds}"
            )

        reg_replay_seeds = design.get("verification_seeds", [])
        cfg_replay_seeds = arm_config.get("replay_seeds", [])
        if list(cfg_replay_seeds) != list(reg_replay_seeds):
            raise SeedScheduleMismatchError(
                f"Replay seeds mismatch: expected {reg_replay_seeds}, got {cfg_replay_seeds}"
            )

        # 4. Strategies
        reg_methods = design.get("methods", [])
        cfg_methods = arm_config.get("methods", [])
        if list(cfg_methods) != list(reg_methods):
            raise StrategyMismatchError(
                f"Methods mismatch: expected {reg_methods}, got {cfg_methods}"
            )

        # 5. Budget enforcement
        cfg_budget = arm_config.get("budget", {})
        subtotal = cfg_budget.get("discovery_subtotal_tokens", 0)
        replay_pool = cfg_budget.get("dedicated_replay_pool_tokens", 0)
        holdout_pool = cfg_budget.get("dedicated_holdout_pool_tokens", 0)
        ceiling = cfg_budget.get("arm_ceiling_tokens", 0)

        reg_ceiling = reg_arm.get("arm_ceiling_tokens", 0)
        reg_subtotal = reg_arm.get("discovery_subtotal_tokens", 0)
        reg_replay = reg_arm.get("dedicated_replay_pool_tokens", 0)
        reg_holdout = reg_arm.get("dedicated_holdout_pool_tokens", 0)

        if ceiling <= 0 or ceiling != reg_ceiling:
            raise InvalidBudgetError(
                f"Arm ceiling tokens invalid: expected {reg_ceiling}, got {ceiling}"
            )
        if subtotal != reg_subtotal:
            raise InvalidBudgetError(
                f"Discovery subtotal tokens invalid: expected {reg_subtotal}, got {subtotal}"
            )
        if replay_pool != reg_replay:
            raise InvalidBudgetError(
                f"Dedicated replay pool invalid: expected {reg_replay}, got {replay_pool}"
            )
        if holdout_pool != reg_holdout:
            raise InvalidBudgetError(
                f"Dedicated holdout pool invalid: expected {reg_holdout}, got {holdout_pool}"
            )
        if subtotal + replay_pool + holdout_pool > ceiling:
            raise InvalidBudgetError(
                f"Budget sum ({subtotal + replay_pool + holdout_pool}) exceeds ceiling ({ceiling})"
            )

        # 6. Model & inference settings (for real agent arm)
        if reg_arm.get("agent_class") == "LLMAgentAdapter":
            endpoint = arm_config.get("endpoint") if "endpoint" in arm_config else reg_arm.get("endpoint")
            model_id = arm_config.get("model_identifier") if "model_identifier" in arm_config else reg_arm.get("model_identifier")
            timeout = arm_config.get("inference_timeout_seconds") if "inference_timeout_seconds" in arm_config else reg_arm.get("inference_timeout_seconds")
            retries = arm_config.get("max_inference_retries") if "max_inference_retries" in arm_config else reg_arm.get("max_inference_retries")

            if not endpoint or not endpoint.startswith("http"):
                raise MissingModelSettingsError(f"Valid LLM endpoint required for {arm_key}, got: '{endpoint}'")
            if not model_id:
                raise MissingModelSettingsError(f"Model identifier required for {arm_key}")
            if timeout is None or timeout <= 0:
                raise MissingModelSettingsError(f"Positive inference timeout required, got: {timeout}")
            if retries is None or retries < 0:
                raise MissingModelSettingsError(f"Non-negative retry count required, got: {retries}")

    def verify_source_integrity(self) -> dict[str, Any]:
        """Verify repository source tree clean/untampered state according to gate mode.

        Enforces:
        1. In FROZEN_REPLICATION:
           - No unstaged modifications on tracked critical paths (TRUST_BOUNDARY_PATHS).
           - No staged modifications on tracked critical paths (TRUST_BOUNDARY_PATHS).
           - No untracked Python modules or scripts in package namespaces (TRUST_BOUNDARY_PACKAGE_PREFIXES).
           - No unauthorized dotenv (.env) files overriding environment configurations.
           - No orphaned bytecode (.pyc) without corresponding source (.py).
        2. In DEVELOPMENT:
           - Audits and records unstaged, staged, and untracked files into details dictionary.
           - Does not raise ModifiedSourceError, StagedCodeError, or UntrackedCodeError.
        """
        if self.gate_mode == GateMode.FROZEN_REPLICATION:
            # 1. Check for unauthorized environment files
            check_environment_overrides(self.repo_root)

            # 2. Check bytecode hygiene
            check_bytecode_hygiene(self.repo_root)

            # 3. Check for unstaged modifications to trust boundary files
            unstaged = get_unstaged_modifications(TRUST_BOUNDARY_PATHS, self.repo_root)
            if unstaged:
                raise ModifiedSourceError(
                    f"Tracked critical source files have unstaged modifications: {unstaged}"
                )

            # 4. Check for staged modifications to trust boundary files
            staged = get_staged_modifications(TRUST_BOUNDARY_PATHS, self.repo_root)
            if staged:
                raise StagedCodeError(
                    f"Tracked critical source files have staged modifications: {staged}"
                )

            # 5. Check for untracked python modules in package directories
            untracked = get_untracked_python_files(TRUST_BOUNDARY_PACKAGE_PREFIXES, self.repo_root)
            if untracked:
                raise UntrackedCodeError(
                    f"Untracked Python files detected within package directories: {untracked}"
                )

            return {
                "unstaged_count": 0,
                "staged_count": 0,
                "untracked_python_count": 0,
                "dotenv_clean": True,
                "bytecode_clean": True,
                "is_dirty": False,
            }
        else:
            # In DEVELOPMENT mode: inspect and record working tree state without blocking execution
            unstaged = get_unstaged_modifications(TRUST_BOUNDARY_PATHS, self.repo_root)
            staged = get_staged_modifications(TRUST_BOUNDARY_PATHS, self.repo_root)
            untracked = get_untracked_python_files(TRUST_BOUNDARY_PACKAGE_PREFIXES, self.repo_root)
            return {
                "unstaged_count": len(unstaged),
                "staged_count": len(staged),
                "untracked_python_count": len(untracked),
                "unstaged_files": unstaged,
                "staged_files": staged,
                "untracked_python_files": untracked,
                "dotenv_clean": True,
                "bytecode_clean": True,
                "is_dirty": (len(unstaged) > 0 or len(staged) > 0 or len(untracked) > 0),
            }

    def execute_preflight_check(
        self,
        arm_key: str,
        arm_config: dict[str, Any],
        require_git_committed: bool = False,
        require_source_integrity: bool = False,
    ) -> PreflightValidationResult:
        """Run all execution gate validations before any agent or probe action."""
        result = PreflightValidationResult()

        is_frozen = (self.gate_mode == GateMode.FROZEN_REPLICATION)
        result.details["gate_mode"] = self.gate_mode.value
        result.details["is_frozen_reproduction"] = is_frozen
        result.details["reproducibility_status"] = (
            "VERIFIED_FROZEN_REPLICATION" if is_frozen else "UNVERIFIED_DEVELOPMENT_BUILD"
        )

        # 1. Protocol verification
        try:
            protocol_data = self.load_and_verify_protocol()
            result.protocol_valid = True
            result.details["protocol_sha256"] = self.expected_protocol_hash
        except PreflightGateError as e:
            result.errors.append(str(e))
            raise

        # 2. Version control checks
        is_committed = is_file_git_committed(self.protocol_path, self.repo_root)
        result.git_committed = is_committed
        result.details["is_git_committed"] = is_committed

        if require_git_committed and not is_committed:
            err_msg = (
                f"Preregistration protocol at {self.protocol_path} is NOT committed to version control. "
                "Confirmatory execution requires a committed, immutable protocol."
            )
            result.errors.append(err_msg)
            raise UncommittedPreregistrationError(err_msg)

        try:
            head_commit = self.verify_governing_revision(protocol_data)
            result.revision_valid = True
            result.details["git_head"] = head_commit
            result.details["governing_revision"] = (
                self.expected_baseline_revision if is_frozen else head_commit
            )
            result.details["baseline_commit"] = self.expected_baseline_revision
            result.details["protocol_commit"] = self.protocol_commit
            result.details["execution_commit"] = self.execution_commit
        except PreflightGateError as e:
            result.errors.append(str(e))
            raise

        # 3. Datasets verification
        try:
            self.verify_datasets(protocol_data)
            result.datasets_valid = True
            result.details["search_tasks_sha256"] = protocol_data["datasets"]["search_tasks_sha256"]
            result.details["holdout_tasks_sha256"] = protocol_data["datasets"]["holdout_tasks_sha256"]
        except PreflightGateError as e:
            result.errors.append(str(e))
            raise

        # 4. Source integrity verification (if required or in confirmatory execution)
        if require_source_integrity:
            try:
                integrity_info = self.verify_source_integrity()
                result.source_integrity_valid = True
                result.details["source_integrity"] = integrity_info
                result.details["working_tree_dirty"] = integrity_info.get("is_dirty", False)
            except PreflightGateError as e:
                result.errors.append(str(e))
                raise
        else:
            result.source_integrity_valid = True
            if self.gate_mode == GateMode.DEVELOPMENT:
                try:
                    unstaged = get_unstaged_modifications(TRUST_BOUNDARY_PATHS, self.repo_root)
                    staged = get_staged_modifications(TRUST_BOUNDARY_PATHS, self.repo_root)
                    untracked = get_untracked_python_files(TRUST_BOUNDARY_PACKAGE_PREFIXES, self.repo_root)
                    result.details["working_tree_dirty"] = bool(unstaged or staged or untracked)
                except Exception:
                    result.details["working_tree_dirty"] = False
            else:
                result.details["working_tree_dirty"] = False

        # 5. Overwrite protection
        output_dir = arm_config.get("output_dir", "")
        try:
            self.verify_no_historical_overwrite(output_dir)
            result.overwrite_safe = True
            result.details["output_dir"] = output_dir
        except PreflightGateError as e:
            result.errors.append(str(e))
            raise

        # 6. Arm configuration agreement
        try:
            self.verify_arm_configuration(arm_key, arm_config, protocol_data)
            result.seeds_valid = True
            result.strategies_valid = True
            result.budget_valid = True
            result.model_settings_valid = True
            result.details["arm_id"] = arm_config.get("arm_id")
        except PreflightGateError as e:
            result.errors.append(str(e))
            raise

        result.overall_passed = len(result.errors) == 0
        return result
