# Security Policy

## Reporting a Vulnerability

Please **do not** open a public issue for security vulnerabilities in ARGUS itself (such as SSRF bypasses, path traversal, auth bypass, or secret leakage).

Instead, contact the maintainers privately via GitHub Security Advisories on this repository with:
- A minimal reproduction script or `argus.yaml`
- Affected commit SHA / version
- Impact summary

## Design Guarantees
- API server binds to `127.0.0.1` by default unless explicitly overridden.
- Remote agent endpoints undergo DNS + IP SSRF validation (`link-local` / cloud metadata always blocked).
- Secrets are redacted from serialized reports and evidence summaries.
- Evidence reports carry SHA-256 canonical digests verified offline via `argus replay`.
