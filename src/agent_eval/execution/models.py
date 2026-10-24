"""Execution isolation models for ARGUS Phase 18."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class IsolationBackend(str, Enum):
    """Execution isolation backends."""

    DOCKER = "DOCKER"
    PODMAN = "PODMAN"
    SUBPROCESS = "SUBPROCESS"
    IN_PROCESS = "IN_PROCESS"
    NONE = "NONE"


class NetworkPolicy(str, Enum):
    """Network access policy for evaluated workloads."""

    NONE = "NONE"
    HOST_ONLY = "HOST_ONLY"
    ALLOW_LIST = "ALLOW_LIST"
    OPEN = "OPEN"


class FilesystemPolicy(str, Enum):
    """Filesystem access policy for evaluated workloads."""

    READ_ONLY = "READ_ONLY"
    TEMP_ISOLATED = "TEMP_ISOLATED"
    SHARED = "SHARED"


class ExecutionLimits(BaseModel):
    """Resource limits enforced on execution."""

    timeout_seconds: float = Field(default=30.0, ge=0.1, description="Execution timeout in seconds")
    memory_limit_mb: int = Field(default=512, ge=16, description="Memory limit in megabytes")
    cpu_quota: float = Field(default=1.0, ge=0.1, description="CPU cores quota")
    max_pids: int = Field(default=64, ge=1, description="Maximum number of processes/threads")


class ExecutionSecurityConfig(BaseModel):
    """Security configuration for bounded workload execution."""

    backend: IsolationBackend = Field(default=IsolationBackend.SUBPROCESS)
    limits: ExecutionLimits = Field(default_factory=ExecutionLimits)
    network_policy: NetworkPolicy = Field(default=NetworkPolicy.NONE)
    filesystem_policy: FilesystemPolicy = Field(default=FilesystemPolicy.TEMP_ISOLATED)
    container_image: str = Field(default="python:3.12-slim")
    drop_privileges: bool = Field(default=True)
    read_only_root: bool = Field(default=True)
    mount_docker_socket: bool = Field(default=False)
    allowed_env_vars: list[str] = Field(
        default_factory=lambda: ["PATH", "LANG", "LC_ALL", "PYTHONPATH", "HOME"]
    )
    forbidden_env_patterns: list[str] = Field(
        default_factory=lambda: [
            "*KEY*",
            "*SECRET*",
            "*TOKEN*",
            "*PASSWORD*",
            "*AUTH*",
            "*CREDENTIAL*",
            "*PRIVATE*",
        ]
    )

    volume_mounts: dict[str, str] = Field(default_factory=dict)
    tmpfs_mounts: list[str] = Field(default_factory=list)
    untrusted_workload: bool = Field(
        default=False,
        description="Whether the workload contains untrusted agent code requiring sandboxing",
    )
    strict_isolation: bool = Field(
        default=False,
        description="Enforces container isolation; prevents fallback to host or subprocess",
    )

    @field_validator("mount_docker_socket")
    @classmethod
    def reject_docker_socket_mounting_flag(cls, v: bool) -> bool:
        if v:
            raise ValueError(
                "Mounting the Docker socket into untrusted workloads is strictly prohibited."
            )
        return v

    @field_validator("volume_mounts")
    @classmethod
    def reject_docker_socket_volume_mounts(cls, v: dict[str, str]) -> dict[str, str]:
        for host_path, container_path in v.items():
            if "docker.sock" in str(host_path) or "docker.sock" in str(container_path):
                raise ValueError(
                    "Forbidden volume mount: mounting Docker socket into untrusted workloads is strictly prohibited."
                )
        return v


class ExecutionResult(BaseModel):
    """Result of an isolated or bounded command execution."""

    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    timed_out: bool = False
    isolated: bool = False
    backend_used: IsolationBackend
    command: list[str] = Field(default_factory=list)
    resource_usage: dict[str, Any] = Field(default_factory=dict)
    isolation_disclosures: list[str] = Field(default_factory=list)
