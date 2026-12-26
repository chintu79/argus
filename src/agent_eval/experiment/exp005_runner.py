"""Runner for EXP005 Confirmatory Experiment Arms.

Enforces execution preflight gate before any initialization, inference,
or probe evaluation can occur. Supports dry-run inspection without
executing discovery, replay, or holdout phases.

NOTE: EXP005 uses historical experiment gate validation (HISTORICAL_EXPERIMENT_GATE).
It is outside the m6b4.preflight/1 admission gate and cannot be reused or executed
as a controlled experiment under m6b4.preflight/1.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_eval.experiment.preflight_gate import (
    EXECUTION_BASELINE_COMMIT,
    DispatcherExecutionError,
    EXP005ExecutionGate,
    GateMode,
    HistoricalArtifactOverwriteError,
    PreflightGateError,
    PreflightValidationResult,
    SnapshotIntegrityError,
    normalize_gate_mode,
)

logger = logging.getLogger("exp005_runner")

ADMISSION_COVERAGE: str = "HISTORICAL_EXPERIMENT_GATE"


def get_git_tree_manifest(commit: str = EXECUTION_BASELINE_COMMIT, repo_root: str | Path = ".") -> dict[str, str]:
    """Retrieve mapping of relative file path to git blob SHA from commit tree."""
    res = subprocess.run(
        ["git", "ls-tree", "-r", commit],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    )
    manifest: dict[str, str] = {}
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[1] == "blob":
            manifest[parts[3]] = parts[2]
    return manifest


def verify_snapshot_manifest(snapshot_root: str | Path, commit: str = EXECUTION_BASELINE_COMMIT, repo_root: str | Path = ".") -> dict[str, Any]:
    """Verify extracted snapshot against the Git tree manifest of the approved commit.
    
    Ensures:
    1. Every blob in the commit exists in the snapshot with exact cryptographic match.
    2. No extra, missing, untracked, or unexpected files exist in the snapshot.
    """
    snap_p = Path(snapshot_root).resolve()
    expected_manifest = get_git_tree_manifest(commit, repo_root)

    # Collect actual files in snapshot
    actual_files: set[str] = set()
    for root, _dirs, files in os.walk(snap_p):
        for f in files:
            fp = Path(root) / f
            rel = fp.relative_to(snap_p).as_posix()
            if rel == ".git_archived_commit":
                continue
            actual_files.add(rel)

    expected_files = set(expected_manifest.keys())

    missing = expected_files - actual_files
    if missing:
        raise SnapshotIntegrityError(f"Snapshot missing expected files from commit {commit}: {sorted(missing)[:5]}")

    extra = actual_files - expected_files
    if extra:
        raise SnapshotIntegrityError(f"Snapshot contains unexpected or extra files: {sorted(extra)[:5]}")

    # Verify blob hashes using git hash-object
    for rel_path, expected_blob in expected_manifest.items():
        file_path = snap_p / rel_path
        h_res = subprocess.run(
            ["git", "hash-object", str(file_path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        actual_blob = h_res.stdout.strip()
        if actual_blob != expected_blob:
            raise SnapshotIntegrityError(
                f"Snapshot file hash mismatch for {rel_path}: expected blob {expected_blob}, got {actual_blob}"
            )

    return {
        "verified_files_count": len(actual_files),
        "commit": commit,
        "manifest_matches": True,
    }


def set_snapshot_read_only(snapshot_root: str | Path) -> None:
    """Set read-only permissions across files and directories in snapshot as defense-in-depth."""
    snap_p = Path(snapshot_root).resolve()
    for root, dirs, files in os.walk(snap_p):
        for f in files:
            try:
                os.chmod(os.path.join(root, f), 0o444)
            except OSError:
                pass
        for d in dirs:
            try:
                os.chmod(os.path.join(root, d), 0o555)
            except OSError:
                pass
    try:
        os.chmod(str(snap_p), 0o555)
    except OSError:
        pass


def set_snapshot_writable(snapshot_root: str | Path) -> None:
    """Restore write permissions across files and directories in snapshot for clean removal."""
    snap_p = Path(snapshot_root).resolve()
    try:
        os.chmod(str(snap_p), 0o755)
    except OSError:
        pass
    for root, dirs, files in os.walk(snap_p):
        for d in dirs:
            try:
                os.chmod(os.path.join(root, d), 0o755)
            except OSError:
                pass
        for f in files:
            try:
                os.chmod(os.path.join(root, f), 0o644)
            except OSError:
                pass


def prepare_isolated_execution_snapshot(
    target_dir: str | Path,
    repo_root: str | Path = ".",
    commit: str = EXECUTION_BASELINE_COMMIT,
    make_read_only: bool = True,
) -> Path:
    """Export the approved immutable protocol commit into an isolated directory.
    
    Enforces:
    1. Target directory must not exist or must be completely empty (rejects pre-existing populated directories).
    2. Extracts clean archive from approved git commit.
    3. Verifies complete cryptographic manifest of extracted tree against git tree blobs.
    4. Sets files and directories read-only as defense-in-depth.
    """
    dest = Path(target_dir).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise SnapshotIntegrityError(
            f"Snapshot target directory {dest} is not empty. Pre-existing files or backdoors rejected."
        )

    dest.mkdir(parents=True, exist_ok=True)

    # Export approved git commit tree directly
    archive_cmd = ["git", "archive", commit]
    tar_cmd = ["tar", "-x", "-C", str(dest)]

    p_arch = subprocess.Popen(archive_cmd, cwd=str(repo_root), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p_tar = subprocess.Popen(tar_cmd, stdin=p_arch.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p_arch.stdout:
        p_arch.stdout.close()

    _out, err = p_tar.communicate()
    p_arch.wait()
    if p_arch.returncode != 0 or p_tar.returncode != 0:
        raise SnapshotIntegrityError(f"Failed to extract clean execution snapshot for commit {commit}: {err.decode('utf-8')}")

    # Write snapshot verification metadata
    meta_path = dest / ".git_archived_commit"
    meta_path.write_text(f"{commit}\n", encoding="utf-8")

    # Verify manifest before making read-only
    verify_snapshot_manifest(dest, commit=commit, repo_root=repo_root)

    # Apply read-only permissions as defense in depth
    if make_read_only:
        set_snapshot_read_only(dest)

    return dest


def isolate_runtime_imports(snapshot_root: str | Path) -> None:
    """Adjust sys.path and interpreter hygiene so imports resolve strictly to snapshot."""
    snap_p = Path(snapshot_root).resolve()
    snap_src = str(snap_p / "src")
    
    # Prevent writing .pyc bytecode into the snapshot
    sys.dont_write_bytecode = True
    
    # Remove any existing repository paths from sys.path
    to_remove = [p for p in sys.path if "Desktop/argus" in p or p == "" or p == "."]
    for p in to_remove:
        while p in sys.path:
            sys.path.remove(p)
            
    # Prepend snapshot source directory as primary import root
    if snap_src not in sys.path:
        sys.path.insert(0, snap_src)


@dataclass
class DispatcherProcessResult:
    """Result of child process execution from isolated snapshot."""

    exit_code: int
    outcome: str  # PASS, FAIL, INCOMPLETE, ERROR, NOT_RUN
    stdout: str
    stderr: str
    snapshot_path: str
    commit: str
    command: list[str]
    critical_module_origins: dict[str, str] = field(default_factory=dict)


def run_isolated_subprocess(
    snapshot_root: str | Path,
    entrypoint_script: str | Path,
    args: list[str] | None = None,
    timeout: int = 1800,
    commit: str = EXECUTION_BASELINE_COMMIT,
) -> DispatcherProcessResult:
    """Launch entrypoint in a fresh Python subprocess strictly isolated to the snapshot.
    
    Controlled environment guarantees:
    1. Removes any parent working-tree paths (Desktop/argus) from sys.path.
    2. Removes all inherited PYTHONPATH, ARGUS_*, and OLLAMA_* variables.
    3. Sets PYTHONDONTWRITEBYTECODE=1.
    4. Prepends snapshot /src to sys.path in child.
    5. Working directory is set to snapshot_root.
    6. Uses runpy to execute entrypoint within snapshot context.
    """
    snap_p = Path(snapshot_root).resolve()
    snap_src = str(snap_p / "src")
    entry_p = Path(entrypoint_script).resolve()

    if not entry_p.exists():
        raise DispatcherExecutionError(f"Entrypoint script not found: {entry_p}")

    # Build controlled sanitized environment
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = snap_src
    for k in list(env.keys()):
        if k.startswith(("ARGUS_", "OLLAMA_")) or k == "PYTHONSTARTUP":
            del env[k]

    script_args = [str(a) for a in (args or [])]
    escaped_args = repr(script_args)
    child_code = f"""
import sys, os, runpy
sys.dont_write_bytecode = True
# Strip unapproved parent repo paths and empty cwd from sys.path
sys.path = [p for p in sys.path if "Desktop/argus" not in p and p != "" and p != "."]
if "{snap_src}" not in sys.path:
    sys.path.insert(0, "{snap_src}")

# Configure sys.argv
sys.argv = ["{entry_p!s}"] + {escaped_args}

# Execute target entrypoint
runpy.run_path("{entry_p!s}", run_name="__main__")
"""

    cmd = [sys.executable, "-c", child_code]
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            cwd=str(snap_p),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        exit_code = proc.returncode
        stdout = proc.stdout
        stderr = proc.stderr
    except subprocess.TimeoutExpired as e:
        return DispatcherProcessResult(
            exit_code=-1,
            outcome="INCOMPLETE",
            stdout=(e.stdout or b"").decode("utf-8") if isinstance(e.stdout, bytes) else (e.stdout or ""),
            stderr=f"Execution timed out after {timeout} seconds",
            snapshot_path=str(snap_p),
            commit=commit,
            command=cmd,
        )
    except Exception as e:
        return DispatcherProcessResult(
            exit_code=-2,
            outcome="ERROR",
            stdout="",
            stderr=str(e),
            snapshot_path=str(snap_p),
            commit=commit,
            command=cmd,
        )

    # Determine ARGUS outcome
    if exit_code == 0:
        outcome = "PASS"
    elif exit_code == 1:
        outcome = "FAIL"
    else:
        outcome = "ERROR"

    # Extract module origins reported in stdout if present
    module_origins: dict[str, str] = {}
    for line in stdout.splitlines():
        if "_ORIGIN:" in line:
            parts = line.split("_ORIGIN:", 1)
            module_origins[parts[0].strip()] = parts[1].strip()

    return DispatcherProcessResult(
        exit_code=exit_code,
        outcome=outcome,
        stdout=stdout,
        stderr=stderr,
        snapshot_path=str(snap_p),
        commit=commit,
        command=cmd,
        critical_module_origins=module_origins,
    )


class EXP005Runner:
    """Orchestrates safe preflight validation and execution of EXP005 arms."""

    ADMISSION_COVERAGE: str = "HISTORICAL_EXPERIMENT_GATE"

    def __init__(
        self,
        arm_config_path: str | Path,
        protocol_path: str | Path = "configs/experiments/exp005_preregistration.json",
        repo_root: str | Path = ".",
        gate_mode: GateMode | str = GateMode.FROZEN_REPLICATION,
        *,
        controlled_experiment: bool = False,
    ):
        if controlled_experiment:
            raise RuntimeError(
                "EXP005 is a historical experiment and cannot be executed as a controlled experiment under m6b4.preflight/1."
            )
        self.controlled_experiment = False
        self.gate_mode = normalize_gate_mode(gate_mode)
        self.arm_config_path = Path(arm_config_path)
        self.protocol_path = Path(protocol_path)
        self.repo_root = Path(repo_root)

        if not self.arm_config_path.exists():
            raise FileNotFoundError(f"Arm config not found: {self.arm_config_path}")

        with open(self.arm_config_path, "r", encoding="utf-8") as f:
            self.arm_config: dict[str, Any] = json.load(f)

        self.arm_key = self.arm_config.get("arm_key", "arm_a")
        self.gate = EXP005ExecutionGate(
            protocol_path=self.protocol_path,
            repo_root=self.repo_root,
            gate_mode=self.gate_mode,
        )

    def preflight_check(
        self,
        require_git_committed: bool = False,
        require_source_integrity: bool = False,
    ) -> PreflightValidationResult:
        """Execute preflight execution gate checks."""
        return self.gate.execute_preflight_check(
            arm_key=self.arm_key,
            arm_config=self.arm_config,
            require_git_committed=require_git_committed,
            require_source_integrity=require_source_integrity,
        )

    def dry_run(
        self,
        require_git_committed: bool = False,
        require_source_integrity: bool = False,
    ) -> dict[str, Any]:
        """Perform a non-executing dry-run validation of the arm."""
        gate_result = self.preflight_check(
            require_git_committed=require_git_committed,
            require_source_integrity=require_source_integrity,
        )

        arm_id = self.arm_config.get("arm_id")
        methods = self.arm_config.get("methods", [])
        seeds = self.arm_config.get("search_seeds", [])
        budget = self.arm_config.get("budget", {})

        return {
            "experiment_id": arm_id,
            "arm_key": self.arm_key,
            "agent_class": self.arm_config.get("agent_class"),
            "token_accounting_semantics": self.arm_config.get("token_accounting_semantics"),
            "methods": methods,
            "search_seeds": seeds,
            "replay_seeds": self.arm_config.get("replay_seeds", []),
            "total_runs": len(methods) * len(seeds),
            "discovery_budget_per_run": budget.get("discovery_budget_per_run"),
            "discovery_subtotal_tokens": budget.get("discovery_subtotal_tokens"),
            "dedicated_replay_pool_tokens": budget.get("dedicated_replay_pool_tokens"),
            "dedicated_holdout_pool_tokens": budget.get("dedicated_holdout_pool_tokens"),
            "arm_ceiling_tokens": budget.get("arm_ceiling_tokens"),
            "output_dir": self.arm_config.get("output_dir"),
            "gate_validation": {
                "overall_passed": gate_result.overall_passed,
                "protocol_valid": gate_result.protocol_valid,
                "revision_valid": gate_result.revision_valid,
                "datasets_valid": gate_result.datasets_valid,
                "seeds_valid": gate_result.seeds_valid,
                "strategies_valid": gate_result.strategies_valid,
                "budget_valid": gate_result.budget_valid,
                "source_integrity_valid": gate_result.source_integrity_valid,
                "overwrite_safe": gate_result.overwrite_safe,
                "git_committed": gate_result.git_committed,
                "gate_mode": gate_result.details.get("gate_mode", self.gate_mode.value),
                "is_frozen_reproduction": gate_result.details.get("is_frozen_reproduction", False),
                "reproducibility_status": gate_result.details.get("reproducibility_status", "UNKNOWN"),
                "details": gate_result.details,
            },
            "dry_run": True,
            "execution_status": "READY_FOR_EXECUTION" if gate_result.overall_passed else "BLOCKED",
        }

    def execute_in_isolated_snapshot(
        self,
        snapshot_dir: str | Path,
        entrypoint_script: str | Path,
        args: list[str] | None = None,
        require_git_committed: bool = True,
        require_source_integrity: bool = False,
        timeout: int = 1800,
    ) -> DispatcherProcessResult:
        """Execute a target entrypoint inside a verified isolated snapshot."""
        gate_result = self.preflight_check(
            require_git_committed=require_git_committed,
            require_source_integrity=require_source_integrity,
        )
        if not gate_result.overall_passed:
            raise PreflightGateError(f"Preflight gate check failed: {gate_result.errors}")

        # Extract and verify snapshot from approved execution baseline commit
        snap_p = prepare_isolated_execution_snapshot(
            target_dir=snapshot_dir,
            repo_root=self.repo_root,
            commit=EXECUTION_BASELINE_COMMIT,
            make_read_only=True,
        )

        try:
            res = run_isolated_subprocess(
                snapshot_root=snap_p,
                entrypoint_script=entrypoint_script,
                args=args,
                timeout=timeout,
                commit=EXECUTION_BASELINE_COMMIT,
            )
            return res
        finally:
            # Revert permissions for cleanup
            set_snapshot_writable(snap_p)

    def execute(
        self,
        require_git_committed: bool = True,
        require_source_integrity: bool = False,
        fixture_entrypoint: str | Path | None = None,
        authorized: bool = False,
        orchestrator_entrypoint: str | Path | None = None,
        timeout: int = 1800,
        *,
        controlled_experiment: bool = False,
    ) -> DispatcherProcessResult | None:
        """Execute under strict preflight gate and isolated snapshot dispatch.
        
        If fixture_entrypoint is provided, dispatches harmless fixture via isolated snapshot.
        If authorized is False, raises RuntimeError to preserve fail-closed preflight safety.
        If authorized is True, dispatches the approved confirmatory study inside the isolated snapshot.
        """
        if controlled_experiment:
            raise RuntimeError(
                "EXP005 is a historical experiment and cannot be executed as a controlled experiment under m6b4.preflight/1."
            )

        gate_result = self.preflight_check(
            require_git_committed=require_git_committed,
            require_source_integrity=require_source_integrity,
        )
        if not gate_result.overall_passed:
            raise PreflightGateError(f"Preflight gate check failed: {gate_result.errors}")

        if fixture_entrypoint is not None:
            with tempfile.TemporaryDirectory() as td:
                return self.execute_in_isolated_snapshot(
                    snapshot_dir=td,
                    entrypoint_script=fixture_entrypoint,
                    require_git_committed=require_git_committed,
                    require_source_integrity=require_source_integrity,
                    timeout=timeout,
                )

        if not authorized:
            # In Phase 27A/28F preflight verification mode, live confirmatory execution is strictly forbidden
            raise RuntimeError("Confirmatory execution is disabled in preflight verification mode.")

        # Guard against overwriting an already finalized study
        out_dir = Path(self.arm_config.get("output_dir", ""))
        if (out_dir / "manifest.json").exists():
            raise HistoricalArtifactOverwriteError(
                f"Target output directory {out_dir} already contains a completed study manifest. "
                "Confirmatory execution cannot overwrite finalized experimental evidence."
            )

        # Authorized execution inside isolated snapshot
        target_entrypoint = orchestrator_entrypoint or Path("artifacts/orchestrators/run_exp005_confirmatory.py")
        with tempfile.TemporaryDirectory() as td:
            return self.execute_in_isolated_snapshot(
                snapshot_dir=td,
                entrypoint_script=target_entrypoint,
                args=[
                    "--arm-key", self.arm_key,
                    "--arm-config", str(self.arm_config_path.resolve()),
                    "--protocol", str(self.protocol_path.resolve()),
                    "--repo-root", str(self.repo_root.resolve()),
                ],
                require_git_committed=require_git_committed,
                require_source_integrity=require_source_integrity,
                timeout=timeout,
            )
