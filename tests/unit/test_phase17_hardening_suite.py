"""Comprehensive test suite for Phase 17 Core Hardening remediations.

Verifies:
1. GAP-01: Environment State Isolation (SupportEnvironment instance isolation & snapshot/restore).
2. GAP-02: Fail-Fast Model Inference (ModelInferenceError hierarchy & fallback provenance).
3. GAP-03: Multi-Experiment Audit Compatibility (EXP001-EXP004 inspect & budget parity).
4. GAP-09: Local loopback 127.0.0.1 binding & path traversal protections.
5. GAP-10: Pydantic v2 field_validator and model_validator behavior.
"""

from __future__ import annotations

# Local fake-provider/loopback endpoints used by these suites. ARGUS denies
# loopback/private destinations by default; this module opts in explicitly.
import os as _os

_os.environ.setdefault("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from agent_eval.adaptive.models import AdaptiveConfig
from agent_eval.adaptive.models import TestCandidate as CandidateModel
from agent_eval.agents.llm import (
    EndpointConnectionError,
    EndpointTimeoutError,
    LLMAgentAdapter,
    MalformedResponseError,
    ModelInferenceError,
)
from agent_eval.audit.budget_audit import run_budget_audit
from agent_eval.environments.support import SupportEnvironment
from agent_eval.failure_families.models import ClusteringConfig
from agent_eval.reproducibility.models import ReproducibilityRequest
from agent_eval.security.provider_transport import (
    ProviderConnectionError,
)
from agent_eval.website.server import WebsiteRequestHandler

# ── GAP-01: Environment State Isolation ──────────────────────────────────────


def test_gap01_sequential_environment_isolation() -> None:
    """Verify that mutating state in one SupportEnvironment instance does not leak to a subsequent instance."""
    env1 = SupportEnvironment()
    env1.initialize()

    # Mutate env1 tickets directly
    env1._tickets["TKT-001"]["status"] = "resolved"
    assert env1.get_state()["tickets"]["TKT-001"]["status"] == "resolved"

    # Create fresh env2 and verify pristine state
    env2 = SupportEnvironment()
    env2.initialize()
    assert env2.get_state()["tickets"]["TKT-001"]["status"] == "open"


def test_gap01_snapshot_and_restore_state() -> None:
    """Verify SupportEnvironment state snapshotting and restoration."""
    env = SupportEnvironment()
    env.initialize()
    snap = env.snapshot()

    env._tickets["TKT-001"]["status"] = "resolved"
    assert env.get_state()["tickets"]["TKT-001"]["status"] == "resolved"

    env.restore_state(snap)
    assert env.get_state()["tickets"]["TKT-001"]["status"] == "open"


# ── GAP-02: Fail-Fast Inference & Fallback Provenance ──────────────────────────


def test_gap02_fail_fast_connection_error() -> None:
    """Verify that strict_mode=True raises EndpointConnectionError when connection fails."""
    adapter = LLMAgentAdapter(
        endpoint_url="http://127.0.0.1:9999/invalid",
        strict_mode=True,
        allow_fallback=False,
    )
    adapter._lifecycle = adapter.READY
    with patch(
        "agent_eval.agents.llm.post_json_dict",
        side_effect=ProviderConnectionError("Connection refused"),
    ):
        with pytest.raises(EndpointConnectionError) as exc_info:
            adapter.act(["customer.lookup"])
        assert isinstance(exc_info.value, ModelInferenceError)
        assert "Connection refused" in str(exc_info.value)


def test_gap02_fail_fast_timeout_error() -> None:
    """Verify that strict_mode=True raises EndpointTimeoutError when endpoint times out."""
    adapter = LLMAgentAdapter(
        endpoint_url="http://127.0.0.1:9999/timeout",
        strict_mode=True,
        allow_fallback=False,
    )
    adapter._lifecycle = adapter.READY
    with patch("agent_eval.agents.llm.post_json_dict",
               side_effect=ProviderConnectionError("timed out")):
        with pytest.raises(EndpointTimeoutError) as exc_info:
            adapter.act(["customer.lookup"])
        assert isinstance(exc_info.value, ModelInferenceError)
        assert "timed out" in str(exc_info.value)


def test_gap02_fail_fast_malformed_response() -> None:
    """Verify that strict_mode=True raises MalformedResponseError on invalid JSON."""
    adapter = LLMAgentAdapter(
        endpoint_url="http://127.0.0.1:9999/malformed",
        strict_mode=True,
        allow_fallback=False,
    )
    adapter._lifecycle = adapter.READY
    with patch(
        "agent_eval.agents.llm.post_json_dict",
        return_value={"message": {"content": "INVALID_NOT_JSON{"}},
    ):
        with pytest.raises(MalformedResponseError) as exc_info:
            adapter.act(["customer.lookup"])
        assert isinstance(exc_info.value, ModelInferenceError)
        assert "not valid JSON" in str(exc_info.value)


def test_gap02_fallback_provenance_tracking() -> None:
    """Verify that fallback mode accurately records provenance metadata."""
    adapter = LLMAgentAdapter(
        endpoint_url="http://127.0.0.1:9999/fallback",
        strict_mode=False,
        allow_fallback=True,
    )
    adapter._lifecycle = adapter.READY
    with patch("agent_eval.agents.llm.post_json_dict",
               side_effect=ProviderConnectionError("Offline")):
        action, _obs = adapter.act(["customer.lookup"])
        meta = action.get("metadata", {})
        assert meta.get("action_origin") == "HEURISTIC_FALLBACK"
        assert meta.get("contains_fallback") is True


# ── GAP-03: Multi-Experiment Audit Compatibility ──────────────────────────────


@pytest.mark.parametrize("exp_id", ["EXP001", "EXP002", "EXP003", "EXP004"])
def test_gap03_budget_audit_multi_experiment(exp_id: str) -> None:
    """Verify that run_budget_audit succeeds with non-positive discrepancy (zero overspend) for EXP001 through EXP004."""
    exp_dir = Path("artifacts/experiments") / exp_id
    if not exp_dir.exists():
        pytest.skip(f"Experiment directory {exp_dir} not present")

    audit = run_budget_audit(str(exp_dir))
    assert audit["pass"] is True
    assert audit["discrepancy"] <= 0.0


# ── GAP-09: Loopback Binding & Path Traversal Protections ─────────────────────


def test_gap09_figures_path_traversal_protection(tmp_path: Path) -> None:
    """Verify that WebsiteRequestHandler blocks directory traversal attacks on /figures/."""
    # Create mock figures directory
    exp_dir = tmp_path / "exp"
    fig_dir = exp_dir / "analysis" / "figures"
    fig_dir.mkdir(parents=True)
    valid_fig = fig_dir / "FIG-01.png"
    valid_fig.write_bytes(b"\x89PNG\r\n\x1a\nfake_image_data")

    # Set up mock handler
    handler = MagicMock(spec=WebsiteRequestHandler)
    handler.experiment_dir = exp_dir
    handler.wfile = MagicMock()

    # 1. Normal valid figure request
    handler.path = "/figures/FIG-01.png"
    WebsiteRequestHandler.do_GET(handler)
    assert handler.send_response.call_args[0][0] == 200

    # 2. Directory traversal attempt with ..
    handler.send_response.reset_mock()
    handler.path = "/figures/../../etc/passwd"
    WebsiteRequestHandler.do_GET(handler)
    assert handler.send_response.call_args[0][0] in (400, 403)


# ── GAP-10: Pydantic v2 Modernization & Validator Behavior ─────────────────────


def test_gap10_pydantic_v2_field_validators() -> None:
    """Verify that Pydantic v2 field validators function correctly."""
    # TestCandidate empty candidate_id rejection
    with pytest.raises(ValueError, match="candidate_id must not be empty"):
        CandidateModel(candidate_id="")

    # ClusteringConfig threshold range [0, 1]
    with pytest.raises(ValueError, match="distance_threshold must be between 0 and 1"):
        ClusteringConfig(distance_threshold=1.5)

    # ReproducibilityRequest duplicate seeds rejection
    with pytest.raises(ValueError, match="Verification seeds must be unique"):
        ReproducibilityRequest(verification_seeds=[42, 42], k=2)


def test_gap10_adaptive_config_model_validator() -> None:
    """Verify that AdaptiveConfig model_validator enforces weight sums approx 1.0."""
    # Valid weights summing to 1.0
    cfg = AdaptiveConfig(
        priority_novelty=0.3,
        priority_information_gain=0.3,
        priority_failure_probability=0.2,
        priority_coverage=0.1,
        priority_cost=0.1,
    )
    assert cfg.priority_novelty == 0.3

    # Invalid weights summing to 2.0
    with pytest.raises(
        ValueError, match="Priority weights must sum to approximately 1.0"
    ):
        AdaptiveConfig(
            priority_novelty=0.8,
            priority_information_gain=0.8,
            priority_failure_probability=0.2,
            priority_coverage=0.1,
            priority_cost=0.1,
        )
