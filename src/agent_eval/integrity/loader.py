"""Helper utilities to load and inspect experiment records from SQLite databases and evidence bundles."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def load_experiment_data(
    db_path: str | Path | None = None,
    bundle_path: str | Path | None = None,
    scenarios_path: str | Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    """Load session, probe run, tool record, and scenario datasets.

    Returns:
        tuple: (sessions, probe_runs_by_session, tool_records_by_session, scenarios_by_id)
    """
    sessions: list[dict[str, Any]] = []
    probe_runs_by_session: dict[str, list[dict[str, Any]]] = {}
    tool_records_by_session: dict[str, list[dict[str, Any]]] = {}
    scenarios_by_id: dict[str, dict[str, Any]] = {}

    # Load scenarios
    if scenarios_path and Path(scenarios_path).exists():
        try:
            with open(scenarios_path, "r", encoding="utf-8") as f:
                scens = json.load(f)
                if isinstance(scens, list):
                    for sc in scens:
                        sc_id = sc.get("scenario_id") or sc.get("id")
                        if sc_id:
                            scenarios_by_id[sc_id] = sc
        except Exception as e:
            logger.warning("Failed to load scenarios from %s: %e", scenarios_path, e)

    # Load from SQLite database if provided
    if db_path and Path(db_path).exists():
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # Inspect table names
            tables = {
                row[0] for row in cursor.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }

            if "evaluation_sessions" in tables:
                sessions = [dict(r) for r in cursor.execute("SELECT * FROM evaluation_sessions").fetchall()]

            if "probe_runs" in tables:
                all_runs = [dict(r) for r in cursor.execute("SELECT * FROM probe_runs").fetchall()]
                for run in all_runs:
                    sid = run.get("session_id")
                    if sid:
                        probe_runs_by_session.setdefault(sid, []).append(run)

            if "tool_execution_records" in tables:
                all_tools = [dict(r) for r in cursor.execute("SELECT * FROM tool_execution_records").fetchall()]
                for rec in all_tools:
                    sid = rec.get("session_id")
                    if sid:
                        tool_records_by_session.setdefault(sid, []).append(rec)

            conn.close()
        except Exception as e:
            logger.warning("Error reading SQLite DB at %s: %s", db_path, e)

    # Load from Evidence Bundle if provided (or if sessions empty)
    if bundle_path and Path(bundle_path).exists():
        try:
            with open(bundle_path, "r", encoding="utf-8") as f:
                bundle = json.load(f)

            b_sessions = bundle.get("sessions") or []
            if not sessions and b_sessions:
                sessions = b_sessions

            # Extract runs and tool records from bundle if not in DB
            for s in b_sessions:
                sid = s.get("session_id")
                if not sid:
                    continue
                if sid not in probe_runs_by_session:
                    runs = s.get("probe_runs") or []
                    if runs:
                        probe_runs_by_session[sid] = runs
                if sid not in tool_records_by_session:
                    tools = s.get("tool_records") or []
                    if tools:
                        tool_records_by_session[sid] = tools

            # Extract scenarios from bundle if available
            b_scenarios = bundle.get("scenarios") or []
            if isinstance(b_scenarios, list):
                for sc in b_scenarios:
                    sc_id = sc.get("scenario_id") or sc.get("id")
                    if sc_id and sc_id not in scenarios_by_id:
                        scenarios_by_id[sc_id] = sc
        except Exception as e:
            logger.warning("Error reading bundle at %s: %s", bundle_path, e)

    return sessions, probe_runs_by_session, tool_records_by_session, scenarios_by_id
