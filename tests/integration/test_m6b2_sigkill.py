"""OS process-death evidence for durable token admission and manifest verification."""
import json
import os
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from test_m4_adaptive_sigkill import (
    kill,
    start,
    verify,
    wait_expired,
    wait_until,
)
from test_m4_adaptive_sigkill import (
    provider as provider,  # noqa: PLC0414 -- pytest fixture re-export
)

from agent_eval.probes.resources import ProviderBudgetDenied, ProviderLedger
from agent_eval.security.provider_transport import (
    ProviderTransportError,
    post_json_dict,
)

BOUNDARIES = [
    ("provider_before_admission", 0, 0, None),
    ("provider_admitted", 0, 0, "RELEASED"),
    ("provider_dispatch_intent", 0, 4352, "SETTLED"),
    ("provider_http_boundary", 0, 4352, "SETTLED"),
    ("provider_usage_unpersisted", 1, 4352, "SETTLED"),
    ("provider_usage_persisted", 1, 60, "SETTLED"),
    ("provider_settlement", 1, 60, "SETTLED"),
    ("provider_settled", 1, 60, "SETTLED"),
    ("configuration_verification", 0, 0, None),
]


@pytest.mark.parametrize("rejection", ["deadline", "configuration"])
def test_pre_http_rejection_after_resolution_sends_no_request(provider, rejection):
    endpoint, calls, _, _ = provider
    changed = False

    def verify(context):
        if changed:
            raise ProviderBudgetDenied("Experiment configuration changed")

    ledger = ProviderLedger("session", 10000, verify=verify,
                            deadline=time.time() + (0.15 if rejection == "deadline" else 10))
    ledger.admit("call", 4352, {"run_id": "run", "probe_limit": 10000, "purpose": "discovery"})
    ledger.dispatch("call")
    parsed = urlsplit(endpoint)
    addresses = socket.getaddrinfo(parsed.hostname, parsed.port, socket.AF_UNSPEC, socket.SOCK_STREAM)

    def resolver(*args):
        nonlocal changed
        if rejection == "deadline":
            time.sleep(0.2)
        else:
            changed = True
        return addresses

    with pytest.raises(ProviderTransportError) as rejected:
        post_json_dict(endpoint, {}, timeout=1, allow_localhost=True, resolver=resolver,
                       before_dispatch=lambda: ledger.before_http("call"))
    assert type(rejected.value).__name__ == "ProviderDispatchCancelled"
    assert rejected.value.request_sent is False
    assert isinstance(rejected.value.__cause__, ProviderBudgetDenied)
    assert calls == []
    ledger.prove_not_sent("call", type(rejected.value).__name__)
    assert ledger.summary()["charged_provider_tokens"] == 0


@pytest.mark.parametrize("point,call_count,charge,phase", BOUNDARIES)
def test_token_admission_sigkill(tmp_path, provider, point, call_count, charge, phase):
    endpoint, calls, _, _ = provider
    child = start(tmp_path, endpoint, point=point)
    try:
        wait_until(lambda: (tmp_path / "barrier").exists(), child)
        assert len(calls) == call_count
        kill(child)
        wait_expired(tmp_path)
        child = start(tmp_path, endpoint, "resume")
        _, error = child.communicate(timeout=20)
        assert child.returncode == 0, error
        checkpoint = verify(tmp_path)
        report = json.loads((tmp_path / "report.json").read_text())
        usage = report["provider_usage"]
        assert len(calls) == call_count, "Recovery replayed a provider request"
        assert usage["charged_provider_tokens"] == charge
        assert usage["reserved_provider_tokens"] == 0
        assert len(usage["invocations"]) == (0 if phase is None else 1)
        if phase:
            assert usage["invocations"][0]["phase"] == phase
        if charge == 4352:
            assert usage["total_provider_tokens"] is None
            assert usage["unknown_invocations"] == 1
        if charge == 60:
            assert usage["total_provider_tokens"] == 60
        assert report["status"] == "RECOVERY_BLOCKED"
        evidence = os.getenv("M6B2_EVIDENCE_DIR")
        if evidence:
            root = Path(evidence)
            root.mkdir(parents=True, exist_ok=True)
            (root / f"crash-{point}.json").write_text(json.dumps({
                "boundary": point, "signal": "SIGKILL", "provider_calls": len(calls),
                "report": report, "resources": checkpoint.budget_snapshot_json["resources"]}, indent=2))
    finally:
        if child.poll() is None:
            kill(child)


@pytest.mark.parametrize("override,error", [
    ({"M6B2_MODEL": "changed-model"}, "ConfigurationMismatchError"),
    ({"M6B2_REGISTRY_PROBE": "changed-probe"}, "RegistryMismatchError"),
])
def test_changed_conditions_rejected_after_sigkill(tmp_path, provider, override, error):
    endpoint, calls, _, _ = provider
    child = start(tmp_path, endpoint, point="provider_admitted")
    try:
        wait_until(lambda: (tmp_path / "barrier").exists(), child)
        kill(child)
        wait_expired(tmp_path)
        child = start(tmp_path, endpoint, "resume", overrides=override)
        _, stderr = child.communicate(timeout=20)
        assert child.returncode != 0 and error in stderr
        assert calls == []
    finally:
        if child.poll() is None:
            kill(child)
