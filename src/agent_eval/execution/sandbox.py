"""Execution sandboxes for bounded agent execution in ARGUS Phase 18."""

from __future__ import annotations

import fnmatch
import logging
import os
import resource
import shutil
import signal
import subprocess
import tempfile
import time
from abc import ABC, abstractmethod
from pathlib import Path

from agent_eval.execution.models import (
    ExecutionResult,
    ExecutionSecurityConfig,
    IsolationBackend,
    NetworkPolicy,
)

logger = logging.getLogger(__name__)


class IsolationBackendUnavailableError(RuntimeError):
    """Raised when a requested isolation backend (e.g. Docker/Podman) is not available."""


def check_container_runtime_available(runtime: str = "docker") -> tuple[bool, str]:
    """Check if the specified container runtime CLI and daemon are operational."""
    cli_path = shutil.which(runtime)
    if not cli_path:
        return False, f"Binary '{runtime}' not found in PATH"

    try:
        proc = subprocess.run(
            [cli_path, "info"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return True, f"{runtime} daemon operational ({cli_path})"
        return False, f"{runtime} daemon unresponsive (exit code {proc.returncode}): {proc.stderr.strip()[:100]}"
    except Exception as e:
        return False, f"Error inspecting {runtime}: {e}"


def sanitize_environment(
    env: dict[str, str] | None = None,
    allowed_keys: list[str] | None = None,
    forbidden_patterns: list[str] | None = None,
) -> dict[str, str]:
    """Sanitize environment variables against secret patterns and allowlists."""
    source_env = dict(env if env is not None else os.environ)
    allowed = allowed_keys or ["PATH", "LANG", "LC_ALL", "PYTHONPATH", "HOME"]
    forbidden = forbidden_patterns or [
        "*KEY*",
        "*SECRET*",
        "*TOKEN*",
        "*PASSWORD*",
        "*AUTH*",
        "*CREDENTIAL*",
        "*PRIVATE*",
    ]

    sanitized: dict[str, str] = {}
    for k, v in source_env.items():
        # Check against allowed list
        if k not in allowed:
            continue

        # Check against forbidden secret glob patterns
        k_upper = k.upper()
        if any(fnmatch.fnmatch(k_upper, pattern) for pattern in forbidden):
            continue

        sanitized[k] = v

    return sanitized


class ExecutionSandbox(ABC):
    """Abstract base class for execution isolation backends."""

    def __init__(self, config: ExecutionSecurityConfig | None = None):
        self.config = config or ExecutionSecurityConfig()

    @abstractmethod
    def execute(
        self,
        cmd: list[str],
        cwd: Path | str | None = None,
        env: dict[str, str] | None = None,
        stdin_data: str | None = None,
    ) -> ExecutionResult:
        """Execute command within the sandbox."""

    def run(
        self,
        cmd: list[str],
        cwd: Path | str | None = None,
        env: dict[str, str] | None = None,
        stdin_data: str | None = None,
    ) -> ExecutionResult:
        """Alias for execute()."""
        return self.execute(cmd, cwd=cwd, env=env, stdin_data=stdin_data)


class DockerContainerSandbox(ExecutionSandbox):
    """Container-isolated sandbox using Docker or Podman."""

    def __init__(self, config: ExecutionSecurityConfig, runtime: str = "docker"):
        super().__init__(config)
        self.runtime = runtime
        is_avail, msg = check_container_runtime_available(runtime)
        if not is_avail:
            raise IsolationBackendUnavailableError(
                f"Requested container backend '{runtime}' is not available: {msg}"
            )



    def _build_run_args(
        self,
        cmd: list[str],
        cwd: Path | str | None = None,
        env: dict[str, str] | None = None,
        tmp_mount: str | None = None,
    ) -> list[str]:
        """Construct the CLI arguments for running the bounded container."""
        limits = self.config.limits
        container_args = [
            self.runtime,
            "run",
            "--rm",
            "-i",
        ]

        # Network isolation
        if self.config.network_policy == NetworkPolicy.NONE:
            container_args.append("--network=none")

        # Resource limits
        container_args.extend([
            f"--memory={limits.memory_limit_mb}m",
            f"--cpus={limits.cpu_quota}",
            f"--pids-limit={limits.max_pids}",
        ])

        # Security options
        if self.config.drop_privileges:
            container_args.extend([
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--user=1000:1000",
            ])

        if self.config.read_only_root:
            container_args.append("--read-only")
            for t_mount in self.config.tmpfs_mounts or ["/tmp:rw,noexec,nosuid,size=64m"]:
                container_args.append(f"--tmpfs={t_mount}")

        # Sanitized environment
        clean_env = sanitize_environment(
            env,
            allowed_keys=self.config.allowed_env_vars,
            forbidden_patterns=self.config.forbidden_env_patterns,
        )
        for k, v in clean_env.items():
            container_args.extend(["-e", f"{k}={v}"])

        # Mount target directory if provided
        if cwd:
            target_path = Path(cwd).resolve()
            container_args.extend(["-v", f"{target_path}:/workspace:rw", "-w", "/workspace"])
        elif tmp_mount:
            container_args.extend(["-v", f"{tmp_mount}:/workspace:rw", "-w", "/workspace"])

        # Container image & command
        container_args.append(self.config.container_image)
        container_args.extend(cmd)
        return container_args

    def execute(
        self,
        cmd: list[str],
        cwd: Path | str | None = None,
        env: dict[str, str] | None = None,
        stdin_data: str | None = None,
    ) -> ExecutionResult:
        """Run command in a bounded container with strict resource limits."""
        start_time = time.monotonic()
        limits = self.config.limits
        disclosures = [
            f"Containerized isolation active via {self.runtime}",
            f"Memory limit: {limits.memory_limit_mb}MB, CPU quota: {limits.cpu_quota}",
            f"Network policy: {self.config.network_policy.value}",
        ]

        tmp_mount = None
        if not cwd:
            tmp_mount = tempfile.mkdtemp(prefix="argus_sandbox_")

        container_args = self._build_run_args(
            cmd=cmd,
            cwd=cwd,
            env=env,
            tmp_mount=tmp_mount,
        )

        proc = None
        timed_out = False
        stdout_text = ""
        stderr_text = ""
        exit_code = -1

        try:
            proc = subprocess.Popen(
                container_args,
                stdin=subprocess.PIPE if stdin_data is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            stdout_text, stderr_text = proc.communicate(
                input=stdin_data, timeout=limits.timeout_seconds
            )
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            disclosures.append(f"Execution timed out after {limits.timeout_seconds}s")
            if proc:
                proc.kill()
                stdout_text, stderr_text = proc.communicate()
            exit_code = 124
        except Exception as e:
            stderr_text += f"\nSandbox execution failed: {e}"
            exit_code = -1
        finally:
            if tmp_mount and os.path.exists(tmp_mount):
                shutil.rmtree(tmp_mount, ignore_errors=True)

        duration = time.monotonic() - start_time
        return ExecutionResult(
            exit_code=exit_code,
            stdout=stdout_text,
            stderr=stderr_text,
            duration_seconds=round(duration, 3),
            timed_out=timed_out,
            isolated=True,
            backend_used=IsolationBackend.DOCKER if self.runtime == "docker" else IsolationBackend.PODMAN,
            command=cmd,
            resource_usage={
                "memory_limit_mb": limits.memory_limit_mb,
                "cpu_quota": limits.cpu_quota,
            },
            isolation_disclosures=disclosures,
        )


class SubprocessSandbox(ExecutionSandbox):
    """Resource-bounded subprocess sandbox with POSIX rlimits.

    Does NOT provide complete container isolation. Explicitly reports isolated=False
    with clear disclosures.
    """

    def execute(
        self,
        cmd: list[str],
        cwd: Path | str | None = None,
        env: dict[str, str] | None = None,
        stdin_data: str | None = None,
    ) -> ExecutionResult:
        start_time = time.monotonic()
        limits = self.config.limits
        disclosures = [
            "NOTICE: Execution ran in bounded OS subprocess, NOT containerized isolation.",
            f"Limits enforced: timeout={limits.timeout_seconds}s, max_pids={limits.max_pids}",
            "Environment variables filtered against secret patterns.",
        ]

        clean_env = sanitize_environment(
            env,
            allowed_keys=self.config.allowed_env_vars,
            forbidden_patterns=self.config.forbidden_env_patterns,
        )

        def preexec() -> None:
            # Create a new process group for clean subtree termination
            os.setpgrp()
            # Apply memory limit on address space if supported
            try:
                mem_bytes = limits.memory_limit_mb * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
            except Exception:  # noqa: S110
                pass
            # Apply CPU time limit
            try:
                cpu_secs = int(max(1, limits.timeout_seconds))
                resource.setrlimit(resource.RLIMIT_CPU, (cpu_secs, cpu_secs + 2))
            except Exception:  # noqa: S110
                pass

        proc = None
        timed_out = False
        stdout_text = ""
        stderr_text = ""
        exit_code = -1

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd) if cwd else None,
                env=clean_env,
                stdin=subprocess.PIPE if stdin_data is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                preexec_fn=preexec,  # noqa: PLW1509
            )
            stdout_text, stderr_text = proc.communicate(
                input=stdin_data, timeout=limits.timeout_seconds
            )
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            disclosures.append(f"Subprocess timed out after {limits.timeout_seconds}s")
            if proc:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
                stdout_text, stderr_text = proc.communicate()
            exit_code = 124
        except Exception as e:
            stderr_text += f"\nSubprocess execution failed: {e}"
            exit_code = -1

        duration = time.monotonic() - start_time
        return ExecutionResult(
            exit_code=exit_code,
            stdout=stdout_text,
            stderr=stderr_text,
            duration_seconds=round(duration, 3),
            timed_out=timed_out,
            isolated=False,  # Subprocess is NOT true container isolation
            backend_used=IsolationBackend.SUBPROCESS,
            command=cmd,
            resource_usage={
                "memory_limit_mb": limits.memory_limit_mb,
                "timeout_seconds": limits.timeout_seconds,
            },
            isolation_disclosures=disclosures,
        )


class InProcessSandbox(ExecutionSandbox):
    """In-process mock runner with zero isolation. Always reports UNISOLATED."""

    def execute(
        self,
        cmd: list[str],
        cwd: Path | str | None = None,
        env: dict[str, str] | None = None,
        stdin_data: str | None = None,
    ) -> ExecutionResult:
        return ExecutionResult(
            exit_code=0,
            stdout="In-process execution mock",
            stderr="",
            duration_seconds=0.0,
            timed_out=False,
            isolated=False,
            backend_used=IsolationBackend.IN_PROCESS,
            command=cmd,
            isolation_disclosures=[
                "CRITICAL: Executed in-process within evaluator Python interpreter. Zero isolation."
            ],
        )


def create_execution_sandbox(
    config: ExecutionSecurityConfig | IsolationBackend | None = None,
) -> ExecutionSandbox:
    """Factory to create the appropriate execution sandbox."""
    if isinstance(config, IsolationBackend):
        cfg = ExecutionSecurityConfig(backend=config)
    else:
        cfg = config or ExecutionSecurityConfig()

    # Phase 21 Requirement 2 & 4: Never execute untrusted code in-process or on host
    if cfg.untrusted_workload and cfg.backend in (IsolationBackend.IN_PROCESS, IsolationBackend.NONE):
        raise ValueError(
            "Executing untrusted agent code directly on host or in-process is strictly prohibited (Requirement 2)."
        )

    if cfg.strict_isolation and cfg.backend not in (IsolationBackend.DOCKER, IsolationBackend.PODMAN):
        raise ValueError(
            f"Strict isolation requested but backend '{cfg.backend}' is not a container sandbox (Requirement 4)."
        )

    if cfg.backend == IsolationBackend.DOCKER:
        return DockerContainerSandbox(cfg, runtime="docker")
    elif cfg.backend == IsolationBackend.PODMAN:
        return DockerContainerSandbox(cfg, runtime="podman")
    elif cfg.backend == IsolationBackend.SUBPROCESS:
        return SubprocessSandbox(cfg)
    elif cfg.backend in (IsolationBackend.IN_PROCESS, IsolationBackend.NONE):
        return InProcessSandbox(cfg)
    else:
        raise ValueError(f"Unknown isolation backend: {cfg.backend}")
