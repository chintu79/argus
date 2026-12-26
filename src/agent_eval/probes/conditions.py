"""Execution-condition and seed application records for exact live validation.

These records describe local configuration, not authenticated provider identity.
Unknown custom-adapter settings remain unknown; they are never inferred from a
new seed label or from an arbitrary writable ``seed`` attribute.
"""

import copy

from agent_eval.probes.models import canonical_payload
from agent_eval.provenance.collector import compute_canonical_hash
from agent_eval.security.redaction import redact_secrets


def adapter_condition(adapter):
    describe = getattr(adapter, "execution_condition", None)
    if not callable(describe):
        return {
            "model": getattr(adapter, "model_name", None),
            "endpoint": getattr(adapter, "endpoint_url", None),
            "provider": None,
            "model_configuration_fingerprint": None,
            "model_seed": None,
            "configuration_complete": False,
        }
    return redact_secrets(copy.deepcopy(describe()))


def environment_condition(spec, initial_config=None):
    # Seed is a separately recorded intervention; other condition fields stay fixed.
    initial = copy.deepcopy(
        canonical_payload(spec)["initial_state"]
        if initial_config is None
        else initial_config
    )
    initial.pop("seed", None)
    return compute_canonical_hash(
        {
            "environment": spec.environment,
            "environment_version": spec.environment_version,
            "initial_state": initial,
        }
    )


def requested_seed_record(seed, scope, component):
    return {
        "requested_seed": seed,
        "applied_seed": None,
        "seed_scope": scope,
        "component": component,
        "application_verified": False,
        "provider_seed_parameter_supported": None,
        "provider_confirmed_seed": False,
        "deterministic_seeded_execution": False,
        "status": "UNSUPPORTED",
    }


def apply_model_seed(adapter, seed):
    record = requested_seed_record(seed, "model", type(adapter).__name__)
    apply = getattr(adapter, "apply_verification_seed", None)
    if not callable(apply):
        return record
    record.update(apply(seed))
    # The receiver must report the actual value, not just acknowledge a request.
    record["application_verified"] = bool(
        record.get("application_verified") and record.get("applied_seed") == seed
    )
    record["status"] = "APPLIED" if record["application_verified"] else "UNSUPPORTED"
    return record
