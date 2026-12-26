"""Canonical serialization, hashing, and atomic bundle directory handling."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import Any


class EvidenceBundleError(Exception):
    """Base error for evidence-bundle export, verification, and reconstruction."""


class UnsafeBundlePath(EvidenceBundleError):
    """A bundle path would escape its root or is otherwise unsafe."""


def canonical_json_dumps(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )


def canonical_json_bytes(value: Any) -> bytes:
    return (canonical_json_dumps(value) + "\n").encode("utf-8")


def jsonl_bytes(records: Iterable[dict[str, Any]]) -> bytes:
    return b"".join(canonical_json_bytes(record) for record in records)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_bytes(canonical_json_dumps(value).encode("utf-8"))


def safe_relative_path(value: str) -> str:
    """Return a normalized relative POSIX path or raise."""
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise UnsafeBundlePath(f"unsafe bundle path: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise UnsafeBundlePath(f"unsafe bundle path: {value!r}")
    return str(path)


def resolve_bundle_path(root: Path, relative: str) -> Path:
    safe_relative_path(relative)
    candidate = (root / relative).resolve()
    root_resolved = root.resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise UnsafeBundlePath(f"bundle path escapes root: {relative!r}")
    return candidate


def write_atomic(path: Path, data: bytes) -> None:
    temp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    with temp.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def prepare_bundle_directory(target: Path, *, overwrite: bool) -> Path:
    """Create a staging directory next to the target; commit only after success."""
    target = Path(target)
    resolved = target.resolve()
    cwd = Path.cwd().resolve()
    if resolved == Path(resolved.anchor) or resolved == Path.home():
        raise UnsafeBundlePath("refusing to export over a filesystem root or home directory")
    if resolved == cwd or resolved in cwd.parents:
        raise UnsafeBundlePath("refusing to export over the working directory or its ancestor")
    if target.is_symlink():
        raise UnsafeBundlePath("refusing to export through a symbolic link")
    if target.exists():
        if not target.is_dir():
            raise EvidenceBundleError(f"output path is not a directory: {target}")
        if any(target.iterdir()) and not overwrite:
            raise FileExistsError(f"output directory is not empty: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f".{target.name}.tmp-", dir=target.parent))


def commit_bundle_directory(staging: Path, target: Path) -> None:
    target = Path(target)
    if not target.exists():
        os.replace(staging, target)
        return
    backup = target.with_name(f".{target.name}.old-{os.getpid()}")
    if backup.exists():
        shutil.rmtree(backup)
    os.replace(target, backup)
    try:
        os.replace(staging, target)
    except BaseException:
        os.replace(backup, target)
        raise
    shutil.rmtree(backup, ignore_errors=True)
