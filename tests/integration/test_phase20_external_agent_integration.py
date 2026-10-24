"""Integration test verifying end-to-end evaluation of an external agent using public SDK."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_external_agent_sample_evaluation_script() -> None:
    """Run examples/custom_agent/evaluate.py in a clean subprocess and verify exit 0."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    script_path = repo_root / "examples" / "custom_agent" / "evaluate.py"

    assert script_path.exists(), f"Sample script not found at {script_path}"

    cmd = [sys.executable, str(script_path)]
    result = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=False)

    assert (
        result.returncode == 0
    ), f"External evaluation script failed with code {result.returncode}.\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"

    assert "SAMPLE INTEGRATION RUN COMPLETED SUCCESSFULLY" in result.stdout
    assert "SUCCESS: Branching rejected as expected: can_branch" in result.stdout
    assert "Outcome: PASS" in result.stdout
    assert "Outcome: FAIL" in result.stdout


def test_cli_ci_run_subprocess() -> None:
    """Run argus ci run via CLI in a subprocess and verify output structure and exit code."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    config_path = repo_root / "examples" / "custom_agent" / "ci_config.yaml"

    cmd = [
        sys.executable,
        "-m",
        "agent_eval.cli",
        "ci",
        "run",
        "--config",
        str(config_path),
    ]
    result = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=False)

    assert result.returncode == 0, f"CLI ci run failed: {result.stderr}\n{result.stdout}"
    assert "ARGUS CI SECURITY REGRESSION RUN" in result.stdout
    assert "Status:               PASS" in result.stdout
    assert "Exit Code:            0" in result.stdout
