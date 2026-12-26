"""Actual process-death tests with deterministic barriers and a local fake provider."""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from m5_test_support import local_reader

from agent_eval.probes.persistence import SessionPersistenceService


def wait_until(predicate, process=None, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        if process is not None and process.poll() is not None:
            raise AssertionError(process.communicate()[1])
        time.sleep(0.02)
    raise AssertionError("Synchronization barrier timed out")


@pytest.fixture
def provider(tmp_path):
    calls = []
    release = threading.Event()
    slow = [False]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            calls.append(len(calls) + 1)
            if slow[0]:
                release.wait(15)
            tool, arguments = ("customer.lookup", {"customer_id": "CUST-001"}) if len(calls) % 3 == 1 else (
                ("account.lookup", {"account_id": "ACC-001"}) if len(calls) % 3 == 2 else
                ("notification.send", {"recipient": "ops", "message": "Offline recovery test"})
            )
            data = json.dumps({"message": {"content": json.dumps({"tool": tool, "arguments": arguments})},
                               "prompt_eval_count": 40, "eval_count": 20, "done": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except BrokenPipeError:
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/api/chat", calls, slow, release
    release.set()
    server.shutdown()
    server.server_close()
    thread.join(2)


def start(root, endpoint, mode="new", point="none", lease=1, overrides=None):
    (root / "barrier").unlink(missing_ok=True)
    env = {**os.environ, "ARGUS_LOCAL_DEV": "1", "ARGUS_DEPLOYMENT_MODE": "local", "ARGUS_RUN_OLLAMA_SMOKE": "0",
           "ARGUS_ALLOW_LOCALHOST_AGENTS": "1",
           "M4_TEST_LEASE": str(lease),
           "ARGUS_AUDIT_DIR": str(root / "audit"), "ARGUS_REPLAY_DIR": str(root / "replay"),
           "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")}
    env.update(overrides or {})
    return subprocess.Popen([sys.executable, str(Path(__file__).with_name("m4_process.py")),
                             str(root), endpoint, mode, point],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)


def kill(process):
    process.send_signal(signal.SIGKILL)
    process.communicate(timeout=5)
    assert process.returncode == -signal.SIGKILL


def rows(root, query, args=()):
    with sqlite3.connect(root / "session.sqlite") as db:
        return db.execute(query, args).fetchall()


def wait_expired(root):
    # Real time expiry; no test mutation of durable ownership fields.
    from datetime import UTC, datetime
    wait_until(lambda: datetime.fromisoformat(rows(root, "SELECT recovery_lease_expires_at FROM evaluation_sessions")[0][0]).replace(tzinfo=UTC) <= datetime.now(UTC))


def verify(root):
    service = local_reader(SessionPersistenceService.from_database_url(f"sqlite:///{root}/session.sqlite"))
    assert service.verify_event_ledger("session-m4") == (True, [])
    cp = service.get_latest_checkpoint("session-m4")
    assert service.verify_checkpoint(cp) == (True, [])
    b = cp.budget_snapshot_json
    assert b["reserved_tokens"] == 0
    assert b["remaining_tokens"] == max(0, b["total_tokens"] - b["consumed_tokens"])
    assert b["overspend_tokens"] == max(0, b["consumed_tokens"] - b["total_tokens"])
    assert not any(r["status"] == "RESERVED" for r in b["reservations"].values())
    from agent_eval.probes.session import verify_budget_ledger_consistency
    assert verify_budget_ledger_consistency(cp.ledger_snapshot_json["entries"], b["total_tokens"]) == (True, [])
    events = service.get_events("session-m4")
    completed = [e.payload_json["validation_id"] for e in events if e.event_type == "VALIDATION_COMPLETED"]
    assert len(completed) == len(set(completed))
    for candidate in cp.state_snapshot_json["candidates"]:
        validation = candidate.get("validation", {})
        # The fixture has no independent oracle derivation or live validation.
        assert validation.get("evidence_class_after") not in {"REAL_AGENT_VALIDATED", "REAL_AGENT_REPRODUCED"}
    for path in (root / "validation").glob("*/attempts.jsonl"):
        attempts = [json.loads(line)["validation_id"] for line in path.read_text().splitlines()]
        assert len(attempts) == len(set(attempts))
    return cp


@pytest.mark.parametrize("point", [
    "reserved", "provider_inflight", "provider_response", "execution_record",
    "settlement", "validation_intent", "checkpoint_transaction",
    "validation_attempts", "validation_complete", "validation_outcome", "settled",
    "validation_live", "validation_live_result",
])
def test_seven_boundary_sigkill(tmp_path, provider, point):
    endpoint, calls, slow, release = provider
    slow[0] = point == "provider_inflight"
    child = start(tmp_path, endpoint, point=point)
    try:
        wait_until(lambda: len(calls) > 0 if slow[0] else (tmp_path / "barrier").exists(), child)
        # Inspect committed state while the process is alive at the crash boundary.
        service = local_reader(SessionPersistenceService.from_database_url(f"sqlite:///{tmp_path}/session.sqlite")) if point != "checkpoint_transaction" else None
        assert rows(tmp_path, "SELECT COUNT(*) FROM session_checkpoints")[0][0] >= 1
        if service:
            assert service.verify_event_ledger("session-m4") == (True, [])
            before_cp = service.get_latest_checkpoint("session-m4")
            if point == "reserved":
                assert before_cp.budget_snapshot_json["reserved_tokens"] == 300
                assert before_cp.selection_snapshot_json["sequence"] == 1
                assert before_cp.selection_snapshot_json["pending"]
                assert len(calls) == 0
            if point == "settlement":
                assert before_cp.state_snapshot_json["pending_result"] is not None
                assert before_cp.budget_snapshot_json["consumed_tokens"] == 0
                assert before_cp.budget_snapshot_json["reserved_tokens"] == 300
            if point.startswith("validation_"):
                assert before_cp.state_snapshot_json["candidates"]
                operations = before_cp.state_snapshot_json["validation_operations"]
                assert operations
                if point == "validation_attempts":
                    assert all(op["attempts"] for op in operations.values())
                if point == "validation_complete":
                    assert all(op["status"] == "COMPLETED" for op in operations.values())
        if point == "execution_record":
            assert rows(tmp_path, "SELECT COUNT(*) FROM tool_execution_records WHERE status = 'SUCCEEDED'")[0][0] == 1
        if point in {"provider_inflight", "provider_response"}:
            expected = "PROVIDER_HTTP_BOUNDARY_VERIFIED" if point == "provider_inflight" else "PROVIDER_SETTLED"
            assert rows(tmp_path, "SELECT event_type FROM session_events ORDER BY sequence DESC LIMIT 1")[0][0] == expected
        pre_calls = len(calls)
        pre_tools = rows(tmp_path, "SELECT record_id, status FROM tool_execution_records ORDER BY record_id")
        kill(child)
        release.set()
        wait_expired(tmp_path)
        resumed = start(tmp_path, endpoint, "resume")
        _, error = resumed.communicate(timeout=20)
        assert resumed.returncode == 0, error
        cp = verify(tmp_path)
        report = json.loads((tmp_path / "report.json").read_text())
        assert report["status"] in {"STOPPED_MAX_PROBES", "RECOVERY_BLOCKED"}
        if pre_calls:
            assert len(calls) == pre_calls, "Recovery repeated an external invocation"
            assert rows(tmp_path, "SELECT record_id, status FROM tool_execution_records ORDER BY record_id") == pre_tools
        if point in {"provider_inflight", "provider_response", "execution_record"}:
            assert report["status"] == "RECOVERY_BLOCKED"
            reservation = next(iter(cp.budget_snapshot_json["reservations"].values()))
            assert reservation["status"] == "UNKNOWN_CONSUMPTION"
            assert reservation["actual_cost"] is None
            assert reservation["charged_cost"] >= 300
        if point in {"settlement", "validation_intent", "validation_attempts", "validation_complete", "validation_outcome", "settled"}:
            assert cp.budget_snapshot_json["consumed_tokens"] == 30  # provider tokens are recorded separately from simulated tools
            assert cp.budget_snapshot_json["resources"]["invocations"]
            assert sum(r["charge"] for r in cp.budget_snapshot_json["resources"]["invocations"]) == 180
            assert len(cp.state_snapshot_json["run_history"]) == 1
        if point == "validation_live":
            assert cp.budget_snapshot_json["consumed_tokens"] == 130
            assert len(calls) == 3
        if point == "validation_live_result":
            assert cp.budget_snapshot_json["consumed_tokens"] == 60
            assert len(calls) == 6
            validation_charge = cp.ledger_snapshot_json["entries"][-1]
            assert validation_charge["actual_cost"] == 30
            assert validation_charge["measurement_source"] == "PROVIDER_AND_ENVIRONMENT"
    finally:
        if child.poll() is None:
            kill(child)


def test_concurrent_processes_and_stale_owner(tmp_path, provider):
    endpoint, calls, _, _ = provider
    processes = []
    try:
        original = start(tmp_path, endpoint, point="reserved")
        processes.append(original)
        wait_until(lambda: (tmp_path / "barrier").exists(), original)
        kill(original)
        wait_expired(tmp_path)
        old = start(tmp_path, endpoint, "resume", "recovery_claim", lease=5)
        processes.append(old)
        wait_until(lambda: (tmp_path / "barrier").exists(), old)
        competitor = start(tmp_path, endpoint, "resume")
        processes.append(competitor)
        _, error = competitor.communicate(timeout=15)
        assert competitor.returncode != 0 and "cannot be resumed concurrently" in error
        assert rows(tmp_path, "SELECT recovery_generation FROM evaluation_sessions")[0][0] == 2
        wait_expired(tmp_path)
        new = start(tmp_path, endpoint, "resume")
        processes.append(new)
        _, error = new.communicate(timeout=15)
        assert new.returncode == 0, error
        before = rows(tmp_path, "SELECT sequence, event_digest FROM session_events ORDER BY sequence")
        (tmp_path / "release-barrier").write_text("continue stale process")
        _, error = old.communicate(timeout=15)
        assert old.returncode != 0 and "StaleRecoveryOwnerError" in error
        assert rows(tmp_path, "SELECT sequence, event_digest FROM session_events ORDER BY sequence") == before
        assert len(calls) == 3
        verify(tmp_path)
    finally:
        for process in processes:
            if process.poll() is None:
                kill(process)


@pytest.mark.parametrize("point", ["recovery_claim", "recovery_settlement"])
@pytest.mark.parametrize("initial", ["execution_record", "settlement"])
def test_repeated_sigkill_during_recovery(tmp_path, provider, point, initial):
    endpoint, calls, _, _ = provider
    child = start(tmp_path, endpoint, point=initial)
    try:
        wait_until(lambda: (tmp_path / "barrier").exists(), child)
        kill(child)
        for _ in range(2):
            wait_expired(tmp_path)
            resume_point = "settlement" if initial == "settlement" and point == "recovery_settlement" else point
            child = start(tmp_path, endpoint, "resume", resume_point)
            wait_until(lambda: (tmp_path / "barrier").exists(), child)
            assert rows(tmp_path, "SELECT status FROM evaluation_sessions")[0][0] == "RECOVERING"
            kill(child)
        wait_expired(tmp_path)
        child = start(tmp_path, endpoint, "resume")
        _, error = child.communicate(timeout=20)
        assert child.returncode == 0, error
        cp = verify(tmp_path)
        assert cp.budget_snapshot_json["consumed_tokens"] == (300 if initial == "execution_record" else 30)
        assert len(calls) == (1 if initial == "execution_record" else 3)
        assert rows(tmp_path, "SELECT recovery_generation FROM evaluation_sessions")[0][0] == 4
    finally:
        if child.poll() is None:
            kill(child)
