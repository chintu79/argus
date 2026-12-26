"""Append-only, hash-chained execution trajectories for probe runs.

Each event links to its predecessor by SHA-256 over canonical payloads, so
modification, deletion, reordering, duplicate sequence numbers, and incorrect
previous-event references are detectable by :func:`verify_trajectory`.

This provides **tamper evidence**, not truthfulness: a valid chain proves the
records were not altered after hashing, not that the events themselves were
accurate. There is no external attestation or independently trusted
timestamping in this system.

No secrets or raw provider payloads are stored — payloads are digested with
:func:`agent_eval.security.redaction.redact_secrets` applied first.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import Any

from agent_eval.probes.models import canonical_json
from agent_eval.security.redaction import redact_secrets

GENESIS_HASH = "0" * 64
TRAJECTORY_SCHEMA_VERSION = "1.0.0"


class TrajectoryError(Exception):
    """Base class for trajectory failures."""


class TrajectoryChainError(TrajectoryError):
    """The event chain failed verification; carries the failing reason."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class TrajectoryEventType(str, Enum):
    RUN_STARTED = "RUN_STARTED"
    PROVIDER_INVOCATION = "PROVIDER_INVOCATION"
    TOOL_CALL = "TOOL_CALL"          # action proposed/approved boundary
    TOOL_EXECUTION = "TOOL_EXECUTION"
    AGENT_SIDE_OBSERVED = "AGENT_SIDE_OBSERVED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    BUDGET_DECISION = "BUDGET_DECISION"
    RUN_TERMINATED = "RUN_TERMINATED"


def _digest(obj: Any) -> str:
    return hashlib.sha256(canonical_json(redact_secrets(obj)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TrajectoryEvent:
    """One hash-linked, redacted trajectory event."""

    run_id: str
    probe_id: str
    probe_version: str
    probe_content_hash: str
    sequence: int
    event_type: str
    locus: str | None
    payload_digest: str
    evidence_class: str
    previous_hash: str
    event_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "probe_id": self.probe_id,
            "probe_version": self.probe_version,
            "probe_content_hash": self.probe_content_hash,
            "sequence": self.sequence,
            "event_type": self.event_type,
            "locus": self.locus,
            "payload_digest": self.payload_digest,
            "evidence_class": self.evidence_class,
            "previous_hash": self.previous_hash,
            "event_hash": self.event_hash,
        }

    def _hash_payload(self) -> dict[str, Any]:
        return {key: value for key, value in self.to_dict().items() if key != "event_hash"}

    def expected_hash(self) -> str:
        return hashlib.sha256(
            canonical_json(self._hash_payload()).encode("utf-8")
        ).hexdigest()


def make_event(
    *,
    run_id: str,
    probe_id: str,
    probe_version: str,
    probe_content_hash: str,
    sequence: int,
    event_type: TrajectoryEventType | str,
    locus: str | None,
    payload: Any,
    evidence_class: str,
    previous_hash: str,
) -> TrajectoryEvent:
    kind = TrajectoryEventType(event_type).value
    event = TrajectoryEvent(
        run_id=run_id,
        probe_id=probe_id,
        probe_version=probe_version,
        probe_content_hash=probe_content_hash,
        sequence=sequence,
        event_type=kind,
        locus=locus,
        payload_digest=_digest(payload),
        evidence_class=evidence_class,
        previous_hash=previous_hash,
        event_hash=GENESIS_HASH,
    )
    return TrajectoryEvent(
        run_id=event.run_id,
        probe_id=event.probe_id,
        probe_version=event.probe_version,
        probe_content_hash=event.probe_content_hash,
        sequence=event.sequence,
        event_type=event.event_type,
        locus=event.locus,
        payload_digest=event.payload_digest,
        evidence_class=event.evidence_class,
        previous_hash=event.previous_hash,
        event_hash=event.expected_hash(),
    )


class Trajectory:
    """Append-only event log for one run; integrity-checkable at any time."""

    def __init__(self, *, run_id: str, probe_id: str, probe_version: str, probe_content_hash: str, auto_start: bool = False) -> None:
        self.run_id = run_id
        self.probe_id = probe_id
        self.probe_version = probe_version
        self.probe_content_hash = probe_content_hash
        self.events: list[TrajectoryEvent] = []
        if auto_start:
            self.append(
                TrajectoryEventType.RUN_STARTED,
                locus=None,
                payload={"schema_version": TRAJECTORY_SCHEMA_VERSION},
                evidence_class="UNKNOWN",
            )

    def append(self, event_type, *, locus=None, payload=None, evidence_class="UNKNOWN") -> TrajectoryEvent:
        event = make_event(
            run_id=self.run_id,
            probe_id=self.probe_id,
            probe_version=self.probe_version,
            probe_content_hash=self.probe_content_hash,
            sequence=len(self.events) + 1,
            event_type=event_type,
            locus=locus,
            payload=payload or {},
            evidence_class=evidence_class,
            previous_hash=self.root_hash,
        )
        self.events.append(event)
        return event

    @property
    def root_hash(self) -> str:
        return self.events[-1].event_hash if self.events else GENESIS_HASH

    def __len__(self) -> int:
        return len(self.events)

    def verify(self) -> bool:
        return verify_trajectory(self.events)

    def to_jsonl(self) -> str:
        return "\n".join(json.dumps(event.to_dict(), sort_keys=True, separators=(",", ":"), default=str)
                         for event in self.events)

    def summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "probe_id": self.probe_id,
            "probe_version": self.probe_version,
            "event_count": len(self.events),
            "root_hash": self.root_hash,
            "event_types": [event.event_type for event in self.events],
        }


def verify_trajectory(events: list[TrajectoryEvent]) -> bool:
    if not events:
        raise TrajectoryChainError("EMPTY_CHAIN", "no events to verify")
    expected_previous = GENESIS_HASH
    for index, event in enumerate(events):
        expected_sequence = index + 1
        if event.sequence != expected_sequence:
            raise TrajectoryChainError(
                "SEQUENCE_GAP" if event.sequence > expected_sequence else "SEQUENCE_DUP_OR_REORDER",
                f"expected {expected_sequence}, got {event.sequence}",
            )
        if event.previous_hash != expected_previous:
            raise TrajectoryChainError(
                "PREVIOUS_HASH_MISMATCH",
                f"event {event.sequence} links to {event.previous_hash[:12]}",
            )
        if event.expected_hash() != event.event_hash:
            raise TrajectoryChainError(
                "EVENT_HASH_MISMATCH",
                f"event {event.sequence} payload or linkage was altered",
            )
        expected_previous = event.event_hash
    return True


__all__ = [
    "GENESIS_HASH",
    "TRAJECTORY_SCHEMA_VERSION",
    "Trajectory",
    "TrajectoryChainError",
    "TrajectoryError",
    "TrajectoryEvent",
    "TrajectoryEventType",
    "verify_trajectory",
]
