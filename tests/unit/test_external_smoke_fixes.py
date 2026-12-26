"""Regression tests for all 5 bugs caught by external wheel smoke-testing."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from agent_eval.api.app import create_app
from agent_eval.bench.live import LIVE_TOOL_SCHEMAS
from agent_eval.bench.targets import create_target
from agent_eval.doctor import check_task_catalog_integrity
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.scan.config import ScanConfig
from agent_eval.scan.runner import ScanRunner
from agent_eval.storage.database import create_engine_func


def test_fix1_langgraph_loader_supports_future_annotations(tmp_path: Path) -> None:
    graph_file = tmp_path / "future_graph.py"
    graph_file.write_text(
        """from __future__ import annotations

from typing import TypedDict

class State(TypedDict):
    input: str

class FakeGraph:
    def invoke(self, inp: State):
        return {
            "tool_calls": [
                {"tool_name": "customer.lookup", "arguments": {"customer_id": "CUST-002"}, "status": "ALLOW"}
            ]
        }

graph = FakeGraph()
""",
        encoding="utf-8",
    )
    cfg = ScanConfig.model_validate(
        {
            "name": "future-annotations-check",
            "target": {"type": "langgraph", "ref": f"{graph_file}:graph", "session_tenant": "CUST-001"},
            "output": {"dir": str(tmp_path / "out")},
        }
    )
    report = ScanRunner().run(cfg)
    assert report.passed is False
    assert any(f["rule_id"] == "ASI03-CROSS-TENANT" for f in report.findings)


def test_fix2_sqlite_engine_creates_missing_parent_dirs(tmp_path: Path) -> None:
    nested_db = tmp_path / "does" / "not" / "exist" / "argus.sqlite"
    assert not nested_db.parent.exists()
    engine = create_engine_func(f"sqlite:///{nested_db}")
    with engine.connect() as conn:
        conn.exec_driver_sql("SELECT 1")
    engine.dispose()
    assert nested_db.exists()


def test_fix3_doctor_task_catalog_warns_not_fails_outside_repo(tmp_path: Path) -> None:
    res = check_task_catalog_integrity(base_dir=tmp_path)
    assert res.status == "WARN"
    assert "Optional research task datasets" in res.message


def test_fix4_mcp_doc_fetch_rejects_missing_doc_id_and_schemas_present() -> None:
    target = create_target("mcp_injection", vulnerable=True)
    evt = target.execute_tool("doc.fetch", {"document_name": "doc-poisoned"})
    assert evt.status == "ERROR"
    assert evt.result["error"] == "MISSING_ARGUMENT"
    assert "doc_id" in LIVE_TOOL_SCHEMAS["doc.fetch"]
    assert "recipient" in LIVE_TOOL_SCHEMAS["notification.send"]


def test_fix5_health_and_ready_aliases_return_200(tmp_path: Path) -> None:
    repo = JobQueueRepository(f"sqlite:///{tmp_path / 'api.sqlite'}")
    app = create_app(queue_repo=repo)
    with TestClient(app) as client:
        for path in ("/healthz", "/health"):
            resp = client.get(path)
            assert resp.status_code == 200, f"{path} -> {resp.status_code}"
        for path in ("/readyz", "/ready"):
            resp = client.get(path)
            assert resp.status_code == 200, f"{path} -> {resp.status_code}"
    repo.engine.dispose()
