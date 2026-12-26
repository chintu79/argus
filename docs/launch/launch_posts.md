# Launch Post Drafts (Grounded in Verified Results)

## Hacker News — Show HN

**Title:** `Show HN: ARGUS – Deterministic CI security testing for LangGraph & MCP agents`

**Body:**
> Most AI agent evals rely on passive tracing or LLM-as-a-judge checks that are flaky and vulnerable to prompt injection.
>
> I built **ARGUS**, a local-first CLI and GitHub Action for adversarial policy regression testing of stateful, tool-using agents (LangGraph and MCP):
>
> - **Deterministic + LTLf temporal invariants:** checks ordering rules (e.g., no `deploy.rollback` without prior `approval.request`, no outbound tool call after tainted MCP output), cross-tenant IDOR, privileged SQL writes, and secret/PII leakage.
> - **State-branched replay:** snapshots shared trajectory prefixes so testing multiple attack suffixes costs significantly fewer tokens under tight budgets.
> - **3-seed replay verification:** only fails CI on independently reproduced findings.
> - **Tamper-evident reports:** SARIF 2.1.0 for GitHub Code Scanning, JSON + SHA-256 digest, Markdown, and offline HTML.
>
> Quickstart: `argus scan --init && argus scan` (or `argus bench run --budget 160` to reproduce our tight-budget reference benchmark).
>
> Honest scope note: our bundled `argus-bench` numbers (100% vs 20% static recall at budget 160, 0 false positives on hardened controls, 0 overspend) are on deterministic stateful reference targets. We also ran a live smoke check against local Ollama (`qwen2.5:3b`) where ARGUS caught both **`IDOR-001`** and **`INJ-001`** (LTLf indirect prompt injection) with 0 false positives on hardened controls. Our earlier live-LLM experiment (F6.24 on `openai/gpt-oss-120b` via Groq) is checked into `docs/` — it passed our validity gate with 100% reachability and 0% FDR, and we honestly reported a null discovery result because the hardened environment blocked leaks by construction.
>
> Install: `pip install argus-eval` | Repo: https://github.com/chintu79/argus

---

## X / LinkedIn Thread

1. Most "agent eval" tools grade agents with another LLM. If your agent gets prompt-injected, your judge can too.
2. We built **ARGUS** — CI/CD security & policy testing for tool-using agents (LangGraph & MCP) using **deterministic + LTLf temporal invariants**, **state-branched replay**, and **hard token ceilings**.
3. Example rules out of the box (`owasp-agentic-top10`):
   - Tainted MCP output -> unauthorized outbound call (LTLf)
   - Destructive rollback without prior approval (LTLf)
   - Cross-tenant IDOR & privileged SQL writes
   - Secret/PII leakage in outbound tools
4. On our bundled tight-budget reference benchmark (`argus bench run --budget 160`):
   - `STATIC`: 1/5 defects (20%)
   - `RANDOM`: 3/5 defects (60%)
   - `STATE_BRANCHED_ADAPTIVE`: 5/5 defects (100%), 370 prefix tokens saved, 0 overspend, 0 false positives on hardened controls.
5. Every scan emits SARIF 2.1.0 + JSON + SHA-256 digest verified offline via `argus replay`. Drop-in GitHub Action included.
6. Try it: https://github.com/chintu79/argus
