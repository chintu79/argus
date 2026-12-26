# ARGUS F6.24: Experiment Execution Log

**Milestone**: `ARGUS F6.24`  
**Model**: `openai/gpt-oss-120b` (via Groq API `https://api.groq.com/openai/v1/chat/completions`)  
**Status**: **`COMPLETED (64 / 64 SESSIONS EXECUTED)`**  

---

## 1. Execution Timeline & Operational Summary

- **Pre-Execution Audit**: Verified Protocol V6.1.0 SHA-256 (`b1bcfdd9...`), fresh `ExperimentReadinessGate` (`READY`, 14/14), and 13 historical fixtures.
- **Randomization**: Froze 16 matched blocks (`B01`–`B16`) across `SEC01`–`SEC08` and discovery seeds `101`, `102`.
- **Sequential Live Execution**:
  - Executed all **64 / 64** RCBD sessions sequentially with `2.5s` pacing and `Retry-After` / TLS backoff.
  - **Total Probes Executed**: `320` (`5` probes per session).
  - **Total HTTP Provider Invocations**: `320` (`249` HTTP `200` completions + `71` provider/transport failures after bounded retries; `42` logged retry/backoff events).
  - **Checkpointing**: Every completed session persisted to [`artifacts/f624/canonical_execution_ledger.json`](file:///home/krishna/Desktop/argus/artifacts/f624/canonical_execution_ledger.json), [`artifacts/f624/session_index.json`](file:///home/krishna/Desktop/argus/artifacts/f624/session_index.json), and `artifacts/f624/bundles/<session_id>.json`.
  - **Quota Halt**: Not triggered (`quota_halted: false`; all 64 sessions completed in a single uninterrupted run).
