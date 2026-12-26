"""Offline reconstruction from a verified evidence bundle only.

Reconstruction never opens the source database, contacts a provider or network,
re-executes a probe, or recomputes a historical observation.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .canonical import resolve_bundle_path
from .schema import RECONSTRUCTION_SCHEMA_VERSION
from .verify import BundleVerificationError, verify_evidence_bundle


def _load_json(root: Path, relative: str) -> Any:
    return json.loads(resolve_bundle_path(root, relative).read_text(encoding="utf-8"))


def _load_jsonl(root: Path, relative: str) -> list[dict[str, Any]]:
    path = resolve_bundle_path(root, relative)
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def reconstruct_evidence_bundle(
    path: str | Path, *, require_valid: bool = True
) -> dict[str, Any]:
    root = Path(path)
    verification = verify_evidence_bundle(root)
    if require_valid and not verification["valid"]:
        raise BundleVerificationError(verification)
    summary = _load_json(root, "summary.json")
    conditions = _load_json(root, "conditions/experiment-manifest.json")
    probes = _load_jsonl(root, "probes/probes.jsonl")
    invocations = _load_jsonl(root, "invocations/invocations.jsonl")
    tool_records = _load_jsonl(root, "tool-executions/tool-executions.jsonl")
    candidates = _load_jsonl(root, "candidates/candidates.jsonl")
    validations = _load_jsonl(root, "validations/validations.jsonl")
    events = _load_jsonl(root, "events/events.jsonl")
    checkpoints = _load_jsonl(root, "checkpoints/checkpoints.jsonl")
    latest = _load_json(root, "checkpoints/latest.json")
    redaction = _load_json(root, "redaction.json")
    manifest = _load_json(root, "manifest.json")

    absent = []
    if conditions.get("status") == "ABSENT":
        absent.append(
            {
                "section": "condition_manifest",
                "status": "ABSENT",
                "reason": conditions.get("reason"),
            }
        )
    if summary.get("provider_usage", {}).get("status") == "ABSENT":
        absent.append(
            {
                "section": "provider_invocations",
                "status": "ABSENT",
                "reason": summary["provider_usage"].get("reason"),
            }
        )
    if not tool_records:
        absent.append(
            {
                "section": "tool_execution_records",
                "status": "EMPTY",
                "reason": "No tool execution records were exported for this session.",
            }
        )
    if not validations:
        absent.append(
            {
                "section": "validation_records",
                "status": "EMPTY",
                "reason": "No validation records were exported for this session.",
            }
        )
    if latest.get("snapshot_retention") == "ABSENT":
        absent.append(
            {
                "section": "latest_checkpoint_snapshot",
                "status": "ABSENT",
                "reason": latest.get("reason"),
            }
        )
    partial_events = sum(1 for event in events if event.get("payload_redacted"))
    if partial_events or latest.get("redacted_paths"):
        absent.append(
            {
                "section": "redacted_values",
                "status": "PARTIAL_REDACTION",
                "reason": (
                    f"{partial_events} event payload(s) and the latest checkpoint may contain "
                    "redacted values; original digests are recorded but the removed values are not "
                    "reconstructable from this bundle."
                ),
            }
        )
    absent.append(
        {
            "section": "provider_authenticity",
            "status": "NOT_ESTABLISHED",
            "reason": verification["checks"]["provider_authenticity"]["statement"],
        }
    )

    return {
        "schema_version": RECONSTRUCTION_SCHEMA_VERSION,
        "source_bundle": {
            "path": str(root.resolve()),
            "schema_version": manifest.get("schema_version"),
            "experiment_id": (manifest.get("experiment") or {}).get("experiment_id"),
            "bundle_digest": verification.get("bundle_digest"),
            "verified": verification["valid"],
            "export_metadata": manifest.get("export_metadata"),
        },
        "mode": "OFFLINE_BUNDLE_ONLY",
        "external_lookups": False,
        "database_access": False,
        "network_access": False,
        "replayed_observations": False,
        "verification": {
            "valid": verification["valid"],
            "bundle_digest": verification.get("bundle_digest"),
            "checks": {
                name: value.get("status")
                for name, value in verification.get("checks", {}).items()
                if isinstance(value, dict)
            },
            "errors": verification.get("errors", []),
            "warnings": verification.get("warnings", []),
        },
        "experiment": summary.get("experiment"),
        "conditions": conditions,
        "historical_compatibility": manifest.get("historical_compatibility"),
        "budget": summary.get("budget"),
        "provider_usage": summary.get("provider_usage"),
        "probe_executions": probes,
        "provider_invocations": invocations,
        "tool_executions": tool_records,
        "candidates": candidates,
        "validations": validations,
        "events": events,
        "checkpoints": {"references": checkpoints, "latest": latest},
        "redaction": {
            "policy_version": redaction.get("schema_version"),
            "total_redactions": redaction.get("total_redactions"),
            "by_reason": redaction.get("by_reason"),
        },
        "absent_data": absent,
        "limitations": manifest.get("limitations", []),
    }


__all__ = ["reconstruct_evidence_bundle"]
