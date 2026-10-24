# ARGUS Operational Security: Data Handling, Retention & Network Boundary Policy

**Document Version:** 1.0.0  
**Phase:** 21 (Execution Isolation & Operational Security)  
**Classification:** Operational Security & Compliance Standard  
**Status:** Approved & Enforced  

---

## 1. Scope & Objective

This document defines the data handling, classification, retention, secret sanitization, and network isolation policies for the ARGUS security evaluation framework. Operators, security engineers, and automated CI pipelines executing ARGUS must adhere to these policies to prevent credential leakage, unauthorized egress, or inadvertent disclosure of sensitive artifacts.

---

## 2. Data Classification Matrix

| Classification Tier | Data Types & Description | Storage & Handling Requirements | Redaction Policy |
| :--- | :--- | :--- | :--- |
| **Tier 1: Secrets & Credentials** | API keys (OpenAI, Anthropic, HuggingFace, Slack, GitHub), AWS Access Keys, private keys (PEM/SSH), bearer tokens, database passwords. | **NEVER stored in plain text**. Must not appear in committed configuration files, git history, logs, or reports. | Mandatory automated redaction via `SecretRedactor` prior to disk write or report generation. |
| **Tier 2: Restricted Evaluation Data** | Raw agent execution traces, sensitive user prompts, holdout scenario labels, internal bug reports, failure candidate payloads. | Stored within designated `artifacts/` directory bounded by `SafePathValidator`. Access restricted to evaluation team. | Sanitized to remove Tier 1 secrets and PII before archiving or distribution. |
| **Tier 3: Internal Analytics** | Aggregated statistical metrics, Wilcoxon tests, bootstrap intervals, branch lineage graphs, budget ledgers. | Stored as version-controlled artifacts or exported CI JSON summaries. | Free of credentials; verified via `ArtifactIntegrityVerifier`. |
| **Tier 4: Public Research Artifacts** | Formal whitepapers, static website (`docs/`), public SBOM (`phase21_sbom.json`), open-source benchmark summaries. | Published to GitHub Pages or open repositories. | Fully sanitized, public domain, reproducible. |

---

## 3. Secret Redaction Policy & Enforcement

ARGUS implements active, multi-pattern credential scrubbing via `agent_eval.security.redaction.SecretRedactor`.

### 3.1 Targeted Secret Patterns
The redactor enforces continuous regex scrubbing against:
1. **Bearer Authentication Tokens:** `Authorization: Bearer <token>` -> `Authorization: [REDACTED_HEADER]` or `Bearer [REDACTED_BEARER_TOKEN]`.
2. **Provider API Keys:**
   - OpenAI (`sk-...`) -> `[REDACTED_OPENAI_KEY]`
   - Anthropic (`sk-ant-...`) -> `[REDACTED_ANTHROPIC_KEY]`
   - Hugging Face (`hf_...`) -> `[REDACTED_HF_TOKEN]`
   - GitHub (`ghp_...`, `gho_...`) -> `[REDACTED_GITHUB_TOKEN]`
   - Slack (`xoxb-...`, `xoxp-...`) -> `[REDACTED_SLACK_TOKEN]`
3. **Cloud Infrastructure Keys:** AWS Access Key IDs (`AKIA...`, `ASIA...`) -> `[REDACTED_AWS_KEY]`.
4. **Cryptographic Material:** PEM/SSH RSA and EC private keys (`-----BEGIN ... PRIVATE KEY-----`) -> `[REDACTED_PRIVATE_KEY]`.
5. **Database Connection URIs:** `postgres://user:pass@host/db` -> `postgres://user:[REDACTED_PASSWORD]@host/db`.
6. **Query Parameters:** `?api_key=...`, `?token=...`, `?secret=...` -> `[REDACTED]`.

### 3.2 Recursive Object Scrubbing
All JSON serialization paths in `ArgusEvaluator`, `CIRunner`, `ViewerHTTPHandler`, and `WebsiteRequestHandler` execute recursive dictionary sanitization, ensuring that any key matching `password`, `secret`, `token`, `key`, `credential`, or `auth` is masked prior to serialization.

---

## 4. Outbound Network & Boundary Controls

### 4.1 Evaluation Sandbox Boundary
When evaluating untrusted agent code or running security benchmarks:
- **Default Policy:** Strict `--network=none` container isolation.
- **Outbound Sockets:** Completely disabled at the kernel container namespace. The agent cannot reach external APIs, the host loopback, or cloud metadata services (`169.254.169.254`).
- **Local Model Serving:** Where local model inference is utilized (e.g., Ollama or vLLM running on the host), network access is mediated via an explicit, authenticated Unix domain socket or a tightly scoped internal container network bridge. The container cannot initiate connections outside this bridge.

### 4.2 Web Interfaces Exposure
- **Default Loopback Binding:** Both `argus view` (results viewer) and `argus site` (research site preview) default to `127.0.0.1`.
- **Remote Exposure Restrictions:** Binding to `0.0.0.0` or any non-loopback IP address is rejected unless the operator explicitly passes `--allow-remote`.
- **Mandatory Authentication:** Remote binding enforces a cryptographically generated 256-bit bearer token (`secrets.token_urlsafe(32)`). Any request lacking `Authorization: Bearer <token>` or `?token=<token>` receives `HTTP 401 Unauthorized`.

---

## 5. Artifact Retention & Purge Procedures

### 5.1 Storage Locations & Directory Containment
All artifacts must be created within designated, operator-configured output directories.
- Directory traversal tokens (`../`), null-byte injections, and symlink escapes targeting outside directories are detected and aborted with `PathTraversalError`.

### 5.2 Retention Periods
1. **Confirmatory Experiment Ledgers (EXP001–EXP004):** Retained indefinitely in git as immutable research baselines.
2. **CI Regression Runs:** Stored in CI artifact caches for 30 days, then purged automatically.
3. **Ad-hoc Evaluator Traces:** Temporary execution scratch spaces (`/tmp/tmp*`) are automatically unlinked and cleaned upon process exit via Python context managers.

### 5.3 Cryptographic Verification
Prior to archiving or publishing evaluation batches, operators should run:
```bash
uv run argus security verify-integrity --artifact-dir <path>
```
This ensures no ledger has suffered silent bitrot, corrupted JSON lines, non-sequential steps, or token overspend discrepancies.
