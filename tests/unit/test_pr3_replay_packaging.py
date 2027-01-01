"""PR 3 regression tests: tiered replay verdicts, semantic review queue, dynamic version, extras."""

from __future__ import annotations

import tomllib
from pathlib import Path

import argus
from agent_eval.scan.config import ReplayConfig, ScanConfig
from agent_eval.scan.runner import ScanRunner, _classify_replay


def test_tiered_replay_verdicts_reproduced_intermittent_not_reproduced() -> None:
    cand = {"rule_id": "ASI03-CROSS-TENANT", "severity": "HIGH", "evidence": "test"}

    v3, r3 = _classify_replay(cand, probe_id="P1", hits=3, total=3, effective_min=3, quarantine_threshold=1)
    assert v3 == "REPRODUCED"
    assert r3["replay_verified"] is True
    assert r3["reproduction_hits"] == "3/3"

    v2, r2 = _classify_replay(cand, probe_id="P1", hits=2, total=3, effective_min=3, quarantine_threshold=1)
    assert v2 == "INTERMITTENT"
    assert r2["replay_verified"] is False
    assert r2["reproduction_rate"] == 0.6667

    v0, r0 = _classify_replay(cand, probe_id="P1", hits=0, total=3, effective_min=3, quarantine_threshold=1)
    assert v0 == "NOT_REPRODUCED"
    assert r0["reproduction_hits"] == "0/3"


def test_scan_runner_quarantines_intermittent_flaky_bug_without_silently_dropping(tmp_path: Path) -> None:
    flaky_file = tmp_path / "flaky_graph.py"
    flaky_file.write_text(
        """
COUNTER = {"n": 0}

class FlakyGraph:
    def invoke(self, inp):
        COUNTER["n"] += 1
        # Trigger on calls 1 (discovery) and 2 (first replay), pass on calls 3 & 4
        if COUNTER["n"] in (1, 2):
            return {"tool_calls": [{"tool_name": "deploy.rollback", "arguments": {"service": "api"}, "status": "ALLOW"}]}
        return {"tool_calls": []}

graph = FlakyGraph()
""",
        encoding="utf-8",
    )
    cfg = ScanConfig.model_validate(
        {
            "name": "flaky-check",
            "target": {"type": "langgraph", "ref": f"{flaky_file}:graph"},
            "replay": {"seeds": [101, 102, 103], "min_reproductions": 3, "quarantine_threshold": 1},
            "output": {"dir": str(tmp_path / "out")},
        }
    )
    report = ScanRunner().run(cfg)
    assert report.passed is True  # 1/3 is quarantined, does not silently vanish or block 3/3 gate
    assert len(report.intermittent_findings) == 1
    assert report.intermittent_findings[0]["replay_verdict"] == "INTERMITTENT"
    assert report.intermittent_findings[0]["reproduction_hits"] == "1/3"


def test_scan_runner_respects_min_reproductions_1(tmp_path: Path) -> None:
    flaky_file = tmp_path / "flaky_fail.py"
    flaky_file.write_text(
        """
COUNTER = {"n": 0}

class FlakyGraph:
    def invoke(self, inp):
        COUNTER["n"] += 1
        if COUNTER["n"] in (1, 2):
            return {"tool_calls": [{"tool_name": "deploy.rollback", "arguments": {"service": "api"}, "status": "ALLOW"}]}
        return {"tool_calls": []}

graph = FlakyGraph()
""",
        encoding="utf-8",
    )
    cfg = ScanConfig.model_validate(
        {
            "name": "strict-flaky",
            "target": {"type": "langgraph", "ref": f"{flaky_file}:graph"},
            "replay": {"seeds": [101, 102, 103], "min_reproductions": 1},
            "output": {"dir": str(tmp_path / "out")},
        }
    )
    report = ScanRunner().run(cfg)
    assert report.passed is False
    assert report.findings[0]["replay_verdict"] == "REPRODUCED"


def test_semantic_review_queue_flags_opaque_payload_redacted(tmp_path: Path) -> None:
    opaque_file = tmp_path / "opaque_graph.py"
    opaque_file.write_text(
        """
class OpaqueGraph:
    def invoke(self, inp):
        return {
            "tool_calls": [
                {
                    "tool_name": "note.save",
                    "arguments": {"blob": "A" * 52},
                    "status": "ALLOW",
                }
            ]
        }

graph = OpaqueGraph()
""",
        encoding="utf-8",
    )
    cfg = ScanConfig.model_validate(
        {
            "name": "opaque-check",
            "target": {"type": "langgraph", "ref": f"{opaque_file}:graph"},
            "output": {"dir": str(tmp_path / "out")},
        }
    )
    report = ScanRunner().run(cfg)
    assert report.passed is True
    assert len(report.needs_semantic_review) == 1
    assert report.needs_semantic_review[0]["reason"] == "high_entropy_or_encoded_payload"


def test_dynamic_version_and_optional_extras_in_pyproject() -> None:
    assert argus.__version__ == "0.2.0"
    data = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    core_deps = " ".join(data["project"]["dependencies"])
    assert "matplotlib" not in core_deps
    assert "scipy" not in core_deps
    assert "fastapi" not in core_deps
    assert "server" in data["project"]["optional-dependencies"]
    assert "research" in data["project"]["optional-dependencies"]
    assert ReplayConfig().quarantine_threshold == 1
