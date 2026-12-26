# Contributing to ARGUS

Thank you for helping improve deterministic security evaluation for AI agents.

## Local Setup

```bash
uv sync --group dev
uv run argus doctor
```

## Checks Before Opening a PR

```bash
uv run ruff check src/ tests/unit/test_phase0_provider_protocols.py tests/unit/test_phase1_bench.py tests/unit/test_phase2_scan_mcp.py
uv run pytest -q tests/unit/test_phase0_provider_protocols.py tests/unit/test_phase1_bench.py tests/unit/test_phase2_scan_mcp.py tests/integration/test_langgraph_adapter.py
uv run python examples/custom_agent/evaluate.py
```

## Principles
- **No fabricated claims:** Clearly separate deterministic reference-target runs from live-LLM empirical runs.
- **Fail closed:** Never swallow authorization, schema, or provider budget errors into synthetic defaults.
- **Deterministic oracles:** Prefer programmatic and LTLf temporal invariants over LLM-as-a-judge checks.
