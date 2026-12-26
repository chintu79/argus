"""Stable bundle layout and version constants for experiment evidence."""

from __future__ import annotations

BUNDLE_SCHEMA_VERSION = "argus.experiment-evidence/1"
SUPPORTED_BUNDLE_SCHEMA_VERSIONS = frozenset({BUNDLE_SCHEMA_VERSION})
INTEGRITY_SCHEMA_VERSION = "argus.experiment-evidence.integrity/1"
VERIFICATION_SCHEMA_VERSION = "argus.experiment-evidence.verification/1"
RECONSTRUCTION_SCHEMA_VERSION = "argus.experiment-evidence.reconstruction/1"
REDACTION_POLICY_VERSION = "argus.experiment-evidence.redaction/1"

# (section name, artifact path, format)
ARTIFACTS: tuple[tuple[str, str, str], ...] = (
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
)
ARTIFACT_FORMAT = {name: fmt for name, _path, fmt in ARTIFACTS}
ARTIFACT_PATH = {name: path for name, path, _fmt in ARTIFACTS}
PATH_SECTION = {path: name for name, path, _fmt in ARTIFACTS}

# Artifacts covered by integrity.json, plus the manifest itself. integrity.json
# never covers itself.
INTEGRITY_PATHS: tuple[str, ...] = ("manifest.json",) + tuple(path for _, path, _ in ARTIFACTS)

LIMITATIONS: tuple[str, ...] = (
    "SHA-256 hashes prove that this bundle's bytes match its integrity manifest; they do not prove that a provider produced any recorded response.",
    "Provider authenticity is not established by this schema; external attestation would be required.",
    "Redaction can make original event and checkpoint digests non-recomputable; affected records are marked and reported as PARTIAL_REDACTION.",
    "Only the latest checkpoint snapshot is retained; older checkpoints are exported as digest and event references.",
    "Validation independence is recomputed from recorded attempt metadata under the existing F5.1 rules; hashes cannot prove the underlying observation is true.",
)
