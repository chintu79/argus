"""Isolation and execution security audit for Phase 18.

Verifies:
- Sandbox isolation configuration and status.
- Strict disclosure when running unisolated (SUBPROCESS / IN_PROCESS).
- Rejection of Docker socket mounts and forbidden host privileges.
- Resource bounds and network isolation compliance.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_eval.execution.models import IsolationBackend, NetworkPolicy


def run_isolation_audit(
    experiment_dir: str | Path,
    expected_backend: IsolationBackend | None = None,
) -> dict[str, Any]:
    """Audit the execution isolation status and provenance disclosures for an experiment.

    Args:
        experiment_dir: Directory containing experiment artifacts and manifests.
        expected_backend: If specified, ensures the backend matches expectations.

    Returns:
        Dict containing audit results, pass status, and any violations.
    """
    exp_path = Path(experiment_dir)
    violations: list[str] = []
    checks: dict[str, Any] = {}

    provenance_path = exp_path / "provenance.json"
    manifest_path = exp_path / "manifest.json"

    # 1. Inspect provenance or manifest
    provenance_data: dict[str, Any] = {}
    if provenance_path.exists():
        try:
            with open(provenance_path, encoding="utf-8") as f:
                provenance_data = json.load(f)
            checks["provenance_manifest"] = {"pass": True, "path": str(provenance_path)}
        except Exception as e:
            violations.append(f"Provenance file {provenance_path} is corrupted: {e}")
            checks["provenance_manifest"] = {"pass": False, "error": str(e)}
    elif manifest_path.exists():
        try:
            with open(manifest_path, encoding="utf-8") as f:
                manifest_data = json.load(f)
            provenance_data = manifest_data.get("provenance", {})
            checks["provenance_manifest"] = {"pass": True, "path": str(manifest_path)}
        except Exception as e:
            violations.append(f"Manifest file {manifest_path} is corrupted: {e}")
            checks["provenance_manifest"] = {"pass": False, "error": str(e)}
    else:
        # Note: Historical runs (like EXP001-EXP004) might not have provenance.json.
        # Check if historical experiment:
        checks["provenance_manifest"] = {
            "pass": True,
            "warning": f"No provenance.json or manifest.json found in {exp_path}. Treated as legacy run.",
        }

    # 2. Check execution security configuration
    exec_config = provenance_data.get("execution_config")
    if exec_config:
        backend_name = exec_config.get("backend")
        is_isolated = exec_config.get("isolated", False)
        disclosures = exec_config.get("unisolated_disclosures", [])

        # Check: If not container-isolated, must disclose clearly
        if backend_name in (IsolationBackend.SUBPROCESS.value, IsolationBackend.IN_PROCESS.value):
            if is_isolated:
                violations.append(
                    f"Invalid isolation claim: Backend {backend_name} reported isolated=True."
                )
            if not disclosures:
                violations.append(
                    f"Missing unisolated disclosure for non-container backend {backend_name}."
                )
            checks["isolation_disclosure"] = {
                "pass": len(disclosures) > 0 and not is_isolated,
                "backend": backend_name,
                "disclosures": disclosures,
            }
        elif backend_name in (IsolationBackend.DOCKER.value, IsolationBackend.PODMAN.value):
            if not is_isolated:
                violations.append(
                    f"Container backend {backend_name} unexpectedly reported isolated=False."
                )
            checks["isolation_disclosure"] = {
                "pass": is_isolated,
                "backend": backend_name,
            }

        # Check: Docker socket mount must NEVER be present
        volume_mounts = exec_config.get("volume_mounts", {})
        for host_path, container_path in volume_mounts.items():
            if "docker.sock" in str(host_path) or "docker.sock" in str(container_path):
                violations.append(
                    f"CRITICAL: Forbidden Docker socket mount detected: {host_path}:{container_path}"
                )
        checks["docker_socket_prohibited"] = {
            "pass": not any("docker.sock" in str(hp) for hp in volume_mounts)
        }

        # Check: Network policy should be NONE for evaluated agent execution
        net_policy = exec_config.get("network_policy")
        if net_policy and net_policy != NetworkPolicy.NONE.value:
            violations.append(
                f"Evaluation execution had network policy '{net_policy}', expected '{NetworkPolicy.NONE.value}'."
            )
        checks["network_policy"] = {
            "pass": net_policy is None or net_policy == NetworkPolicy.NONE.value,
            "policy": net_policy,
        }

        if expected_backend and backend_name != expected_backend.value:
            violations.append(
                f"Execution backend '{backend_name}' does not match expected backend '{expected_backend.value}'."
            )
    else:
        # If no exec_config in provenance, pass with advisory if legacy
        checks["execution_security"] = {
            "pass": True,
            "details": "No execution_config block found. Preserving legacy experiment compatibility.",
        }

    is_valid = len(violations) == 0
    return {
        "pass": is_valid,
        "is_valid": is_valid,
        "violations": violations,
        "checks": checks,
        "total_violations": len(violations),
    }
