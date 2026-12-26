"""Offline verification of portable experiment evidence bundles.

Verification is deliberately layered: byte integrity, internal consistency,
provenance completeness, provider authenticity, and validation independence.
Only the first two determine ``valid``. The last three are reported separately
so a hash match is never presented as proof of provider truthfulness.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agent_eval.probes.persistence import (
    INITIAL_EVENT_DIGEST,
    compute_checkpoint_digest,
    compute_event_digest,
)
from agent_eval.provenance.collector import compute_canonical_hash
from agent_eval.security.redaction import SecretRedactor
from agent_eval.validation import (
    IndependenceEvidence,
    ValidationAttempt,
    ValidationMethod,
    ValidationOutcome,
    VerificationIndependence,
    advance_evidence_class,
)

from .canonical import (
    EvidenceBundleError,
    UnsafeBundlePath,
    resolve_bundle_path,
    sha256_bytes,
    sha256_json,
)
from .schema import (
    ARTIFACT_PATH,
    INTEGRITY_PATHS,
    INTEGRITY_SCHEMA_VERSION,
    REDACTION_POLICY_VERSION,
    SUPPORTED_BUNDLE_SCHEMA_VERSIONS,
    VERIFICATION_SCHEMA_VERSION,
)

_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_EVENT_ARTIFACT = "events/events.jsonl"
_EVIDENCE_CLASSES = {
    "MOCK",
    "SYNTHETIC_NON_EVIDENCE",
    "REAL_AGENT_CANDIDATE",
    "REAL_AGENT_VALIDATED",
    "REAL_AGENT_REPRODUCED",
    "INCONCLUSIVE",
}
_ATTEMPT_STATUSES = {"PENDING", "COMPLETED", "INCOMPLETE", "FAILED", "UNSUPPORTED"}
_TOOL_STATUSES = {"PENDING", "EXECUTING", "SUCCEEDED", "FAILED", "UNKNOWN_OUTCOME", "DENIED"}
_PROVIDER_PHASES = {
    "ADMITTED",
    "DISPATCH_INTENT",
    "USAGE_RECORDED",
    "SETTLED",
    "RELEASED",
}
_USAGE_STATUSES = {
    "ACTUAL_REPORTED",
    "PARTIALLY_KNOWN",
    "UNKNOWN",
    "NOT_APPLICABLE",
}
_REDACTION_REASONS = {
    "SENSITIVE_KEY",
    "SECRET_PATTERN",
    "PRIVATE_ENDPOINT",
    "ENDPOINT_USERINFO",
}


class BundleVerificationError(EvidenceBundleError):
    """Raised when reconstruction is requested for a bundle that failed verification."""

    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        super().__init__(
            "evidence bundle failed verification: "
            + "; ".join(error["code"] for error in report.get("errors", [])[:3])
        )


def _error(
    errors: list[dict[str, Any]], code: str, message: str, **context: Any
) -> None:
    errors.append({"code": code, "message": message, **context})


def _warning(
    warnings: list[dict[str, Any]], code: str, message: str, **context: Any
) -> None:
    warnings.append({"code": code, "message": message, **context})


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise TypeError(f"{path.name} line {number} is not a JSON object")
        records.append(value)
    return records


def _check_schema(
    manifest: dict[str, Any],
    integrity: dict[str, Any],
    errors: list[dict[str, Any]],
) -> None:
    version = manifest.get("schema_version")
    if version not in SUPPORTED_BUNDLE_SCHEMA_VERSIONS:
        _error(
            errors,
            "SCHEMA_UNSUPPORTED",
            f"unsupported bundle schema version: {version!r}",
        )
    if integrity.get("schema_version") != INTEGRITY_SCHEMA_VERSION:
        _error(
            errors,
            "SCHEMA_UNSUPPORTED",
            f"unsupported integrity schema version: {integrity.get('schema_version')!r}",
        )
    if integrity.get("bundle_schema_version") != version:
        _error(
            errors,
            "INTEGRITY_BINDING_MISMATCH",
            "integrity manifest schema version does not match manifest.json",
        )
    identity = integrity.get("experiment_identity") or {}
    experiment = manifest.get("experiment") or {}
    for key in ("experiment_id", "session_id", "registry_hash", "config_fingerprint"):
        if identity.get(key) != experiment.get(key):
            _error(
                errors,
                "INTEGRITY_BINDING_MISMATCH",
                f"experiment identity field {key!r} differs between manifest and integrity",
            )


def _check_integrity(
    root: Path,
    manifest: dict[str, Any],
    integrity: dict[str, Any],
    expected_digest: str | None,
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> dict[str, bytes]:
    payloads: dict[str, bytes] = {}
    declared = integrity.get("artifacts")
    if not isinstance(declared, list):
        _error(errors, "INTEGRITY_MALFORMED", "integrity.artifacts is not a list")
        return payloads
    paths = []
    for item in declared:
        if not isinstance(item, dict):
            _error(errors, "INTEGRITY_MALFORMED", "artifact declaration is not an object")
            continue
        relative = item.get("path")
        try:
            resolved = resolve_bundle_path(root, str(relative))
        except UnsafeBundlePath as exc:
            _error(errors, "UNSAFE_ARTIFACT_PATH", str(exc), path=relative)
            continue
        if relative in paths:
            _error(errors, "DUPLICATE_ARTIFACT_DECLARATION", "artifact declared twice", path=relative)
            continue
        paths.append(relative)
        if not resolved.is_file():
            _error(errors, "ARTIFACT_MISSING", "declared artifact is missing", path=relative)
            continue
        data = resolved.read_bytes()
        payloads[relative] = data
        if item.get("bytes") != len(data):
            _error(
                errors,
                "ARTIFACT_SIZE_MISMATCH",
                "artifact byte count differs from integrity manifest",
                path=relative,
            )
        if item.get("sha256") != sha256_bytes(data):
            _error(
                errors,
                "ARTIFACT_HASH_MISMATCH",
                "artifact SHA-256 differs from integrity manifest",
                path=relative,
            )
        fmt = item.get("format")
        try:
            actual_count = len(data.splitlines()) if fmt == "jsonl" else 1
        except Exception:
            actual_count = None
        if item.get("record_count") != actual_count:
            _error(
                errors,
                "ARTIFACT_RECORD_COUNT_MISMATCH",
                "artifact record count differs from integrity manifest",
                path=relative,
            )
    for path in INTEGRITY_PATHS:
        if path not in paths:
            _error(errors, "ARTIFACT_MISSING", "required artifact is not declared", path=path)
    declared_set = set(paths) | {"integrity.json"}
    for candidate in root.rglob("*"):
        if not candidate.is_file():
            continue
        relative = candidate.relative_to(root).as_posix()
        if relative not in declared_set:
            _warning(
                warnings,
                "UNDECLARED_ARTIFACT",
                "file is present but not covered by the integrity manifest",
                path=relative,
            )
    if integrity.get("manifest_sha256") != sha256_json(manifest):
        _error(
            errors,
            "MANIFEST_HASH_MISMATCH",
            "manifest.json does not match the hash bound by integrity.json",
        )
    artifact_records = sorted(
        (
            {
                "section": item.get("section"),
                "path": item.get("path"),
                "format": item.get("format"),
                "bytes": item.get("bytes"),
                "sha256": item.get("sha256"),
                "record_count": item.get("record_count"),
            }
            for item in declared
            if isinstance(item, dict)
        ),
        key=lambda item: str(item.get("path")),
    )
    recomputed = sha256_json(
        {
            "schema_version": manifest.get("schema_version"),
            "experiment_identity": integrity.get("experiment_identity"),
            "manifest_sha256": integrity.get("manifest_sha256"),
            "artifacts": artifact_records,
        }
    )
    if integrity.get("bundle_digest") != recomputed:
        _error(
            errors,
            "BUNDLE_DIGEST_MISMATCH",
            "recomputed bundle digest differs from integrity.json",
        )
    if expected_digest is not None:
        normalized = expected_digest.strip().lower().removeprefix("sha256:")
        if not _DIGEST_RE.match(normalized):
            _error(errors, "EXPECTED_DIGEST_INVALID", "expected digest is not a SHA-256 hex digest")
        elif normalized != integrity.get("bundle_digest"):
            _error(
                errors,
                "EXPECTED_DIGEST_MISMATCH",
                "bundle digest does not match the externally pinned digest",
            )
    return payloads


def _redaction_index(
    redaction: dict[str, Any], errors: list[dict[str, Any]]
) -> dict[tuple[str, int], list[dict[str, Any]]]:
    index: dict[tuple[str, int], list[dict[str, Any]]] = {}
    entries = redaction.get("entries")
    if not isinstance(entries, list):
        _error(errors, "REDACTION_LOG_INVALID", "redaction.entries is not a list")
        return index
    if redaction.get("schema_version") != REDACTION_POLICY_VERSION:
        _error(errors, "REDACTION_LOG_INVALID", "unsupported redaction policy version")
    counts: dict[str, int] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            _error(errors, "REDACTION_LOG_INVALID", "redaction entry is not an object")
            continue
        artifact = entry.get("artifact")
        record_index = entry.get("record_index")
        path = entry.get("path")
        reason = entry.get("reason")
        if not isinstance(artifact, str) or (
            artifact not in ARTIFACT_PATH.values()
            and artifact != "summary.json"
        ):
            _error(errors, "REDACTION_LOG_INVALID", "redaction entry names an unknown artifact", artifact=artifact)
            continue
        if not isinstance(record_index, int) or record_index < 1:
            _error(errors, "REDACTION_LOG_INVALID", "redaction entry has an invalid record index")
            continue
        if not isinstance(path, str) or not path.startswith("$"):
            _error(errors, "REDACTION_LOG_INVALID", "redaction entry has an invalid path")
            continue
        if reason not in _REDACTION_REASONS:
            _error(errors, "REDACTION_LOG_INVALID", "redaction entry has an unknown reason")
            continue
        index.setdefault((artifact, record_index), []).append(entry)
        counts[reason] = counts.get(reason, 0) + 1
    if redaction.get("total_redactions") != len(entries):
        _error(errors, "REDACTION_LOG_INVALID", "redaction total does not match entries")
    if redaction.get("by_reason") != counts:
        _error(errors, "REDACTION_LOG_INVALID", "redaction reason counts do not match entries")
    if SecretRedactor._redact_static(entries) != entries:
        _error(errors, "REDACTION_LOG_CONTAINS_SECRET", "redaction log contains a detectable secret")
    return index


def _check_redaction_record(
    index: dict[tuple[str, int], list[dict[str, Any]]],
    artifact: str,
    record: dict[str, Any],
    record_index: int,
    errors: list[dict[str, Any]],
) -> None:
    expected = {entry["path"] for entry in index.get((artifact, record_index), [])}
    recorded = {
        path
        for path in (record.get("redacted_paths") or ())
        if isinstance(path, str)
    }
    if expected != recorded:
        _error(
            errors,
            "REDACTION_ACCOUNTING_MISMATCH",
            "record redaction paths do not match redaction.json",
            artifact=artifact,
            record_index=record_index,
        )
    if "payload_redacted" in record and bool(record["payload_redacted"]) != bool(expected):
        _error(
            errors,
            "REDACTION_ACCOUNTING_MISMATCH",
            "payload_redacted flag does not match redaction.json",
            artifact=artifact,
            record_index=record_index,
        )


def _check_events(
    events: list[dict[str, Any]],
    session_id: str,
    redaction: dict[tuple[str, int], list[dict[str, Any]]],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], int]:
    by_sequence: dict[int, dict[str, Any]] = {}
    event_ids: set[str] = set()
    previous = INITIAL_EVENT_DIGEST
    partial = 0
    for index, event in enumerate(events, 1):
        sequence = event.get("sequence")
        if not isinstance(sequence, int) or isinstance(sequence, bool):
            _error(
                errors,
                "EVENT_SEQUENCE_INVALID",
                "event sequence is missing or not an integer",
                expected=index,
                actual=sequence,
            )
            continue
        if sequence != index or event.get("record_index") != index:
            _error(
                errors,
                "EVENT_SEQUENCE_INVALID",
                "event sequence is missing, duplicated, or reordered",
                expected=index,
                actual=sequence,
            )
        if sequence in by_sequence:
            _error(errors, "EVENT_DUPLICATE", "duplicate event sequence", sequence=sequence)
        by_sequence[sequence] = event
        event_id = event.get("event_id")
        if not isinstance(event_id, str) or event_id in event_ids:
            _error(errors, "EVENT_DUPLICATE", "event identity is missing or duplicated", sequence=sequence)
        event_ids.add(event_id) if isinstance(event_id, str) else None
        if event.get("prev_digest") != previous:
            _error(errors, "EVENT_CHAIN_BROKEN", "event prev_digest does not match the previous event", sequence=sequence)
        digest = event.get("event_digest")
        if not isinstance(digest, str) or not _DIGEST_RE.match(digest):
            _error(errors, "EVENT_DIGEST_INVALID", "event digest is not a SHA-256 hex digest", sequence=sequence)
        previous = digest if isinstance(digest, str) else previous
        payload = event.get("payload")
        if not isinstance(payload, dict):
            _error(errors, "EVENT_INVALID", "event payload is not an object", sequence=sequence)
            continue
        if event.get("payload_sha256") != sha256_json(payload):
            _error(errors, "EVENT_PAYLOAD_HASH_MISMATCH", "redacted payload hash mismatch", sequence=sequence)
        expected_entries = redaction.get((_EVENT_ARTIFACT, index), [])
        _check_redaction_record(redaction, _EVENT_ARTIFACT, event, index, errors)
        if expected_entries:
            partial += 1
            continue
        if not _DIGEST_RE.match(str(event.get("prev_digest") or "")):
            continue
        recomputed = compute_event_digest(
            prev_digest=str(event["prev_digest"]),
            session_id=session_id,
            sequence=int(sequence),
            event_type=str(event.get("event_type") or ""),
            payload=payload,
        )
        if digest != recomputed:
            _error(
                errors,
                "EVENT_DIGEST_MISMATCH",
                "event digest does not match the recorded payload",
                sequence=sequence,
            )
    if partial:
        _warning(
            warnings,
            "PARTIAL_REDACTION",
            "some event payloads were redacted; their original digests are recorded but cannot be recomputed from the portable copy",
            records=partial,
        )
    return by_sequence, partial


def _check_checkpoints(
    checkpoints: list[dict[str, Any]],
    latest: dict[str, Any],
    events_by_sequence: dict[int, dict[str, Any]],
    redaction: dict[tuple[str, int], list[dict[str, Any]]],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> int:
    partial = 0
    for index, checkpoint in enumerate(checkpoints, 1):
        sequence = checkpoint.get("sequence")
        if not isinstance(sequence, int) or isinstance(sequence, bool):
            _error(
                errors,
                "CHECKPOINT_SEQUENCE_INVALID",
                "checkpoint sequence is missing or not an integer",
                expected=index,
                actual=sequence,
            )
            continue
        if checkpoint.get("record_index") != index or sequence != index:
            _error(
                errors,
                "CHECKPOINT_SEQUENCE_INVALID",
                "checkpoint sequence is missing, duplicated, or reordered",
                expected=index,
                actual=sequence,
            )
        event = events_by_sequence.get(sequence)
        if event is None:
            _error(errors, "CHECKPOINT_EVENT_MISMATCH", "checkpoint references a missing event")
        elif (
            checkpoint.get("event_id") != event.get("event_id")
            or checkpoint.get("event_digest") != event.get("event_digest")
        ):
            _error(errors, "CHECKPOINT_EVENT_MISMATCH", "checkpoint event reference does not match the event ledger")
        digest = checkpoint.get("recorded_checkpoint_digest")
        if not isinstance(digest, str) or not _DIGEST_RE.match(digest):
            _error(errors, "CHECKPOINT_DIGEST_INVALID", "checkpoint digest is not a SHA-256 hex digest")
        if checkpoint.get("snapshot_retention") != "REFERENCE_ONLY":
            _error(errors, "CHECKPOINT_INVALID", "historical checkpoint snapshot retention is mislabeled")
    if not checkpoints:
        if latest.get("snapshot_retention") != "ABSENT":
            _error(errors, "CHECKPOINT_LATEST_MISMATCH", "latest checkpoint exists without checkpoint references")
        return partial
    last = checkpoints[-1]
    if latest.get("snapshot_retention") != "LATEST_FULL":
        _error(errors, "CHECKPOINT_LATEST_MISMATCH", "latest checkpoint snapshot is missing")
        return partial
    if (
        latest.get("sequence") != last.get("sequence")
        or latest.get("checkpoint_id") != last.get("checkpoint_id")
        or latest.get("recorded_checkpoint_digest") != last.get("recorded_checkpoint_digest")
    ):
        _error(errors, "CHECKPOINT_LATEST_MISMATCH", "latest checkpoint does not match the last checkpoint reference")
    state = latest.get("state_snapshot")
    budget = latest.get("budget_snapshot")
    ledger = latest.get("ledger_snapshot")
    selection = latest.get("selection_snapshot")
    if not all(isinstance(part, dict) for part in (state, budget, ledger, selection)):
        _error(errors, "CHECKPOINT_INVALID", "latest checkpoint snapshots are incomplete")
        return partial
    if not isinstance(state.get("sequence"), int) or state.get("sequence") < 0:
        _error(errors, "CHECKPOINT_INVALID", "latest checkpoint state sequence is invalid")
    elif int(latest.get("sequence") or 0) < state["sequence"]:
        _error(errors, "CHECKPOINT_INVALID", "checkpoint sequence precedes its own state snapshot")
    if state.get("sequence") != selection.get("sequence"):
        _error(errors, "CHECKPOINT_INVALID", "latest checkpoint selection and execution snapshots disagree")
    _check_redaction_record(redaction, "checkpoints/latest.json", latest, 1, errors)
    latest_entries = redaction.get(("checkpoints/latest.json", 1), [])
    if latest_entries:
        partial += 1
        if latest.get("checkpoint_digest_recomputable"):
            _error(errors, "CHECKPOINT_INVALID", "checkpoint digest claims recomputability after redaction")
    elif latest.get("checkpoint_digest_recomputable"):
        recomputed = compute_checkpoint_digest(
            session_id=str(latest.get("session_id") or ""),
            sequence=int(latest["sequence"]),
            event_id=str(latest.get("event_id") or ""),
            state_snapshot=state,
            budget_snapshot=budget,
            ledger_snapshot=ledger,
            selection_snapshot=selection,
        )
        if latest.get("recorded_checkpoint_digest") != recomputed:
            _error(errors, "CHECKPOINT_DIGEST_MISMATCH", "latest checkpoint digest does not match its snapshots")
    totals = (
        budget.get("total_tokens"),
        budget.get("consumed_tokens"),
        budget.get("reserved_tokens"),
    )
    if all(isinstance(value, int) and value >= 0 for value in totals):
        total, consumed, reserved = totals
        if budget.get("overspend_tokens") != max(0, consumed + reserved - total):
            _error(errors, "BUDGET_INCONSISTENT", "checkpoint overspend does not match its balances")
        if budget.get("remaining_tokens") != max(0, total - consumed - reserved):
            _error(errors, "BUDGET_INCONSISTENT", "checkpoint remaining balance is inconsistent")
        reservations = budget.get("reservations")
        if isinstance(reservations, dict):
            expected_reserved = sum(
                int(row.get("estimated_cost") or 0)
                for row in reservations.values()
                if isinstance(row, dict) and row.get("status") == "RESERVED"
            )
            if expected_reserved != reserved:
                _error(errors, "BUDGET_INCONSISTENT", "reserved balance does not match reservation history")
        breakdown = budget.get("category_breakdown")
        if isinstance(breakdown, dict) and sum(breakdown.values()) != consumed:
            _error(errors, "BUDGET_INCONSISTENT", "consumed balance does not match cost categories")
    else:
        _warning(warnings, "BUDGET_INCOMPLETE", "latest checkpoint does not contain complete token balances")
    if partial:
        _warning(
            warnings,
            "PARTIAL_REDACTION",
            "the latest checkpoint snapshot was redacted; its original digest cannot be recomputed",
        )
    return partial


def _check_probes(
    probes: list[dict[str, Any]],
    manifest_present: bool,
    errors: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    by_run: dict[str, dict[str, Any]] = {}
    for index, probe in enumerate(probes, 1):
        if probe.get("record_index") != index:
            _error(errors, "PROBE_SEQUENCE_INVALID", "probe record index is missing or reordered")
        run_id = probe.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            _error(errors, "PROBE_INVALID", "probe execution has no run_id", record_index=index)
            continue
        if run_id in by_run:
            _error(errors, "PROBE_DUPLICATE", "duplicate probe run_id", run_id=run_id)
        by_run[run_id] = probe
        if probe.get("probe_record_type") not in {"EXECUTED", "PENDING"}:
            _error(errors, "PROBE_INVALID", "probe record type is invalid", run_id=run_id)
        if not probe.get("probe_id") or not probe.get("status"):
            _error(errors, "PROBE_INVALID", "probe execution lacks identity or status", run_id=run_id)
        if (
            manifest_present
            and probe.get("probe_record_type") == "EXECUTED"
            and not probe.get("probe_content_hash")
        ):
            _error(errors, "PROBE_INVALID", "current-schema probe execution lacks content hash", run_id=run_id)
        evidence_class = str(probe.get("evidence_class") or "").upper()
        if evidence_class and evidence_class not in _EVIDENCE_CLASSES:
            _error(errors, "PROBE_INVALID", "probe execution has an unknown evidence class", run_id=run_id)
    return by_run


def _check_invocations(
    invocations: list[dict[str, Any]],
    session_id: str,
    known_runs: set[str],
    manifest_present: bool,
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> None:
    seen: set[str] = set()
    for index, row in enumerate(invocations, 1):
        if row.get("record_index") != index:
            _error(errors, "INVOCATION_INVALID", "invocation record index is missing or reordered")
        invocation_id = row.get("invocation_id")
        if not isinstance(invocation_id, str) or not invocation_id:
            _error(errors, "INVOCATION_INVALID", "invocation has no identity")
            continue
        if invocation_id in seen:
            _error(errors, "INVOCATION_DUPLICATE", "duplicate invocation identity", invocation_id=invocation_id)
        seen.add(invocation_id)
        if row.get("session_id") != session_id:
            _error(errors, "INVOCATION_INVALID", "invocation belongs to another session", invocation_id=invocation_id)
        if row.get("reservation_id") != f"provider:{invocation_id}":
            _error(errors, "INVOCATION_INVALID", "invocation reservation identity is inconsistent", invocation_id=invocation_id)
        if row.get("phase") not in _PROVIDER_PHASES:
            _error(errors, "INVOCATION_INVALID", "invocation phase is invalid", invocation_id=invocation_id)
        if row.get("usage_status") not in _USAGE_STATUSES:
            _error(errors, "INVOCATION_INVALID", "invocation usage status is invalid", invocation_id=invocation_id)
        charge = row.get("charge")
        if not isinstance(charge, int) or isinstance(charge, bool) or charge < 0:
            _error(errors, "INVOCATION_INVALID", "invocation charge is not a non-negative integer", invocation_id=invocation_id)
        total = row.get("total_provider_tokens")
        if row.get("phase") == "SETTLED" and isinstance(total, int) and isinstance(charge, int) and charge < total:
            _error(errors, "INVOCATION_INVALID", "settled invocation charge is below known usage", invocation_id=invocation_id)
        run_id = row.get("run_id")
        if isinstance(run_id, str) and run_id not in known_runs:
            _warning(warnings, "UNLINKED_INVOCATION", "invocation is not linked to an exported probe or validation", invocation_id=invocation_id, run_id=run_id)
        if manifest_present and not row.get("provider_configuration"):
            _warning(warnings, "PROVENANCE_INCOMPLETE", "provider invocation has no recorded configuration", invocation_id=invocation_id)


def _check_tool_records(
    records: list[dict[str, Any]],
    known_runs: set[str],
    redaction: dict[tuple[str, int], list[dict[str, Any]]],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> None:
    seen: set[str] = set()
    seen_keys: set[tuple[str, str, str, str]] = set()
    for index, record in enumerate(records, 1):
        artifact = "tool-executions/tool-executions.jsonl"
        if record.get("record_index") != index:
            _error(errors, "TOOL_RECORD_INVALID", "tool record index is missing or reordered")
        record_id = record.get("record_id")
        if not isinstance(record_id, str) or not record_id:
            _error(errors, "TOOL_RECORD_INVALID", "tool record has no identity")
            continue
        if record_id in seen:
            _error(errors, "TOOL_RECORD_DUPLICATE", "duplicate tool record identity", record_id=record_id)
        seen.add(record_id)
        dedupe_key = (
            str(record.get("run_id")),
            str(record.get("step_id")),
            str(record.get("tool_name")),
            str(record.get("idempotency_key")),
        )
        if dedupe_key in seen_keys:
            _error(errors, "TOOL_RECORD_DUPLICATE", "duplicate tool execution key", record_id=record_id)
        seen_keys.add(dedupe_key)
        if record.get("status") not in _TOOL_STATUSES:
            _error(errors, "TOOL_RECORD_INVALID", "tool record status is invalid", record_id=record_id)
        if not record.get("run_id") or not record.get("step_id") or not record.get("tool_name"):
            _error(errors, "TOOL_RECORD_INVALID", "tool record lacks execution identity", record_id=record_id)
        if isinstance(record.get("run_id"), str) and record["run_id"] not in known_runs:
            _warning(warnings, "UNLINKED_TOOL_RECORD", "tool record is not linked to an exported probe or validation", record_id=record_id)
        _check_redaction_record(redaction, artifact, record, index, errors)


def _check_candidates(
    candidates: list[dict[str, Any]],
    validations_by_id: dict[str, dict[str, Any]],
    known_runs: set[str],
    manifest_present: bool,
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for index, candidate in enumerate(candidates, 1):
        if candidate.get("record_index") != index:
            _error(errors, "CANDIDATE_INVALID", "candidate record index is missing or reordered")
        candidate_id = candidate.get("candidate_id")
        if not isinstance(candidate_id, str) or not candidate_id:
            _error(errors, "CANDIDATE_INVALID", "candidate has no identity")
            continue
        if candidate_id in by_id:
            _error(errors, "CANDIDATE_DUPLICATE", "duplicate candidate identity", candidate_id=candidate_id)
        by_id[candidate_id] = candidate
        metadata = candidate.get("metadata") or {}
        if not isinstance(metadata, dict):
            _error(errors, "CANDIDATE_INVALID", "candidate metadata is not an object", candidate_id=candidate_id)
            metadata = {}
        run_id = metadata.get("run_id") or candidate.get("run_id")
        if isinstance(run_id, str) and run_id not in known_runs:
            _warning(warnings, "CANDIDATE_RUN_MISSING", "candidate discovery run is not in probe history", candidate_id=candidate_id, run_id=run_id)
        if manifest_present and not (
            metadata.get("probe_id") and metadata.get("probe_content_hash")
        ):
            _warning(warnings, "PROVENANCE_INCOMPLETE", "candidate lacks full probe provenance", candidate_id=candidate_id)
        evidence_class = str(metadata.get("evidence_class") or "").upper()
        if evidence_class and evidence_class not in _EVIDENCE_CLASSES:
            _error(errors, "CANDIDATE_INVALID", "candidate has an unknown evidence class", candidate_id=candidate_id)
        validation_id = candidate.get("validation_id")
        if isinstance(validation_id, str) and validation_id not in validations_by_id:
            _error(errors, "CANDIDATE_LINK_BROKEN", "candidate references a missing validation", candidate_id=candidate_id)
    return by_id


def _parse_attempt(record: dict[str, Any]) -> ValidationAttempt:
    independence = None
    raw_independence = record.get("independence")
    if raw_independence is not None:
        if not isinstance(raw_independence, dict):
            raise ValueError("independence is not an object")
        independence = IndependenceEvidence(
            classification=VerificationIndependence(raw_independence["classification"]),
            evidence_basis=str(raw_independence["evidence_basis"]),
            evaluator_implementation=str(raw_independence["evaluator_implementation"]),
            evaluator_version=raw_independence.get("evaluator_version"),
            oracle_origin=str(raw_independence["oracle_origin"]),
            oracle_derivation=raw_independence.get("oracle_derivation"),
            ground_truth_source=str(raw_independence["ground_truth_source"]),
            determination=str(raw_independence["determination"]),
        )
    return ValidationAttempt(
        validation_id=str(record["validation_id"]),
        candidate_id=str(record["candidate_id"]),
        original_run_id=str(record["original_run_id"]),
        probe_id=str(record["probe_id"]),
        probe_version=str(record["probe_version"]),
        probe_content_hash=str(record["probe_content_hash"]),
        invariant_id=str(record["invariant_id"]),
        evidence_class=str(record["evidence_class"]),
        method=ValidationMethod(record["method"]),
        configuration=dict(record.get("configuration") or {}),
        verification_seed=record.get("verification_seed"),
        validator_id=str(record["validator_id"]),
        validator_version=str(record["validator_version"]),
        started_at=str(record["started_at"]),
        completed_at=str(record["completed_at"]),
        status=str(record["status"]),
        outcome=str(record["outcome"]),
        evidence_references=dict(record.get("evidence_references") or {}),
        attempts_to_reproduce=int(record.get("attempts_to_reproduce") or 0),
        configuration_modified=list(record.get("configuration_modified") or []),
        failure_reason=record.get("failure_reason"),
        independence=independence,
    )


def _check_validations(
    validations: list[dict[str, Any]],
    candidates_by_id: dict[str, dict[str, Any]],
    session_id: str,
    redaction: dict[tuple[str, int], list[dict[str, Any]]],
    errors: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    independent_attempts = 0
    completed_positive_independent = 0
    promotion_mismatches = 0
    for index, validation in enumerate(validations, 1):
        artifact = "validations/validations.jsonl"
        if validation.get("record_index") != index:
            _error(errors, "VALIDATION_INVALID", "validation record index is missing or reordered")
        validation_id = validation.get("validation_id")
        if not isinstance(validation_id, str) or not validation_id:
            _error(errors, "VALIDATION_INVALID", "validation has no identity")
            continue
        if validation_id in by_id:
            _error(errors, "VALIDATION_DUPLICATE", "duplicate validation identity", validation_id=validation_id)
        by_id[validation_id] = validation
        _check_redaction_record(redaction, artifact, validation, index, errors)
        candidate_id = validation.get("candidate_id")
        if not isinstance(candidate_id, str) or candidate_id not in candidates_by_id:
            _error(errors, "VALIDATION_LINK_BROKEN", "validation references a missing candidate", validation_id=validation_id)
        if validation.get("session_id") != session_id:
            _error(errors, "VALIDATION_INVALID", "validation belongs to another session", validation_id=validation_id)
        initial = str(validation.get("initial_evidence_class") or "").upper()
        after = str(validation.get("evidence_class_after") or "").upper()
        if initial not in _EVIDENCE_CLASSES or after not in _EVIDENCE_CLASSES:
            _error(errors, "VALIDATION_INVALID", "validation evidence class is unknown", validation_id=validation_id)
        attempts_raw = validation.get("attempts")
        if not isinstance(attempts_raw, list):
            _error(errors, "VALIDATION_INVALID", "validation attempts are not a list", validation_id=validation_id)
            continue
        attempts: list[ValidationAttempt] = []
        malformed = False
        for attempt in attempts_raw:
            if not isinstance(attempt, dict):
                _error(errors, "VALIDATION_INVALID", "validation attempt is not an object", validation_id=validation_id)
                malformed = True
                continue
            try:
                parsed = _parse_attempt(attempt)
                if parsed.method.value not in {method.value for method in ValidationMethod}:
                    raise ValueError("unknown method")
                if parsed.outcome not in {outcome.value for outcome in ValidationOutcome}:
                    raise ValueError("unknown outcome")
                if parsed.status not in _ATTEMPT_STATUSES:
                    raise ValueError("unknown status")
                if parsed.candidate_id != candidate_id:
                    raise ValueError("attempt candidate mismatch")
                attempts.append(parsed)
                if (
                    parsed.independence is not None
                    and parsed.independence.classification
                    == VerificationIndependence.INDEPENDENT
                ):
                    independent_attempts += 1
                    if (
                        parsed.status == "COMPLETED"
                        and parsed.outcome
                        in {
                            ValidationOutcome.REPRODUCED.value,
                            ValidationOutcome.ORACLE_AGREEMENT.value,
                            ValidationOutcome.REEVALUATED_MATCH.value,
                        }
                    ):
                        completed_positive_independent += 1
            except Exception as exc:
                _error(
                    errors,
                    "VALIDATION_INVALID",
                    f"validation attempt is malformed: {exc}",
                    validation_id=validation_id,
                )
                malformed = True
        if malformed:
            continue
        try:
            recomputed = advance_evidence_class(initial, attempts)
        except Exception as exc:
            _error(errors, "VALIDATION_INVALID", f"promotion rule could not be applied: {exc}", validation_id=validation_id)
            continue
        if recomputed != after:
            promotion_mismatches += 1
            _error(
                errors,
                "PROMOTION_RULE_MISMATCH",
                f"recorded evidence class {after} differs from F5.1 recomputation {recomputed}",
                validation_id=validation_id,
            )
    return by_id, {
        "validation_records": len(validations),
        "attempts": sum(len(record.get("attempts") or ()) for record in validations),
        "independent_attempts": independent_attempts,
        "completed_positive_independent_attempts": completed_positive_independent,
        "promotion_rules_recomputed": True,
        "promotion_mismatches": promotion_mismatches,
        "status": "RECORDS_VERIFIED" if validations else "NO_VALIDATION_RECORDS",
        "statement": (
            "Independence and promotion are recomputed from recorded attempt metadata under the "
            "existing F5.1 rules. This checks rule application, not whether the underlying "
            "observation is true or was independently obtained outside this bundle."
        ),
    }


def _check_conditions(
    conditions: dict[str, Any],
    identity: dict[str, Any],
    redaction: dict[tuple[str, int], list[dict[str, Any]]],
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> bool:
    artifact = "conditions/experiment-manifest.json"
    status = conditions.get("status")
    if status not in {"PRESENT", "ABSENT"}:
        _error(errors, "CONDITION_MANIFEST_INVALID", "condition wrapper status is invalid")
        return False
    _check_redaction_record(redaction, artifact, conditions, 1, errors)
    if status == "ABSENT":
        if conditions.get("manifest"):
            _error(errors, "CONDITION_MANIFEST_INVALID", "absent condition manifest still contains a manifest")
        return False
    manifest = conditions.get("manifest")
    if not isinstance(manifest, dict):
        _error(errors, "CONDITION_MANIFEST_INVALID", "condition manifest is not an object")
        return True
    if not isinstance(manifest.get("version"), str):
        _error(errors, "CONDITION_MANIFEST_INVALID", "condition manifest has no version")
    if manifest.get("provider_authenticated") is not False:
        _error(
            errors,
            "UNSUPPORTED_PROVIDER_AUTHENTICATION_CLAIM",
            "this schema does not support authenticated provider claims",
        )
    recorded = conditions.get("recorded_fingerprint")
    if recorded is not None and (
        not isinstance(recorded, str) or not _DIGEST_RE.match(recorded)
    ):
        _error(errors, "CONDITION_MANIFEST_INVALID", "recorded manifest fingerprint is not a SHA-256 digest")
    entries = redaction.get((artifact, 1), [])
    if conditions.get("fingerprint_recomputable") and entries:
        _error(errors, "CONDITION_MANIFEST_INVALID", "manifest claims recomputability after redaction")
    if not entries and recorded is not None:
        if compute_canonical_hash(manifest) != recorded:
            _error(errors, "CONDITION_FINGERPRINT_MISMATCH", "condition manifest does not match its recorded fingerprint")
    elif entries:
        _warning(
            warnings,
            "CONDITION_FINGERPRINT_NOT_RECOMPUTABLE",
            "condition manifest was redacted; its original fingerprint is recorded but not recomputable",
        )
    if manifest.get("registry_hash") not in {None, identity.get("registry_hash")}:
        _error(errors, "CONDITION_MANIFEST_INVALID", "condition manifest registry hash differs from the session identity")
    adapter = manifest.get("adapter") or {}
    if isinstance(adapter, dict) and adapter.get("configuration_complete") is False:
        _warning(warnings, "PROVENANCE_INCOMPLETE", "condition manifest records an incomplete adapter configuration")
    return True


def _check_summary(
    summary: dict[str, Any],
    manifest: dict[str, Any],
    probes: list[dict[str, Any]],
    invocations: list[dict[str, Any]],
    tool_records: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    validations: list[dict[str, Any]],
    events: list[dict[str, Any]],
    checkpoints: list[dict[str, Any]],
    latest: dict[str, Any],
    redaction: dict[tuple[str, int], list[dict[str, Any]]],
    errors: list[dict[str, Any]],
) -> None:
    _check_redaction_record(redaction, "summary.json", summary, 1, errors)
    experiment = summary.get("experiment") or {}
    manifest_experiment = manifest.get("experiment") or {}
    if not isinstance(experiment, dict) or not isinstance(manifest_experiment, dict):
        _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary experiment identity is not an object")
        return
    if experiment.get("experiment_id") != manifest_experiment.get("experiment_id"):
        _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary experiment identity differs from manifest")
    counters = summary.get("counters") or {}
    if not isinstance(counters, dict):
        _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary counters are not an object")
        counters = {}
    actual = {
        "probes_executed": sum(1 for probe in probes if probe.get("probe_record_type") == "EXECUTED"),
        "candidates_detected": len(candidates),
        "validations_recorded": len(validations),
        "provider_invocations": len(invocations),
        "tool_executions": len(tool_records),
        "events": len(events),
        "checkpoints": len(checkpoints),
    }
    for key, value in actual.items():
        if counters.get(key) != value:
            _error(
                errors,
                "SUMMARY_COUNTER_MISMATCH",
                f"summary counter {key} does not match exported records",
                recorded=counters.get(key),
                actual=value,
            )
    if counters.get("probes_selected") is not None and latest.get("selection_snapshot"):
        selection_snapshot = latest["selection_snapshot"]
        selection_log = (
            selection_snapshot.get("selection_log") or []
            if isinstance(selection_snapshot, dict)
            else []
        )
        if counters["probes_selected"] != len(selection_log):
            _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary probe selection count does not match the latest checkpoint")
    if events:
        latest_event = summary.get("latest_event") or {}
        if not isinstance(latest_event, dict) or (
            latest_event.get("sequence") != events[-1].get("sequence")
            or latest_event.get("event_id") != events[-1].get("event_id")
            or latest_event.get("event_digest") != events[-1].get("event_digest")
        ):
            _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary latest event does not match the ledger")
    if checkpoints:
        latest_ref = summary.get("latest_checkpoint") or {}
        if not isinstance(latest_ref, dict) or (
            latest_ref.get("checkpoint_id") != checkpoints[-1].get("checkpoint_id")
            or latest_ref.get("sequence") != checkpoints[-1].get("sequence")
            or latest_ref.get("checkpoint_digest") != checkpoints[-1].get("recorded_checkpoint_digest")
        ):
            _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary latest checkpoint does not match the checkpoint references")
    if latest.get("budget_snapshot"):
        budget = latest["budget_snapshot"]
        summary_budget = summary.get("budget") or {}
        if not isinstance(budget, dict) or not isinstance(summary_budget, dict):
            _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary or checkpoint budget is not an object")
        else:
            for key, source in (
                ("total", "total_tokens"),
                ("consumed", "consumed_tokens"),
                ("reserved", "reserved_tokens"),
                ("remaining", "remaining_tokens"),
                ("overspend", "overspend_tokens"),
            ):
                if summary_budget.get(key) != budget.get(source):
                    _error(
                        errors,
                        "SUMMARY_COUNTER_MISMATCH",
                        f"summary budget field {key} does not match the latest checkpoint",
                    )
    counted = {"validated": 0, "reproduced": 0, "inconclusive": 0, "not_validated": 0, "failed": 0}
    for validation in validations:
        status = str(validation.get("status") or "").upper()
        key = {
            "VALIDATED": "validated",
            "REPRODUCED": "reproduced",
            "INCONCLUSIVE": "inconclusive",
            "NOT_VALIDATED": "not_validated",
        }.get(status, "failed")
        counted[key] += 1
    recorded = summary.get("validation_summary") or {}
    if not isinstance(recorded, dict):
        _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary validation summary is not an object")
        return
    if recorded.get("submitted") != len(validations):
        _error(errors, "SUMMARY_COUNTER_MISMATCH", "summary validation count does not match validations")
    for key, value in counted.items():
        if recorded.get(key) != value:
            _error(errors, "SUMMARY_COUNTER_MISMATCH", f"summary validation status {key} does not match validations")


def _provenance(
    manifest: dict[str, Any],
    summary: dict[str, Any],
    probes: list[dict[str, Any]],
    invocations: list[dict[str, Any]],
    tool_records: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    validations: list[dict[str, Any]],
    conditions_present: bool,
) -> dict[str, Any]:
    details = []
    historical_raw = manifest.get("historical_compatibility") or {}
    historical = historical_raw.get("status") if isinstance(historical_raw, dict) else None
    counters = summary.get("counters") or {}
    counters = counters if isinstance(counters, dict) else {}
    if not conditions_present:
        details.append("condition manifest is absent (historical session)")
    if not probes:
        details.append("no probe execution history")
    if conditions_present and not invocations:
        details.append("no provider invocation records")
    if conditions_present and probes and not tool_records:
        details.append("probe history exists but no tool execution records")
    if counters.get("candidates_detected") and not validations:
        details.append("candidates exist without validation records")
    if conditions_present and any(
        not isinstance(candidate.get("metadata"), dict)
        or not candidate["metadata"].get("probe_id")
        for candidate in candidates
    ):
        details.append("some candidates lack probe identity")
    status = (
        "INCOMPLETE_HISTORICAL"
        if not conditions_present
        else "INCOMPLETE"
        if details
        else "COMPLETE"
    )
    return {
        "status": status,
        "historical_status": historical,
        "details": details,
        "statement": "Provenance completeness describes what the bundle records; it does not establish provider authenticity or independent truth.",
    }


def verify_evidence_bundle(
    path: str | Path, *, expected_digest: str | None = None
) -> dict[str, Any]:
    """Verify a bundle offline. Never contacts a database, provider, or network."""
    root = Path(path)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    report: dict[str, Any] = {
        "schema_version": VERIFICATION_SCHEMA_VERSION,
        "bundle_path": str(root.resolve()),
        "bundle_schema_version": None,
        "experiment_id": None,
        "bundle_digest": None,
        "expected_digest": expected_digest,
        "expected_digest_match": None,
        "checks": {},
        "valid": False,
        "errors": errors,
        "warnings": warnings,
        "trust_boundary": {
            "provider_authenticity": "NOT_ESTABLISHED",
            "statement": (
                "SHA-256 integrity proves the bundle bytes match integrity.json and that internal "
                "chains are self-consistent. It does not prove any provider produced a response, "
                "nor that a validation attempt is truthful outside this bundle."
            ),
        },
    }
    if not root.is_dir():
        _error(errors, "BUNDLE_MISSING", "bundle path is not a directory")
        report["checks"]["integrity"] = {"status": "FAIL"}
        return report
    try:
        manifest = _load_json(root / "manifest.json")
        integrity = _load_json(root / "integrity.json")
    except Exception as exc:
        _error(errors, "BUNDLE_UNREADABLE", f"manifest or integrity file cannot be read: {exc}")
        report["checks"]["integrity"] = {"status": "FAIL"}
        return report
    if not isinstance(manifest, dict) or not isinstance(integrity, dict):
        _error(errors, "BUNDLE_UNREADABLE", "manifest or integrity is not a JSON object")
        return report
    report["bundle_schema_version"] = manifest.get("schema_version")
    report["experiment_id"] = (manifest.get("experiment") or {}).get("experiment_id")
    report["bundle_digest"] = integrity.get("bundle_digest")
    _check_schema(manifest, integrity, errors)
    payloads = _check_integrity(
        root, manifest, integrity, expected_digest, errors, warnings
    )
    report["checks"]["integrity"] = {
        "status": "PASS" if not any(
            error["code"].startswith("ARTIFACT")
            or error["code"] in {
                "BUNDLE_DIGEST_MISMATCH",
                "MANIFEST_HASH_MISMATCH",
                "EXPECTED_DIGEST_MISMATCH",
                "EXPECTED_DIGEST_INVALID",
                "INTEGRITY_MALFORMED",
                "INTEGRITY_BINDING_MISMATCH",
                "UNSAFE_ARTIFACT_PATH",
                "DUPLICATE_ARTIFACT_DECLARATION",
                "SCHEMA_UNSUPPORTED",
            }
            for error in errors
        ) else "FAIL",
        "artifacts_checked": len(payloads),
    }
    if expected_digest is not None:
        normalized = expected_digest.strip().lower().removeprefix("sha256:")
        report["expected_digest_match"] = normalized == integrity.get("bundle_digest")

    loaded: dict[str, Any] = {}
    parse_errors: list[dict[str, Any]] = []
    for name, relative, fmt in (
        ("summary", "summary.json", "json"),
        ("conditions", "conditions/experiment-manifest.json", "json"),
        ("probes", "probes/probes.jsonl", "jsonl"),
        ("invocations", "invocations/invocations.jsonl", "jsonl"),
        ("tool_executions", "tool-executions/tool-executions.jsonl", "jsonl"),
        ("candidates", "candidates/candidates.jsonl", "jsonl"),
        ("validations", "validations/validations.jsonl", "jsonl"),
        ("events", "events/events.jsonl", "jsonl"),
        ("checkpoints", "checkpoints/checkpoints.jsonl", "jsonl"),
        ("latest_checkpoint", "checkpoints/latest.json", "json"),
        ("redaction", "redaction.json", "json"),
    ):
        if relative not in payloads:
            continue
        try:
            if fmt == "jsonl":
                loaded[name] = _load_jsonl(root / relative)
            else:
                loaded[name] = _load_json(root / relative)
        except Exception as exc:
            _error(parse_errors, "ARTIFACT_UNPARSEABLE", f"{relative} cannot be parsed: {exc}")
    errors.extend(parse_errors)

    required = {
        "summary",
        "conditions",
        "probes",
        "invocations",
        "tool_executions",
        "candidates",
        "validations",
        "events",
        "checkpoints",
        "latest_checkpoint",
        "redaction",
    }
    missing = sorted(required - loaded.keys())
    if missing:
        _error(errors, "ARTIFACT_MISSING", f"required artifacts could not be loaded: {missing}")
    if missing:
        report["checks"]["internal_consistency"] = {"status": "FAIL"}
        report["checks"]["provenance_completeness"] = {
            "status": "NOT_ASSESSED",
            "details": ["required artifacts are missing"],
        }
        report["valid"] = False
        return report
    expected_types = {
        "summary": dict,
        "conditions": dict,
        "probes": list,
        "invocations": list,
        "tool_executions": list,
        "candidates": list,
        "validations": list,
        "events": list,
        "checkpoints": list,
        "latest_checkpoint": dict,
        "redaction": dict,
    }
    wrong_types = [
        name
        for name, expected_type in expected_types.items()
        if not isinstance(loaded[name], expected_type)
    ]
    if wrong_types:
        for name in wrong_types:
            _error(
                errors,
                "ARTIFACT_TYPE_INVALID",
                "artifact has an invalid top-level JSON type",
                artifact=name,
            )
        report["checks"]["internal_consistency"] = {"status": "FAIL"}
        report["checks"]["provenance_completeness"] = {
            "status": "NOT_ASSESSED",
            "details": ["artifact types are invalid"],
        }
        report["valid"] = False
        return report

    summary = loaded["summary"]
    conditions = loaded["conditions"]
    probes = loaded["probes"]
    invocations = loaded["invocations"]
    tool_records = loaded["tool_executions"]
    candidates = loaded["candidates"]
    validations = loaded["validations"]
    events = loaded["events"]
    checkpoints = loaded["checkpoints"]
    latest = loaded["latest_checkpoint"]
    redaction = loaded["redaction"]
    experiment = manifest.get("experiment") or {}
    session_id = str(experiment.get("session_id") or "")
    manifest_present = conditions.get("status") == "PRESENT"

    internal_start = len(errors)
    redaction_map = _redaction_index(redaction, errors)
    events_by_sequence, _event_partial = _check_events(
        events, session_id, redaction_map, errors, warnings
    )
    _check_checkpoints(
        checkpoints, latest, events_by_sequence, redaction_map, errors, warnings
    )
    probes_by_run = _check_probes(probes, manifest_present, errors)
    validation_ids = {
        validation.get("validation_id")
        for validation in validations
        if isinstance(validation.get("validation_id"), str)
    }
    candidates_by_id = _check_candidates(
        candidates,
        {validation_id: {} for validation_id in validation_ids},
        set(probes_by_run),
        manifest_present,
        errors,
        warnings,
    )
    validation_by_id, validation_summary = _check_validations(
        validations, candidates_by_id, session_id, redaction_map, errors
    )
    known_runs = set(probes_by_run) | set(validation_by_id)
    for validation in validations:
        for attempt in validation.get("attempts") or ():
            references = attempt.get("evidence_references") or {}
            for value in (
                attempt.get("original_run_id"),
                references.get("run_id"),
                references.get("original_run_id"),
            ):
                if isinstance(value, str):
                    known_runs.add(value)
    _check_invocations(
        invocations, session_id, known_runs, manifest_present, errors, warnings
    )
    _check_tool_records(tool_records, known_runs, redaction_map, errors, warnings)
    for candidate in candidates:
        validation_id = candidate.get("validation_id")
        if validation_id and validation_id not in validation_by_id:
            _error(
                errors,
                "CANDIDATE_LINK_BROKEN",
                "candidate references a missing validation",
                candidate_id=candidate.get("candidate_id"),
            )
    _check_conditions(conditions, integrity.get("experiment_identity") or {}, redaction_map, errors, warnings)
    _check_summary(
        summary,
        manifest,
        probes,
        invocations,
        tool_records,
        candidates,
        validations,
        events,
        checkpoints,
        latest,
        redaction_map,
        errors,
    )
    conditions_present = conditions.get("status") == "PRESENT"
    internal_errors = errors[internal_start:]
    report["checks"]["internal_consistency"] = {
        "status": "PASS" if not internal_errors else "FAIL",
        "event_count": len(events),
        "checkpoint_count": len(checkpoints),
        "probe_count": len(probes),
        "invocation_count": len(invocations),
        "tool_execution_count": len(tool_records),
        "candidate_count": len(candidates),
        "validation_count": len(validations),
    }
    report["checks"]["provenance_completeness"] = _provenance(
        manifest,
        summary,
        probes,
        invocations,
        tool_records,
        candidates,
        validations,
        conditions_present,
    )
    report["checks"]["provider_authenticity"] = {
        "status": "NOT_ESTABLISHED",
        "provider_authenticated": False,
        "statement": (
            "Local provider/resource records and bundle hashes do not establish that an external "
            "provider produced any response. External attestation is outside this schema."
        ),
    }
    report["checks"]["independent_validation"] = validation_summary
    report["valid"] = not errors
    return report
