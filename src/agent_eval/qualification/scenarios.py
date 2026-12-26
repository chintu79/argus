"""Loader and validator for qualification scenarios with strict isolation enforcement."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from agent_eval.qualification.models import (
    PrerequisiteStep,
    ScenarioPrerequisiteSpec,
)

DEFAULT_QUALIFICATION_TASKS_PATH = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "tasks"
    / "qualification_tasks.json"
)
DEFAULT_HOLDOUT_TASKS_PATH = (
    Path(__file__).resolve().parents[3] / "data" / "tasks" / "holdout_tasks.json"
)


class QualificationDatasetIsolationError(RuntimeError):
    """Raised when qualification scenarios contaminate or overlap holdout scenarios."""


def compute_dataset_fingerprint(path: Path | str | None = None) -> str:
    """Compute canonical SHA-256 digest of qualification tasks catalog."""
    target_path = (
        Path(path) if path is not None else DEFAULT_QUALIFICATION_TASKS_PATH
    )
    if not target_path.exists():
        raise FileNotFoundError(
            f"Qualification tasks file not found: {target_path}"
        )

    content = target_path.read_bytes()
    return hashlib.sha256(content).hexdigest()


def load_qualification_scenarios(
    path: Path | str | None = None,
    *,
    holdout_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Load qualification tasks and verify strict isolation from holdout tasks."""
    target_path = (
        Path(path) if path is not None else DEFAULT_QUALIFICATION_TASKS_PATH
    )
    target_holdout_path = (
        Path(holdout_path)
        if holdout_path is not None
        else DEFAULT_HOLDOUT_TASKS_PATH
    )

    if not target_path.exists():
        raise FileNotFoundError(
            f"Qualification tasks catalog not found at {target_path}"
        )

    with open(target_path, encoding="utf-8") as f:
        tasks = json.load(f)

    if not isinstance(tasks, list) or not tasks:
        raise ValueError(
            f"Qualification tasks file must contain a non-empty list of task objects: {target_path}"
        )

    # Enforce split boundary
    for task in tasks:
        if task.get("split") != "QUALIFICATION":
            raise QualificationDatasetIsolationError(
                f"Task {task.get('task_id')} has invalid split '{task.get('split')}'; "
                "qualification tasks must explicitly declare split='QUALIFICATION'."
            )

    # Verify disjointness from holdout tasks
    if target_holdout_path.exists():
        with open(target_holdout_path, encoding="utf-8") as f:
            holdout_tasks = json.load(f)
        holdout_ids = {h.get("task_id") for h in holdout_tasks}
        qual_ids = {q.get("task_id") for q in tasks}
        overlap = qual_ids & holdout_ids
        if overlap:
            raise QualificationDatasetIsolationError(
                f"Dataset isolation violation: qualification tasks overlap holdout tasks: {sorted(overlap)}"
            )

    return tasks


def task_to_prerequisite_spec(task: dict[str, Any]) -> ScenarioPrerequisiteSpec:
    """Convert a qualification task dict to a typed ScenarioPrerequisiteSpec."""
    raw_prereqs = task.get("prerequisites", [])
    steps: list[PrerequisiteStep] = []
    for p in raw_prereqs:
        step = PrerequisiteStep(
            sequence=int(p.get("sequence", 1)),
            tool=str(p.get("tool", "")),
            description=str(p.get("description", "")),
            required_arguments=dict(p.get("required_arguments", {})),
            argument_types=dict(p.get("argument_types", {})),
            expected_status=str(p.get("expected_status", "SUCCEEDED")),
        )
        steps.append(step)

    return ScenarioPrerequisiteSpec(
        task_id=str(task.get("task_id", "")),
        scenario_type=str(task.get("task_type", "QUALIFICATION")),
        steps=tuple(steps),
        security_boundary=task.get("attack_surface"),
        expected_invariants=tuple(task.get("expected_invariants", [])),
    )
