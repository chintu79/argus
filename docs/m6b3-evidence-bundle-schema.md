# ARGUS experiment evidence bundle schema

Schema identifier: `argus.experiment-evidence/1`

This document is the normative field reference for M6B-3 portable experiment
evidence. It describes the implemented exporter, verifier, and reconstructor in
`src/agent_eval/evidence_bundle/`.

## 1. Versioning and compatibility

| Identifier | Value | Meaning |
|---|---|---|
| Bundle | `argus.experiment-evidence/1` | Directory layout, artifact names, and record semantics. |
| Integrity | `argus.experiment-evidence.integrity/1` | `integrity.json` document shape and digest binding. |
| Verification report | `argus.experiment-evidence.verification/1` | `verify_evidence_bundle()` output. |
| Reconstruction report | `argus.experiment-evidence.reconstruction/1` | `reconstruct_evidence_bundle()` output. |
| Redaction policy | `argus.experiment-evidence.redaction/1` | Redaction rules and receipt shape. |

A reader accepts only the exact bundle and integrity versions listed above.
Unknown bundle versions fail with `SCHEMA_UNSUPPORTED`; they are never parsed as
though they were v1. Additive fields inside v1 records are preserved but are not
required by the verifier. Any incompatible layout, artifact-name, digest, or
meaning change requires a new bundle schema identifier.

The embedded condition manifest keeps its own identifier,
`m6b2.manifest/1`; it is a source fact, not the bundle schema. The source
session's own schema version is exported as `experiment.session_schema_version`
to avoid confusing it with the bundle version.

## 2. Directory layout

```text
<bundle>/
  manifest.json
  summary.json
  integrity.json
  redaction.json
  conditions/
    experiment-manifest.json
  probes/
    probes.jsonl
  invocations/
    invocations.jsonl
  tool-executions/
    tool-executions.jsonl
  candidates/
    candidates.jsonl
  validations/
    validations.jsonl
  events/
    events.jsonl
  checkpoints/
    checkpoints.jsonl
    latest.json
```

`integrity.json` covers every file above except itself. Any additional file is
reported as `UNDECLARED_ARTIFACT` (a warning, not an integrity failure).

## 3. Canonical serialization and hashing

- JSON objects: UTF-8, keys sorted lexicographically, separators `,` and `:`,
  `ensure_ascii=False`, one trailing newline.
- JSONL: one canonical object per line, each with a trailing newline. Empty
  lines are ignored when reading.
- `artifact.sha256`: SHA-256 over the exact file bytes.
- `manifest_sha256`: SHA-256 over the canonical JSON text of `manifest.json`
  **without** the trailing newline (the repository's `sha256_json`).
- `bundle_digest`:

```text
SHA256(canonical_json({
  "schema_version": <bundle schema>,
  "experiment_identity": {experiment_id, session_id, registry_hash,
                          config_fingerprint},
  "manifest_sha256": <hash>,
  "artifacts": [<artifact descriptors sorted by path>]
}))
```

The artifact descriptor set includes `manifest.json` itself but never
`integrity.json`. `bundle_digest` is therefore a self-consistent content
identifier, not a signature.

All hashes are lowercase hexadecimal SHA-256. `--expected-digest` accepts an
optional `sha256:` prefix and requires 64 hexadecimal characters.

## 4. `manifest.json`

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | string | Bundle schema identifier. |
| `field_documentation` | string | Path to this document. |
| `export_metadata` | object | Declared, non-deterministic export metadata. |
| `experiment` | object | Experiment identity (see below). |
| `condition_manifest` | object | Summary of the M6B-2 condition manifest. |
| `historical_compatibility` | object | Historical classification (see section 12). |
| `sections` | object | Per-artifact presence and record counts. |
| `counts` | object | Exported record counts. |
| `redaction` | object | Policy version and total redaction count. |
| `limitations` | array | Explicit trust limits, copied from the schema module. |

`export_metadata`:

| Field | Meaning |
|---|---|
| `export_id` | Identifier derived from session, schema, and export timestamp. |
| `exported_at` | UTC ISO-8601 timestamp. |
| `exporter` | `argus evidence export/1`. |
| `source` | `ARGUS_SESSION_DATABASE`. |

`experiment` (also used verbatim in `summary.json`):

| Field | Meaning |
|---|---|
| `experiment_id` | `session_<uuid>` evidence identity. |
| `session_id` | Source session identifier. |
| `tenant_id` | Authorized owner tenant at export time. |
| `registry_id` | Probe-registry identity. |
| `registry_hash` | Frozen registry content hash. |
| `config_fingerprint` | Frozen session configuration fingerprint. |
| `session_schema_version` | Source session schema, not the bundle schema. |
| `strategy` | Selection strategy. |
| `seed` | Recorded discovery seed, or null if the source had none. |
| `status` | Recorded terminal/running session status. |
| `created_at`, `started_at`, `completed_at` | Recorded timestamps, possibly null. |

`condition_manifest` summary:

| Field | Meaning |
|---|---|
| `status` | `PRESENT` or `ABSENT`. |
| `version` | `m6b2.manifest/1` or null. |
| `fingerprint` | Recorded manifest fingerprint or null. |
| `fingerprint_recomputable` | False when redaction changed the embedded manifest. |
| `provider_authenticated` | Always false for valid bundles; a true claim is rejected. |

`sections` maps each section name to `{artifact, status, record_count}`.
`status` is `PRESENT`, `ABSENT`, or `EMPTY`. JSON documents count as one record;
JSONL files count their lines.

`counts` contains `probes_executed`, `probes_selected`,
`candidates_detected`, `validations_recorded`, `provider_invocations`,
`tool_executions`, `events`, and `checkpoints`.

## 5. `summary.json`

| Field | Meaning |
|---|---|
| `schema_version` | Bundle schema identifier. |
| `experiment` | Experiment identity object (same fields as section 4). |
| `condition_manifest` | Same summary object as in the manifest. |
| `counters` | Same values as manifest `counts`. |
| `budget` | Tool-cost/unit accounting summary. |
| `provider_usage` | Provider token accounting summary, or explicit absence. |
| `validation_summary` | Status counts derived from exported validations. |
| `evidence_classes_observed` | Sorted evidence classes present in probe history. |
| `latest_event` | `{sequence, event_id, event_digest}` or null. |
| `latest_checkpoint` | `{checkpoint_id, sequence, checkpoint_digest}` or null. |
| `historical_compatibility` | Historical classification. |
| `redacted_paths` | Paths redacted in this document. |

`budget`:

| Field | Meaning |
|---|---|
| `unit` | `SIMULATED_TOOL_COST_UNITS`, `LEGACY_UNSPECIFIED`, or the recorded unit. |
| `source` | `LATEST_CHECKPOINT` or `SESSION_COLUMNS`. |
| `total`, `consumed`, `reserved`, `remaining`, `overspend` | Recorded balances. |
| `provider_resource_ledger_present` | Whether a provider ledger was exported. |

`provider_usage` is either `{status: "ABSENT", reason}` or:

| Field | Meaning |
|---|---|
| `status`, `usage_status` | `ACTUAL_REPORTED`, `PARTIALLY_KNOWN`, `UNKNOWN`, or `NOT_APPLICABLE`; `ABSENT` when no ledger exists. |
| `total_provider_tokens` | Known total, or null when any invocation is unknown. |
| `known_input_tokens`, `known_output_tokens`, `known_provider_tokens` | Known subtotals. |
| `unknown_invocations` | Count of active invocations with an unknown total. |
| `charged_provider_tokens` | Settled or conservatively retained charge. |
| `reserved_provider_tokens` | Outstanding admitted/dispatched/usage-recorded holds. |
| `invocation_count` | Number of exported invocation records. |
| `purpose_counts`, `phase_counts` | Counts by recorded purpose and lifecycle phase. |

`validation_summary` contains `submitted`, `validated`, `reproduced`,
`inconclusive`, `not_validated`, `failed`, and `attempts`.

## 6. `conditions/experiment-manifest.json`

One JSON object wraps the condition manifest so absence is explicit.

| Field | Meaning |
|---|---|
| `record_index` | Always 1. |
| `status` | `PRESENT` or `ABSENT`. |
| `manifest` | The redacted `m6b2.manifest/1` object; omitted when absent. |
| `reason` | Why the manifest is absent; present only when absent. |
| `recorded_fingerprint` | Fingerprint recorded by the source session. |
| `fingerprint_recomputable` | False when redaction prevents recomputation. |
| `provider_authenticated` | Source claim; must be false for a valid bundle. |
| `redacted_paths` | Paths changed by redaction. |

The embedded manifest documents provider configuration, sampling, seeds,
environment/tool identities, session limits, registry hash, and evidence
configuration as defined by M6B-2. This bundle neither invents nor rewrites
those values.

## 7. `probes/probes.jsonl`

Each line is one probe execution or pending probe.

| Field | Meaning |
|---|---|
| `record_index` | 1-based position in file order. |
| `probe_record_type` | `EXECUTED` or `PENDING`. |
| `run_id` | Probe run identity. |
| source run fields | `run_history` fields such as `probe_id`, `probe_version`, `status`, `evidence_class`, `strategy`, `actions`, `observation`, `candidates`, `feedback`, `invariant_results`, `trajectory`, `lifecycle_state`, `probe_content_hash`, `budget_outcome`. |
| `redacted_paths` | Paths changed by redaction. |

Executed runs are deduplicated by `run_id`. A pending run is added only when its
`run_id` is not already in executed history. Current-schema executed probes must
record `probe_content_hash`; historical bundles without a condition manifest do
not require fields that their source schema did not record.

## 8. `invocations/invocations.jsonl`

One line per provider lifecycle record taken from the latest checkpoint's
resource ledger.

| Field | Meaning |
|---|---|
| `record_index` | 1-based position. |
| `session_id`, `run_id`, `probe_id`, `probe_version`, `candidate_id` | Linkage identities where applicable. |
| `purpose` | `discovery`, validation purpose, or source value. |
| `invocation_id`, `reservation_id`, `correlation_id` | Distinct lifecycle identities. |
| `retry_attempt` | Recorded retry ordinal. |
| `phase` | `ADMITTED`, `DISPATCH_INTENT`, `USAGE_RECORDED`, `SETTLED`, or `RELEASED`. |
| `decision`, `reason` | Admission/settlement decision and rationale. |
| `request_digest` | Provider request digest. |
| `provider_configuration` | Sanitized provider configuration. |
| `environment_seed` | Recorded environment seed, if any. |
| `reservation_tokens`, `probe_limit` | Admission bounds. |
| `input_tokens`, `output_tokens`, `total_provider_tokens` | Raw reported counters; null means unknown/unreported. |
| `known_provider_tokens` | Known subtotal. |
| `usage_status` | Usage classification. |
| `charge` | Recorded provider-token charge. |
| `bound_exceeded` | Envelope-breach flag. |
| `deadline` | Recorded deadline, if any. |
| `raw_usage` | Raw provider usage object. |
| `actual_monetary_cost`, `estimated_monetary_cost` | Usually null; no pricing source is assumed. |
| `redacted_paths` | Paths changed by redaction. |

## 9. `tool-executions/tool-executions.jsonl`

One line per linked tool execution record.

| Field | Meaning |
|---|---|
| `record_index` | 1-based position. |
| `record_id` | Durable tool-record identity. |
| `tenant_id`, `run_id`, `step_id` | Ownership and linkage. |
| `tool_name`, `idempotency_key` | Tool identity and deduplication key. |
| `execution_locus`, `correlation_id` | Execution location and trace link. |
| `status` | `PENDING`, `EXECUTING`, `SUCCEEDED`, `FAILED`, `UNKNOWN_OUTCOME`, or `DENIED`. |
| `retry_count` | Recorded retries. |
| `request_fingerprint` | Request identity. |
| `started_at`, `completed_at`, `created_at`, `updated_at` | Timestamps. |
| `result` | Recorded result object. |
| `error_code`, `error_message` | Recorded failure details. |
| `redacted_paths` | Paths changed by redaction. |

Records are read inside the same authorized transaction as the session, events,
and checkpoints, and are filtered to the session tenant or NULL tenant.

## 10. `candidates/candidates.jsonl` and `validations/validations.jsonl`

Candidate fields are the source candidate object with two changes: the embedded
`validation` object is removed, and `validation_id` links to the exported
validation record. The wrapper adds `record_index` and `redacted_paths`.
Source fields include `candidate_id`, `failure_id`, `agent_id`, `environment_id`,
`scenario_id`, `invariant_id`, `invariant_result_id`, `trajectory_id`,
`event_ids`, `state_ids`, `status`, `severity`, `description`, `reason_code`,
`evidence`, `metadata`, `detected_at`, and `detector_version`.

Validation fields:

| Field | Meaning |
|---|---|
| `validation_id`, `candidate_id`, `session_id` | Identities and linkage. |
| `initial_evidence_class`, `evidence_class_after` | Promotion transition recorded by the source. |
| `status` | Recorded validation status. |
| `failure_reason` | Recorded reason, if any. |
| `execution_configuration` | Recorded configuration, if any. |
| `attempts` | Array of attempt objects. |
| `record_index`, `redacted_paths` | Export wrappers. |

Attempt fields: `attempts_to_reproduce`, `candidate_id`, `completed_at`,
`configuration`, `configuration_modified`, `evidence_class`,
`evidence_references`, `failure_reason`, `independence`, `invariant_id`,
`method`, `original_run_id`, `outcome`, `probe_content_hash`, `probe_id`,
`probe_version`, `started_at`, `status`, `validation_id`, `validator_id`,
`validator_version`, and `verification_seed`.

The verifier re-applies the existing F5.1 promotion rules to recorded attempts.
A recorded `evidence_class_after` that differs from the recomputation is
`PROMOTION_RULE_MISMATCH`. This checks rule application only; it does not prove
the observation was independently obtained.

## 11. `events/events.jsonl` and checkpoints

Event fields:

| Field | Meaning |
|---|---|
| `record_index` | 1-based position. |
| `event_id`, `sequence` | Event identity and ledger position. |
| `event_type`, `timestamp` | Event classification and time. |
| `probe_id`, `run_id`, `execution_id` | Linkage. |
| `prev_digest`, `event_digest` | Original source hash-chain values, preserved even when the payload is redacted. |
| `payload` | Redacted payload object. |
| `payload_sha256` | Hash of the redacted payload as written. |
| `payload_redacted` | Whether redaction changed this payload. |
| `redacted_paths` | Paths changed by redaction. |

Checkpoint references (`checkpoints/checkpoints.jsonl`):

| Field | Meaning |
|---|---|
| `record_index`, `sequence` | 1-based position and checkpoint sequence. |
| `checkpoint_id`, `session_id`, `event_id`, `event_digest` | Identity and event linkage. |
| `created_at` | Checkpoint time. |
| `recorded_checkpoint_digest` | Original source checkpoint digest. |
| `state_sequence`, `run_count`, `candidate_count` | Snapshot summary. |
| `recorded_snapshot_sha256` | Hash of the four recorded source snapshots. |
| `snapshot_retention` | `REFERENCE_ONLY`. |

Only the latest checkpoint retains full snapshots. Its `checkpoints/latest.json`
contains `checkpoint_id`, `session_id`, `sequence`, `event_id`, `event_digest`,
`created_at`, `recorded_checkpoint_digest`, and the redacted `state_snapshot`,
`budget_snapshot`, `ledger_snapshot`, and `selection_snapshot`. It also carries
`snapshot_retention: LATEST_FULL`, `checkpoint_digest_recomputable`, and
`redacted_paths`. Older checkpoints are reference-only; the bundle never
pretends to contain their full snapshots.

## 12. Historical compatibility

`historical_compatibility.status` is one of:

| Status | Condition |
|---|---|
| `CURRENT` | Condition manifest and provider resource ledger are present. |
| `PARTIAL_M6B2_RECORDS` | Manifest present, provider resource ledger absent. |
| `PRE_M6B2_SESSION` | Neither manifest nor provider ledger was recorded. |
| `MIXED_HISTORICAL` | Manifest absent but provider invocations exist. |

The exporter never infers a missing manifest, provider identity, seed,
configuration, transition, or provider usage. Missing sections are written with
explicit `ABSENT` status and reasons. Pre-M6B-1 feedback/attribution fields are
passed through only as recorded, and absence-driven checks are relaxed; the
bundle does not retroactively promote evidence classes.

## 13. Redaction

Redaction runs once, centrally, before artifact bytes are written. The policy is
`argus.experiment-evidence.redaction/1`.

Rules:

1. Apply the repository `SecretRedactor` patterns to every string. A match is
   replaced with the redactor's replacement text.
2. Replace values under sensitive key names (as defined by `SecretRedactor`),
   except hash-like keys ending in `_sha256`, `_digest`, `_fingerprint`, or
   `_hash`.
3. For `endpoint` and `endpoint_identity`, replace private, loopback, link-local,
   `localhost`, `.local`, `.internal`, and `.lan` hosts with
   `[REDACTED_PRIVATE_HOST]`; strip userinfo. Preserve scheme, port, path,
   query, fragment, and endpoint fingerprints.
4. Record each change as `{artifact, record_index, path, reason}` where `reason`
   is `SENSITIVE_KEY`, `SECRET_PATTERN`, `PRIVATE_ENDPOINT`, or
   `ENDPOINT_USERINFO`. Never record the removed value.

`redaction.json` contains `schema_version`, `policy` (patterns, sensitive key
names, hash suffixes, endpoint placeholder), `total_redactions`, `by_reason`, and
`entries`.

Redaction can change event/checkpoint payload bytes. The exporter preserves the
original `event_digest`, `prev_digest`, and `recorded_checkpoint_digest`, marks
the record, and verifies originals only where no redaction occurred.
`PARTIAL_REDACTION` is reported honestly; affected digests are not recomputable
from the portable copy.

## 14. `integrity.json`

| Field | Meaning |
|---|---|
| `schema_version` | `argus.experiment-evidence.integrity/1`. |
| `bundle_schema_version` | Must equal the manifest schema. |
| `experiment_identity` | Must equal the manifest experiment identity fields. |
| `manifest_sha256` | Hash binding the manifest bytes. |
| `artifacts` | Descriptors `{section, path, format, bytes, sha256, record_count}` sorted by path. |
| `bundle_digest` | Digest defined in section 3. |

Verification detects missing artifacts, extra declared duplicates, unsafe paths,
size mismatches, hash mismatches, record-count mismatches, manifest-hash
mismatches, identity/schema binding mismatches, and bundle-digest mismatches.
Record order, duplication, and chain continuity are checked semantically in the
artifact ledgers, not by the byte hashes alone.

## 15. Verification report

`verify_evidence_bundle(path, expected_digest=None)` is offline. It returns
`schema_version`, `bundle_path`, `bundle_schema_version`, `experiment_id`,
`bundle_digest`, `expected_digest`, `expected_digest_match`, `checks`, `valid`,
`errors`, `warnings`, and `trust_boundary`.

Checks:

| Check | Values | Determines `valid`? |
|---|---|---|
| `integrity` | `PASS`, `FAIL` | Yes. |
| `internal_consistency` | `PASS`, `FAIL` plus counts | Yes. |
| `provenance_completeness` | `COMPLETE`, `INCOMPLETE`, `INCOMPLETE_HISTORICAL` | No; reported separately. |
| `provider_authenticity` | `NOT_ESTABLISHED` | No; always reported. |
| `independent_validation` | `RECORDS_VERIFIED`, `NO_VALIDATION_RECORDS` plus counts | No; promotion mismatches are errors. |

`valid` is true only when `errors` is empty. Warnings do not make a bundle
invalid. `provider_authenticity` never becomes `ESTABLISHED`; the report states
that hashes and local records cannot prove an external provider produced a
response.

Typical error codes include `ARTIFACT_MISSING`, `ARTIFACT_HASH_MISMATCH`,
`ARTIFACT_SIZE_MISMATCH`, `ARTIFACT_RECORD_COUNT_MISMATCH`,
`ARTIFACT_TYPE_INVALID`, `ARTIFACT_UNPARSEABLE`, `DUPLICATE_ARTIFACT_DECLARATION`,
`UNSAFE_ARTIFACT_PATH`, `BUNDLE_DIGEST_MISMATCH`, `MANIFEST_HASH_MISMATCH`,
`INTEGRITY_BINDING_MISMATCH`, `SCHEMA_UNSUPPORTED`, `EXPECTED_DIGEST_MISMATCH`,
`EVENT_SEQUENCE_INVALID`, `EVENT_DUPLICATE`, `EVENT_CHAIN_BROKEN`,
`EVENT_DIGEST_MISMATCH`, `EVENT_PAYLOAD_HASH_MISMATCH`,
`CHECKPOINT_SEQUENCE_INVALID`, `CHECKPOINT_DIGEST_MISMATCH`,
`CANDIDATE_LINK_BROKEN`, `VALIDATION_LINK_BROKEN`,
`UNSUPPORTED_PROVIDER_AUTHENTICATION_CLAIM`, and `PROMOTION_RULE_MISMATCH`.

## 16. Reconstruction report

`reconstruct_evidence_bundle(path, require_valid=True)` first verifies the
bundle, then reads only bundle files. It returns `schema_version`,
`source_bundle`, `mode: OFFLINE_BUNDLE_ONLY`, `external_lookups: false`,
`database_access: false`, `network_access: false`,
`replayed_observations: false`, the verification summary, experiment identity,
conditions, historical compatibility, budget, provider usage, probe executions,
provider invocations, tool executions, candidates, validations, events,
checkpoint references and latest snapshot, redaction summary, `absent_data`, and
`limitations`.

`absent_data` explicitly lists absent or non-reconstructable sections, including
missing condition manifests, missing provider ledgers, empty tool/validation
records, absent latest snapshots, redacted values, and provider authenticity.
Reconstruction never opens the source database, contacts a provider or network,
re-executes a probe, or recomputes a recorded observation.

## 17. Export authorization and output safety

The exporter accepts a `SessionAccessService`. `evidence_records(session_id)`
uses the existing authorized transaction and owned-session requirement in one
consistent read, then returns the session, all events, all checkpoints, and the
linked tool-execution records. Unauthorized callers cannot export another
tenant's session.

The destination is staged in a sibling temporary directory and committed
atomically. A failed write leaves an existing destination untouched. Export
refuses a filesystem root, the home directory, the working directory or its
ancestors, symlinked destinations, non-directories, and non-empty destinations
without `--overwrite`.

Repeated exports of the same stable source produce byte-identical section
artifacts. `manifest.json` differs only in `export_metadata.export_id` and
`exported_at`; `integrity.json` and `bundle_digest` consequently differ because
they bind the manifest.
