# ARGUS F6.6B-M6B-3 completion

## A. Executive summary

M6B-3 adds a versioned, portable, independently verifiable experiment evidence
bundle. A persisted adaptive session can now be exported with
`argus evidence export`, verified offline with `argus evidence verify` or
`verify_evidence_bundle(path)`, and reconstructed offline with
`argus evidence reconstruct` or `reconstruct_evidence_bundle(path)`.

The schema is `argus.experiment-evidence/1`. Every artifact has a SHA-256 and
record count; the manifest hash and bundle digest are bound to the experiment
identity and schema version. Verification is layered: byte integrity and
internal consistency determine validity; provenance completeness, provider
authenticity, and independent validation are reported separately. Provider
authenticity is always `NOT_ESTABLISHED`, and a bundle that claims otherwise is
rejected.

Redaction is centralized and deterministic before any artifact is written. The
example bundle contains no secret values; endpoint hosts are replaced while
endpoint fingerprints are preserved. Redacted records keep their original source
digests and are reported as `PARTIAL_REDACTION` rather than silently rewritten.

Historical sessions are handled by explicit absence. The exporter does not
invent manifests, provider identities, seeds, configuration, provider usage, or
evidence transitions. A pre-M6B-2 fixture verifies as `PRE_M6B2_SESSION` with
absent condition and provider sections.

Final verification: M6B-3 tests **20 passed**; required regression matrix
**314 passed**; full suite **1,345 passed, 1 skipped**, exit **0**;
repository-wide Ruff exit **0**. The one skip is the pre-existing manual
Ollama live smoke test. All provider evidence was produced by deterministic
local fake transports; no live provider or external service was contacted.

No commits, resets, deployments, dependency installations, or next-milestone
work were performed. The workspace remains dirty as inherited.

## B. File-level change inventory

| File | Change |
|---|---|
| `src/agent_eval/evidence_bundle/__init__.py` | Public exports for export, verify, reconstruct, and bundle errors. |
| `src/agent_eval/evidence_bundle/canonical.py` | Canonical JSON/JSONL bytes, SHA-256 helpers, safe relative paths, atomic file/directory staging and commit. |
| `src/agent_eval/evidence_bundle/schema.py` | Schema/version constants, artifact layout, integrity paths, declared limitations. |
| `src/agent_eval/evidence_bundle/redaction.py` | Central recursive redaction, endpoint handling, receipts, policy document. |
| `src/agent_eval/evidence_bundle/export.py` | Authorized snapshot export, artifact assembly, counts, manifest, integrity, atomic commit. |
| `src/agent_eval/evidence_bundle/verify.py` | Layered offline verifier, integrity and semantic checks, digest pinning, promotion recheck. |
| `src/agent_eval/evidence_bundle/reconstruct.py` | Offline reconstruction with explicit `absent_data`. |
| `src/agent_eval/probes/access.py` | `SessionAccessService.evidence_records()`: one authorized transaction returning session, events, checkpoints, and linked tool records. |
| `src/agent_eval/cli.py` | `evidence export|verify|reconstruct` command group. |
| `src/agent_eval/sdk/__init__.py` | Lazy SDK exports and error types. |
| `tests/unit/test_m6b3_evidence_bundle.py` | 20 M6B-3 tests. |
| `tests/unit/test_m5_cli_isolation.py` | Registered-command inventory includes the three new evidence commands. |
| `docs/m6b3-evidence-bundle-schema.md` | Normative schema and field reference. |
| `docs/m6b3-completion.md` | This A–K report. |

Generated, gitignored artifacts:

```text
artifacts/m6b3/example-bundle/
artifacts/m6b3/verification/01-example-verify.json
artifacts/m6b3/verification/02-pinned-verify.json
artifacts/m6b3/03-reconstruction.json
artifacts/m6b3/tamper/hash-only/
artifacts/m6b3/tamper/01-hash-only-verify.json
artifacts/m6b3/tamper/resealed-reorder/
artifacts/m6b3/tamper/02-resealed-reorder-verify.json
artifacts/m6b3/README.md
```

No F5.1 promotion function, M5 tenant-isolation path, M6B-1 attribution format,
M6B-2 budget authority, M2 transport, or M3 authentication code was edited.
Protected-file hashes checked against the M6B-2 inventory remain identical:
`validation.py`, `probes/session_validation.py`, `probes/resources.py`,
`security/provider_transport.py`, `probes/persistence.py`, and
`probes/manifest.py`.

## C. Example bundle

The example is a persisted adaptive session using the deterministic fake
provider transport from the test suite. It is not a live experiment.

```text
example-bundle/
  manifest.json
  summary.json
  integrity.json
  redaction.json
  conditions/experiment-manifest.json
  probes/probes.jsonl
  invocations/invocations.jsonl
  tool-executions/tool-executions.jsonl
  candidates/candidates.jsonl
  validations/validations.jsonl
  events/events.jsonl
  checkpoints/checkpoints.jsonl
  checkpoints/latest.json
```

| Fact | Value |
|---|---|
| Bundle digest | `e8b31445f28cf2a392203947fca7cce766376d1de13709b7e3e5eecdc84f7dd4` |
| Experiment | `session_s:b069aead-891f-4f29-88c0-7d500881e0c5` |
| Probes | 1 executed |
| Provider invocations | 3 settled, `ACTUAL_REPORTED`, 150 tokens (120 input + 30 output) |
| Tool executions | 3 |
| Candidates | 1 |
| Validations | 1 (`INCONCLUSIVE`, candidate remains `REAL_AGENT_CANDIDATE`) |
| Events / checkpoints | 29 / 29 |
| Redactions | 58 (49 `PRIVATE_ENDPOINT`, 9 `SENSITIVE_KEY`) |
| Verification | `valid: true`, integrity `PASS`, internal consistency `PASS`, provenance `COMPLETE` |
| Provider authenticity | `NOT_ESTABLISHED` |
| Pinned verification | `expected_digest_match: true` |

The condition manifest is present and its recorded fingerprint is exported, but
the fingerprint is not recomputable from the redacted portable copy. Mutation of
the source database's mutable `SessionReport` cannot change the bundle: the
bundle is assembled from the latest durable checkpoint snapshot, events,
checkpoint references, and linked tool records.

## D. Integrity demonstration

Two deliberate attacks were captured under `artifacts/m6b3/tamper/`.

### D1. Hash-only modification

Appending a newline to `probes/probes.jsonl` without updating the integrity
manifest produced:

```text
valid: false
integrity: FAIL
errors:
  ARTIFACT_SIZE_MISMATCH
  ARTIFACT_HASH_MISMATCH
  ARTIFACT_RECORD_COUNT_MISMATCH
internal_consistency: PASS (not reached for the changed artifact)
```

### D2. Resealed semantic attack

Reordering the first two event records and then recomputing every artifact hash,
the manifest hash, and the bundle digest produced:

```text
valid: false
integrity: PASS
internal_consistency: FAIL
errors:
  EVENT_SEQUENCE_INVALID
  EVENT_CHAIN_BROKEN
```

This is the key distinction: the integrity manifest is a content check, not a
signature. An attacker who can rewrite the whole bundle can make the hashes
self-consistent. Sequence, chain, duplicate, linkage, and promotion checks still
detect known semantic tampering, but only an externally pinned digest
(`--expected-digest`) anchors the bundle to prior knowledge.

Additional M6B-3 tests detect a missing artifact, duplicate artifact
declaration, reordered records after resealing, duplicated records after
resealing, a missing event after resealing, a modified event payload that breaks
the digest chain, malformed top-level artifact types, a forged promotion
transition, and a forged provider-authentication claim.

## E. Offline reconstruction demonstration

`artifacts/m6b3/03-reconstruction.json` was produced with
`reconstruct_evidence_bundle(example-bundle)`. Its top-level facts:

```text
mode: OFFLINE_BUNDLE_ONLY
external_lookups: false
database_access: false
network_access: false
replayed_observations: false
source schema: argus.experiment-evidence/1
source digest: e8b31445f28cf2a392203947fca7cce766376d1de13709b7e3e5eecdc84f7dd4
```

Reconstructed counts match the bundle: 1 probe execution, 3 provider
invocations, 3 tool executions, 1 candidate, 1 validation, 29 events, 29
checkpoint references, and the latest full checkpoint snapshot.

`absent_data` explicitly reports:

| Section | Status | Meaning |
|---|---|---|
| `redacted_values` | `PARTIAL_REDACTION` | Some event payloads and the latest checkpoint contain redacted values; original digests are recorded but removed values are not reconstructable. |
| `provider_authenticity` | `NOT_ESTABLISHED` | Local records and hashes do not prove an external provider produced any response. |

The offline test monkeypatches `SessionPersistenceService.from_database_url` and
`socket.create_connection` to raise; both verification and reconstruction still
succeed. Reconstruction never reruns a probe or recomputes a historical
observation.

## F. Redaction report

Policy: `argus.experiment-evidence.redaction/1`.

The example bundle records 58 changes:

| Reason | Count |
|---|---:|
| `PRIVATE_ENDPOINT` | 49 |
| `SENSITIVE_KEY` | 9 |

Rules applied:

- All strings pass through the repository `SecretRedactor` patterns.
- Values under sensitive key names are replaced, except hash-like keys ending
  in `_sha256`, `_digest`, `_fingerprint`, or `_hash`.
- Endpoint hosts that are private, loopback, link-local, `localhost`, `.local`,
  `.internal`, or `.lan` become `[REDACTED_PRIVATE_HOST]`; userinfo is removed;
  ports, paths, and endpoint fingerprints are preserved.
- Each receipt records artifact, record index, JSON path, and reason. Removed
  values are never recorded.

Verification warns `PARTIAL_REDACTION` for redacted event payloads and the
redacted latest checkpoint, and `CONDITION_FINGERPRINT_NOT_RECOMPUTABLE` for the
redacted condition manifest. Original event/checkpoint digests are preserved
but are not recomputed where redaction changed the payload. The verifier also
checks that the redaction log itself does not contain a recognizable secret
(`REDACTION_LOG_CONTAINS_SECRET`).

The test `test_redaction_covers_nested_metadata_errors_and_endpoints` places a
bearer token and a literal test password inside nested metadata and an error
message, and a private endpoint plus fingerprint at the top level. Neither
secret appears in the redacted record or in `redaction.json`; the fingerprint
survives.

Absolute local execution paths (for example a validation working directory) are
environment metadata, not credentials, and are not rewritten unless they match
a secret pattern. The example uses neutral `/tmp` paths.

## G. Historical compatibility report

The historical test exports a session whose latest checkpoint omits
`experiment_manifest`, `manifest_fingerprint`, and the provider `resources`
ledger. The resulting bundle verifies as valid with:

```text
historical_compatibility.status = PRE_M6B2_SESSION
condition manifest status      = ABSENT
provider usage status          = ABSENT
provider invocations           = []
absent_data                    = condition_manifest, provider_invocations
provider authenticity          = NOT_ESTABLISHED
```

No manifest, provider identity, seed, configuration, provider usage, evidence
transition, or promotion is inferred. Pre-M6B-1 records are likewise passed
through only as recorded; checks that require fields the source schema never
recorded are not invented.

Classification rules (`CURRENT`, `PARTIAL_M6B2_RECORDS`, `PRE_M6B2_SESSION`,
`MIXED_HISTORICAL`) are documented in the schema.

Caveat: this compatibility evidence uses a synthetic persisted checkpoint that
removes current fields. No genuine pre-M6B-1 database snapshot exists in the
workspace (the active instance database has zero evaluation sessions). The
absence-driven code path is exercised, but migration of arbitrary historical
rows remains unproven.

## H. SDK and CLI

SDK:

```python
from agent_eval.sdk import (
    BundleVerificationError,
    export_evidence_bundle,
    reconstruct_evidence_bundle,
    verify_evidence_bundle,
)

report = verify_evidence_bundle("artifacts/m6b3/example-bundle")
assert report["valid"] is True
assert report["checks"]["provider_authenticity"]["status"] == "NOT_ESTABLISHED"

rebuilt = reconstruct_evidence_bundle("artifacts/m6b3/example-bundle")
assert rebuilt["mode"] == "OFFLINE_BUNDLE_ONLY"
```

`export_evidence_bundle(access, session_id, output, overwrite=False)` requires a
`SessionAccessService`; it is the only operation that reads the database.
`verify_evidence_bundle(path, expected_digest=None)` and
`reconstruct_evidence_bundle(path, require_valid=True)` are offline.
`BundleVerificationError` carries the verification report when reconstruction
refuses an invalid bundle.

CLI:

```sh
argus evidence export SESSION_ID --output BUNDLE_DIR [--overwrite] [--db-url URL]
argus evidence verify BUNDLE_DIR [--expected-digest SHA256]
argus evidence reconstruct BUNDLE_DIR [--output FILE]
```

`evidence verify` prints the full JSON report and exits `1` when the bundle is
invalid; `0` when valid. `evidence reconstruct` refuses an invalid bundle and
writes JSON to stdout or `--output`. Export requires an authorized owned session
and fails rather than following symlinks or replacing a non-empty directory
unless `--overwrite` is given.

## I. Exact test report

All commands ran from `/home/krishna/Desktop/argus`.

| Command | Result | Exit |
|---|---|---:|
| `ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b3_evidence_bundle.py` | 20 passed in 9.18s | 0 |
| `ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b3_evidence_bundle.py tests/unit/test_p5_6f6_1_adaptive_session.py tests/unit/test_p5_6f6_4_durable_session.py tests/unit/test_p5_6f5_validation.py tests/unit/test_p5_6f5_1_independence.py tests/unit/test_m6b1_integrity.py tests/unit/test_m6b2_resources.py tests/unit/test_m5_cli_isolation.py tests/unit/test_phase5_sdk.py tests/unit/test_cli.py` | 314 passed in 47.92s | 0 |
| `python -m ruff check .` | All checks passed | 0 |
| `ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration timeout 1200s python -m pytest -q -ra tests` | 1,345 passed, 1 skipped in 310.37s | 0 |

The focused matrix covers M6B-3, session report behavior, durable persistence,
F5.1 validation and independence, M6B-1 attribution integrity, M6B-2 resource
and budget behavior, M5 CLI tenant isolation, SDK, and CLI.

The one skip is
`tests/integration/test_p5_6f6_2_real_agent_adapter.py:874`, the pre-existing
manual test requiring a running Ollama instance
(`ARGUS_RUN_OLLAMA_SMOKE=1`). It is not counted as a passing test.

An earlier focused run surfaced one expected caller break: the M5 command
inventory asserted the exact pre-M6B-3 command set and rejected the three new
`evidence` commands. The inventory was updated and the complete focused matrix
was rerun from scratch; the numbers above are the rerun.

The M6B-3 test module covers roundtrip, offline-only behavior, modified/missing/
duplicated/reordered records including resealed attacks, digest pinning,
deterministic repeated exports, atomic and path-safe output, nested redaction,
redaction honesty, validation promotion recheck, forged promotion, forged
provider-authentication claims, historical absence, malformed artifact types,
and SDK/CLI contracts.

## J. Remaining findings

1. **In-bundle hashes are not a signature.** A fully rewritten bundle can be
   resealed. Semantic checks catch known reorder, duplication, chain, linkage,
   and promotion attacks, but an externally pinned digest is the only anchor to
   prior knowledge. `--expected-digest` is provided for that purpose.
2. **Provider authenticity remains unestablished by design.** Hashes and local
   provider/resource records do not prove an external provider produced a
   response. External attestation is outside this schema and is never claimed.
3. **Redacted payloads are not reconstructable.** Original event/checkpoint
   digests are retained, but verification reports `PARTIAL_REDACTION` and does
   not recompute originals where the portable payload changed.
4. **Historical evidence is synthetic.** The absence-driven path is tested with
   a persisted fixture that omits M6B-2 fields. A genuine legacy database
   snapshot was not available, so arbitrary old-row migration remains unproven.
5. **Only the latest checkpoint retains a full snapshot.** Older checkpoints are
   reference-only with recorded digests and event links; this is declared in
   every bundle and in reconstruction.
6. **Hashes do not prove truth.** Validation independence and promotion are
   rechecked from recorded attempt metadata under F5.1 rules; that checks rule
   application, not whether an observation is true or independently obtained.
7. **Undeclared files are warnings, not errors.** A file added beside a valid
   bundle is reported as `UNDECLARED_ARTIFACT` but does not by itself invalidate
   the manifest-covered content.
8. **Local execution paths may remain.** Paths such as a validation root are
   environment metadata, not secrets, and are not rewritten unless they match a
   secret pattern. Apply an environment-specific sanitization step before
   publishing bundles outside the trust domain.
9. **No live-provider experiment was performed.** All example and test provider
   evidence uses deterministic fake transports or local fake servers, as
   required for this milestone.

## K. Verdict

**ACCEPTED WITH CAVEATS**

The M6B-3 implementation meets the requested export, verification, and offline
reconstruction requirements, preserves the prior milestone semantics, and
passes the required regression and full-suite checks. The caveats are the
inherent trust limits above: a resealable in-bundle manifest cannot authenticate
provider truth, redaction makes some original payloads non-reconstructable, and
historical compatibility is demonstrated with a synthetic absence fixture rather
than a genuine legacy database.

No work on the next milestone was started.
