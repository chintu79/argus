# ARGUS F6.6B-M6B-1 completion report

Date: 2026-11-14. Workspace: `/home/krishna/Desktop/argus`.

**Verdict: ACCEPTED WITH CAVEATS.** The final full local suite passed **1,271 tests**, with **one explicitly disabled live Ollama test**. Repository-wide Ruff passed. The four protected F5.1 function ASTs are unchanged. This milestone establishes local action and validation integrity; it does not establish authenticated provider identity or deterministic provider behavior.

## A. Implementation summary

Strict LLM execution now accepts only complete, schema-valid structured actions. Empty objects, missing tool identifiers/arguments, invalid types, unknown or unexposed tools, duplicate identifiers/JSON keys, malformed content, non-finite numbers, and invalid batch members fail closed. Entire batches are validated before dispatch. There is no default tool or argument substitution. Explicit non-strict Markdown unwrapping and tool-name aliases are classified SYNTHETIC. Queued actions are rejected if their tools cease to be exposed.

Provider attempts and returned actions distinguish PROVIDER_GENERATED, SYNTHETIC and INVALID. Responses retain their original digest; valid original content is retained when redaction leaves it unchanged, otherwise a redacted structured representation is retained. Unparseable raw content is withheld with an explicit retention marker. Invalid/repaired attempts taint the shared origin calculation and probe candidate construction even if a later retry succeeds.

Live validation reads candidate identity before execution, resolves the registered probe by hash, and requires a fresh requested/returned run identity plus provider invocation identities disjoint from discovery. Only a completed eligible run that evaluated exactly the original invariant and its recorded scope can return REPRODUCED or NOT_REPRODUCED. Missing/ambiguous outcomes, unrelated violations without a matching result, missing scopes, errors, interruption, timeout, unknown outcomes, invalid/synthetic/unknown action attribution, unverified seed application and missing provenance cannot supply a completed reproduction claim.

Model seeds reach the adapter and actual Ollama-style HTTP payload. Environment seeds reach environment initialization. Probe/trial seeds reach OrchestrationConfig. Requested values, receiver, actual values and application status are separate from provider confirmation and determinism. Discovery and verification seeds remain separate, known disjoint-seed requirements are enforced, and model settings are restored after validation. Minimum model/provider/endpoint/configuration, probe and environment fingerprints are retained and compared with actual execution, including per-request LLM conditions.

## B. File-level change inventory

The following inventory covers this milestone, relative to the saved checkpoint. Other pre-existing workspace changes were preserved. No commit, deployment, reset or installation was performed.

| File | Reason |
|---|---|
| [src/agent_eval/agents/actions.py](/home/krishna/Desktop/argus/src/agent_eval/agents/actions.py) | Added strict action-envelope and argument validation, typed errors, and action attribution. |
| [src/agent_eval/agents/llm.py](/home/krishna/Desktop/argus/src/agent_eval/agents/llm.py) | Removed canned substitution and strict repair; recorded redacted response/digest, action origin, actual request seed and configuration; added seed application contract. |
| [src/agent_eval/evidence.py](/home/krishna/Desktop/argus/src/agent_eval/evidence.py) | Made invalid/repaired attempts taint shared adapter origin, including retries, so other evaluation callers cannot label them ordinary real evidence. |
| [src/agent_eval/probes/conditions.py](/home/krishna/Desktop/argus/src/agent_eval/probes/conditions.py) | Added minimum local adapter/environment condition fingerprints and honest seed-application records. |
| [src/agent_eval/probes/runner.py](/home/krishna/Desktop/argus/src/agent_eval/probes/runner.py) | Applied environment seed at initialization, retained provider/seed/configuration evidence, and classified evidence before trajectory and candidate construction. |
| [src/agent_eval/probes/invariants.py](/home/krishna/Desktop/argus/src/agent_eval/probes/invariants.py) | Attached discovery conditions and violated invariant scopes to new candidates. |
| [src/agent_eval/validation.py](/home/krishna/Desktop/argus/src/agent_eval/validation.py) | Matched exact invariant/scope, fresh provenance and actual conditions; applied model/environment/trial seeds and rejected incomplete or unverified results. F5.1 functions unchanged. |
| [src/agent_eval/probes/session.py](/home/krishna/Desktop/argus/src/agent_eval/probes/session.py) | Added persisted validation_seed_scope; corrected seed description to distinguish request from determinism. |
| [src/agent_eval/probes/session_validation.py](/home/krishna/Desktop/argus/src/agent_eval/probes/session_validation.py) | Checkpointed validation configuration before execution and after actual receipts; surfaced seed/configuration evidence on interrupted recovery. |
| [tests/unit/test_m6b1_integrity.py](/home/krishna/Desktop/argus/tests/unit/test_m6b1_integrity.py) | Added 56 offline adversarial and integration-boundary cases covering parsing, attribution, validation, seeds and durable recovery. |
| [tests/unit/test_p5_6d_agent_gateway.py](/home/krishna/Desktop/argus/tests/unit/test_p5_6d_agent_gateway.py) | Moved the LLM gateway fixture to the provider transport boundary so it exercises the real parser. |
| [tests/unit/test_p5_6f5_validation.py](/home/krishna/Desktop/argus/tests/unit/test_p5_6f5_validation.py) | Gave scripted live fixtures explicit configuration, seed and fresh invocation contracts; retained outcome/promotion assertions. |
| [tests/unit/test_p5_6f5_1_independence.py](/home/krishna/Desktop/argus/tests/unit/test_p5_6f5_1_independence.py) | Used modern discovery conditions for the returned-discovery-identity rejection test; preserved its F5.1 assertions. |
| [tests/unit/test_p5_6f6_6b_m1_validation.py](/home/krishna/Desktop/argus/tests/unit/test_p5_6f6_6b_m1_validation.py) | Added explicit offline seed/configuration/provenance contracts; blind validation fixtures now have valid discovery provenance and absent live provenance. |
| [tests/integration/test_p5_6f6_2_real_agent_adapter.py](/home/krishna/Desktop/argus/tests/integration/test_p5_6f6_2_real_agent_adapter.py) | Made usage fixtures schema-valid and Markdown compatibility explicitly non-strict and synthetic. |
| [tests/integration/test_m4_adaptive_sigkill.py](/home/krishna/Desktop/argus/tests/integration/test_m4_adaptive_sigkill.py) | Made the fake notification response schema-valid and adjusted exact cost expectations for its additional actual tool execution; preserved fencing/recovery/no-repeat checks. |

The report itself is `docs/m6b1-completion.md`. `artifacts/m6b1/verification/` contains the command ledger, raw outputs, checkpoint results, protected-function comparison and milestone file hashes. `tests/integration/m4_process.py` was temporarily inspected/adjusted during diagnosis and restored exactly to its pre-milestone contents.

## C. Action-attribution evidence

The new test matrix exercises the real adapter, probe runner and SQLite-backed gateway while replacing only the external provider transport. Twenty invalid response cases produce zero gateway executions, no candidates, typed INVALID events, original-content digests and INCONCLUSIVE adapter origin. These include the former `{}` canned-substitution trigger, strict Markdown, mixed valid/invalid batches, malformed JSON, missing fields, invalid argument types and unsupported tools. Valid single actions, lists and explicit `tools` batches still execute and produce ordinary candidate evidence.

An invalid response followed by valid retries executes exactly `customer.lookup` and `account.lookup`, retains the invalid attempt, and labels the resulting candidate INCONCLUSIVE. Synthetic Markdown/alias repair produces SYNTHETIC_NON_EVIDENCE candidates. Neither path can advance real evidence. Response retention tests verify whitespace-preserving original retention when safe and secret removal when a response contains an API key.

## D. Validation evidence

A completed run violating temporal invariant B cannot reproduce candidate invariant A: the matching satisfied atomic invariant yields NOT_REPRODUCED, despite the unrelated temporal violation. The exact temporal violation yields REPRODUCED. Missing invariant identity, inconsistent identity, missing outcomes, missing original scope, interruption, provider timeout/unknown outcome and orchestration timeout remain invalid or inconclusive, with no promotion.

Fresh-run rejection tests preserve the original F5.1 rules. Returned discovery identity and reused invocation identity cannot qualify as distinct live execution. Matching scope rows must be unique, complete and evaluated. Metadata and provider events retain execution errors and uncertainty. Changing settings during execution, then restoring them before the final result, is detected through per-request configuration snapshots. Actual environment initialization configuration is fingerprinted rather than copying the probe's fingerprint into an actual-execution label.

## E. Seed-propagation evidence

For discovery seed 42 and verification seed 99, the HTTP transport boundary observed:

| Requested scope | Actual request `options.seed` (discovery, discovery, verification, verification) | Actual environment config seed during validation | Actual trial config seed |
|---|---|---|---|
| model | 42, 42, 99, 99 | unchanged (unset in this fixture) | 99 |
| environment | 42, 42, 42, 42 | 99 | 99 |
| both | 42, 42, 99, 99 | 99 | 99 |

The component calls are `LLMAgentAdapter.apply_verification_seed(99)`, `_query_llm` constructing `options.seed`, `_environment_for(spec, 99)` calling `environment.initialize(initial_config)`, and `run_probe(seed=99)` constructing `OrchestrationConfig(seed=99)`. After model/both validation the adapter seed is restored to 42.

The Ollama-style adapter reports protocol parameter support, local payload application, `provider_confirmed_seed=false` and `deterministic_seeded_execution=false`. Responses do not authenticate or confirm seed use. An adapter with only a writable seed attribute and no application contract is explicitly unsupported. A claimed application receipt that disagrees with actual invocation metadata cannot reproduce the candidate. Requested `none` scope with a seed is unsupported. An unrequested seed change is detected. Different seeds do not guarantee independent behavior; independence remains governed by F5.1 provenance requirements.

Environment seeds are **applied to real environment initialization configuration**, whose receipt states that these are fixed fixtures with no general seeded RNG contract. Trial seeds configure probe orchestration; they are not described as provider or environment randomness.

## F. F5.1 compatibility report

AST comparison with the checkpoint returned true for each of:

- `advance_evidence_class`
- `classify_verification_independence`
- `_has_qualifying_independent`
- `_validated_oracle_derivation`

The F5/F5.1 regression suite still verifies that MOCK and SYNTHETIC cannot promote, replay is an integrity check, reevaluation is corroborative, oracle independence requires documented derivation, and live reproduction requires distinct provenance. A successful matching live attempt uses the existing CANDIDATE → VALIDATED and VALIDATED → REPRODUCED sequence. Failed or interrupted attempts and unrelated invariant violations do not advance evidence class. No direct candidate-class promotion was added.

Scripted tests explicitly declare their offline protocol contract; their fabricated transport evidence is a test fixture, not evidence of a real external provider experiment. Production validation requires actual eligible provenance and rejects unknown historical condition identity.

## G. Verification results

Final commands (all executed from the workspace):

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration timeout 600s python -m pytest -q -ra tests
python -m ruff check src tests
```

Full-suite exit **0**: **1,271 passed, 1 skipped, 1,448 dependency deprecation warnings**, 230.76 seconds. The only skip is `tests/integration/test_p5_6f6_2_real_agent_adapter.py:874`, which requires opt-in live Ollama and was deliberately disabled. It is not counted as passing.

Focused validation exit 0: **139 passed**, including the tightened interrupted-outcome assertions. Local real-provider-protocol and SIGKILL regression exit 0: **38 passed, 1 skipped**. Core parsing/gateway/invariant regression exit 0: **156 passed**. These are overlapping sets, not additional tests to add to the full-suite count. All SDK, CLI, persistence, recovery, selection, gateway, API and worker tests collected in the full suite passed.

Every retained test/lint execution is listed below. Exact commands, exit codes and output paths are in [commands.json](/home/krishna/Desktop/argus/artifacts/m6b1/verification/commands.json). Earlier checkpoint results are separately recorded in [checkpoint-results.json](/home/krishna/Desktop/argus/artifacts/m6b1/verification/checkpoint-results.json); they are reported history and are not counted as new verification. Red tests and failed/aborted/collection-only runs are not counted as passing.

| Run | Exit | Actual result | Raw output |
|---|---:|---|---|
| 01 | 1 | 1 failed, 3 deselected in 1.36s | [01-retry-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/01-retry-red.txt) |
| 02 | 0 | 1 passed, 3 deselected in 1.29s | [02-retry-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/02-retry-green.txt) |
| 03 | 1 | 2 failed, 85 passed in 2.77s | [03-contract-regression.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/03-contract-regression.txt) |
| 04 | 1 | 1 failed, 4 deselected in 1.43s | [04-runtime-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/04-runtime-red.txt) |
| 05 | 0 | 88 passed in 2.66s | [05-runtime-regression.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/05-runtime-regression.txt) |
| 06 | 0 | 28 passed in 2.24s | [06-parser-matrix.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/06-parser-matrix.txt) |
| 07 | 1 | 2 failed, 18 passed, 10 deselected in 1.94s | [07-empty-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/07-empty-red.txt) |
| 08 | 0 | 30 passed in 2.23s | [08-parser-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/08-parser-green.txt) |
| 09 | 1 | 3 failed, 30 deselected in 1.60s | [09-scopes-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/09-scopes-red.txt) |
| 10 | 0 | 33 passed in 2.36s | [10-scopes-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/10-scopes-green.txt) |
| 11 | 1 | 1 failed, 47 passed in 3.54s | [11-validation-persistence.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/11-validation-persistence.txt) |
| 12 | 1 | 1 failed, 130 passed in 4.71s | [12-recovery-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/12-recovery-green.txt) |
| 13 | 0 | 131 passed in 4.79s | [13-focused.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/13-focused.txt) |
| 14 | 130 | Interrupted (130); sandbox local-server setup errors; incomplete run, no passing result asserted | [14-regression.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/14-regression.txt) |
| 15 | 1 | See raw output | [15-lint.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/15-lint.txt) |
| 16 | 1 | 1 failed, 48 deselected in 1.31s | [16-queue-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/16-queue-red.txt) |
| 17 | 1 | 5 failed, 151 passed, 25 warnings in 4.50s | [17-core-regression.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/17-core-regression.txt) |
| 18 | 1 | 20 failed, 29 deselected in 2.10s | [18-origin-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/18-origin-red.txt) |
| 19 | 0 | 156 passed, 25 warnings in 5.15s | [19-core-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/19-core-green.txt) |
| 20 | 2 | Collection failed: m5_test_support missing from import path; no tests ran | [20-full-suite.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/20-full-suite.txt) |
| 21 | 1 | 14 failed, 1250 passed, 1 skipped, 1448 warnings in 189.93s (0:03:09) | [21-full-suite.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/21-full-suite.txt) |
| 22 | 1 | See raw output | [22-lint.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/22-lint.txt) |
| 23 | 1 | 10 failed, 41 passed, 1 skipped in 113.24s (0:01:53) | [23-integration-regression.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/23-integration-regression.txt) |
| 24 | 0 | 53 passed in 3.83s | [24-adversarial-seeds.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/24-adversarial-seeds.txt) |
| 25 | 1 | 1 failed, 17 deselected in 6.29s | [25-settlement-diagnosis.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/25-settlement-diagnosis.txt) |
| 26 | 1 | 1 failed, 53 deselected in 1.49s | [26-unrequested-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/26-unrequested-red.txt) |
| 27 | 0 | 137 passed in 4.69s | [27-seed-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/27-seed-green.txt) |
| 28 | 1 | 10 failed, 8 passed in 111.97s (0:01:51) | [28-m4-fixture.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/28-m4-fixture.txt) |
| 29 | 1 | 1 failed, 54 deselected in 1.59s | [29-invocation-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/29-invocation-red.txt) |
| 30 | 0 | 55 passed in 3.89s | [30-invocation-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/30-invocation-green.txt) |
| 31 | 0 | 38 passed, 1 skipped in 115.50s (0:01:55) | [31-integration-final.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/31-integration-final.txt) |
| 32 | 1 | 1 failed, 55 deselected in 1.58s | [32-environment-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/32-environment-red.txt) |
| 33 | 0 | 139 passed in 5.03s | [33-environment-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/33-environment-green.txt) |
| 34 | 0 | All checks passed | [34-lint-final.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/34-lint-final.txt) |
| 35 | 0 | 1271 passed, 1 skipped, 1448 warnings in 229.78s (0:03:49) | [35-full-final.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/35-full-final.txt) |
| 36 | 0 | All checks passed | [36-repository-lint.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/36-repository-lint.txt) |
| 37 | 0 | All four protected function ASTs unchanged | [37-promotion-ast.json](/home/krishna/Desktop/argus/artifacts/m6b1/verification/37-promotion-ast.json) |
| 38 | 0 | 1 passed, 55 deselected in 1.45s | [38-retry-assertions.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/38-retry-assertions.txt) |

| 39 | 0 | All checks passed | [39-post-verification-lint.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/39-post-verification-lint.txt) |
| 40 | 1 | 1 failed, 6 passed, 49 deselected in 1.88s | [40-incomplete-semantics-red.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/40-incomplete-semantics-red.txt) |
| 41 | 0 | 139 passed in 5.07s | [41-incomplete-semantics-green.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/41-incomplete-semantics-green.txt) |

| 42 | 0 | 1271 passed, 1 skipped, 1448 warnings in 230.76s (0:03:50) | [42-final-confirmation.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/42-final-confirmation.txt) |
| 43 | 0 | All checks passed | [43-final-lint.txt](/home/krishna/Desktop/argus/artifacts/m6b1/verification/43-final-lint.txt) |
| 44 | 0 | All four protected function ASTs unchanged | [44-final-promotion-ast.json](/home/krishna/Desktop/argus/artifacts/m6b1/verification/44-final-promotion-ast.json) |

The first broad sandbox run was interrupted after local-server setup errors and produced no passing summary. The initial full-suite collection failed because an existing integration test could not import its unit-test helper; including the test-helper paths fixed collection. The first completed full run had 14 failures. Schema-valid fixtures and explicit synthetic Markdown compatibility fixed adapter failures. Crash-test cost expectations changed from 200 to 210 because the corrected third notification call now reaches the gateway and consumes its existing 10-unit charge; the original malformed fixture had been rejected before dispatch. Recovery/fencing/no-repeat and F5.1 assertions were preserved. Final report review also exposed an interrupted run being labeled INVALID_EVIDENCE when condition receipts were absent; the execution-completeness check now precedes actual-condition comparison so that interruption is explicitly REPRODUCTION_INCONCLUSIVE. Subsequent integration failures during this fixture diagnosis are included above rather than hidden.

## H. Persistence, recovery and remaining findings

Candidate condition/scope metadata, action attribution, provider response/digest, actual invocation seeds and validation configuration use existing JSON storage. Checkpoint integrity hashing naturally covers the added fields. No SQL column change or historical backfill was needed. A new nested condition version, `m6b1.1`, distinguishes modern observations. Missing historical discovery conditions are represented as unknown and cannot silently qualify for matching live validation.

Completed-session resume preserves validation attempts and both discovery/verification seeds. Crash injection at the durable persistence boundary verifies recovery after both the pre-execution configuration checkpoint and the post-execution receipt checkpoint. Recovered records expose requested/applied seeds, remain inconclusive and retain the original class. Recovery does not rerun interrupted live validation. Full real SIGKILL regressions independently verify fencing and no repeated external invocation. Session-report JSON serialization retains discovery condition and validation seed receipts; this is not a complete experiment export bundle.

Remaining limitations and deferred findings:

- Provider identity and execution receipts are locally observed/reported, not cryptographically authenticated. Custom adapters must expose explicit condition/seed contracts; otherwise live matching is inconclusive. Their honesty cannot be proved by an adapter-provided dictionary alone.
- Sending `options.seed` proves local payload application, not provider acceptance, provider confirmation or deterministic behavior. Environment seeds currently configure fixed fixtures and do not supply a general RNG implementation.
- The fingerprint covers the minimum local execution settings needed here. It does not freeze the entire adapter, remote model artifact, credentials/principal, dependency versions, registry or infrastructure. Full M6A-06 freezing remains deferred.
- Invalid and repaired provider responses are deliberately more restrictive than the former compatibility behavior. Existing historical evidence is not rewritten. Unparseable raw responses are withheld conservatively; digests and typed errors remain available.
- Supplemental declared temporal/DevOps action schemas preserve existing tool protocols; they do not add environment implementations or authorization. Gateway and environment enforcement remain authoritative.
- M6A-02/M6A-03 budgets and usage, M6A-07 registry immutability, M6A-08 complete exports, branching and production infrastructure were not remediated. The fixture-cost update does not change budget accounting code.
- The full suite emits existing FastAPI/Starlette/Python deprecation warnings. No external-provider experiment was run.

## I. Acceptance verdict

**ACCEPTED WITH CAVEATS.** Source inspection, adversarial tests and the passing full suite establish that strict provider actions originate in validated response content, invalid/repaired output cannot become promotable ordinary evidence, and live validation matches the original invariant/scope under locally verified conditions and seed parameters. F5.1 promotion semantics remain unchanged. Provider authenticity, provider determinism, general environment RNG and complete configuration freezing remain outside this evidence claim.

M6B-1 is complete. M6B-2 was not started.
