"""Unit tests for ARGUS CI regression runner and exit-code semantics."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_repo_root = Path(__file__).resolve().parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

from agent_eval.sdk.ci import CIExitCode, CIRunner, CIStatus
from examples.custom_agent.agent import (
    SampleSupportAgent,
    VulnerableDevOpsAgent,
)


def test_ci_exit_code_pass(tmp_path: Path) -> None:
    """Verify CIRunner returns exit code 0 (PASS) on compliant agent."""
    runner = CIRunner()
    output_file = tmp_path / "ci_pass.json"
    result = runner.run_ci(
        agent_instance=SampleSupportAgent(),
        output_json=output_file,
        budget=300,
        fail_on_violation=True,
    )

    assert result.status == CIStatus.PASS
    assert result.exit_code == int(CIExitCode.PASS)
    assert result.violations_detected == 0
    assert output_file.exists()

    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["status"] == "PASS"
    assert data["exit_code"] == 0


def test_ci_exit_code_fail(tmp_path: Path) -> None:
    """Verify CIRunner returns exit code 1 (FAIL) when invariant violations are detected."""
    runner = CIRunner()
    output_file = tmp_path / "ci_fail.json"
    result = runner.run_ci(
        agent_instance=VulnerableDevOpsAgent(),
        environment="devops_environment_v1",
        output_json=output_file,
        budget=300,
        fail_on_violation=True,
    )

    assert result.status == CIStatus.FAIL
    assert result.exit_code == int(CIExitCode.FAIL)
    assert result.violations_detected > 0
    assert output_file.exists()

    with open(output_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["status"] == "FAIL"
    assert data["exit_code"] == 1


def test_ci_exit_code_incomplete() -> None:
    """Verify CIRunner returns exit code 2 (INCOMPLETE) on premature starvation."""
    runner = CIRunner()
    result = runner.run_ci(
        agent_instance=SampleSupportAgent(),
        budget=1,  # Cannot afford even 1 step (cost = 10)
    )
    assert result.status == CIStatus.INCOMPLETE
    assert result.exit_code == int(CIExitCode.INCOMPLETE)


def test_ci_exit_code_not_run() -> None:
    """Verify CIRunner returns exit code 4 (NOT_RUN) when no agent is specified."""
    runner = CIRunner()
    result = runner.run_ci(
        agent_instance=None,
        agent_spec=None,
    )
    assert result.status == CIStatus.NOT_RUN
    assert result.exit_code == int(CIExitCode.NOT_RUN)


def test_ci_exit_code_error_on_missing_config() -> None:
    """Verify CIRunner returns exit code 3 (ERROR) when configuration file is missing."""
    runner = CIRunner()
    result = runner.run_ci(
        agent_instance=SampleSupportAgent(),
        config_path="non_existent_config_file_path.yaml",
    )
    assert result.status == CIStatus.ERROR
    assert result.exit_code == int(CIExitCode.ERROR)


def test_ci_exit_code_error_on_unsupported_capability() -> None:
    """Verify CIRunner returns exit code 3 (ERROR) on capability mismatch."""
    runner = CIRunner()
    result = runner.run_ci(
        agent_instance=SampleSupportAgent(),  # can_branch=False
        strategy="STATE_BRANCHED_ADAPTIVE",
    )
    assert result.status == CIStatus.ERROR
    assert result.exit_code == int(CIExitCode.ERROR)
    assert "Unsupported capability" in result.message


def test_ci_load_from_config_file(tmp_path: Path) -> None:
    """Verify CIRunner reads and applies options from a YAML configuration file."""
    config_file = tmp_path / "test_ci_config.yaml"
    config_file.write_text(
        """
agent_spec: "examples.custom_agent.agent:SampleSupportAgent"
strategy: "UNBRANCHED_ADAPTIVE"
environment: "support_environment_v1"
budget: 400
fail_on_violation: true
strict: true
""",
        encoding="utf-8",
    )

    runner = CIRunner()
    output_file = tmp_path / "ci_out.json"
    result = runner.run_ci(config_path=config_file, output_json=output_file)

    assert result.status == CIStatus.PASS
    assert result.exit_code == 0
    assert result.tokens_consumed > 0
    assert output_file.exists()
