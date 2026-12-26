# ARGUS Launch & Open-Core Go-To-Market Kit

## 1. Open-Core Positioning & Pricing Matrix

| Tier | Price | Includes |
|---|---|---|
| **Community (OSS)** | Free (Apache-2.0) | CLI (`argus scan`, `argus replay`, `argus bench`), `argus.yaml`, LangGraph + MCP harness, `owasp-agentic-top10` pack, SARIF/JSON/HTML reports, GitHub Action |
| **Pro / Team** | $49–$199 / mo *(post-validation)* | Hosted PR trend dashboard, Slack/Jira alerts, multi-repo baselines, custom rule pack sync, priority model connectors |
| **Enterprise** | Custom *(annual)* | SOC 2 / EU AI Act compliance evidence packs, multi-tenant Postgres runner, SSO/RBAC, VPC/air-gapped deployment, SLA |
| **Design-Partner Audit** | $2,500–$7,500 fixed *(now)* | Hands-on pre-deployment adversarial audit of 1 LangGraph/MCP agent using ARGUS + custom invariant pack + signed report |

## 2. External Publishing Checklist (Human-Only Actions)

- [x] Pick final PyPI distribution name: **`argus-eval`** (`argus` was already taken on PyPI; `argus-eval` is verified available!).
- [ ] Run `uv build` and inspect `dist/`.
- [ ] Upload to TestPyPI first (`uv publish --publish-url https://test.pypi.org/legacy/`), test `pip install`.
- [ ] Tag `v0.2.0` on GitHub and publish GitHub Release + `action.yml` to GitHub Marketplace.
- [ ] Run `argus-bench` live against 2–3 commercial models using your API keys and publish the signed `summary.json` + `digest.sha256`.
- [ ] Record a 90-second terminal + PR annotation demo video (see [`demo_script_90s.md`](demo_script_90s.md)).
- [ ] Post launch thread (see [`launch_posts.md`](launch_posts.md)) on Hacker News, Reddit (`r/LocalLLaMA`, `r/AI_Agents`, `r/netsec`), X, and LinkedIn.

## 3. Contents
- [`launch_posts.md`](launch_posts.md) — Ready-to-edit launch drafts grounded in verified results
- [`demo_script_90s.md`](demo_script_90s.md) — 90-second video/live walkthrough script
- [`design_partner_offer.md`](design_partner_offer.md) — Outreach template for first 3–5 paying audit clients
