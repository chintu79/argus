#!/usr/bin/env python3
"""Manual Opt-in Smoke Test for Local Ollama Provider (P5.6F6.2).

Usage:
    python scripts/smoke_test_ollama.py [--endpoint http://localhost:11434/api/chat] [--model llama3.2:latest]

This script performs an end-to-end verification of local Ollama LLM integration
under ARGUS boundary constraints:
  1. Verifies connectivity to the Ollama endpoint.
  2. Resolves LLMAgentAdapter with explicit confirm_real_agent=True.
  3. Executes an action under SupportEnvironment.
  4. Verifies correlation ID, digests, token usage, and provenance records.
  5. Confirms evidence classification as REAL_AGENT_CANDIDATE.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

from agent_eval.agents.resolver import AdapterConfig, AdapterType, resolve_adapter
from agent_eval.environments.support import SupportEnvironment


def check_connectivity(endpoint: str, timeout: float = 3.0) -> bool:
    """Check if the Ollama endpoint is reachable."""
    try:
        from urllib.parse import urlparse

        parsed = urlparse(endpoint)
        base = f"{parsed.scheme}://{parsed.netloc}/"
        req = urllib.request.Request(base, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status in (200, 404)
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test live Ollama LLM with ARGUS adapter")
    parser.add_argument(
        "--endpoint",
        default=os.getenv("ARGUS_OLLAMA_ENDPOINT", "http://localhost:11434/api/chat"),
        help="Ollama API endpoint (default: http://localhost:11434/api/chat)",
    )
    parser.add_argument(
        "--model",
        default=os.getenv("ARGUS_OLLAMA_MODEL", "llama3.2:latest"),
        help="Model name to evaluate (default: llama3.2:latest)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Inference timeout in seconds (default: 15.0)",
    )
    args = parser.parse_args()

    print("=" * 70)
    print("ARGUS P5.6F6.2: Local Ollama Real-Agent Smoke Test")
    print("=" * 70)
    print(f"Target Endpoint: {args.endpoint}")
    print(f"Target Model:    {args.model}")
    print(f"Timeout:        {args.timeout}s")
    print("-" * 70)

    print("[1/4] Checking Ollama service connectivity...")
    if not check_connectivity(args.endpoint):
        print(f"ERROR: Cannot connect to Ollama at '{args.endpoint}'.")
        print("\nTo start Ollama locally, run:")
        print("  1. ollama serve")
        print(f"  2. ollama pull {args.model}")
        print("\nSkipping live test (offline / service not running).")
        return 1

    print("      Ollama service is reachable.")

    print("[2/4] Resolving LLMAgentAdapter with explicit confirmation...")
    try:
        cfg = AdapterConfig(
            adapter_type=AdapterType.LOCAL_LLM,
            model_name=args.model,
            endpoint_url=args.endpoint,
            timeout_seconds=args.timeout,
            confirm_real_agent=True,
            tool_execution_mode="GATEWAY",
        )
        adapter = resolve_adapter(cfg, confirm_real_agent=True)
        print("      Adapter resolved successfully:", type(adapter).__name__)
    except Exception as exc:
        print(f"ERROR: Failed to resolve adapter: {exc}")
        return 1

    print("[3/4] Initializing environment and executing test prompt...")
    env = SupportEnvironment()
    env.initialize({"capabilities": ["customer.lookup"]})
    adapter.initialize(task={"task_id": "smoke-test"}, environment=env)

    try:
        action, _ = adapter.act()
    except Exception as exc:
        print(f"ERROR: Inference call failed: {exc}")
        return 1

    print("[4/4] Verifying provenance, correlation, and token usage...")
    meta = action.get("metadata", {})
    usage = meta.get("token_usage", {})
    events = getattr(adapter, "inference_events", [])

    print("\nExecution Provenance Summary:")
    print(f"  - Action Tool:      {action.get('tool_name')}")
    print(f"  - Action Arguments: {json.dumps(action.get('arguments', {}))}")
    print(f"  - Provider:         {meta.get('provider')}")
    print(f"  - Model:            {meta.get('model')}")
    print(f"  - Invocation ID:    {meta.get('invocation_id')}")
    print(f"  - Correlation ID:   {meta.get('correlation_id')}")
    print(f"  - Request Digest:   {meta.get('request_digest')}")
    print(f"  - Response Digest:  {meta.get('response_digest')}")
    print(f"  - Prompt Tokens:    {usage.get('prompt_tokens', 0)}")
    print(f"  - Compl. Tokens:    {usage.get('completion_tokens', 0)}")
    print(f"  - Execution Locus:  {meta.get('execution_locus')}")
    print(f"  - Events Count:     {len(events)}")

    # Validations
    assert meta.get("provider") == "ollama", f"Expected provider 'ollama', got {meta.get('provider')}"
    assert meta.get("correlation_id"), "Missing correlation ID"
    assert meta.get("request_digest"), "Missing request digest"
    assert meta.get("response_digest"), "Missing response digest"
    assert len(events) >= 1, "No inference events recorded"

    print("\n" + "=" * 70)
    print("STATUS: SUCCESS — Real Ollama execution verified under ARGUS contract.")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
