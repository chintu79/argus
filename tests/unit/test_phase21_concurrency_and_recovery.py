"""Tests for cancellation, timeouts, partial writes, concurrent evaluation runs, and recovery."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

_repo_root = Path(__file__).resolve().parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

from agent_eval.execution.models import (
    ExecutionLimits,
    ExecutionSecurityConfig,
    IsolationBackend,
)
from agent_eval.execution.sandbox import SubprocessSandbox
from agent_eval.sdk.ci import CIRunner
from agent_eval.security.integrity import ArtifactIntegrityVerifier
from examples.custom_agent.agent import SampleSupportAgent


class TestTimeoutAndCancellation:
    """Test process isolation, execution timeouts, and cancellation."""

    def test_subprocess_timeout_enforcement(self) -> None:
        cfg = ExecutionSecurityConfig(
            backend=IsolationBackend.SUBPROCESS,
            limits=ExecutionLimits(timeout_seconds=0.5),
        )
        sandbox = SubprocessSandbox(cfg)

        start = time.time()
        res = sandbox.execute(["sleep", "3"])
        duration = time.time() - start

        assert res.timed_out is True
        assert res.exit_code != 0
        assert duration < 2.0  # Terminated swiftly after timeout threshold

    def test_subprocess_handles_quick_command(self) -> None:
        cfg = ExecutionSecurityConfig(
            backend=IsolationBackend.SUBPROCESS,
            limits=ExecutionLimits(timeout_seconds=2.0),
        )
        sandbox = SubprocessSandbox(cfg)

        res = sandbox.execute(["echo", "hello_sandbox"])
        assert res.timed_out is False
        assert res.exit_code == 0
        assert "hello_sandbox" in res.stdout


class TestConcurrentRunsIsolation:
    """Test concurrent evaluation runs do not collide or corrupt artifacts."""

    def test_concurrent_ci_runs_have_distinct_results(self, tmp_path: Path) -> None:
        out1 = tmp_path / "ci_run_1.json"
        out2 = tmp_path / "ci_run_2.json"

        results = {}

        def run_eval(out_file: Path, key: str) -> None:
            runner = CIRunner()
            res = runner.run_ci(
                agent_instance=SampleSupportAgent(),
                output_json=str(out_file),
                budget=300,
                fail_on_violation=False,
            )
            results[key] = res

        t1 = threading.Thread(target=run_eval, args=(out1, "run1"))
        t2 = threading.Thread(target=run_eval, args=(out2, "run2"))

        t1.start()
        t2.start()
        t1.join(timeout=30)
        t2.join(timeout=30)

        assert "run1" in results and "run2" in results
        assert out1.exists() and out2.exists()

        # Check JSON integrity of both files
        with open(out1, "r", encoding="utf-8") as f:
            data1 = json.load(f)
        with open(out2, "r", encoding="utf-8") as f:
            data2 = json.load(f)

        assert data1["eval_id"] != data2["eval_id"]
        assert data1["status"] in ("PASS", "FAIL", "INCOMPLETE")
        assert data2["status"] in ("PASS", "FAIL", "INCOMPLETE")


class TestPartialWritesAndRecovery:
    """Test handling and detection of partial writes and interrupted runs."""

    def test_detect_truncated_jsonl_record(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "interrupted_run"
        run_dir.mkdir()

        actions = run_dir / "actions.jsonl"
        with open(actions, "w", encoding="utf-8") as f:
            f.write(json.dumps({"step": 0, "action": "begin"}) + "\n")
            f.write('{"step": 1, "action": "part')  # Truncated partial write mid-record

        ledger = run_dir / "budget_ledger.json"
        with open(ledger, "w", encoding="utf-8") as f:
            json.dump({"tokens_consumed": 50, "configured_budget": 200, "overspend": 0}, f)

        res = ArtifactIntegrityVerifier.verify_run_integrity(run_dir)
        assert res["is_valid"] is False
        assert any("corrupted JSON" in err for err in res["errors"])

    def test_missing_budget_ledger_flags_incomplete_run(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "crashed_before_ledger"
        run_dir.mkdir()

        actions = run_dir / "actions.jsonl"
        with open(actions, "w", encoding="utf-8") as f:
            f.write(json.dumps({"step": 0, "action": "begin"}) + "\n")

        # Missing budget_ledger.json
        res = ArtifactIntegrityVerifier.verify_run_integrity(run_dir)
        assert res["is_valid"] is False
        assert any("Missing required budget_ledger.json" in err for err in res["errors"])
