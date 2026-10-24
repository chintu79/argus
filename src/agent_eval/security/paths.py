"""Path traversal prevention and directory jail validation for ARGUS.

Ensures that all file operations, scenario loads, and artifact storage writes
remain strictly contained within configured parent directories and rejects
directory traversal tokens, symlink escapes, and null byte injections.
"""

from __future__ import annotations

import os
from pathlib import Path


class ArgusSecurityError(Exception):
    """Base exception for security, sandboxing, and operational integrity violations."""


class PathTraversalError(ArgusSecurityError, PermissionError):
    """Raised when an operation attempts to escape the designated base directory."""


class SafePathValidator:
    """Validates filesystem paths against directory containment jails."""

    @staticmethod
    def ensure_safe_path(
        target_path: Path | str,
        base_directory: Path | str,
        allow_symlinks: bool = False,
    ) -> Path:
        """Validate and resolve target_path ensuring it resides strictly within base_directory.

        Args:
            target_path: Relative or absolute path to be accessed or created.
            base_directory: Permitted root directory boundary.
            allow_symlinks: If False, rejects target paths that resolve through symlinks.

        Returns:
            Resolved, canonical Path guaranteed to reside inside base_directory.

        Raises:
            PathTraversalError: If target_path escapes base_directory or contains null bytes.
        """
        raw_str = str(target_path)
        if "\0" in raw_str:
            raise PathTraversalError(f"Path contains forbidden null byte: {raw_str!r}")

        base_res = Path(base_directory).resolve()
        try:
            target_res = (base_res / target_path).resolve() if not os.path.isabs(raw_str) else Path(raw_str).resolve()
        except Exception as exc:
            raise PathTraversalError(f"Failed to resolve path '{raw_str}': {exc}") from exc

        # Check containment
        try:
            if not target_res.is_relative_to(base_res):
                raise PathTraversalError(
                    f"Path traversal detected: target '{target_res}' is outside base directory '{base_res}'."
                )
        except ValueError as exc:
            raise PathTraversalError(
                f"Path traversal detected: target '{target_res}' is outside base directory '{base_res}'."
            ) from exc

        # Check symlink escape
        if not allow_symlinks:
            # If the original path was a symlink pointing outside
            p = Path(target_path)
            if p.is_symlink():
                symlink_target = p.resolve()
                if not symlink_target.is_relative_to(base_res):
                    raise PathTraversalError(
                        f"Symlink escape detected: symlink '{p}' points to '{symlink_target}' outside '{base_res}'."
                    )

        return target_res

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Sanitize a filename by removing path separators and directory traversal tokens."""
        if "\0" in filename:
            raise PathTraversalError("Filename contains forbidden null byte.")
        # Strip path separators
        clean = os.path.basename(filename.replace("\\", "/"))
        # Remove traversal sequences
        clean = clean.replace("..", "").strip()
        if not clean:
            raise PathTraversalError("Sanitized filename resulted in empty string.")
        return clean
