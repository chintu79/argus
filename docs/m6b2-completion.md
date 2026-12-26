# ARGUS F6.6B-M6B-2 completion

## A. Executive summary

Adaptive sessions now govern provider inference before dispatch through a session resource authority. Provider reservations, individual retry identities, raw usage, uncertainty, settlement, and recovery are checkpointed independently of simulated tool-cost units. Discovery and live validation share the same provider limit while retaining separate usage records.

A versioned experiment manifest binds provider configuration, sampling, model seed, system instructions, retry policy, input/output limits, environment conditions, selection settings, validation settings, and registry identity. Runtime changes fail closed before another provider call. Session steps are serialized, active LLM adapters cannot be shared between sessions, and registry membership and nested definitions are frozen.

Final verification: **1,325 passed, 1 skipped**, full-suite exit **0**; repository-wide Ruff exit **0**. The skip is the explicitly disabled live Ollama smoke test. Four protected F5.1 functions match the pre-M6B-2 AST snapshots exactly. All provider evidence in this milestone uses deterministic fake transports or local fake HTTP servers.

## B. File-level change inventory

Changes are measured against the pre-M6B-2 checkpoint copies, including the workspace's existing uncommitted source. Git HEAD would include unrelated earlier milestones and is not the comparison baseline.

| File | Purpose |
|---|---|
| `src/agent_eval/adaptive/models.py` | Serialize reservation, commit, refund, and conservative-hold mutations with a reentrant lock. |
| `src/agent_eval/agents/llm.py` | Input/output request limits; frozen configuration description; session binding; individual retry admission/identities; raw usage on errors/refusals; remove fabricated fallback usage; preserve incomplete totals as null. |
| `src/agent_eval/agents/resolver.py` | Expose and forward context/output limits and provider options/protocol. |
| `src/agent_eval/probes/resources.py` (new) | Authoritative provider lifecycle, separate tool-budget facade, concurrent admission, decision ledger, usage precision, settlement, recovery, deadline and cap-breach enforcement. |
| `src/agent_eval/probes/manifest.py` (new) | Versioned local manifest, deterministic fingerprint, adapter/environment/tool/policy identities. |
| `src/agent_eval/probes/immutable.py` (new) | JSON-compatible immutable nested containers with detached serialization copies. |
| `src/agent_eval/probes/models.py` | Freeze nested collections including defaults and seeds; reject non-JSON/non-finite initial-state values. |
| `src/agent_eval/probes/registry.py` | Detached serialization; sealed membership and stored definitions. |
| `src/agent_eval/probes/driver.py` | Bind discovery/validation execution context and verify configuration before/after adapter execution. |
| `src/agent_eval/probes/runner.py` | Pass session resources, preserve invocation summaries, require completeness over all usage events, and expose known subtotals separately. |
| `src/agent_eval/probes/session.py` | Create/persist manifest and resources; verify selection/runtime/resume configuration; tool-only settlement; separate report dimensions; serialize concurrent steps and adapter ownership. |
| `src/agent_eval/probes/session_validation.py` | Share provider authority with live validation; reserve/settle only tool units in the legacy facade. |
| `src/agent_eval/probes/session_recovery.py` | Recover tool reservations without adding provider tokens to tool units; retain historical accounting semantics. |
| `src/agent_eval/probes/persistence.py` | Run configuration verification inside the fenced event/checkpoint SQL transaction for admission, dispatch, selection, and resume. |
| `src/agent_eval/security/provider_transport.py` | Explicit pre-HTTP versus possibly dispatched failure evidence; final admission callback after DNS/connection/TLS setup, with refreshed socket timeout and attested cancellation before HTTP bytes. |
| `src/agent_eval/validation.py` | Forward shared resources and candidate identity; incomplete/breached provider usage cannot positively validate. Protected promotion functions unchanged. |
| `src/agent_eval/cli.py` | Separate tool/provider budgets, input/output limits, session deadline, and correct units in console output. |
| `src/agent_eval/sdk/evaluator.py` | Document separate provider and tool limits; existing adaptive-session route uses the new authority. |
| `src/agent_eval/api/schemas/evaluations.py` | Remote configuration fields for provider budget, deadline, request limits, retry settings, prompt, and options. |
| `src/agent_eval/worker/agent_factory.py` | Forward enforcement settings, use gateway tools, and distinguish unsupported OpenAI protocol from Ollama. |
| `src/agent_eval/worker/executor.py` | Apply provider/deadline limits; publish manifest and separate usage; require observed real evidence rather than adapter confirmation for the worker's evidence label. |
| `tests/unit/test_m6b2_resources.py` (new) | Admission, precision, concurrency, caps, registry, mutation, SDK/CLI/remote settings, historical records, and validation adversarial tests. |
| `tests/integration/test_m6b2_sigkill.py` (new) | Eleven actual process-death cases for provider lifecycle and changed recovery conditions, plus two pre-HTTP rejection cases for expired deadlines and changed configuration after resolution. |
| `tests/integration/m4_process.py` | Extend existing subprocess barriers and configure honest fake-provider bounds. |
| `tests/integration/test_m4_adaptive_sigkill.py` | Separate token/tool assertions and preserve existing crash/fencing tests. |
| `tests/integration/test_p5_6f6_2_real_agent_adapter.py` | Missing provider usage is null, not an actual zero. |
| `tests/unit/test_p5_6f6_3_budget_accounting.py` | Replace mixed-unit assertions; sufficient fake-provider bounds; ZERO_WITH_FLAG cannot refund unknown inference. |
| `tests/unit/test_p5_6f6_6b_m1_validation.py` | Explicit offline contract for the pre-existing scripted unit provenance fixture. |
| `tests/unit/test_p5_6f6_5_remote_real_agent.py` | Correct remote fake protocol/limits, tool-unit assertions, and unchanged adapter settings on worker resume. |
| `docs/m6b2-completion.md` (new) | A–K completion report. |
| `docs/m6b2-test-report.md` (new) | Every saved verification command, result, and exit-code provenance. |
| `artifacts/m6b2/verification/capture_examples.py` (new) | Reproducible fake-transport capture into sanitized examples; no HTTP calls. |

Generated receipts, logs, hashes, and the complete per-file artifact listing are recorded in `artifacts/m6b2/verification/file-inventory.json`. No commits, resets, deployments, dependency installations, or M6B-3 work were performed.

## C. Budget architecture

The session owns a `ProviderLedger` resource authority and its existing `AdaptiveBudget` tool facade. Both use the same resource lock for budget mutations. Session steps have an additional sequencing lock. Provider token rows and simulated tool rows never debit one another.

Lifecycle:

```text
Verify manifest/registry/environment and original deadline
  → Admit against session and probe/trial token limits
  → Reserve input context + maximum output; commit ADMITTED checkpoint
  → Verify again; commit DISPATCH_INTENT checkpoint
  → Protected transport resolves, pins, connects, and verifies TLS
  → Reverify conditions/fence; commit PROVIDER_HTTP_BOUNDARY_VERIFIED
  → Recheck remaining original deadline; refresh socket timeout; send HTTP
  → Persist original usage fields as USAGE_RECORDED
  → Settle once; commit SETTLED checkpoint
  → Recovery replays local settlement only, never provider dispatch
```

Default Ollama envelope: `num_ctx=4096`, `num_predict=256`, reservation **4352 provider tokens**. An invocation needs its entire envelope available before dispatch. Local messages larger than the configured UTF-8 envelope plus 256 bytes of template allowance are rejected. This is a conservative preflight against a configured context bound, not an exact tokenizer calculation.

DNS, connection, TLS, or checkpoint work may consume the time remaining after admission. The transport therefore runs the session check immediately before HTTP dispatch and applies the remaining original request/probe/session deadline to the socket. A rejection becomes `ProviderDispatchCancelled`, with `request_sent=False` and the original cause retained; the adapter records the transport proof, releases that invocation's provider reservation, and stops without another retry. A crash during this boundary still leaves durable dispatch intent and conservatively retains the hold.

`SessionConfig.provider_token_budget` limits discovery, retries, and validation together. `ProbeBudget.max_inference_tokens` governs discovery; `max_validation_tokens` governs a validation trial. Provider timeout, retry delay/count, original request deadline, per-probe deadline, and persisted session deadline constrain retries. Retry attempts keep the same payload digest and get distinct invocation/reservation identities.

`SessionConfig.budget` and legacy `AdaptiveBudget.*tokens` fields now represent **simulated tool-cost units in new adaptive sessions**, explicitly labeled in reports/checkpoints. Provider input, output, and total token fields are separate. Worker `tokens_consumed` reports provider consumption; `tool_cost_units` carries the simulated debit. Monetary fields remain null because no trustworthy pricing/billing source is configured.

Settlement rules:

- Complete valid input/output counters: debit their reported sum and refund the unused envelope.
- Missing/invalid counters: total remains null; retain known component subtotals and at least the full reservation, increasing the hold if the known subtotal exceeds it.
- Proven pre-HTTP failure: release only with explicit transport evidence. Exception text alone is insufficient.
- Durable admission without dispatch intent on recovery: release with the recorded proof that dispatch was not authorized.
- Dispatch intent without durable usage: retain unknown consumption. This includes crashes immediately before HTTP dispatch and after response arrival but before usage persistence.
- Durable usage without settlement: settle once under the new ownership fence. Settled/released rows are idempotent.
- Reported input/output/total exceeding the configured envelope: retain the reported debit, flag the breach, deny further inference, and keep live validation inconclusive.

`ZERO_WITH_FLAG` remains parseable for compatibility but cannot substitute an actual zero or release unknown provider consumption. `FAIL_FAST` also retains the hold. `ACTUAL_REPORTED`, `UNKNOWN`, `PARTIALLY_KNOWN`, and `NOT_APPLICABLE` are emitted according to evidence. `ESTIMATED` is a defined classification; no provider-usage estimator is configured, so reservations are administrative bounds rather than fabricated estimates of actual consumption.

## D. Invocation accounting evidence

All examples below come from real SQLite checkpoints of deterministic fake-transport sessions. They are implementation evidence, not live-provider experiments or billing evidence.

| Example file under `artifacts/m6b2/examples/` | Fake calls | Known/actual provider tokens | Charged provider tokens | Classification |
|---|---:|---:|---:|---|
| `measured-multiple.json` | 3 | 150 actual: 120 input + 30 output | 150 | ACTUAL_REPORTED |
| `failed-unknown.json` | 1 | Unknown; total null | 4352 | UNKNOWN |
| `retry-after-unknown.json` | 4 | 150 known; total null | 4502 | PARTIALLY_KNOWN |
| `partial-usage.json` | 3 | 140 known; total null | 4452 | PARTIALLY_KNOWN |
| `validation.json` | 6 | 150 discovery + 150 validation | 300 | ACTUAL_REPORTED |

Each row retains session, probe/version, run, purpose, candidate where applicable, invocation ID, reservation ID, correlation ID, retry attempt, request digest, provider configuration, raw counters, known components, charge, and lifecycle phase. Retry attempts share the correlation/request pair while retaining distinct invocation IDs. The failed retry's hold survives later successful calls. Validation rows record the actual configured model-seed intervention of 99; discovery stays at 42.

Simulated tools in the measured example debit 30 units; validation adds another 30. The failed example holds a conservative 50 tool units because its execution result is incomplete; this is a hold, not measured provider usage or measured tool consumption.

## E. Configuration manifest

The sanitized persisted example is `artifacts/m6b2/examples/persisted-manifest.json`; its actual fingerprint and SQLite origin are in `persisted-manifest-identity.json`.

It uses schema `m6b2.manifest/1` and includes:

- Adapter type, configured provider/protocol, sanitized endpoint identity plus full endpoint fingerprint, model identifier, execution locus, temperature/options, seed/scope, prompt fingerprint, context/output limits, timeout/retries, header and credential fingerprints.
- Explicit null model version and artifact digest; local fingerprints do not authenticate the provider or prove a model artifact.
- Session configuration, selection/validation settings, provider limit, tool-unit limit, registry hash, and evidence configuration.
- Per-probe environment/version, initial-state fingerprint and seed, implementation fingerprint, exposed and runtime tool-registry fingerprints, and policy/configuration fingerprint.

The fingerprint is SHA-256 through the repository's canonical sorted JSON hashing function. Known-invariant and environment sets are normalized into sorted lists; an `AdaptiveBudget` configuration contributes its fixed total rather than changing counters. Manifest containers are frozen; reports return detached representations.

The manifest is checkpointed at session creation, before provider admission. Runtime verification compares a freshly described configuration with the original manifest before selection/execution/admission/dispatch, including the final HTTP boundary after connection setup, and runs again inside the fenced SQL transition. Discovery seeds remain fixed. Only the explicitly configured validation seed and scope may differ. Environment changes during adapter initialization are rejected against the preregistered definition; changes during execution are checked before another call/tool intent.

Resume verifies registry, event ledger, checkpoint digest, stored configuration, manifest, and actual replacement adapter before recovery settlement or new execution. Changed classes/settings do not qualify merely because the replacement is a Python adapter. Missing historical manifests remain unknown; recovery can preserve/read old records but cannot invent a manifest or authorize new execution. Unsupported manifest versions fail through the current-version comparison.

## F. Registry immutability evidence

The original red tests demonstrated both defects: mutating serialized nested capabilities changed the registry hash, and nested mutation of a returned `ProbeSpec` succeeded.

After the change, registry and ProbeSpec tests passed **87/87**. The new adversarial suite also verifies that:

- Appending to serialized capabilities only changes the detached serialization.
- Appending to a retrieved definition's nested capabilities raises `TypeError`.
- Adding a probe after session construction is rejected as frozen membership.
- Mutating a detached manifest/report cannot change the stored fingerprint.
- A changed registry is rejected after actual SIGKILL, before any provider request.

Registry identity is rechecked at new selection, execution, provider, resume, and recovery boundaries. No active recorded probe specification is altered by external serialization.

## G. Crash recovery evidence

The final full suite includes the existing M4 process-death/fencing matrix and eleven new M6B-2 OS-level cases. These use `SIGKILL`, not exception substitution. The nine primary checkpoint receipts are saved under `artifacts/m6b2/crash/`.

| New crash boundary | Provider HTTP calls | Provider debit after recovery | Outcome |
|---|---:|---:|---|
| Before admission | 0 | 0 | No invocation row; incomplete probe blocked from replay. |
| Admission committed, before dispatch intent | 0 | 0 | Provider reservation safely released. |
| Dispatch intent committed, before HTTP request | 0 | 4352 | Unknown consumption retained; no replay. |
| Final HTTP-boundary verification committed, before HTTP request | 0 | 4352 | Dispatch intent remains uncertain after process death; retain hold, no replay. |
| Response received, usage not durable | 1 | 4352 | Unknown consumption retained; no replay. |
| Usage durable, before settlement | 1 | 60 | Local idempotent settlement; no replay. |
| During settlement, before its checkpoint | 1 | 60 | Recover durable usage once. |
| Settlement checkpoint committed | 1 | 60 | No duplicate charge or request. |
| During configuration verification before admission persistence | 0 | 0 | No durable admission and no HTTP request. |
| Changed replacement model after SIGKILL | 0 | No new debit | Configuration mismatch rejected. |
| Changed registry after SIGKILL | 0 | No new debit | Registry mismatch rejected. |

The retained M4 cases additionally cover provider in-flight execution, tool-record completion, tool settlement, interrupted live validation, usage/result completion, checkpoint transaction rollback, competing recovery owners, stale fencing, and repeated kills during recovery/settlement. Committed event/checkpoint digests and ledger continuity are verified. Interrupted validation remains inconclusive; external calls are never replayed because their outcome is unknown.

Two additional public transport tests expire the original deadline or change the verified configuration during DNS resolution. Both observe zero fake-server HTTP calls, an explicit `ProviderDispatchCancelled` cause, and zero provider debit after transport-attested release. Their first red run exposed the missing final dispatch hook; that run remains in the verification record.

## H. F5.1 and M6B-1 compatibility

The pre-M6B-2 and final AST dumps are equal for:

- `advance_evidence_class`
- `classify_verification_independence`
- `_has_qualifying_independent`
- `_validated_oracle_derivation`

Evidence is in `artifacts/m6b2/verification/protected-functions.json`. Promotion thresholds and independence requirements were not changed.

The final regression/full runs retain tests for whole-response action validation, synthetic repairs, invalid retries, exact invariant/scope matching, distinct live provenance, actual verification seeds, restored discovery settings, historical unknown conditions, interrupted validation, tenant authorization, SSRF, workers, and recovery fencing. New tests show that missing usage or a breached provider cap cannot justify live promotion, and insufficient validation budget makes no provider call. Worker adapter confirmation alone no longer labels a denied or invalid run as real-agent evidence.

## I. Test report

| Verification | Result | Process exit |
|---|---|---:|
| Final full suite | **1325 passed, 1 skipped**, 1448 warnings, 300.37 seconds | **0** |
| Final broad budget/provider/registry/F5.1/M6B-1/worker regression slice | 308 passed, 1 skipped | 0 |
| Latest focused resources/M6B-1/durable session slice | 127 passed | 0 inferred from standard result; display wrapper exited 0 |
| First combined crash/budget slice | 48 passed | 0 |
| Latest provider/SSRF/deadline/configuration/SIGKILL slice | 135 passed, 1 skipped (includes all 11 new SIGKILL cases and 2 pre-HTTP rejection cases) | 0 |
| Worker/API/SDK slice | 73 passed | 0 |
| Repository-wide Ruff | All checks passed | 0 |
| Protected AST comparison | Four exact matches | 0 |

Full command:

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration M6B2_EVIDENCE_DIR=/home/krishna/Desktop/argus/artifacts/m6b2/crash timeout 600s python -m pytest -q -ra tests
```

The skipped test is `tests/integration/test_p5_6f6_2_real_agent_adapter.py::test_manual_ollama_smoke`, a manual opt-in test requiring a running Ollama instance. It is not counted as passing. Existing dependency deprecation warnings are recorded, not suppressed.

Red runs are retained. They include the original registry defects, missing ledger API, provider dispatch before admission, invalid/mixed-unit legacy assertions, missing socket permission in the first restricted run, incomplete fake notification arguments, a removed imported pytest fixture, worker configuration drift, output-component cap breach, duplicate execution IDs under concurrent steps, and the missing final HTTP dispatch hook. The last lint red run also identified callback binding and import formatting; both were fixed before final full verification. The first full run ended **2 failed, 1307 passed, 1 skipped, 10 errors**, exit **1**. Corrected fixtures retain the security assertions and configure honest bounds; they do not lower admission or promotion requirements.

`docs/m6b2-test-report.md` and `artifacts/m6b2/verification/runs.json` preserve all 43 saved verification commands, counts, output hashes, and exit-code provenance. Early shell display wrappers did not separately capture the inner failing command's numeric exit; inferred inner values are explicitly labeled. Final full-suite and selected direct process exits were read from the process tool.

## J. Remaining findings and limitations

1. The hard admission envelope depends on the configured provider honoring its supported context/output parameters. ARGUS cannot prove a remote server's implementation or token accounting. A locally generated fingerprint is not provider authentication. Reported cap breaches stop subsequent inference; they cannot undo a request already executed.
2. Ollama chat is the supported bounded protocol here. OpenAI-compatible worker adapters are explicitly distinguished and fail closed for adaptive inference because this milestone does not implement their protocol/input-accounting contract. Arbitrary custom network adapters remain unsupported. Explicit offline adapters are a caller contract, not an operating-system network sandbox or attestation.
3. Missing usage remains unknown indefinitely unless trustworthy evidence is supplied. Recovery conservatively retains reservations and can block an incomplete probe even when provider admission itself was safely released. No exactly-once external-execution claim is made.
4. Model versions, artifact digests, billing data, and general provider seed confirmation are unavailable and remain null/false. No monetary estimator is configured. Administrative reservation bounds are not actual token estimates or monetary charges.
5. Legacy `AdaptiveBudget` field names still contain “tokens”; new adaptive reports/checkpoints explicitly label them as tool-cost units. Historical mixed-unit rows remain legacy/unknown rather than being rewritten.
6. Session guarantees apply through `AdaptiveEvaluationSession`, its SDK/CLI/worker callers, and live validation attached to that session. Direct adapter calls and standalone probe/validation APIs do not create an adaptive session authority; they must not be represented as budgeted adaptive experiments. They retain request output parameters and integrity checks, but do not prove session-wide admission without the session controller.
7. This is local configuration integrity, not protection against arbitrary malicious Python code rewriting objects, implementation code, databases, or verification functions inside the same process. No distributed budget or identity infrastructure was added.

## K. Acceptance verdict

**ACCEPTED WITH CAVEATS**

Source and adversarial tests establish pre-dispatch admission, separate dimensions, individual retry accounting, preserved uncertainty, frozen local conditions, and fenced non-replaying recovery for adaptive sessions. Full regression, actual process-death tests, lint, and protected-function comparisons pass. The caveats above define provider trust, unknown billing/model identity, supported entry points/protocols, and the limits of local fingerprints; they do not claim more precision or external guarantees than the evidence supplies.
