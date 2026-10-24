"""Artifact cryptographic verification and corrupted ledger detection for ARGUS."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ArtifactIntegrityError(Exception):
    """Raised when an artifact ledger or record fails cryptographic or mathematical integrity checks."""


@dataclass
class IntegrityReport:
    """Summary report of artifact and ledger verification."""

    files_checked: int = 0
    valid_files: int = 0
    corrupted_files: int = 0
    is_valid: bool = True
    errors: list[str] = field(default_factory=list)
    hashes: dict[str, str] = field(default_factory=dict)
    run_reports: list[dict[str, Any]] = field(default_factory=list)


class ArtifactIntegrityVerifier:
    """Verifies cryptographic hashes, sequential consistency, and ledger invariants."""

    def __init__(self, artifact_dir: Path | str | None = None) -> None:
        self.artifact_dir = Path(artifact_dir) if artifact_dir else None

    @staticmethod
    def compute_sha256(filepath: Path | str) -> str:
        """Compute the SHA-256 hex digest of a file."""
        p = Path(filepath)
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(f"File not found for hash computation: {filepath}")
        hasher = hashlib.sha256()
        with open(p, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    def verify_directory(self, expected_hashes: dict[str, str] | None = None) -> IntegrityReport:
        """Verify all files and run ledgers in the configured artifact directory."""
        if not self.artifact_dir or not self.artifact_dir.is_dir():
            return IntegrityReport(
                files_checked=0,
                valid_files=0,
                corrupted_files=0,
                is_valid=False,
                errors=[f"Artifact directory does not exist or is not a directory: {self.artifact_dir}"],
            )

        report = IntegrityReport()
        expected = expected_hashes or {}

        for file_path in sorted(self.artifact_dir.rglob("*")):
            if not file_path.is_file():
                continue
            report.files_checked += 1
            rel_str = str(file_path.relative_to(self.artifact_dir))

            try:
                digest = self.compute_sha256(file_path)
                report.hashes[rel_str] = digest
                if rel_str in expected and expected[rel_str] != digest:
                    report.corrupted_files += 1
                    report.is_valid = False
                    report.errors.append(
                        f"Hash mismatch for {rel_str}: expected {expected[rel_str]}, got {digest}"
                    )
                    continue

                if file_path.suffix == ".json":
                    with open(file_path, "r", encoding="utf-8") as f:
                        json.load(f)
                elif file_path.suffix == ".jsonl":
                    with open(file_path, "r", encoding="utf-8") as f:
                        for line_idx, line in enumerate(f, 1):
                            if line.strip():
                                json.loads(line.strip())

                report.valid_files += 1
            except Exception as e:
                report.corrupted_files += 1
                report.is_valid = False
                report.errors.append(f"Corrupted file {rel_str}: {e}")

        # Check run directories if actions.jsonl or budget_ledger.json present
        candidate_dirs = [self.artifact_dir] + [p for p in self.artifact_dir.rglob("*") if p.is_dir()]
        for cdir in candidate_dirs:
            if (cdir / "actions.jsonl").exists() or (cdir / "budget_ledger.json").exists():
                run_res = self.verify_run_integrity(cdir)
                report.run_reports.append(run_res)
                if not run_res["is_valid"]:
                    report.is_valid = False
                    for err in run_res["errors"]:
                        report.errors.append(f"Run {cdir.name}: {err}")

        return report

    @classmethod
    def verify_run_integrity(cls, run_dir: Path | str) -> dict[str, Any]:
        """Perform comprehensive integrity verification on a single run directory.

        Checks:
        1. actions.jsonl line-by-line JSON validity and step sequence integrity.
        2. budget_ledger.json arithmetic and budget limit invariants.
        3. branch_lineage.json node/edge graph consistency.
        4. Cryptographic SHA-256 manifest of all present files.
        """
        p = Path(run_dir)
        errors: list[str] = []
        hashes: dict[str, str] = {}
        checks: dict[str, bool] = {
            "directory_exists": p.is_dir(),
            "actions_valid": True,
            "ledger_consistent": True,
            "lineage_valid": True,
        }

        if not p.is_dir():
            return {
                "is_valid": False,
                "errors": [f"Run directory does not exist: {p}"],
                "hashes": {},
                "checks": checks,
            }

        # 1. actions.jsonl verification
        actions_file = p / "actions.jsonl"
        action_count = 0
        total_action_tokens = 0
        if actions_file.exists():
            hashes["actions.jsonl"] = cls.compute_sha256(actions_file)
            last_step = -1
            with open(actions_file, "r", encoding="utf-8") as f:
                for line_num, line in enumerate(f, 1):
                    line_str = line.strip()
                    if not line_str:
                        continue
                    try:
                        record = json.loads(line_str)
                    except json.JSONDecodeError as exc:
                        errors.append(f"actions.jsonl line {line_num} corrupted JSON: {exc}")
                        checks["actions_valid"] = False
                        continue

                    action_count += 1
                    step = record.get("step") if "step" in record else record.get("step_number")
                    if step is not None and isinstance(step, int):
                        if last_step != -1 and step < last_step:
                            errors.append(f"actions.jsonl non-sequential step {step} following step {last_step}")
                            checks["actions_valid"] = False
                        last_step = step

                    cost = record.get("tokens_consumed") or record.get("cost") or record.get("token_cost") or 0
                    if isinstance(cost, (int, float)):
                        total_action_tokens += int(cost)
        else:
            checks["actions_valid"] = False
            errors.append("Missing required actions.jsonl artifact")

        # 2. budget_ledger.json verification
        ledger_file = p / "budget_ledger.json"
        if ledger_file.exists():
            hashes["budget_ledger.json"] = cls.compute_sha256(ledger_file)
            try:
                with open(ledger_file, "r", encoding="utf-8") as f:
                    ledger = json.load(f)

                # Check budget ledger mathematical invariants
                tokens_consumed = ledger.get("tokens_consumed") or ledger.get("total_tokens_used", 0)
                configured_budget = ledger.get("configured_budget") or ledger.get("budget", {}).get("total_tokens", 0)
                overspend = ledger.get("overspend", 0)

                expected_overspend = max(0, tokens_consumed - configured_budget)
                if configured_budget > 0 and overspend != expected_overspend:
                    errors.append(
                        f"budget_ledger.json overspend invariant mismatch: recorded {overspend}, "
                        f"expected {expected_overspend} (tokens_consumed={tokens_consumed}, budget={configured_budget})"
                    )
                    checks["ledger_consistent"] = False

            except json.JSONDecodeError as exc:
                errors.append(f"budget_ledger.json corrupted: {exc}")
                checks["ledger_consistent"] = False
        else:
            checks["ledger_consistent"] = False
            errors.append("Missing required budget_ledger.json artifact")

        # 3. branch_lineage.json verification
        lineage_file = p / "branch_lineage.json"
        if lineage_file.exists():
            hashes["branch_lineage.json"] = cls.compute_sha256(lineage_file)
            try:
                with open(lineage_file, "r", encoding="utf-8") as f:
                    lineage = json.load(f)

                nodes = lineage.get("nodes", [])
                edges = lineage.get("edges", [])
                node_set = set(nodes) if isinstance(nodes, list) else set()

                if isinstance(edges, list):
                    for edge in edges:
                        if isinstance(edge, (list, tuple)) and len(edge) >= 2:
                            src, dst = edge[0], edge[1]
                            if src not in node_set or dst not in node_set:
                                errors.append(f"branch_lineage edge ({src} -> {dst}) references non-existent node")
                                checks["lineage_valid"] = False

            except json.JSONDecodeError as exc:
                errors.append(f"branch_lineage.json corrupted: {exc}")
                checks["lineage_valid"] = False

        # Summary file if present
        for s_name in ("summary.json", "demo_summary.json"):
            s_file = p / s_name
            if s_file.exists():
                hashes[s_name] = cls.compute_sha256(s_file)

        is_valid = len(errors) == 0
        return {
            "run_dir": str(p),
            "is_valid": is_valid,
            "errors": errors,
            "hashes": hashes,
            "checks": checks,
            "verified_actions": action_count,
        }
