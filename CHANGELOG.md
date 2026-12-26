# Changelog

All notable changes to ARGUS are documented in this file.

## [0.2.0] - 2026-12-26

### Added
- **Phase 0 — Stabilization:** Unified `OPENAI_CHAT` (with `OPENAI_COMPATIBLE` alias) and `ANTHROPIC_MESSAGES` support in `LLMAgentAdapter` with accurate token usage extraction, refusal detection, and bounded exponential backoff retries for transient 429/5xx/connection errors. Added `argus serve` CLI command, `[dependency-groups] dev`, repaired `Dockerfile` & `docker-compose.yml`, and added `.github/workflows/ci.yml`.
- **Phase 1 — `argus-bench`:** Added deliberately vulnerable vs. hardened stateful targets (`support_crm`, `devops_sql`, `mcp_injection`), deterministic atomic + LTLf temporal invariants, 3-seed independent replay, live-LLM wrapper (`agent_eval.bench.live`), `argus bench list/run` CLI, and reproducible benchmark report at `docs/bench-results.md`.
- **Phase 2 — Developer Experience:** Added declarative `argus.yaml` schema, `argus scan` & `argus replay` CLI commands, OWASP Agentic Top-10 starter rule pack (`owasp-agentic-top10`), SARIF 2.1.0 exporter, zero-boilerplate LangGraph `module.py:graph` loader, `MCPToolHarness` proxy/poisoning wrapper, offline HTML reports, and composite GitHub Action (`action.yml`).
- **Phase 3 — Launch Readiness:** Developer-first `README.md`, PyPI packaging metadata, `CONTRIBUTING.md`, `SECURITY.md`, and `docs/launch/` go-to-market kit.

### Fixed
- Fixed `worker/agent_factory.py` passing unsupported `"OPENAI_COMPATIBLE"` protocol string that caused `ProviderBudgetDenied` in `LLMAgentAdapter`.
- Fixed dead `exc.code` attribute error inside `json.JSONDecodeError` handler in `LLMAgentAdapter`.
- Fixed `parse_provider_actions` rejecting custom tools explicitly listed in `available_tools`.
- Fixed `.gitignore` to exclude multi-GB SQLite databases and runtime caches.
- Fixed all `ruff` lint errors in `src/`.
