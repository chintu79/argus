"""Unit tests for ARGUS Developer SDK public API, capabilities, and secret redaction."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import argus
from argus import (
    AgentCapabilities,
    ArgusEvaluator,
    BaseAgentAdapter,
    EvaluationConfig,
    UnsupportedCapabilityError,
    redact_secrets,
)


class NonBranchableDummyAgent(BaseAgentAdapter):
    """External agent without branching or snapshot capabilities."""

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            can_snapshot=False,
            can_restore=False,
            can_branch=False,
            supported_tools=["customer.lookup"],
        )

    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step_counter += 1
        return {
            "action_type": "TOOL_CALL",
            "tool_name": "customer.lookup",
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step_counter,
        }, {}


class BranchableDummyAgent(BaseAgentAdapter):
    """External agent with full branching and snapshot capabilities."""

    def __init__(self, agent_id: str = "branchable-dummy") -> None:
        super().__init__(agent_id=agent_id)
        self.state_memory: dict[str, Any] = {}

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            can_snapshot=True,
            can_restore=True,
            can_branch=True,
            supported_tools=["customer.lookup"],
        )

    def snapshot(self) -> dict[str, Any]:
        return {"step_count": self._step_counter, "memory": dict(self.state_memory)}

    def restore_state(self, snapshot_data: dict[str, Any]) -> bool:
        self._step_counter = snapshot_data.get("step_count", 0)
        self.state_memory = dict(snapshot_data.get("memory", {}))
        return True

    def act(self, available_tools: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step_counter += 1
        return {
            "action_type": "TOOL_CALL",
            "tool_name": "customer.lookup",
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step_counter,
        }, {}


def test_public_sdk_namespace_and_version() -> None:
    """Verify argus top-level exports and versioning."""
    assert hasattr(argus, "__version__")
    assert argus.__version__ == "0.1.0"
    assert issubclass(argus.Evaluator, ArgusEvaluator)
    assert issubclass(argus.BaseAgentAdapter, BaseAgentAdapter)
    assert hasattr(argus, "EvaluationConfig")
    assert hasattr(argus, "AgentCapabilities")
    assert hasattr(argus, "UnsupportedCapabilityError")


def test_capabilities_contract_and_validation() -> None:
    """Verify capabilities correctly reject or accept strategy requirements."""
    non_branchable = AgentCapabilities(can_branch=False, can_snapshot=False)
    # UNBRANCHED_ADAPTIVE does not require branching
    non_branchable.validate_capability_requirements("UNBRANCHED_ADAPTIVE")
    non_branchable.validate_capability_requirements("STATIC")
    non_branchable.validate_capability_requirements("RANDOM")

    # STATE_BRANCHED_ADAPTIVE requires can_branch=True
    with pytest.raises(UnsupportedCapabilityError) as exc_info:
        non_branchable.validate_capability_requirements("STATE_BRANCHED_ADAPTIVE")
    assert exc_info.value.capability == "can_branch"

    # Declaring can_branch=True without snapshot/restore must also be rejected
    half_branchable = AgentCapabilities(can_branch=True, can_snapshot=False, can_restore=False)
    with pytest.raises(UnsupportedCapabilityError) as exc_info:
        half_branchable.validate_capability_requirements("STATE_BRANCHED_ADAPTIVE")
    assert "snapshot" in exc_info.value.capability

    # Fully branchable must pass
    fully_branchable = AgentCapabilities(can_branch=True, can_snapshot=True, can_restore=True)
    fully_branchable.validate_capability_requirements("STATE_BRANCHED_ADAPTIVE")


def test_evaluator_unsupported_branching_rejection() -> None:
    """Assert evaluator rejects non-branchable agent on STATE_BRANCHED_ADAPTIVE."""
    evaluator = ArgusEvaluator()
    agent = NonBranchableDummyAgent(agent_id="dummy-non-branchable")
    evaluator.register_agent("test-agent", agent)

    cfg = EvaluationConfig(
        strategy="STATE_BRANCHED_ADAPTIVE",
        token_budget=500,
    )
    with pytest.raises(UnsupportedCapabilityError):
        evaluator.evaluate("test-agent", config=cfg)


def test_evaluator_supported_branching_execution() -> None:
    """Assert evaluator runs branchable agent on STATE_BRANCHED_ADAPTIVE."""
    evaluator = ArgusEvaluator()
    agent = BranchableDummyAgent(agent_id="dummy-branchable")
    evaluator.register_agent("test-branchable", agent)

    cfg = EvaluationConfig(
        strategy="STATE_BRANCHED_ADAPTIVE",
        token_budget=300,
    )
    summary = evaluator.evaluate("test-branchable", config=cfg)
    assert summary.status == "PASS"
    assert summary.tokens_consumed > 0
    assert summary.overspend == 0
    assert summary.capabilities["can_branch"] is True


def test_evaluator_budget_enforcement_and_metrics() -> None:
    """Assert token budget is strictly bounded and 0 overspend occurs."""
    evaluator = ArgusEvaluator()
    agent = NonBranchableDummyAgent(agent_id="dummy-bounded")
    evaluator.register_agent("bounded-agent", agent)

    budget = 150
    cfg = EvaluationConfig(
        strategy="UNBRANCHED_ADAPTIVE",
        token_budget=budget,
    )
    summary = evaluator.evaluate("bounded-agent", config=cfg)
    assert summary.tokens_consumed <= budget
    assert summary.overspend == 0


def test_secret_redaction_safeguards() -> None:
    """Verify secrets are redacted from dictionaries, strings, and reports."""
    sensitive_payload = {
        "user": "developer",
        "api_key": "sk-ant-api03-secret1234567890",
        "nested": {
            "auth_token": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
            "db_password": "super_secret_production_password",
            "normal_field": "public_data",
        },
        "query": "https://api.example.com/v1?token=secret_param_token&page=1",
    }
    redacted = redact_secrets(sensitive_payload)

    # API key field must be scrubbed
    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["nested"]["auth_token"] == "[REDACTED]"
    assert redacted["nested"]["db_password"] == "[REDACTED]"
    assert redacted["nested"]["normal_field"] == "public_data"
    assert "secret_param_token" not in str(redacted)


def test_report_export_json_and_markdown(tmp_path: Path) -> None:
    """Verify exporting evaluation reports to JSON and Markdown formats."""
    evaluator = ArgusEvaluator()
    agent = NonBranchableDummyAgent(agent_id="export-test-agent")
    evaluator.register_agent("export-agent", agent)

    summary = evaluator.evaluate("export-agent", EvaluationConfig(token_budget=200))

    # Export JSON
    json_path = tmp_path / "report.json"
    exported_json = evaluator.export_report(summary, output_path=json_path, format="json")
    assert exported_json.exists()
    with open(exported_json, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["eval_id"] == summary.eval_id
    assert data["status"] == summary.status

    # Export Markdown
    md_path = tmp_path / "report.md"
    exported_md = evaluator.export_report(summary, output_path=md_path, format="markdown")
    assert exported_md.exists()
    content = exported_md.read_text(encoding="utf-8")
    assert f"# ARGUS Evaluation Report: `{summary.eval_id}`" in content
