"""Export a durable adaptive-session record as a portable evidence bundle."""

from __future__ import annotations

import copy
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.provenance.collector import compute_canonical_hash

from .canonical import (
    EvidenceBundleError,
    canonical_json_bytes,
    commit_bundle_directory,
    jsonl_bytes,
    prepare_bundle_directory,
    sha256_bytes,
    sha256_json,
    write_atomic,
)
from .redaction import RedactionCollector
from .schema import (
    ARTIFACTS,
    BUNDLE_SCHEMA_VERSION,
    INTEGRITY_SCHEMA_VERSION,
    LIMITATIONS,
    REDACTION_POLICY_VERSION,
)


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def _candidate_identity(candidate: dict[str, Any]) -> str | None:
    value = candidate.get("candidate_id") or candidate.get("failure_id")
    return value if isinstance(value, str) and value else None


def _provider_usage(invocations: list[dict[str, Any]], resources_present: bool) -> dict[str, Any]:
    if not resources_present:
        return {
            "status": "ABSENT",
            "reason": "The source checkpoint contains no provider resource ledger; no usage is inferred.",
        }
    active = [row for row in invocations if row.get("phase") != "RELEASED"]
    unknown = sum(1 for row in active if row.get("total_provider_tokens") is None)
    known = sum(int(row.get("known_provider_tokens") or 0) for row in active)
    status = (
        "PARTIALLY_KNOWN"
        if unknown and known
        else "UNKNOWN"
        if unknown
        else "ACTUAL_REPORTED"
        if active
        else "NOT_APPLICABLE"
    )
    return {
        "status": status,
        "usage_status": status,
        "total_provider_tokens": None if unknown else known,
        "known_input_tokens": sum(int(row.get("input_tokens") or 0) for row in active),
        "known_output_tokens": sum(int(row.get("output_tokens") or 0) for row in active),
        "known_provider_tokens": known,
        "unknown_invocations": unknown,
        "charged_provider_tokens": sum(int(row.get("charge") or 0) for row in invocations),
        "reserved_provider_tokens": sum(
            int(row.get("charge") or 0)
            for row in invocations
            if row.get("phase") in {"ADMITTED", "DISPATCH_INTENT", "USAGE_RECORDED"}
        ),
        "invocation_count": len(invocations),
        "purpose_counts": {
            purpose: sum(1 for row in invocations if row.get("purpose") == purpose)
            for purpose in sorted({str(row.get("purpose")) for row in invocations})
        },
        "phase_counts": {
            phase: sum(1 for row in invocations if row.get("phase") == phase)
            for phase in sorted({str(row.get("phase")) for row in invocations})
        },
    }


def _usage_absent(reason: str) -> dict[str, Any]:
    return {"status": "ABSENT", "usage_status": "ABSENT", "reason": reason}


def _validation_counts(validations: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {
        "submitted": len(validations),
        "validated": 0,
        "reproduced": 0,
        "inconclusive": 0,
        "not_validated": 0,
        "failed": 0,
        "attempts": 0,
    }
    for record in validations:
        status = str(record.get("status") or "").upper()
        key = {
            "VALIDATED": "validated",
            "REPRODUCED": "reproduced",
            "INCONCLUSIVE": "inconclusive",
            "NOT_VALIDATED": "not_validated",
        }.get(status, "failed")
        counts[key] += 1
        counts["attempts"] += len(record.get("attempts") or ())
    return counts


def _historical(
    *,
    condition_manifest: dict[str, Any] | None,
    resources_present: bool,
    invocations_present: bool,
) -> dict[str, Any]:
    if condition_manifest is None:
        absent = ["condition_manifest"]
        if not resources_present:
            absent.append("provider_resource_ledger")
        return {
            "status": "MIXED_HISTORICAL" if invocations_present else "PRE_M6B2_SESSION",
            "absent": absent,
            "notes": [
                "No M6B-2 condition manifest was recorded by the source session.",
                "This bundle does not infer provider identity, model seed, configuration, or evidence transitions.",
            ],
        }
    absent = []
    if not resources_present:
        absent.append("provider_resource_ledger")
    return {
        "status": "CURRENT" if not absent else "PARTIAL_M6B2_RECORDS",
        "absent": absent,
        "notes": [] if not absent else [
            "A condition manifest exists but the provider resource ledger is absent."
        ],
    }


def _section_entry(
    name: str, path: str, records: list[dict[str, Any]] | None, *, status: str
) -> dict[str, Any]:
    if records is None:
        return {
            "artifact": path,
            "status": status,
            "record_count": 1 if status == "PRESENT" else 0,
        }
    return {
        "artifact": path,
        "status": status if records else "EMPTY",
        "record_count": len(records),
    }


def export_evidence_bundle(
    access: Any,
    session_id: str,
    output: str | Path,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Export one authorized session. The destination is replaced only on success."""
    session, events, checkpoints, tool_records = access.evidence_records(session_id)
    target = Path(output)
    staging = prepare_bundle_directory(target, overwrite=overwrite)
    collector = RedactionCollector()
    try:
        latest = checkpoints[-1] if checkpoints else None
        state = copy.deepcopy(latest.state_snapshot_json) if latest else {}
        budget = copy.deepcopy(latest.budget_snapshot_json) if latest else {}
        ledger = copy.deepcopy(latest.ledger_snapshot_json) if latest else {}
        selection = copy.deepcopy(latest.selection_snapshot_json) if latest else {}
        condition_manifest = state.get("experiment_manifest")
        recorded_fingerprint = state.get("manifest_fingerprint")
        resources = budget.get("resources")
        resources_present = isinstance(resources, dict)
        raw_invocations = (resources or {}).get("invocations")
        invocations = copy.deepcopy(raw_invocations) if isinstance(raw_invocations, list) else []
        raw_run_history = state.get("run_history")
        run_history = list(raw_run_history) if isinstance(raw_run_history, list) else []
        pending = state.get("pending_result")
        raw_candidates = state.get("candidates")
        candidates = [
            copy.deepcopy(candidate)
            for candidate in (raw_candidates if isinstance(raw_candidates, list) else [])
            if isinstance(candidate, dict)
        ]
        validations = [
            copy.deepcopy(candidate["validation"])
            for candidate in candidates
            if isinstance(candidate.get("validation"), dict)
        ]

        event_rows = []
        event_by_id: dict[str, Any] = {}
        for index, event in enumerate(events, 1):
            event_by_id[event.event_id] = event
            payload, paths = collector.redact("events/events.jsonl", index, event.payload_json)
            event_rows.append(
                {
                    "record_index": index,
                    "event_id": event.event_id,
                    "sequence": event.sequence,
                    "event_type": event.event_type,
                    "timestamp": _iso(event.timestamp),
                    "probe_id": event.probe_id,
                    "run_id": event.run_id,
                    "execution_id": event.execution_id,
                    "prev_digest": event.prev_digest,
                    "event_digest": event.event_digest,
                    "payload": payload,
                    "payload_sha256": sha256_json(payload),
                    "payload_redacted": bool(paths),
                    "redacted_paths": paths,
                }
            )

        probe_rows = []
        seen_runs: set[str] = set()
        for run in run_history:
            if not isinstance(run, dict):
                continue
            run_id = run.get("run_id")
            if isinstance(run_id, str) and run_id in seen_runs:
                continue
            if isinstance(run_id, str):
                seen_runs.add(run_id)
            index = len(probe_rows) + 1
            redacted, paths = collector.redact("probes/probes.jsonl", index, run)
            probe_rows.append(
                {
                    "record_index": index,
                    "probe_record_type": "EXECUTED",
                    **redacted,
                    "redacted_paths": paths,
                }
            )
        if isinstance(pending, dict):
            run_id = pending.get("run_id")
            if not (isinstance(run_id, str) and run_id in seen_runs):
                index = len(probe_rows) + 1
                redacted, paths = collector.redact("probes/probes.jsonl", index, pending)
                probe_rows.append(
                    {
                        "record_index": index,
                        "probe_record_type": "PENDING",
                        **redacted,
                        "redacted_paths": paths,
                    }
                )

        invocation_rows = []
        for index, row in enumerate(invocations, 1):
            redacted, paths = collector.redact("invocations/invocations.jsonl", index, row)
            invocation_rows.append(
                {"record_index": index, **redacted, "redacted_paths": paths}
            )

        tool_rows = []
        for index, record in enumerate(tool_records, 1):
            raw = {
                "record_id": record.record_id,
                "tenant_id": record.tenant_id,
                "run_id": record.run_id,
                "step_id": record.step_id,
                "tool_name": record.tool_name,
                "idempotency_key": record.idempotency_key,
                "execution_locus": record.execution_locus,
                "correlation_id": record.correlation_id,
                "status": record.status,
                "retry_count": record.retry_count,
                "request_fingerprint": record.request_fingerprint,
                "started_at": _iso(record.started_at),
                "completed_at": _iso(record.completed_at),
                "result": copy.deepcopy(record.result_json),
                "error_code": record.error_code,
                "error_message": record.error_message,
                "created_at": _iso(record.created_at),
                "updated_at": _iso(record.updated_at),
            }
            redacted, paths = collector.redact(
                "tool-executions/tool-executions.jsonl", index, raw
            )
            tool_rows.append(
                {"record_index": index, **redacted, "redacted_paths": paths}
            )

        candidate_rows = []
        for index, candidate in enumerate(candidates, 1):
            embedded_validation = candidate.pop("validation", None)
            if isinstance(embedded_validation, dict) and embedded_validation.get(
                "validation_id"
            ):
                candidate["validation_id"] = embedded_validation["validation_id"]
            if not candidate.get("candidate_id"):
                candidate["candidate_id"] = _candidate_identity(candidate)
            redacted, paths = collector.redact("candidates/candidates.jsonl", index, candidate)
            candidate_rows.append(
                {"record_index": index, **redacted, "redacted_paths": paths}
            )

        validation_rows = []
        for index, validation in enumerate(validations, 1):
            redacted, paths = collector.redact(
                "validations/validations.jsonl", index, validation
            )
            validation_rows.append(
                {"record_index": index, **redacted, "redacted_paths": paths}
            )

        checkpoint_rows = []
        for index, checkpoint in enumerate(checkpoints, 1):
            event = event_by_id.get(checkpoint.event_id)
            raw_state = checkpoint.state_snapshot_json or {}
            checkpoint_rows.append(
                {
                    "record_index": index,
                    "checkpoint_id": checkpoint.checkpoint_id,
                    "session_id": session.session_id,
                    "sequence": checkpoint.sequence,
                    "event_id": checkpoint.event_id,
                    "event_digest": event.event_digest if event else None,
                    "created_at": _iso(checkpoint.created_at),
                    "recorded_checkpoint_digest": checkpoint.checkpoint_digest,
                    "state_sequence": raw_state.get("sequence"),
                    "run_count": len(raw_state.get("run_history") or ()),
                    "candidate_count": len(raw_state.get("candidates") or ()),
                    "recorded_snapshot_sha256": sha256_json(
                        {
                            "state_snapshot": checkpoint.state_snapshot_json,
                            "budget_snapshot": checkpoint.budget_snapshot_json,
                            "ledger_snapshot": checkpoint.ledger_snapshot_json,
                            "selection_snapshot": checkpoint.selection_snapshot_json,
                        }
                    ),
                    "snapshot_retention": "REFERENCE_ONLY",
                }
            )

        if latest is not None:
            latest_raw = {
                "checkpoint_id": latest.checkpoint_id,
                "session_id": session.session_id,
                "sequence": latest.sequence,
                "event_id": latest.event_id,
                "event_digest": event_by_id[latest.event_id].event_digest
                if latest.event_id in event_by_id
                else None,
                "created_at": _iso(latest.created_at),
                "recorded_checkpoint_digest": latest.checkpoint_digest,
                "state_snapshot": state,
                "budget_snapshot": budget,
                "ledger_snapshot": ledger,
                "selection_snapshot": selection,
            }
            latest_redacted, latest_paths = collector.redact(
                "checkpoints/latest.json", 1, latest_raw
            )
            latest_redacted["snapshot_retention"] = "LATEST_FULL"
            latest_redacted["checkpoint_digest_recomputable"] = not latest_paths
            latest_redacted["redacted_paths"] = latest_paths
        else:
            latest_redacted = {
                "snapshot_retention": "ABSENT",
                "reason": "The source session has no checkpoint snapshots.",
            }

        conditions_present = isinstance(condition_manifest, dict)
        if conditions_present:
            conditions_redacted, condition_paths = collector.redact(
                "conditions/experiment-manifest.json", 1, condition_manifest
            )
            condition_row: dict[str, Any] = {
                "record_index": 1,
                "status": "PRESENT",
                "manifest": conditions_redacted,
                "recorded_fingerprint": recorded_fingerprint,
                "fingerprint_recomputable": not condition_paths,
                "provider_authenticated": bool(
                    condition_manifest.get("provider_authenticated", False)
                ),
                "redacted_paths": condition_paths,
            }
        else:
            condition_row = {
                "record_index": 1,
                "status": "ABSENT",
                "reason": (
                    "The source checkpoint recorded no M6B-2 condition manifest; "
                    "this bundle does not infer one."
                ),
                "recorded_fingerprint": None,
                "fingerprint_recomputable": False,
                "provider_authenticated": False,
                "redacted_paths": [],
            }

        summary_raw = {
            "schema_version": BUNDLE_SCHEMA_VERSION,
            "experiment": {
                "experiment_id": session.session_id,
                "session_id": session.session_id,
                "tenant_id": session.tenant_id,
                "registry_id": session.registry_id,
                "registry_hash": session.registry_hash,
                "config_fingerprint": session.config_fingerprint,
                "session_schema_version": session.schema_version,
                "strategy": session.strategy,
                "seed": session.seed,
                "status": session.status,
                "created_at": _iso(session.created_at),
                "started_at": _iso(session.started_at),
                "completed_at": _iso(session.completed_at),
            },
            "condition_manifest": {
                "status": "PRESENT" if conditions_present else "ABSENT",
                "version": condition_manifest.get("version")
                if conditions_present
                else None,
                "fingerprint": recorded_fingerprint,
                "fingerprint_recomputable": condition_row["fingerprint_recomputable"],
                "provider_authenticated": condition_row["provider_authenticated"],
            },
            "counters": {
                "probes_executed": len(run_history),
                "probes_selected": len(selection.get("selection_log") or ()),
                "candidates_detected": len(candidates),
                "validations_recorded": len(validations),
                "provider_invocations": len(invocations),
                "tool_executions": len(tool_records),
                "events": len(events),
                "checkpoints": len(checkpoints),
            },
            "budget": {
                "unit": budget.get("budget_unit")
                or (
                    "SIMULATED_TOOL_COST_UNITS"
                    if conditions_present
                    else "LEGACY_UNSPECIFIED"
                ),
                "source": "LATEST_CHECKPOINT" if latest else "SESSION_COLUMNS",
                "total": budget.get("total_tokens", session.total_budget),
                "consumed": budget.get("consumed_tokens", session.consumed_budget),
                "reserved": budget.get("reserved_tokens", session.reserved_budget),
                "remaining": budget.get("remaining_tokens", session.remaining_budget),
                "overspend": budget.get("overspend_tokens", 0),
                "provider_resource_ledger_present": resources_present,
            },
            "provider_usage": _provider_usage(invocations, resources_present)
            if resources_present
            else _usage_absent(
                "No provider resource ledger was recorded; usage is not inferred."
            ),
            "validation_summary": _validation_counts(validations),
            "evidence_classes_observed": sorted(
                {
                    str(run.get("evidence_class"))
                    for run in run_history
                    if isinstance(run, dict) and run.get("evidence_class")
                }
            ),
            "latest_event": {
                "sequence": events[-1].sequence,
                "event_id": events[-1].event_id,
                "event_digest": events[-1].event_digest,
            }
            if events
            else None,
            "latest_checkpoint": {
                "checkpoint_id": latest.checkpoint_id,
                "sequence": latest.sequence,
                "checkpoint_digest": latest.checkpoint_digest,
            }
            if latest
            else None,
            "historical_compatibility": _historical(
                condition_manifest=condition_manifest,
                resources_present=resources_present,
                invocations_present=bool(invocations),
            ),
        }
        summary_redacted, summary_paths = collector.redact(
            "summary.json", 1, summary_raw
        )
        summary = {**summary_redacted, "redacted_paths": summary_paths}

        redaction = collector.as_dict()
        sections = {
            "summary": _section_entry("summary", "summary.json", None, status="PRESENT"),
            "conditions": _section_entry(
                "conditions",
                "conditions/experiment-manifest.json",
                None,
                status="PRESENT" if conditions_present else "ABSENT",
            ),
            "probes": _section_entry("probes", "probes/probes.jsonl", probe_rows, status="PRESENT"),
            "invocations": _section_entry(
                "invocations",
                "invocations/invocations.jsonl",
                invocation_rows,
                status="ABSENT" if not resources_present else "PRESENT",
            ),
            "tool_executions": _section_entry(
                "tool_executions",
                "tool-executions/tool-executions.jsonl",
                tool_rows,
                status="PRESENT",
            ),
            "candidates": _section_entry(
                "candidates", "candidates/candidates.jsonl", candidate_rows, status="PRESENT"
            ),
            "validations": _section_entry(
                "validations",
                "validations/validations.jsonl",
                validation_rows,
                status="PRESENT",
            ),
            "events": _section_entry("events", "events/events.jsonl", event_rows, status="PRESENT"),
            "checkpoints": _section_entry(
                "checkpoints", "checkpoints/checkpoints.jsonl", checkpoint_rows, status="PRESENT"
            ),
            "latest_checkpoint": _section_entry(
                "latest_checkpoint",
                "checkpoints/latest.json",
                None,
                status="PRESENT" if latest is not None else "ABSENT",
            ),
        }
        exported_at = datetime.now(UTC).isoformat()
        export_id = "bundle_" + compute_canonical_hash(
            {
                "session_id": session.session_id,
                "schema_version": BUNDLE_SCHEMA_VERSION,
                "exported_at": exported_at,
            }
        )[:16]
        identity = {
            "experiment_id": session.session_id,
            "session_id": session.session_id,
            "registry_hash": session.registry_hash,
            "config_fingerprint": session.config_fingerprint,
        }
        manifest = {
            "schema_version": BUNDLE_SCHEMA_VERSION,
            "field_documentation": "docs/m6b3-evidence-bundle-schema.md",
            "export_metadata": {
                "export_id": export_id,
                "exported_at": exported_at,
                "exporter": "argus evidence export/1",
                "source": "ARGUS_SESSION_DATABASE",
            },
            "experiment": summary["experiment"],
            "condition_manifest": summary["condition_manifest"],
            "historical_compatibility": summary["historical_compatibility"],
            "sections": sections,
            "counts": summary["counters"],
            "redaction": {
                "policy_version": REDACTION_POLICY_VERSION,
                "total_redactions": len(collector.entries),
            },
            "limitations": list(LIMITATIONS),
        }

        payloads: dict[str, bytes] = {
            "manifest.json": canonical_json_bytes(manifest),
            "summary.json": canonical_json_bytes(summary),
            "conditions/experiment-manifest.json": canonical_json_bytes(condition_row),
            "probes/probes.jsonl": jsonl_bytes(probe_rows),
            "invocations/invocations.jsonl": jsonl_bytes(invocation_rows),
            "tool-executions/tool-executions.jsonl": jsonl_bytes(tool_rows),
            "candidates/candidates.jsonl": jsonl_bytes(candidate_rows),
            "validations/validations.jsonl": jsonl_bytes(validation_rows),
            "events/events.jsonl": jsonl_bytes(event_rows),
            "checkpoints/checkpoints.jsonl": jsonl_bytes(checkpoint_rows),
            "checkpoints/latest.json": canonical_json_bytes(latest_redacted),
            "redaction.json": canonical_json_bytes(redaction),
        }
        artifact_records = []
        for name, path, fmt in ARTIFACTS:
            data = payloads[path]
            artifact_records.append(
                {
                    "section": name,
                    "path": path,
                    "format": fmt,
                    "bytes": len(data),
                    "sha256": sha256_bytes(data),
                    "record_count": len(payloads[path].splitlines()) if fmt == "jsonl" else 1,
                }
            )
        manifest_sha256 = sha256_json(manifest)
        artifact_records.append(
            {
                "section": "manifest",
                "path": "manifest.json",
                "format": "json",
                "bytes": len(payloads["manifest.json"]),
                "sha256": sha256_bytes(payloads["manifest.json"]),
                "record_count": 1,
            }
        )
        artifact_records.sort(key=lambda item: item["path"])
        bundle_digest = sha256_json(
            {
                "schema_version": BUNDLE_SCHEMA_VERSION,
                "experiment_identity": identity,
                "manifest_sha256": manifest_sha256,
                "artifacts": artifact_records,
            }
        )
        integrity = {
            "schema_version": INTEGRITY_SCHEMA_VERSION,
            "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
            "experiment_identity": identity,
            "manifest_sha256": manifest_sha256,
            "artifacts": artifact_records,
            "bundle_digest": bundle_digest,
        }

        for path, data in payloads.items():
            destination = staging / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(destination, data)
        write_atomic(staging / "integrity.json", canonical_json_bytes(integrity))
        commit_bundle_directory(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return {
        "bundle_path": str(target),
        "experiment_id": session.session_id,
        "bundle_digest": bundle_digest,
        "sections": {name: entry["record_count"] for name, entry in sections.items()},
        "redactions": len(collector.entries),
    }


__all__ = ["EvidenceBundleError", "export_evidence_bundle"]
