"""Provenance collection, canonical serialization, and secret redaction."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.provenance.models import ArtifactReference, ExperimentProvenance

logger = logging.getLogger(__name__)

SECRET_PATTERNS = [
    "*KEY*",
    "*SECRET*",
    "*TOKEN*",
    "*PASSWORD*",
    "*AUTH*",
    "*CREDENTIAL*",
    "*PRIVATE*",
]


def canonical_json_dumps(obj: Any) -> str:
    """Serialize object to canonical, deterministic JSON string.

    Uses sorted keys, no whitespace after delimiters, UTF-8 output.
    """
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def compute_canonical_hash(data: Any) -> str:
    """Compute SHA-256 hash of data using canonical JSON serialization."""
    canonical_bytes = canonical_json_dumps(data).encode("utf-8")
    return hashlib.sha256(canonical_bytes).hexdigest()


def compute_file_sha256(file_path: Path | str) -> str:
    """Compute SHA-256 hash of a file on disk."""
    p = Path(file_path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found for hashing: {p}")

    hasher = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def redact_sensitive_data(obj: Any) -> Any:
    """Recursively redact secrets and credentials from dictionaries and lists."""
    if isinstance(obj, dict):
        redacted = {}
        for k, v in obj.items():
            k_str = str(k).upper()
            if any(fnmatch.fnmatch(k_str, pat) for pat in SECRET_PATTERNS):
                redacted[k] = "[REDACTED]"
            else:
                redacted[k] = redact_sensitive_data(v)
        return redacted
    elif isinstance(obj, list):
        return [redact_sensitive_data(elem) for elem in obj]
    elif isinstance(obj, tuple):
        return tuple(redact_sensitive_data(elem) for elem in obj)
    return obj


def get_git_info(repo_dir: Path | str | None = None) -> tuple[str, bool]:
    """Retrieve current Git commit SHA and dirty-working-tree status."""
    cwd = str(repo_dir or Path.cwd())
    try:
        commit_res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        commit = commit_res.stdout.strip() if commit_res.returncode == 0 else "UNKNOWN_COMMIT"

        status_res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        is_dirty = bool(status_res.stdout.strip()) if status_res.returncode == 0 else False
        return commit, is_dirty
    except Exception as e:
        logger.debug("Failed checking git repository: %s", e)
        return "UNKNOWN_COMMIT", False


def compute_lockfile_hash(repo_dir: Path | str | None = None) -> str | None:
    """Compute hash of dependency lockfile (uv.lock, poetry.lock, or pyproject.toml)."""
    base = Path(repo_dir or Path.cwd())
    for lock_name in ("uv.lock", "poetry.lock", "requirements.txt", "pyproject.toml"):
        lock_path = base / lock_name
        if lock_path.is_file():
            return compute_file_sha256(lock_path)
    return None


def collect_experiment_provenance(
    experiment_id: str,
    config_dict: dict[str, Any] | None = None,
    experiment_dir: Path | str | None = None,
    run_id: str | None = None,
    agent_id: str = "unknown_agent",
    adapter_id: str = "unknown_adapter",
    model_name: str | None = None,
    inference_settings: dict[str, Any] | None = None,
    random_seeds: list[int] | None = None,
    isolation_backend: str = "SUBPROCESS",
    isolation_config: dict[str, Any] | None = None,
    started_at: str | None = None,
    completed_at: str | None = None,
    execution_status: str = "COMPLETED",
    tokens_consumed: int | None = None,
    monetary_cost_usd: float | None = None,
    artifact_paths: list[Path | str] | None = None,
    disclosures: list[str] | None = None,
    repo_dir: Path | str | None = None,
) -> ExperimentProvenance:
    """Collect complete, structured experiment provenance metadata."""
    git_rev, is_dirty = get_git_info(repo_dir)
    lock_hash = compute_lockfile_hash(repo_dir)

    cfg = config_dict or {}
    sanitized_config = redact_sensitive_data(cfg)
    config_hash = compute_canonical_hash(sanitized_config)

    sanitized_inference = redact_sensitive_data(inference_settings or {})
    start_ts = started_at or datetime.now(UTC).isoformat()

    artifact_refs: list[ArtifactReference] = []

    # If experiment_dir is provided and artifact_paths is None, discover artifacts automatically
    all_artifact_paths: list[Path | str] = list(artifact_paths or [])
    if experiment_dir:
        exp_path = Path(experiment_dir)
        if exp_path.is_dir() and not artifact_paths:
            for root, _, files in os.walk(exp_path):
                for f in sorted(files):
                    if f in ("provenance.json", ".DS_Store"):
                        continue
                    full_p = Path(root) / f
                    all_artifact_paths.append(full_p)

    for p in all_artifact_paths:
        path_obj = Path(p)
        if path_obj.is_file():
            h = compute_file_sha256(path_obj)
            sz = path_obj.stat().st_size
            rel_str = str(path_obj.relative_to(experiment_dir)) if experiment_dir and path_obj.is_relative_to(experiment_dir) else path_obj.name
            artifact_refs.append(
                ArtifactReference(
                    name=path_obj.name,
                    relative_path=rel_str,
                    sha256_hash=h,
                    size_bytes=sz,
                    mandatory=True,
                )
            )

    unavail = []
    if git_rev == "UNKNOWN_COMMIT":
        unavail.append("git_revision")
    if lock_hash is None:
        unavail.append("environment_lock_hash")
    if tokens_consumed is None:
        unavail.append("tokens_consumed")
    if monetary_cost_usd is None:
        unavail.append("monetary_cost_usd")

    completeness = "COMPLETE" if not unavail else "INCOMPLETE"

    return ExperimentProvenance(
        schema_version="2.0.0",
        experiment_id=experiment_id,
        run_id=run_id,
        git_revision=git_rev,
        is_git_dirty=is_dirty,
        config_hash=config_hash,
        agent_id=agent_id,
        adapter_id=adapter_id,
        model_name=model_name,
        inference_settings=sanitized_inference,
        random_seeds=random_seeds or [],
        environment_lock_hash=lock_hash,
        isolation_backend=isolation_backend,
        isolation_config=isolation_config or {},
        started_at=start_ts,
        completed_at=completed_at,
        execution_status=execution_status,
        tokens_consumed=tokens_consumed,
        monetary_cost_usd=monetary_cost_usd,
        artifacts=artifact_refs,
        provenance_completeness=completeness,
        unavailable_fields=unavail,
        disclosures=disclosures or [],
    )
