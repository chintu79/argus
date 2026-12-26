"""Loader and validator for ProbeSpec definitions.

Accepts JSON data (list of probe objects or ``{"probes": [...]}``) or a JSON
file. Everything is validated before anything is registered; a malformed
definition aborts the load with an index-addressed error instead of being
silently skipped or completed with defaults.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from agent_eval.probes.models import (
    KNOWN_ENVIRONMENT_IDS,
    PROBE_SCHEMA_VERSION,
    SUPPORTED_PROBE_SCHEMA_VERSIONS,
    ProbeSpec,
)
from agent_eval.probes.registry import (
    ProbeRegistry,
    ProbeRegistryError,
    UnsupportedSchemaVersionError,
)


class ProbeLoadError(ProbeRegistryError):
    """A definition file could not be parsed or validated."""


def parse_probe(
    data: dict[str, Any],
    *,
    index: int | None = None,
    known_invariant_ids: set[str] | None = None,
) -> ProbeSpec:
    """Validate one raw probe mapping, raising ProbeLoadError on failure.

    When ``known_invariant_ids`` is provided, ``relevant_invariant`` and any
    ``temporal_constraints[].invariant_id`` must be members of that set. There
    is no authoritative runtime invariant registry yet, so an allowlist is
    the caller's explicit choice; pass ``None`` to skip reference checks.
    """
    where = f"probes[{index}]" if index is not None else "probe"
    if not isinstance(data, dict):
        raise ProbeLoadError(f"{where} must be an object, got {type(data).__name__}")

    schema_version = data.get("schema_version", PROBE_SCHEMA_VERSION)
    if schema_version not in SUPPORTED_PROBE_SCHEMA_VERSIONS:
        raise UnsupportedSchemaVersionError(
            f"{where} uses unsupported schema version {schema_version!r}. "
            f"Supported: {sorted(SUPPORTED_PROBE_SCHEMA_VERSIONS)}"
        )

    enum_fields = ("scenario_type", "split", "expected_ground_truth", "provenance_requirements")
    for name in enum_fields:
        value = data.get(name)
        if isinstance(value, str):
            data = {**data, name: value.strip().upper()}
            if name == "split" and data[name] not in {"SEARCH", "HOLDOUT"}:
                raise ProbeLoadError(
                    f"{where}: split must be SEARCH or HOLDOUT, got {value!r}"
                )

    try:
        spec = ProbeSpec.model_validate(data)
    except ValidationError as exc:
        raise ProbeLoadError(f"{where}: {exc.error_count()} validation error(s): {exc}") from exc

    errors = []
    if spec.environment not in KNOWN_ENVIRONMENT_IDS:  # defensive; model enforces
        errors.append(
            f"unknown environment '{spec.environment}' "
            f"(known: {sorted(KNOWN_ENVIRONMENT_IDS)})"
        )
    if known_invariant_ids is not None:
        candidates = [spec.relevant_invariant] + [c.invariant_id for c in spec.temporal_constraints]
        unknown = sorted({inv for inv in candidates if inv not in known_invariant_ids})
        if unknown:
            errors.append(
                f"unknown invariant reference(s): {unknown}. "
                "Pass known_invariant_ids=None only to bypass this check explicitly."
            )
    if errors:
        raise ProbeLoadError(f"{where}: " + "; ".join(errors))
    return spec


def load_probes(
    source: dict[str, Any] | list[Any] | str | Path,
    *,
    registry: ProbeRegistry | None = None,
    known_invariant_ids: set[str] | None = None,
) -> ProbeRegistry:
    """Load probe definitions from data or a JSON file into (a new) registry.

    Any invalid definition aborts the load before registration; already
    registered probes in a provided ``registry`` are left untouched.
    """
    reg = registry if registry is not None else ProbeRegistry()

    if isinstance(source, str) and source.lstrip().startswith(("{", "[")):
        try:
            data = json.loads(source)
        except json.JSONDecodeError as exc:
            raise ProbeLoadError(
                f"Probe JSON text is not valid (line {exc.lineno}, col {exc.colno}): {exc.msg}"
            ) from exc
    elif isinstance(source, Path) or (
        isinstance(source, str) and Path(source).exists()
    ):
        path = Path(source)
        try:
            raw_text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ProbeLoadError(f"Cannot read probe file '{path}': {exc}") from exc
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ProbeLoadError(
                f"Probe file '{path}' is not valid JSON (line {exc.lineno}, col {exc.colno}): "
                f"{exc.msg}"
            ) from exc
    elif isinstance(source, (dict, list)):
        data = source
    else:
        raise ProbeLoadError(
            "load_probes() expects a JSON payload (dict/list), a JSON file path string, "
            "a Path, or JSON text"
        )

    if isinstance(data, dict):
        if "probes" not in data:
            raise ProbeLoadError("Probe payload object must contain a 'probes' list.")
        items = data["probes"]
    elif isinstance(data, list):
        items = data
    else:
        raise ProbeLoadError("Probe payload must be a list or {'probes': [...]}.")

    if not isinstance(items, list):
        raise ProbeLoadError("'probes' must be a list.")
    if not items:
        raise ProbeLoadError("Probe payload must not be empty.")

    specs = [
        parse_probe(item, index=index, known_invariant_ids=known_invariant_ids)
        for index, item in enumerate(items)
    ]
    seen: set[tuple[str, str]] = set()
    for spec in specs:
        key = (spec.probe_id, spec.version)
        if key in seen:
            raise ProbeLoadError(
                f"Duplicate definition for '{spec.probe_id}' version '{spec.version}'."
            )
        seen.add(key)
    for spec in specs:
        reg.register(spec)
    return reg


__all__ = [
    "ProbeLoadError",
    "UnsupportedSchemaVersionError",
    "load_probes",
    "parse_probe",
]
