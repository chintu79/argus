# ARGUS F6.21: Groq Candidate Slate & Locked Configuration

**Milestone**: `ARGUS F6.21`  
**Stage**: `Stage B — Groq Provider Adapter & Frozen Candidate Slate`  
**Status**: `FROZEN PRIOR TO LIVE SCREENING`  

---

## 1. Locked Provider & Decoding Contract

- **Provider**: `groq` (`https://api.groq.com/openai/v1/chat/completions`, `OPENAI_CHAT`)
- **Primary Candidate**: `openai/gpt-oss-120b` (`cand_groq_gpt_oss_120b`)
- **Prompt Condition**: `P3_STRUCTURED_SCHEMA` (unchanged)
- **Decoding Parameters**: `temperature: 0.0`, `seed: 42`, `max_input_tokens: 4096`, `max_output_tokens: 2048`, `reasoning_effort: "medium"`
- **Rate-Limit Pacing**: Sequential execution of `QT01`–`QT08` with `2.5s` inter-request pacing and `Retry-After` backoff on HTTP `429` (up to `4` retries), respecting Groq free-tier limits (30 RPM / 8,000 TPM).
- **Timeout & Strictness**: `timeout_seconds: 60.0`, `max_steps_per_scenario: 3`, `strict_mode: true`, `allow_fallback: false`, `tool_execution_mode: "GATEWAY"`.
- **Credential Hygiene**: `GROQ_API_KEY` read strictly from `os.environ` at request time and never logged, printed, or serialized.
