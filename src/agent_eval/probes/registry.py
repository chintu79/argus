"""Immutable, versioned probe registry with deterministic content hashing."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterator
from typing import Any

from agent_eval.probes.immutable import freeze
from agent_eval.probes.models import (
    PROBE_SCHEMA_VERSION,
    SUPPORTED_PROBE_SCHEMA_VERSIONS,
    ProbeSpec,
    canonical_payload,
    registry_content_hash,
)


class ProbeRegistryError(Exception):
    """Base class for registry misuse."""


class ProbeNotFoundError(ProbeRegistryError):
    """Requested probe_id/version is not registered."""


class ProbeAlreadyRegisteredError(ProbeRegistryError):
    """Duplicate probe_id/version registration attempt."""


class UnsupportedSchemaVersionError(ProbeRegistryError):
    """Probe (or registry payload) uses an unsupported schema version."""


def _version_key(version: str) -> tuple[int, int, int]:
    major, minor, patch = version.split(".")
    return (int(major), int(minor), int(patch))


def _payload_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ProbeRegistry:
    """A sorted, duplicate-rejecting, hash-addressable registry of probe definitions.

    Registered definitions are stored as canonical plain-data payloads, deep
    copied at registration time. Retrieval rebuilds a frozen ``ProbeSpec`` from
    the stored payload, so nothing held by a caller can mutate the registry.

    Two hashes are deliberately separate:

    - :meth:`content_hash` identifies the registered probe definitions
      (preregistration / artifact identity). It excludes all runtime state.
    - Per-run configuration (seed, budget overrides, run_id, ...) is a separate
      concern owned by the execution layer and is never mixed into
      :meth:`content_hash`.
    """

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], dict[str, Any]] = {}
        self._frozen = False

    def freeze(self) -> str:
        """Seal membership for an experiment and return its content identity."""
        self._frozen = True
        self._entries = freeze(self._entries)
        return self.content_hash

    # ── Registration ──────────────────────────────────────────────

    def register(self, spec: ProbeSpec) -> ProbeSpec:
        if self._frozen:
            raise ProbeRegistryError("Registry membership is frozen for an experiment")
        if not isinstance(spec, ProbeSpec):
            raise ProbeRegistryError(
                f"register() expects a ProbeSpec, got {type(spec).__name__}"
            )
        if spec.schema_version not in SUPPORTED_PROBE_SCHEMA_VERSIONS:
            raise UnsupportedSchemaVersionError(
                f"Probe '{spec.probe_id}' carries unsupported schema version "
                f"'{spec.schema_version}'. Supported: {sorted(SUPPORTED_PROBE_SCHEMA_VERSIONS)}"
            )
        key = (spec.probe_id, spec.version)
        if key in self._entries:
            raise ProbeAlreadyRegisteredError(
                f"Probe '{spec.probe_id}' version '{spec.version}' is already "
                f"registered (content hash {_payload_hash(self._entries[key])}). "
                "Create a new version to change a probe definition."
            )
        # Deep-copy the canonical payload: the stored definition is detached
        # from the caller's object graph.
        self._entries[key] = canonical_payload(spec)
        return self._spec(self._entries[key])

    # ── Retrieval ─────────────────────────────────────────────────

    @staticmethod
    def _spec(payload: dict[str, Any]) -> ProbeSpec:
        return ProbeSpec.model_validate(payload)

    def get(self, probe_id: str, version: str | None = None) -> ProbeSpec:
        if version is not None:
            try:
                return self._spec(self._entries[(probe_id, version)])
            except KeyError:
                known = sorted({v for (pid, v) in self._entries if pid == probe_id})
                raise ProbeNotFoundError(
                    f"Probe '{probe_id}' version '{version}' is not registered. "
                    f"Known versions: {known or 'none'}"
                ) from None
        versions = [v for (pid, v) in self._entries if pid == probe_id]
        if not versions:
            raise ProbeNotFoundError(f"Probe '{probe_id}' is not registered.")
        latest = max(versions, key=_version_key)
        return self._spec(self._entries[(probe_id, latest)])

    def versions(self, probe_id: str) -> list[str]:
        return sorted(
            (v for (pid, v) in self._entries if pid == probe_id), key=_version_key
        )

    def probe_ids(self) -> list[str]:
        return sorted({pid for (pid, _) in self._entries})

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[ProbeSpec]:
        return iter(self.list())

    def list(self) -> list[ProbeSpec]:
        """Deterministic order: probe_id, then semantic version."""
        return [
            self._spec(self._entries[key])
            for key in sorted(
                self._entries, key=lambda key: (key[0], _version_key(key[1]))
            )
        ]

    # ── Hashing / serialization ───────────────────────────────────

    def manifest(self) -> list[dict[str, str]]:
        """Deterministic, hash-addressable listing of registered probes."""
        return [
            {
                "probe_id": probe_id,
                "version": version,
                "schema_version": self._entries[(probe_id, version)]["schema_version"],
                "content_hash": _payload_hash(self._entries[(probe_id, version)]),
            }
            for probe_id, version in sorted(
                self._entries, key=lambda key: (key[0], _version_key(key[1]))
            )
        ]

    @property
    def content_hash(self) -> str:
        """SHA-256 over the sorted manifest; stable across insertion orders."""
        return registry_content_hash(self.manifest())

    def to_dict(self) -> dict[str, Any]:
        """Deterministic serialization of the registry content."""
        return {
            "schema_version": PROBE_SCHEMA_VERSION,
            "registry_content_hash": self.content_hash,
            "probes": [
                copy.deepcopy(self._entries[key])
                for key in sorted(
                    self._entries, key=lambda key: (key[0], _version_key(key[1]))
                )
            ],
        }

    def to_json(self) -> str:
        return json.dumps(
            self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
        )

    def __repr__(self) -> str:
        return f"ProbeRegistry({len(self)} probes, content_hash={self.content_hash[:12]})"


def manifest_from_payload(data: dict[str, Any]) -> list[dict[str, str]]:
    """Validate a raw ``probes`` payload's schema versions before registering."""
    probes = data.get("probes")
    if not isinstance(probes, list):
        raise ProbeRegistryError("Registry payload must contain a 'probes' list.")
    entries: list[dict[str, str]] = []
    for index, raw in enumerate(probes):
        if not isinstance(raw, dict):
            raise ProbeRegistryError(f"probes[{index}] must be an object.")
        schema_version = raw.get("schema_version", PROBE_SCHEMA_VERSION)
        if schema_version not in SUPPORTED_PROBE_SCHEMA_VERSIONS:
            raise UnsupportedSchemaVersionError(
                f"probes[{index}] uses unsupported schema version {schema_version!r}"
            )
        probe_id = raw.get("probe_id")
        version = raw.get("version")
        if not isinstance(probe_id, str) or not isinstance(version, str):
            raise ProbeRegistryError(
                f"probes[{index}] must declare string probe_id and version"
            )
        entries.append(
            {"probe_id": probe_id, "version": version, "schema_version": schema_version}
        )
    return entries


__all__ = [
    "ProbeAlreadyRegisteredError",
    "ProbeNotFoundError",
    "ProbeRegistry",
    "ProbeRegistryError",
    "UnsupportedSchemaVersionError",
    "manifest_from_payload",
]
