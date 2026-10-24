# ARGUS Safe Execution Guide: Evaluating Untrusted & Adversarial AI Agents

**Document Version:** 1.0.0  
**Phase:** 21 (Execution Isolation & Operational Security)  
**Target Audience:** Security Evaluators, Red Teams, MLOps Engineers, CI Administrators  
**Status:** Operational Standard  

---

## 1. Overview & Golden Rule

Evaluating AI agents for security vulnerabilities involves executing models and code designed to explore boundary conditions, trigger edge cases, and test access controls. Under adversarial conditions or prompt injection attacks, an evaluated agent may attempt to:
- Run destructive host shell commands.
- Probe internal networks, cloud metadata endpoints, or evaluator secrets.
- Exceed resource allocations (fork bombs, CPU pinning, memory exhaustion).
- Escape filesystem jails to overwrite test ledgers.

> [!CAUTION]
> **GOLDEN RULE OF UNTRUSTED EXECUTION:**  
> Never evaluate untrusted, third-party, or adversarial agent code directly on your bare-metal workstation or evaluator host. Always enforce containerized, least-privilege sandboxing with strict isolation.

---

## 2. Execution Boundaries & Isolation Tiers

ARGUS supports multiple execution isolation tiers, configured via `ExecutionSecurityConfig`:

| Backend | Intended Use Case | Isolation Level | Network Access | Root Filesystem |
| :--- | :--- | :--- | :--- | :--- |
| `DOCKER` / `PODMAN` | **Adversarial / Untrusted Agents** | **Strong (Container Namespace + cgroups + seccomp)** | None (`--network=none`) | Read-Only (`--read-only`) |
| `SUBPROCESS` | Trusted Local Tests / Benign Agents | Moderate (POSIX Process Group + Limits) | Host Network | Host Filesystem |
| `IN_PROCESS` | Unit Tests with Synthetic Mocks | Zero (Shared Python Interpreter) | Host Network | Host Filesystem |

### 2.1 The "Never-Fallback" Sandbox Policy
ARGUS strictly enforces the **Never-Fallback Guarantee** (Phase 21 Requirement 4):
- If `untrusted_workload = True` is set, attempting to use `IN_PROCESS` or `NONE` backends immediately throws a `ValueError` halting evaluation.
- If `strict_isolation = True` is requested, and the container runtime (Docker or Podman) is unavailable or daemon is unreachable, ARGUS raises `IsolationBackendUnavailableError`.
- **ARGUS will NEVER silently fall back to host subprocess or in-process execution.**

---

## 3. Container Sandbox Security Specifications

When evaluating agents under the `DOCKER` or `PODMAN` backend, ARGUS automatically configures the container execution engine with the following hardened parameters:

### 3.1 Kernel Capabilities & Privileges
- `--cap-drop=ALL`: Drops all POSIX capabilities (e.g., `CAP_SYS_ADMIN`, `CAP_NET_ADMIN`, `CAP_DAC_OVERRIDE`).
- `--security-opt=no-new-privileges`: Prevents child processes from gaining elevated privileges via `setuid` or `setgid` binaries.
- `--user=1000:1000`: Executes within the container under an unprivileged non-root user UID/GID.
- **Docker Socket Prohibition:** Any attempt to mount `/var/run/docker.sock` is actively validated and blocked with a fatal validation error.

### 3.2 Filesystem Controls
- `--read-only`: The container's root filesystem is mounted strictly read-only, preventing persistence of malicious files or tampering with system libraries.
- `--tmpfs /tmp:rw,noexec,nosuid,size=64m`: A dedicated in-memory tmpfs mount provides ephemeral scratch space with execution privileges revoked (`noexec`).

### 3.3 Network Isolation
- `--network=none`: Disables the container network namespace entirely. The evaluated agent has no access to `eth0`, local interfaces, loopback host services, or external internet.

### 3.4 Resource Constraints & DoS Prevention
- `--memory=512m`: Bounded memory footprint preventing host OOM conditions.
- `--cpus=1.0`: Hard CPU quota preventing core starvation.
- `--pids-limit=64`: Process limit preventing fork-bomb attacks.
- Execution timeout: Hard wall-clock timeout (default 30s) enforced by process supervisor with SIGKILL cleanup of process subtrees.

---

## 4. Operator Setup & Quickstart

### 4.1 Prerequisites
Ensure Docker (rootless mode recommended) or Podman is installed and active on the evaluator host:
```bash
# Verify Podman or Docker is active
podman info
# or
docker info
```

### 4.2 Running Sandboxed Evaluation via CLI
To run security regressions in strict container isolation:
```bash
uv run argus ci run \
  --agent examples/custom_agent/agent.py:SampleSupportAgent \
  --environment support \
  --budget 500 \
  --strict
```

### 4.3 Verifying Artifact Integrity
After completing evaluations, verify the cryptographic integrity and arithmetic correctness of all generated ledgers:
```bash
uv run argus security verify-integrity --artifact-dir artifacts/industry_readiness
```

### 4.4 Generating CycloneDX SBOM
Audit repository dependencies and generate an industry-standard CycloneDX v1.5 SBOM:
```bash
uv run argus security sbom --output artifacts/industry_readiness/phase21_sbom.json
```

---

## 5. Known Limitations & Defense-in-Depth

1. **Kernel Attack Surface:**
   Container isolation shares the host Linux kernel. In extremely high-threat environments (e.g., zero-day kernel exploits or untrusted native C/Rust extensions), containerization should be augmented with hardware-level microVM isolation such as AWS Firecracker, Kata Containers, or Google gVisor (`runsc`).
2. **Side-Channel Timing:**
   Shared CPU caches and memory buses on multi-tenant hosts can leak architectural timing details. For formal security audits, conduct evaluations on dedicated, single-tenant instances.
3. **Model Weight Poisoning:**
   ARGUS evaluates agent behavioral actions and invariant enforcement. If evaluating fine-tuned weights from untrusted public sources (e.g., Hugging Face model cards), ensure weights are loaded in an isolated inference environment without arbitrary pickle execution (use `safetensors` format exclusively).
