"""Diagnostic health check tool for ARGUS environment and artifacts."""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class DoctorCheck:
    """Diagnostic check result."""

    name: str
    status: str  # "OK", "WARN", "FAIL"
    message: str
    details: dict[str, Any] = field(default_factory=dict)


FROZEN_TASK_HASHES: dict[str, str] = {
    "data/tasks/search_tasks.json": "bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7",
    "data/tasks/holdout_tasks.json": "5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8",
}

REQUIRED_DEPENDENCIES: list[str] = [
    "click",
    "pydantic",
    "sqlalchemy",
    "yaml",
]

OPTIONAL_DEPENDENCIES: list[str] = [
    "pytest",
    "ruff",
    "matplotlib",
    "pandas",
    "numpy",
    "scipy",
]


def check_python_version() -> DoctorCheck:
    """Verify Python runtime is 3.11+."""
    major, minor = sys.version_info.major, sys.version_info.minor
    version_str = f"{major}.{minor}.{sys.version_info.micro}"
    if (major, minor) >= (3, 11):
        return DoctorCheck(
            name="Python Runtime",
            status="OK",
            message=f"Python {version_str} meets >= 3.11 requirement",
            details={"version": version_str, "executable": sys.executable},
        )
    return DoctorCheck(
        name="Python Runtime",
        status="FAIL",
        message=f"Python {version_str} is below required >= 3.11",
        details={"version": version_str, "executable": sys.executable},
    )


def check_dependencies() -> DoctorCheck:
    """Verify required Python packages are installed."""
    missing_required = []
    for pkg in REQUIRED_DEPENDENCIES:
        if importlib.util.find_spec(pkg) is None:
            missing_required.append(pkg)

    missing_optional = []
    for pkg in OPTIONAL_DEPENDENCIES:
        if importlib.util.find_spec(pkg) is None:
            missing_optional.append(pkg)

    if missing_required:
        return DoctorCheck(
            name="Dependencies",
            status="FAIL",
            message=f"Missing required packages: {', '.join(missing_required)}",
            details={
                "missing_required": missing_required,
                "missing_optional": missing_optional,
            },
        )

    if missing_optional:
        return DoctorCheck(
            name="Dependencies",
            status="WARN",
            message=f"All required present, but missing optional: {', '.join(missing_optional)}",
            details={"missing_optional": missing_optional},
        )

    return DoctorCheck(
        name="Dependencies",
        status="OK",
        message="All required and optional packages installed",
        details={"checked": REQUIRED_DEPENDENCIES + OPTIONAL_DEPENDENCIES},
    )


def check_database(
    db_path: Path | str = "data/instance/database.sqlite",
) -> DoctorCheck:
    """Verify SQLite database schema and connectivity."""
    db_file = Path(db_path)
    if not db_file.exists():
        return DoctorCheck(
            name="Database Persistence",
            status="WARN",
            message=f"Database file not found at {db_file} (Run 'argus db init' to create)",
            details={"path": str(db_file), "exists": False},
        )

    try:
        import sqlite3

        conn = sqlite3.connect(str(db_file))
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = [
            row[0] for row in cursor.fetchall() if not row[0].startswith("sqlite_")
        ]
        conn.close()

        expected_tables = {
            "experiments",
            "trajectories",
            "states",
            "invariants",
            "failure_candidates",
        }
        present = expected_tables.intersection(set(tables))

        if not present:
            return DoctorCheck(
                name="Database Persistence",
                status="WARN",
                message=f"Database exists at {db_file} but tables are uninitialized",
                details={"tables": tables},
            )

        return DoctorCheck(
            name="Database Persistence",
            status="OK",
            message=f"Database active at {db_file} with {len(tables)} tables registered",
            details={"table_count": len(tables), "tables": sorted(tables)},
        )
    except Exception as e:
        return DoctorCheck(
            name="Database Persistence",
            status="FAIL",
            message=f"Database error: {e}",
            details={"error": str(e)},
        )


def check_task_catalog_integrity(base_dir: Path | str = ".") -> DoctorCheck:
    """Verify frozen task catalog files exist and cryptographic hashes match."""
    root = Path(base_dir)
    mismatches = []
    missing = []
    verified = []

    for rel_path, expected_hash in FROZEN_TASK_HASHES.items():
        file_path = root / rel_path
        if not file_path.exists():
            missing.append(rel_path)
            continue

        try:
            h = hashlib.sha256(file_path.read_bytes()).hexdigest()
            if h != expected_hash:
                mismatches.append(
                    {"path": rel_path, "expected": expected_hash, "computed": h}
                )
            else:
                verified.append(rel_path)
        except Exception as e:
            mismatches.append({"path": rel_path, "error": str(e)})

    if missing:
        return DoctorCheck(
            name="Task Catalog Integrity",
            status="WARN",
            message=(
                f"Optional research task datasets not found in current directory: {', '.join(missing)}"
            ),
            details={"missing": missing, "verified": verified},
        )

    if mismatches:
        return DoctorCheck(
            name="Task Catalog Integrity",
            status="FAIL",
            message="Task catalog SHA-256 hash mismatch detected! Protocol frozen state altered.",
            details={"mismatches": mismatches, "verified": verified},
        )

    return DoctorCheck(
        name="Task Catalog Integrity",
        status="OK",
        message=f"All {len(verified)} task datasets match frozen SHA-256 signatures",
        details={"verified": verified},
    )


def check_git_status() -> DoctorCheck:
    """Verify repository git status and revision tracking."""
    if not shutil.which("git"):
        return DoctorCheck(
            name="Git Repository",
            status="WARN",
            message="git binary not available in PATH",
        )

    try:
        rev = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True
        ).strip()
        status_out = subprocess.check_output(
            ["git", "status", "--porcelain"], stderr=subprocess.DEVNULL, text=True
        ).strip()

        dirty_files = [line.strip() for line in status_out.splitlines() if line.strip()]
        is_clean = len(dirty_files) == 0

        msg = f"Git commit {rev[:8]} ({'clean' if is_clean else f'{len(dirty_files)} modified files'})"
        return DoctorCheck(
            name="Git Repository",
            status="OK" if is_clean else "WARN",
            message=msg,
            details={"commit": rev, "clean": is_clean, "dirty_count": len(dirty_files)},
        )
    except Exception as e:
        return DoctorCheck(
            name="Git Repository",
            status="WARN",
            message=f"Git check skipped or non-git directory: {e}",
        )


def check_artifacts_directory(base_dir: Path | str = "artifacts") -> DoctorCheck:
    """Verify artifact storage directory exists and is writable."""
    art_dir = Path(base_dir)
    try:
        art_dir.mkdir(parents=True, exist_ok=True)
        demo_dir = art_dir / "demo"
        demo_dir.mkdir(parents=True, exist_ok=True)
        exp_dir = art_dir / "experiments"
        exp_dir.mkdir(parents=True, exist_ok=True)

        test_file = art_dir / ".write_test"
        test_file.write_text("ok")
        test_file.unlink()

        return DoctorCheck(
            name="Artifact Storage",
            status="OK",
            message=f"Artifact directory {art_dir} writable (demo & experiments ready)",
            details={"path": str(art_dir)},
        )
    except Exception as e:
        return DoctorCheck(
            name="Artifact Storage",
            status="FAIL",
            message=f"Cannot write to artifact directory {art_dir}: {e}",
            details={"error": str(e)},
        )


def run_all_doctor_checks(base_dir: Path | str = ".") -> list[DoctorCheck]:
    """Execute all diagnostic checks."""
    root = Path(base_dir)
    return [
        check_python_version(),
        check_dependencies(),
        check_database(root / "data/instance/database.sqlite"),
        check_task_catalog_integrity(root),
        check_git_status(),
        check_artifacts_directory(root / "artifacts"),
    ]


def format_doctor_report(checks: list[DoctorCheck]) -> str:
    """Format check results into a clean CLI table."""
    lines = []
    lines.append("=" * 72)
    lines.append("                       ARGUS SYSTEM DOCTOR")
    lines.append("=" * 72)

    has_fail = False
    for c in checks:
        if c.status == "OK":
            badge = "[  OK  ]"
        elif c.status == "WARN":
            badge = "[ WARN ]"
        else:
            badge = "[ FAIL ]"
            has_fail = True

        lines.append(f"  {badge}  {c.name:<25} {c.message}")

    lines.append("-" * 72)
    if has_fail:
        lines.append("  Result: FAIL — One or more critical environment checks failed.")
    else:
        lines.append(
            "  Result: PASS — Environment is operational and ready for evaluation."
        )
    lines.append("=" * 72)
    return "\n".join(lines)
