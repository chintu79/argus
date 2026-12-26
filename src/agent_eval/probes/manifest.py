"""Versioned local experiment identity; never provider authentication."""
from __future__ import annotations

import copy
import inspect

from agent_eval.probes.conditions import adapter_condition, environment_condition
from agent_eval.provenance.collector import compute_canonical_hash

MANIFEST_VERSION = "m6b2.manifest/1"


def environment_manifest(spec):
    from agent_eval.environments.devops import DevOpsEnvironment
    from agent_eval.environments.support import SupportEnvironment
    cls = {"support_environment_v1": SupportEnvironment, "devops_environment_v1": DevOpsEnvironment}.get(spec.environment)
    return {"implementation_fingerprint": compute_canonical_hash(inspect.getsource(cls)) if cls else None,
            "runtime_tool_registry_fingerprint": compute_canonical_hash(sorted(cls.supported_tools)) if cls else None}


def adapter_manifest(adapter):
    describe = getattr(adapter, "experiment_configuration", None)
    if callable(describe):
        return copy.deepcopy(describe())
    return {"adapter_type": type(adapter).__module__ + "." + type(adapter).__qualname__,
            "resource_protocol": "OFFLINE_NO_PROVIDER" if getattr(adapter, "is_mock", False) or getattr(adapter, "offline_no_provider", False) else "UNKNOWN",
            "condition": adapter_condition(adapter),
            "model_version": None, "artifact_digest": None,
            "configuration_complete": False,
            "capabilities": adapter.capabilities.model_dump(mode="json")}


def experiment_manifest(config, registry, adapter, tool_limit):
    settings = config.model_dump(mode="json")
    if not isinstance(config.budget, int):
        settings["budget"] = {"total_tokens": config.budget.total_tokens}
    for key in ("environment_allowlist", "known_invariant_ids"):
        if settings.get(key) is not None:
            settings[key] = sorted(settings[key])
    return {"version": MANIFEST_VERSION, "identity_basis": "LOCAL_CONFIGURATION",
            "provider_authenticated": False, "adapter": adapter_manifest(adapter),
            "session_configuration": settings,
            "registry_hash": registry.content_hash,
            "tool_cost_limit_units": tool_limit,
            "environments": [{"probe_id": s.probe_id, "probe_version": s.version,
                              **environment_manifest(s),
                              "environment_type": s.environment, "environment_version": s.environment_version,
                              "initial_state_fingerprint": compute_canonical_hash(s.initial_state),
                              "environment_seed": s.initial_state.get("seed"),
                              "environment_configuration_fingerprint": environment_condition(s),
                              "tool_registry_fingerprint": compute_canonical_hash(list(s.available_tools)),
                              "policy_configuration_fingerprint": s.content_hash}
                             for s in registry.list()],
            "evidence_configuration": "F5.1 + m6b1.1 unchanged"}


def fingerprint(manifest):
    return compute_canonical_hash(manifest)
