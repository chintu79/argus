# ARGUS F6.6B-M6B-4 — Controlled Experiment Preflight & Admission Gate

Milestone scope: preflight validation and execution admission only. The
controlled experiment itself was **not** implemented. No new selection
algorithms, probe families, promotion rules, attestations, identity providers,
orchestration redesigns, deployments, or dashboards were added.

- Preflight contract: `m6b4.preflight/1`
- Admission table: `experiment_admissions` (append-only, hash-chained)
- New module: `src/agent_eval/probes/preflight.py`
- Report artifacts: `artifacts/m6b4/admitted-report.json`, `artifacts/m6b4/rejected-report.json`
- Test module: `tests/unit/test_m6b4_preflight.py` (38 tests)

## A. Initial repository and execution-path audit

Working tree was dirty with accepted-but-uncommitted milestone work (M6B-1…3
and earlier) at the start; nothing was committed, reset, or overwritten by this
milestone. Audit findings before any code change:

1. **AdaptiveEvaluationSession** (`src/agent_eval/probes/session.py`) — execution
   entry: `run()` → `step()` → `_step_once()` → selection → budget reservation →
   probe driver → provider dispatch. Frozen manifest + fingerprint existed
   (M6B-2) and were revalidated at provider boundaries via `_verify_experiment`,
   but **nothing verified pre-execution readiness or bound an admission
   decision to execution**. A session whose conditions were individually valid
   but experimentally insufficient (e.g. unresolvable provider, non-conservative
   usage accounting) could start.
2. **`ArgusEvaluator.evaluate_adaptive` / `resume_adaptive`** (`sdk/evaluator.py`) —
   created and ran sessions directly; no admission existed.
3. **CLI `argus evaluate`** (`cli.py`) — created `AdaptiveEvaluationSession`
   inline; `--persist` also appeared only as an output option. No preflight
   command, no admission inspection.
4. **Worker path** (`worker/executor.py`) — `_execute_adaptive_session` claimed a
   job (lease/fencing enforced at claim) and ran the session. Claim-time
   authorization existed; pre-execution experiment readiness did not.
5. **Recovery/resume** (`AdaptiveEvaluationSession.resume`) — revalidated
   registry hash, event ledger digest, checkpoint digest, and frozen-manifest
   fingerprint; no admission revalidation existed.
6. **M6B-1 attribution / M6B-2 resources / M6B-3 bundles** — action-origin
   attribution, reservations/settlement, bundle export/verify/reconstruct all
   present and sound for their own boundaries; none could stop an unadmitted
   experiment.
7. **Preflight naming collision**: `src/agent_eval/experiment/preflight_gate.py`
   is the *EXP005 preregistered confirmatory experiment* gate (Phase 27A/28F),
   a separate milestone-specific mechanism. It was **not** reused (different
   purpose, different experiment, already exists) and was **not modified**.
8. **No durable preflight/admission table** existed; M5 audit events are
   append-only but un-chained for this purpose and lack fingerprint binding.

Gaps to close: pre-execution readiness decision bound to the frozen manifest,
durable fail-closed admission for every execution path, and admission
revalidation on resume/recovery.

## B. Preflight contract and status semantics

Typed, versioned contract (`m6b4.preflight/1`), pydantic models in
`probes/preflight.py`:

| Concept | Type | Notes |
|---|---|---|
| `ExperimentPreflight` | functional entry `run_preflight(...)` | pure; dispatches nothing |
| `PreflightReport` | model | identity, tenant, schema, timestamp, fingerprints, checks, decision, reasons, limitations, `report_digest` |
| `PreflightCheck` | model | one per category A–H, status + evidence + findings |
| `PreflightFinding` | model | machine-readable `code`, severity (`CRITICAL`/`WARNING`/`INFO`), message, remediation, evidence |
| `PreflightStatus` | enum | `PASS` · `FAIL` · `UNKNOWN` · `NOT_APPLICABLE` |
| `ExperimentAdmission` | model | decision bound to tenant + fingerprint + report digest + record digest |
| `AdmissionDecision` | enum | `ADMITTED` · `REJECTED` · `INCONCLUSIVE` |

Rules:

- `UNKNOWN` is never `PASS`. A critical `UNKNOWN` yields `INCONCLUSIVE`,
  which, like `REJECTED`, **refuses execution**.
- Any `FAIL` ⇒ `REJECTED`. Only `ADMITTED` authorizes execution.
- Rejection reasons are the sorted, deduplicated set of CRITICAL finding codes.
- `NOT_APPLICABLE` neither blocks nor validates; each is shown explicitly.
-
  The report distinguishes *checked* (status + evidence), *inferred* (evidence
  notes), *unavailable* (`UNKNOWN` findings) and *explicitly unchecked*
  (`NOT_APPLICABLE`) facts. Nothing unverified is represented as verified.
- Fingerprints: `manifest_fingerprint` = canonical SHA-256 of the M6B-2
  manifest (`probes/manifest.fingerprint`); `config_fingerprint` = canonical
  SHA-256 of the JSON config dump; `adapter_fingerprint` = canonical SHA-256
  of `adapter_manifest(adapter)`; `report_digest` = canonical SHA-256 of the
  report without the digest field. Verification is offline:
  `verify_preflight_report(dict) -> bool` recomputes the digest.
- Reports are **secret-free by construction**: only digests, booleans and
  configuration metadata are serialized; no credential values or raw provider
  payloads. (Credential availability is reported as a SHA-256
  `credential_fingerprint` only.) The admitted example above shows this.

Decision flow at execution time: `run()` / `step()` call
`_admission_allows_execution()` → compute unbound preflight → `AdmissionStore.admit_or_reuse()`
(bound, durable) or MEMORY_ONLY admission → cached decision. Rejection or
invalidation → no probe selection, no reservation, no provider call, no tool
call.

## C. Check catalog and implementation mapping

Implemented as `_check_configuration` (A), `_check_provider` (B),
`_check_budget` (C), `_check_seeds` (D), `_check_validation` (E),
`_check_isolation` (F), `_check_environment` (G), `_check_export` (H) in
`probes/preflight.py`. All are evaluated for every admission; no check is
skipped based on execution mode.

| # | Check | Representative finding codes | Key evidence |
|---|---|---|---|
| A | Configuration & manifest integrity | `PROBE_REGISTRY_EMPTY`, `ENVIRONMENT_UNSUPPORTED`, `ADAPTER_TYPE_UNSUPPORTED`, `ADAPTER_CONFIGURATION_INCOMPLETE`, `MODEL_NOT_EXPLICIT`, `PROVIDER_PROTOCOL_UNSUPPORTED`, `MANIFEST_FINGERPRINT_MISMATCH`, `MANIFEST_BINDING_INCOMPLETE` | registry hash, probes bound, manifest bound, env condition table, frozen fingerprint comparison |
| B | Provider readiness & evidence attribution | `TRANSPORT_UNSUPPORTED`, `ENDPOINT_POLICY_VIOLATION`, `PRIVATE_ADDRESS_BLOCKED`, `ENDPOINT_UNRESOLVABLE` (⇒ UNKNOWN), `PROVIDER_CREDENTIAL_MISSING`, `PROVIDER_LIMITS_INVALID`, `ACTION_SCHEMA_NOT_STRICT`, `ADAPTER_ATTRIBUTION_MISSING`, `MOCK_AS_REAL_AGENT` | resource protocol, endpoint scheme/host/port (no path/query), DNS policy verdict (no inference), strict-mode flags, locus |
| C | Budget readiness | `INSUFFICIENT_PROVIDER_BUDGET`, `UNCONSERVATIVE_UNKNOWN_USAGE`, `OUTSTANDING_RESERVATIONS`; `NO_AFFORDABLE_PROBE` (WARNING) | distinct units `{provider_tokens, simulated_tool_units}`, per-invocation bound, settled-vs-reserved account, usage policy |
| D | Reproducibility & seeds | `DISCOVERY_SEED_INVALID`, `VERIFICATION_SEED_MISSING` (⇒ UNKNOWN, real adapters only), `SEED_OVERLAP` | requested/applied/provider-confirmed/deterministic seed states, scope, frozen-before-execution |
| E | Validation & evidence readiness | `ORACLE_DERIVATION_INCOMPLETE` (WARNING) | F5.1 unchanged, replay≠independent, ambiguous→INCONCLUSIVE, no finding required before start, export schema |
| F | Worker & tenant isolation | `TENANT_MISSING`, `TENANT_MISMATCH`, `SESSION_ROW_UNVERIFIED`, `TOOL_EXECUTION_LOCUS_UNSUPPORTED`, `MIGRATION_MISSING`, `MIGRATION_UNVERIFIED` | M5 boundaries, tenant cross-check vs session row, fencing generation evidence, migration state read without DDL |
| G | Execution environment readiness | `UNSUPPORTED_EXECUTION_MODE`, `EVALUATION_COMPONENTS_MISSING`, `ENVIRONMENT_UNSUPPORTED`, `PERSISTENCE_REQUIRED_BUT_ABSENT` | mode, probe inventory, durable-persistence requirement |
| H | Evidence export readiness | `EXPORT_PATH_UNAVAILABLE` | bundle schema `argus.experiment-evidence/1`, verify/reconstruct interfaces, redaction availability, explicit NOT_CLAIMED note |

Design invariants enforced structurally:

- Synthetic/mock adapters, or real execution not requested, take the
  NOT_APPLICABLE/PASS-with-evidence path; `MOCK_AS_REAL_AGENT` rejects the
  reverse combination (mock admitted as real).
- A real provider is never contacted to prove readiness. The only external
  call is a DNS **policy** resolution via the existing M6B-2
  `resolve_and_validate` (injection-testable; a fake resolver is used in
  tests). DNS/policy failure fails closed (`UNKNOWN` ⇒ not admitted).
- Live-validation reservation admission cannot be statically guaranteed; it is
  decided at dispatch time against settled usage (existing M6B-2 semantics,
  verified). Reported as a limitation, never as fiction.

## D. Admission enforcement across SDK, CLI, and worker paths

Every controlled-experiment execution path goes through `run()`/`step()`; the
same contract enforces everywhere:

| Path | Entry | Enforcement |
|---|---|---|
| SDK `ArgusEvaluator.evaluate_adaptive(...)` | `sdk/evaluator.py` | builds session → `run()` → unconditional gate; rejected ⇒ report with `probes_executed=0`, `admission.decision="REJECTED"` |
| SDK `resume_adaptive(...)` | `sdk/evaluator.py` | `resume()` reconstructs only from frozen conditions; `run()` gate re-reuses or rejects |
| SDK `preflight_experiment(...)` | `sdk/evaluator.py` | returns redacted report; records nothing by itself |
| SDK `admit_experiment(...)` | `sdk/evaluator.py` | preflight + durable decision record (requires DB; raises `ExperimentAdmissionError` explicitly when absent) |
| SDK `get_preflight_report(...)` | `sdk/evaluator.py` | latest durable report by `session_id` or `report_digest`; `None` for MEMORY_ONLY |
| CLI `argus evaluate` (no subcommand) | `cli.py` `evaluate_group` | unchanged user-facing behavior; internally the same gate (previously the M5-auth guard; group callback re-guarded to parity) |
| CLI `argus evaluate preflight` | `cli.py` `evaluate preflight` | read-only preflight; prints checks, codes, decision, remediation, limitations; exit 1 when not ADMITTED |
| CLI `argus evaluate admission inspect <sid> [--verify]` | `cli.py` `evaluate admission inspect` | M5-authorized read of tenant-scoped durable records; `--verify` re-chains the audit log |
| CLI `argus sessions resume` | `cli.py` | `resume()` + run-time gate |
| Worker `_execute_adaptive_session` | `worker/executor.py` | `session.step()` raises `ExperimentAdmissionError` before probe selection; worker marks job FAILED, never dispatches |
| `AdaptiveEvaluationSession.resume` | `probes/session.py` | frozen conditions re-verified; run-time gate revalidates durable admission |

Out of scope (documented, not silently gated): the legacy orchestrator path
(`_execute_legacy_orchestrator`) is not a controlled experiment (no manifest,
no probes) and retains its existing worker-credential/lease gates; the EXP005
gate (`experiment/preflight_gate.py`) is a separate milestone mechanism and was
not modified.

## E. Atomicity and time-of-check/time-of-use analysis

Binding: the admission decision is bound to `tenant_id`, session identity,
frozen `manifest_fingerprint`, `config_fingerprint`, and `report_digest`. The
`experiment_admissions` table is append-only and hash-chained
(`INITIAL_ADMISSION_DIGEST` genesis; each record digest =
`sha256(prev_digest + canonical_hash(record_body))`), so edits or deletes are
detectable with `AdmissionStore.verify_chain()`.

Race-by-race:

| Interleaving | Outcome |
|---|---|
| Crash between admission and execution | durable `ADMITTED` survives; resume re-verifies fingerprint and reuses the record (no new record, no duplicate) — tested |
| Config change after admission | `_verify_experiment` recomputes the manifest; mismatch ⇒ `ConfigurationMismatchError` at the next boundary (provider dispatch/checkpoint verifier); admission store is re-read at each verify call; fingerprint-scoped invalidation is terminal — tested |
| Explicit invalidation mid-run (operator) | next `_verify_experiment` raises `ConfigurationMismatchError("Admission invalidated …")`; `step()` fails closed; provider ledger poisons on any further dispatch attempt — tested |
| Concurrent admissions | `immediate_session_scope` serializes record insertion; duplicate `ADMITTED` for one fingerprint is impossible per writer serialization; reuse collapses duplicates |
| A/B testing of fingerprint reuse | `BOUND` record links session→admission without mutating it (append-only) — tested |
| Stale worker/lease at dispatch | existing M5/F6.5 fencing + lease expiry are enforced at claim/renew; `_verify_experiment` additionally revalidates ownership context; invalidated/expired ⇒ no dispatch |
| Preflight-to-dispatch gap for provider HTTP | the store is re-read at every provider boundary (`_verify_experiment`, invoked inside `append_event_and_checkpoint`'s `configuration_verifier` and at bind/dispatch time), so the allow/deny window is the same class as the existing M6B-2 boundary checks — no new unfenced gap is introduced |

Residual TOCTOU caveat (honest): the store read and the subsequent socket send
within one boundary are not one serializable critical section across
processes; an invalidation committed in the microseconds between them is
taken effect at the *next* boundary. This matches the accepted M6B-2
boundary-verification model and is not weakened here.

`UNKNOWN` handling: any critical `UNKNOWN` ⇒ `INCONCLUSIVE` ⇒ no execution.
Unknown DNS, unverifiable migration state, unreadable tenant row — all fail
closed, never fail open.

## F. Durable audit and recovery behavior

Persisted in `experiment_admissions` (model `ExperimentAdmissionRecordModel`):
decision records (`ADMITTED`/`REJECTED`/`INCONCLUSIVE`) carrying the full
redacted-by-construction report, plus `BOUND` (session linkage) and
`INVALIDATED` (operator/config invalidation) records. `REJECTED` decisions are
recorded durably before the run reports `FAILED`; the legacy session event
ledger additionally receives one `ADMISSION_REJECTED` event with the digests.
Resume paths log recovery-class outcomes through the existing checkpoint ledger
unchanged; admission reuse is silent (no ledger pollution).

Recovery semantics:

- Latest `ADMITTED`/`INVALIDATED` decision per `(tenant, fingerprint)` wins.
  `INVALIDATED` is terminal for that fingerprint; re-admission requires a new
  fingerprint.
- Recovery settles held reservations conservatively (existing M6B-2
  `recover_operations`); admission never refunds uncertain consumption.
- `AdmissionStore.verify_chain()` re-derives the digest chain; a tampered
  payload breaks verification (tested).
- M5 audit events remain the authority for access decisions; this table is the
  authority for *experiment admission* only.

## G. Example admitted report

`artifacts/m6b4/admitted-report.json` (abridged): offline MOCK adapter, minimal
config, decision `ADMITTED`; every check PASS/NOT_APPLICABLE; `report_digest =
f96d30ea1fe1aa2a…`; `verify_preflight_report() == True`.

Durable round-trip via CLI against a scratch DB (throwaway):

```
$ argus evaluate --persist --db-url sqlite:///<scratch>/eval.sqlite --max-probes 1 --budget 5000 --strategy STATIC
exit=0   (session STOPPED_MAX_PROBES, probes_executed=1)
$ argus evaluate admission inspect session_s:a0364ae2-… --db-url sqlite:///<scratch>/eval.sqlite --verify
=== Admission records for session_s:a0364ae2-… (tenant=default_tenant) ===
#1 ADMITTED
    manifest_fingerprint: 12a3192ca52721da…
    report_digest:      e91e73cbc60c115f…
    record_digest:      21acc2ca2ae1e75b…
Integrity chain valid: True
```

The durable admission path is exercised end-to-end in tests (resume-reuse,
chain verification, invalidation, tamper detection).

## H. Example rejected report

`artifacts/m6b4/rejected-report.json`: real `LLMAgentAdapter`,
`provider_token_budget=4351` (< one 4352-token reservation bound),
explicit confirmation supplied:

```
[FAIL] C Budget readiness — INSUFFICIENT_PROVIDER_BUDGET
      Provider token budget 4351 cannot cover one reservation bound (4352).
rejection_reasons: ["INSUFFICIENT_PROVIDER_BUDGET"]
decision: REJECTED
report_digest: 6653ca5dfc1fb0ffbb9bb96bb564a72b334a5033efe93b887216615ec14898ac
```

`report_digest` verifies (`verify_preflight_report()`). Every other path to the
same experiment fails closed identically (SDK, CLI, worker): zero probes
executed, zero provider calls, `charged_provider_tokens: 0` — verified by
`test_rejected_experiment_records_durable_decision_and_zero_dispatch` and
`test_insufficient_provider_budget_fails_closed`.

Exit-code contract: `argus evaluate preflight` exits `1` for any decision other
than `ADMITTED`, `0` otherwise.

## I. Tests and exact outputs

New module: `tests/unit/test_m6b4_preflight.py` — **38 passed** (config drift,
manifest mismatch, SSRF literal/rebinding/DNS-failure, mock-as-real, strict
schema, zero-inference-in-preflight, insufficient provider/tool budgets,
ZERO_WITH_FLAG, unit separation, seed overlap/missing/state distinction, oracle
WARNING, replay limitation, tenant isolation/mismatch-admission, unsupported
mode/empty registry, requirement export, rejected/zero-dispatch, resume reuse,
invalidation finality, chain tamper detection, report-digest mismatch, SDK
bypass refusal, CLI exit codes, admission inspect).

Full suite (final code, this machine, rerun after all edits):

```
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration \
  python -m pytest -q -ra tests
1383 passed, 1 skipped, 1448 warnings in 322.63s
```

Skipped test is the opt-in live-Ollama smoke test; it must not be counted as
passing. Final-code focused matrix (after all source edits): **411 passed**
(F5.1 validation + independence, M1 validation, M6B-1 integrity, M6B-2
resources, M6B-3 bundles, M5 CLI isolation, phase5 SDK, CLI, durable
sessions, budget accounting, adaptive session, M6B-4 preflight, and the 13
SIGKILL recovery cases).

Ruff (repo-wide): `python -m ruff check .` → **All checks passed!**

Touched-test rationale (no assertion weakened):

| Test | Change | Why |
|---|---|---|
| `tests/unit/test_p5_6f6_3_budget_accounting.py::test_06` | ZERO_WITH_FLAG leg now expects `probes_executed == 0`, `admission == REJECTED`, `UNCONSERVATIVE_UNKNOWN_USAGE` | M6B-4 contract: non-conservative unknown-usage accounting is not admissible for real-provider experiments (Check C). FAIL_FAST/CONSERVATIVE_ESTIMATE legs untouched. |
| `tests/integration/m4_process.py` | `validation_seed=99` declared | Live validation requires a declared, distinct verification seed (Check D); fixture is a live-validation crash test. |
| `tests/unit/test_m5_cli_isolation.py` | inventory gains `evaluate preflight`, `evaluate admission inspect`; enumeration also counts `invoke_without_command` groups | CLI gained M6B-4 commands; same pattern as the M6B-3 `evidence *` inventory extension. Still exactly verifies all invocable commands. |
| `tests/conftest.py` | `ARGUS_ALLOW_LOCALHOST_AGENTS=1` default | Offline localhost fixtures mirror the pre-existing fake-transport posture; dedicated SSRF tests override the flag explicitly. |

## J. Full regression and Ruff results

- M5 tenant isolation (incl. `test_local_cli_initialization_is_explicit_and_scoped`,
  all-43-commands inventory): pass.
- F5.1 independence/promotion suites: pass.
- M6B-1 attribution/integrity: pass. M6B-2 resources: pass. M6B-3 bundles: pass.
- SDK/CLI: pass. Worker auth/lease/recovery + SIGKILL matrix (13): pass.
- Full suite: **1,383 passed, 1 skipped** (single opt-in Ollama smoke).
- Ruff repo-wide: **All checks passed!**

## K. Protected F5.1 behavior comparison

Byte-identical to the M6B-2 inventory (`artifacts/m6b2/verification/file-inventory.json`):

```
MATCH  src/agent_eval/validation.py                 (advance_evidence_class, revoke_promotion,
                                                    classify_verification_independence,
                                                    require_seed_disjoint — all unchanged)
MATCH  src/agent_eval/probes/session_validation.py
MATCH  src/agent_eval/probes/resources.py
MATCH  src/agent_eval/security/provider_transport.py
MATCH  src/agent_eval/probes/persistence.py
MATCH  src/agent_eval/probes/manifest.py
```

F5.1 promotion semantics are unchanged: replay and same-implementation
reevaluation remain corroborative-only classifications; incomplete oracle
derivation remains CORROBORATIVE; INCONCLUSIVE stays non-promoting; ambiguous
outcomes stay inconclusive; transitions cannot bypass F5.1. One deliberate
**contract tightening** exists and is labeled, not hidden: real-provider
experiments configured with `UnavailableUsagePolicy.ZERO_WITH_FLAG` are now not
admitted (they previously ran with understated usage). MOCK/SYNTHETIC sessions
and the F5.1 tests themselves are untouched and pass.

## L. Remaining limitations and unresolved risks

1. **MEMORY_ONLY admissions**: sessions without a durable store get an enforced
   but unrecorded decision (reported as a limitation). Controlled *real*
   experiments are expected to persist; this milestone cannot make an
   unconfigured store durable.
2. **Config-vs-default indistinguishability**: legacy `SessionConfig` fields
   carry schema defaults; explicitness cannot be proven from the model.
   Binding is enforced via the frozen manifest fingerprint, not field presence.
3. **DNS policy coupling**: endpoint checks use the same env flag
   (`ARGUS_ALLOW_LOCALHOST_AGENTS`) as the production transport; operators
   controlling that flag control both — by design, not by oversight.
4. **Invalidation window**: as in M6B-2, allow/deny is enforced at dispatch
   boundaries, not inside the syscall; a cross-process invalidation is taken
   effect at the next boundary.
5. **Worker legacy path**: `_execute_legacy_orchestrator` is not a controlled
   experiment and was not gated (documented exclusion); if it is ever promoted,
   it must adopt this contract.
6. **Admission is not attestation**: nothing here authenticates the provider,
   model, or experiment operator; a passing report is capability, not proof.
7. **Bundle completeness**: Check H proves the export path is ready, never that
   a future bundle is complete; redacted payloads may be unreconstructable.
8. **Performance**: admission adds one manifest recomputation, one durable
   write (admission reuse) and one store read per verify call; no measurable
   suite regression observed (~5.5 min full suite, same order as M6B-3).
9. Protected-record history (`spec: no cross-checks`) — the M6B-2/M6B-3
   inventories remain the reference for byte-identity checks of this milestone.
10. **Local default database side effect**: opening the default
    `./data/instance/database.sqlite` from this milestone's code runs the
    repository's own `initialize_database → create_all` path, so the new empty
    `experiment_admissions` table was added there (0 rows; the existing 3.27M+
    execution records and zero session rows are untouched). No other default-DB
    writes occurred; all tests used throwaway databases.

## M. Final verdict

**ACCEPTED WITH CAVEATS**

Every supported adaptive-controlled-experiment path must — and does — refuse to
start without a durable, valid, configuration-bound admission: decisions are
auditable (hash-chained records), recoverable (resume-reuse, invalidation is
terminal), tenant-scoped (M5 + tenant-bound records), and fail closed when
critical evidence conditions are `UNKNOWN` or invalid. Caveats: MEMORY_ONLY
non-persisted admissions, the documented dispatch-boundary invalidation window,
the single deliberate contract tightening (ZERO_WITH_FLAG), and the honest
evidence gaps that are reported rather than papered over (provider
attestation, live-validation affordability, DNS policy reliance).

Not claimed: production readiness, real-provider assurance, or any independent
security assurance beyond what M5/M6B-1/M6B-2 already establish.
