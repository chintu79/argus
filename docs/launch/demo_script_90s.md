# 90-Second Demo Script

- **0:00–0:15 (Problem):** "Unit tests pass, your LangGraph or MCP agent ships, and then one poisoned document tricks it into calling `secret.export` or rolling back prod without approval. LLM judges are flaky and injectable."
- **0:15–0:35 (Setup):** Show `argus scan --init` and open the generated `argus.yaml` — highlight `owasp-agentic-top10`, `replay.seeds: [101, 102, 103]`, and `token_budget: 500`.
- **0:35–0:55 (Run Scan):** Run `argus scan --config argus.yaml`. Show `FAIL` exit code, exact reproduced OWASP findings, `prefix_tokens_saved`, and `overspend: 0`.
- **0:55–1:15 (Verify + Benchmark):** Run `argus replay artifacts/scan` showing `"valid": true` SHA-256 digest. Then run `argus bench run --budget 160 --vulnerable-only` showing `STATE_BRANCHED_ADAPTIVE` catching 5/5 vs `STATIC` 1/5.
- **1:15–1:30 (CTA):** Open `artifacts/scan/report.html` and show the 10-line GitHub Action snippet (`action.yml`) uploading `results.sarif` straight into GitHub Code Scanning.
