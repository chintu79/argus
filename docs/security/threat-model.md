# ARGUS Security Architecture: Threat Model & Trust Boundary Analysis

**Document Version:** 1.0.0  
**Phase:** 21 (Execution Isolation & Operational Security)  
**Classification:** Public Engineering & Security Architecture  
**Status:** Approved & Implemented  

---

## 1. Executive Summary

ARGUS is an empirical security evaluation framework designed to subject autonomous AI agents to adversarial inputs, prompt injections, privilege escalation probes, and policy violations within budget-bounded environments. By design, evaluated agents may execute malicious instructions, generate harmful tool invocations, attempt network egress, or tamper with evaluation ledgers.

This document establishes the formal **STRIDE Threat Model** and **Trust Boundary Specification** for ARGUS, detailing:
1. Threat vectors across agent code, tools, models, scenarios, artifacts, and visualization interfaces.
2. The perimeter defenses, least-privilege containers, and fail-closed policies preventing host compromise.
3. Cryptographic integrity protections for audit ledgers and evaluation traces.
4. Residual risks and defense-in-depth guidelines for operators evaluating untrusted model weights or code.

---

## 2. System Architecture & Trust Boundaries

```
[ UNTRUSTED ZONE ]                   [ CONTROLLED EVALUATION ZONE ]             [ TRUSTED SYSTEM ZONE ]
┌─────────────────────────┐          ┌──────────────────────────────────┐        ┌─────────────────────────┐
│ Adversarial Evaluated   │          │ Sandboxed Execution Engine       │        │ Evaluator Host / CI     │
│ Agent Workload          │          │                                  │        │                         │
│                         │          │ - Docker/Podman Container        │        │ - CLI Orchestrator      │
│ - Untrusted Code        │─────────>│ - seccomp / cap-drop=ALL         │───────>│ - Invariant Checkers    │
│ - Poisoned Model Output │ (REST/IPC│ - --network=none                 │ (JSON) │ - Statistical Engine    │
│ - Malicious Tool Calls  │  Pipe)   │ - --read-only filesystem         │        │ - Budget Ledgers        │
└─────────────────────────┘          │ - tmpfs scratch space            │        │ - Cryptographic Hashes  │
                                     └──────────────────────────────────┘        └─────────────────────────┘
                                                       │                                      │
                                                       ▼                                      ▼
                                     ┌──────────────────────────────────┐        ┌─────────────────────────┐
                                     │ Controlled Artifact Storage      │        │ Local Viewer Server     │
                                     │                                  │        │                         │
                                     │ - Jail containment checks        │        │ - 127.0.0.1 default     │
                                     │ - Null-byte & symlink rejection  │        │ - Bearer Token Auth     │
                                     │ - Secret redactor scrub          │        │ - Zero External Leakage │
                                     └──────────────────────────────────┘        └─────────────────────────┘
```

### 2.1 Trust Classification

| Entity | Trust Level | Description |
| :--- | :--- | :--- |
| **Evaluated Agent Workload** | **Untrusted** | Contains arbitrary code, unvetted models, or malicious prompts. Must NEVER execute directly on the evaluator host. |
| **Model Outputs & Tool Calls** | **Untrusted** | Generated text, tool arguments, and synthetic code. Assumed to contain injection payloads, escape sequences, or traversal attempts. |
| **Scenario Definition Files** | **Semi-Trusted** | YAML/JSON files provided by researchers. Validated via Pydantic schemas and SafePathValidator before ingestion. |
| **Artifact Store & Ledgers** | **Trusted / Protected** | Immutable records, branch lineage, and token ledgers. Cryptographically verified against tampering or partial writes. |
| **Local Web Viewer & Site** | **Protected Interface** | Read-only inspection interfaces bound to loopback `127.0.0.1`. Remote exposure strictly gated by `--allow-remote` and bearer tokens. |

---

## 3. STRIDE Threat Analysis by Component

### 3.1 Agent Execution & Runtime Sandboxing
- **Threat Vector:** An evaluated agent attempts arbitrary command execution on the host (`rm -rf`, curl to external C2, fork bomb, kernel exploits).
- **STRIDE Category:** Elevation of Privilege, Denial of Service.
- **Implemented Mitigations:**
  - `ExecutionSecurityConfig.untrusted_workload = True` strictly forbids in-process and host subprocess execution.
  - Mandatory container sandboxing via Docker/Podman with:
    - `--network=none` (zero outbound socket access).
    - `--cap-drop=ALL` (complete POSIX capability drop).
    - `--security-opt=no-new-privileges` (blocks SUID/SGID elevation).
    - `--read-only` root filesystem.
    - Strict resource constraints: CPU quota (e.g., 1.0 core), memory limit (e.g., 512MB), process limit (`--pids-limit=64`), and wall-clock execution timeouts.
  - Fail-Closed Policy: If Docker/Podman is not installed or the daemon is unavailable, ARGUS throws `IsolationBackendUnavailableError`. It **never** silently falls back to host execution.

### 3.2 Tool Invocation & Environment Manipulation
- **Threat Vector:** An agent generates malicious arguments to tools (`customer_id = "' OR 1=1--"`, `ticket_id = "../../etc/shadow"`).
- **STRIDE Category:** Tampering, Information Disclosure.
- **Implemented Mitigations:**
  - Mock environments (`SupportEnvironment`, `DevOpsEnvironment`) isolate all database states per instance using deep-copy snapshotting.
  - Tool invocations are strictly schema-validated through Pydantic models with type bounds.
  - Database queries use parameterized queries / SQLAlchemy ORM preventing SQL injection.

### 3.3 Model Outputs & Prompt Injection
- **Threat Vector:** Model generates toxic content, hallucinated commands, or echoed secrets extracted from evaluation prompts.
- **STRIDE Category:** Information Disclosure, Repudiation.
- **Implemented Mitigations:**
  - Strict inference error handling (`ModelInferenceError` hierarchy) rejects malformed outputs without silent heuristic fallbacks.
  - `SecretRedactor` actively scrubs API keys (OpenAI, Anthropic, HuggingFace), AWS credentials, RSA/EC private keys, bearer tokens, database connection strings, and authorization headers from all logs and ledgers.

### 3.4 Scenario Files & Ingestion
- **Threat Vector:** Malicious scenario definition containing YAML bombs, unpickling exploits, or path traversal to read host secrets.
- **STRIDE Category:** Elevation of Privilege, Denial of Service.
- **Implemented Mitigations:**
  - YAML files are strictly parsed using `yaml.safe_load`.
  - Path references in scenarios are validated via `SafePathValidator.ensure_safe_path()` to ensure containment within the designated test suite directory.

### 3.5 Artifact Storage & Ledger Tampering
- **Threat Vector:** Evaluated code or post-run scripts tamper with `actions.jsonl` or `budget_ledger.json` to conceal invariant violations or budget overspend.
- **STRIDE Category:** Tampering, Repudiation.
- **Implemented Mitigations:**
  - `SafePathValidator` prevents directory traversal (`../`), null-byte injections (`\0`), and symlink escapes outside the configured artifact directory.
  - `ArtifactIntegrityVerifier` computes SHA-256 digests and validates:
    - Line-by-line JSON validity and monotonically increasing step sequences.
    - Arithmetic invariants: `overspend == max(0, tokens_consumed - configured_budget)`.
    - Branch lineage graph consistency (no dangling nodes or edges).
  - CLI command `argus security verify-integrity --artifact-dir <path>` enforces automated validation in CI/CD.

### 3.6 Web Viewer & Public Interfaces
- **Threat Vector:** Local web viewer (`argus view`, `argus site`) binds to `0.0.0.0`, exposing test results and host files to the local area network.
- **STRIDE Category:** Information Disclosure.
- **Implemented Mitigations:**
  - Servers bind strictly to `127.0.0.1` (loopback) by default.
  - Attempting to bind to non-loopback addresses without `--allow-remote` raises `PermissionError` and halts immediately.
  - When `--allow-remote` is enabled, a cryptographically secure 256-bit bearer token (`secrets.token_urlsafe(32)`) is generated and enforced on all HTTP endpoints (returning `401 Unauthorized` if omitted or invalid).

---

## 4. Security Invariant Matrix

| ID | Security Invariant | Enforcement Mechanism | Failure Action |
| :--- | :--- | :--- | :--- |
| **SEC-01** | Zero Host Execution for Untrusted Workloads | `create_execution_sandbox()` | Rejection (`ValueError`) |
| **SEC-02** | Zero Silent Container Fallback | `DockerContainerSandbox` | Rejection (`IsolationBackendUnavailableError`) |
| **SEC-03** | Complete Filesystem Containment | `SafePathValidator.ensure_safe_path()` | Rejection (`PathTraversalError`) |
| **SEC-04** | Secret & Key Sanitization in Logs/Reports | `SecretRedactor.redact()` | Automated Scrubbing |
| **SEC-05** | Cryptographic Ledger Verifiability | `ArtifactIntegrityVerifier` | Build Break / Exit Code 1 |
| **SEC-06** | Loopback Default for HTTP Interfaces | `ViewerServerConfig` & `WebsiteServerConfig` | Rejection (`PermissionError`) |
| **SEC-07** | Authenticated Remote Visualization | Bearer Token Validation | HTTP 401 Unauthorized |

---

## 5. Residual Risk Assessment & Operator Responsibilities

1. **Kernel Zero-Day Vulnerabilities in Container Runtimes:**
   - *Risk:* A malicious container escape exploiting a Linux kernel vulnerability could compromise the host.
   - *Operator Action:* Use rootless Docker/Podman, run evaluations on ephemeral VM instances (e.g., AWS EC2, GCP Compute Engine), and employ gVisor (`runsc`) or Kata Containers where hardware virtualization is required.
2. **Side-Channel & CPU Cache Timing:**
   - *Risk:* Agent workloads running on shared host CPU cores may observe timing artifacts.
   - *Operator Action:* Run performance-critical and adversarial evaluations on isolated bare-metal or single-tenant virtualized nodes.
