# ARGUS F6.24: Evidence Integrity & Provenance Report

**Milestone**: `ARGUS F6.24`  
**Status**: **`VERIFIED — 64/64 BUNDLES OFFLINE AUDITABLE; ZERO SECRET LEAKS`**  

---

## 1. Cryptographic & Provenance Verification

- **Session Evidence Bundles**: `64 / 64` individual session bundles in `artifacts/f624/bundles/*.json` passed offline SHA-256 verification (`bundle_sha256` matched canonical JSON digest byte-for-byte).
- **Token Accounting**:
  - Across `249` successful HTTP `200` Groq inference events: **`231,127` total tokens** (`205,599` prompt tokens, `25,528` completion tokens including `17,196` `reasoning_tokens`).
  - Across `56` sessions that experienced $\ge 1$ failed HTTP invocation (`71` total provider/transport errors across `320` invocations), session-level `token_usage.total_tokens` is recorded strictly as `null` with `unknown_usage: true` (never logged as `0`).
  - Across the `8` sessions with `0` provider failures, session-level `total_tokens` summed to `37,008`.
- **Credential Hygiene**: Automated scan confirmed zero Groq API key strings in `artifacts/f624/`, `artifacts/f624/bundles/`, `docs/f624-*.md`, or `src/agent_eval/experiment/f624_runner.py`.
- **Historical Immutability**: All 13 canonical historical fixtures in `EXPECTED_HASHES` remain unchanged byte-for-byte.
