"""Explicit schema detection and versioned artifact parsers for ARGUS audit inspection.

Supports:
- Legacy CSV layout (EXP001): analysis/ with CSV metrics, manifests, and figure assets.
- Structured Follow-Up JSON layout (EXP002): followup_cost_ledger.json, followup_results.json, etc.
- Structured Real-Agent JSON layout (EXP003): real_agent_cost_ledger.json, real_agent_results.json, holdout_transfer_results.json, etc.
- Structured Replication JSON layout (EXP004): exp004_cost_ledger.json, exp004_replication_results.json, etc.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class ArtifactSchemaType(str, Enum):
    """Supported artifact schema formats across ARGUS experiment generations."""

    LEGACY_CSV_V1 = "LEGACY_CSV_V1"
    FOLLOWUP_JSON_V2 = "STRUCTURED_FOLLOWUP_JSON_V2"
    REAL_AGENT_JSON_V3 = "STRUCTURED_REAL_AGENT_JSON_V3"
    REPLICATION_JSON_V4 = "STRUCTURED_REPLICATION_JSON_V4"
    UNKNOWN = "UNKNOWN"


class ExperimentStatus(str, Enum):
    """Categorized execution and gate outcome for an inspected experiment."""

    PASSED = "PASSED"
    FAILED_GATE = "FAILED_GATE"
    INCOMPLETE = "INCOMPLETE"
    MALFORMED = "MALFORMED"
    MISSING_DATA = "MISSING_DATA"


@dataclass
class SchemaDetectionResult:
    """Outcome of schema detection, structural verification, and numerical validation."""

    schema_type: ArtifactSchemaType
    schema_version: str
    experiment_id: str
    experiment_dir: str
    is_valid: bool
    status: ExperimentStatus
    required_files: list[str] = field(default_factory=list)
    found_files: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    validation_errors: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    details: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_type": self.schema_type.value,
            "schema_version": self.schema_version,
            "experiment_id": self.experiment_id,
            "experiment_dir": self.experiment_dir,
            "is_valid": self.is_valid,
            "status": self.status.value,
            "required_files": self.required_files,
            "found_files": self.found_files,
            "missing_files": self.missing_files,
            "validation_errors": self.validation_errors,
            "metrics": self.metrics,
            "details": self.details,
        }


def detect_experiment_schema(experiment_dir: str | Path) -> SchemaDetectionResult:
    """Detect the artifact schema and perform comprehensive structural validation.

    Distinguishes:
    - MISSING_DATA: Missing directory or mandatory files
    - MALFORMED: Corrupted JSON/CSV or missing required keys
    - INCOMPLETE: Zero runs executed or incomplete metrics
    - FAILED_GATE: Failed budget ceiling or invalid statistical bounds
    - PASSED: Valid schema, complete metrics, and passed gates
    """
    exp_path = Path(experiment_dir)
    exp_id = exp_path.name

    if not exp_path.exists():
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.UNKNOWN,
            schema_version="unknown",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MISSING_DATA,
            details=f"Experiment directory not found: {exp_path}",
            validation_errors=[f"Directory does not exist: {exp_path}"],
        )

    if not exp_path.is_dir():
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.UNKNOWN,
            schema_version="unknown",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MALFORMED,
            details=f"Target path is not a directory: {exp_path}",
            validation_errors=[f"Target path is a file, not a directory: {exp_path}"],
        )

    # 1. Check for Legacy CSV layout (analysis/ directory with CSV files)
    analysis_dir = exp_path / "analysis"
    if analysis_dir.is_dir() and (
        (analysis_dir / "run_metrics.csv").exists()
        or (analysis_dir / "aggregate_metrics.csv").exists()
    ):
        return _validate_legacy_csv_schema(exp_path, analysis_dir, exp_id)

    # 2. Check for Structured Replication JSON (EXP004)
    if (exp_path / "exp004_cost_ledger.json").exists() or (
        exp_path / "exp004_replication_results.json"
    ).exists():
        return _validate_replication_json_schema(exp_path, exp_id)

    # 3. Check for Structured Follow-up JSON (EXP002)
    if (exp_path / "followup_cost_ledger.json").exists() or (
        exp_path / "followup_results.json"
    ).exists():
        return _validate_followup_json_schema(exp_path, exp_id)

    # 4. Check for Structured Real-Agent JSON (EXP003)
    if (exp_path / "real_agent_cost_ledger.json").exists() or (
        exp_path / "real_agent_results.json"
    ).exists():
        return _validate_real_agent_json_schema(exp_path, exp_id)

    # 5. Check if directory has analysis dir that is empty
    if analysis_dir.is_dir():
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.LEGACY_CSV_V1,
            schema_version="v1.0-csv",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MISSING_DATA,
            details="Analysis directory exists but required CSV metric files are missing",
            validation_errors=["Missing run_metrics.csv or aggregate_metrics.csv"],
        )

    # 6. Check if directory contains any JSON or files
    files = [f.name for f in exp_path.iterdir() if not f.name.startswith(".")]
    if not files:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.UNKNOWN,
            schema_version="unknown",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MISSING_DATA,
            details="Experiment directory is empty",
            validation_errors=["No artifact files found in experiment directory"],
        )

    return SchemaDetectionResult(
        schema_type=ArtifactSchemaType.UNKNOWN,
        schema_version="unknown",
        experiment_id=exp_id,
        experiment_dir=str(exp_path),
        is_valid=False,
        status=ExperimentStatus.MALFORMED,
        found_files=files,
        details="Unrecognized artifact schema layout",
        validation_errors=[
            f"Directory contains {len(files)} files but matches neither legacy CSV nor structured JSON schemas"
        ],
    )


def _validate_legacy_csv_schema(
    exp_path: Path, analysis_dir: Path, exp_id: str
) -> SchemaDetectionResult:
    """Validate Legacy CSV (EXP001) artifact schema and numerical consistency."""
    required = [
        "run_metrics.csv",
        "aggregate_metrics.csv",
        "pairwise_comparisons.csv",
        "hypothesis_results.csv",
        "bootstrap_results.csv",
        "effect_sizes.csv",
        "holdout_metrics.csv",
        "branching_metrics.csv",
        "sensitivity_results.csv",
        "analysis_manifest.json",
    ]
    found: list[str] = []
    missing: list[str] = []
    errors: list[str] = []
    metrics: dict[str, Any] = {}

    for req in required:
        req_path = analysis_dir / req
        if req_path.exists():
            found.append(req)
        else:
            missing.append(req)

    if missing:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.LEGACY_CSV_V1,
            schema_version="v1.0-csv",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MISSING_DATA,
            required_files=required,
            found_files=found,
            missing_files=missing,
            details=f"Legacy CSV schema missing {len(missing)} required analysis artifacts",
            validation_errors=[f"Missing file: {m}" for m in missing],
        )

    # Validate CSV parseability and non-emptiness
    total_runs = 0
    try:
        with open(analysis_dir / "run_metrics.csv", newline="") as f:
            reader = csv.DictReader(f)
            runs = list(reader)
            total_runs = len(runs)
            if total_runs == 0:
                errors.append("run_metrics.csv is empty (0 runs recorded)")
            metrics["total_runs"] = total_runs
    except Exception as exc:
        errors.append(f"Failed parsing run_metrics.csv: {exc}")

    # Validate hypothesis results
    try:
        with open(analysis_dir / "hypothesis_results.csv", newline="") as f:
            reader = csv.DictReader(f)
            hyp_list = list(reader)
            metrics["hypotheses_count"] = len(hyp_list)
            for h in hyp_list:
                p_val_raw = h.get("p_value")
                if p_val_raw and p_val_raw not in ("NULL", "None", "", "NA"):
                    try:
                        p_val = float(p_val_raw)
                        if not (0.0 <= p_val <= 1.0):
                            errors.append(f"Invalid p-value in hypothesis_results.csv: {p_val}")
                    except ValueError:
                        errors.append(f"Non-numeric p-value: {p_val_raw}")
    except Exception as exc:
        errors.append(f"Failed parsing hypothesis_results.csv: {exc}")

    # Validate manifest
    try:
        with open(analysis_dir / "analysis_manifest.json") as f:
            manifest = json.load(f)
        if not isinstance(manifest, dict):
            errors.append("analysis_manifest.json must contain a JSON object")
    except Exception as exc:
        errors.append(f"Malformed analysis_manifest.json: {exc}")

    if errors:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.LEGACY_CSV_V1,
            schema_version="v1.0-csv",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MALFORMED,
            required_files=required,
            found_files=found,
            missing_files=missing,
            validation_errors=errors,
            metrics=metrics,
            details="Legacy CSV schema artifacts failed structural validation",
        )

    status = ExperimentStatus.PASSED if total_runs > 0 else ExperimentStatus.INCOMPLETE
    return SchemaDetectionResult(
        schema_type=ArtifactSchemaType.LEGACY_CSV_V1,
        schema_version="v1.0-csv",
        experiment_id=exp_id,
        experiment_dir=str(exp_path),
        is_valid=True,
        status=status,
        required_files=required,
        found_files=found,
        missing_files=[],
        validation_errors=[],
        metrics=metrics,
        details="Legacy CSV schema verified with complete metric tables and manifest",
    )


def _validate_followup_json_schema(
    exp_path: Path, exp_id: str
) -> SchemaDetectionResult:
    """Validate Structured Follow-Up JSON (EXP002) artifact schema and numerical consistency."""
    required = [
        "followup_cost_ledger.json",
        "followup_results.json",
        "followup_validation_records.jsonl",
    ]
    found: list[str] = []
    missing: list[str] = []
    errors: list[str] = []
    metrics: dict[str, Any] = {}

    for req in required:
        if (exp_path / req).exists():
            found.append(req)
        else:
            missing.append(req)

    if missing:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.FOLLOWUP_JSON_V2,
            schema_version="v2.0-followup-json",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MISSING_DATA,
            required_files=required,
            found_files=found,
            missing_files=missing,
            details=f"Follow-up JSON schema missing required files: {missing}",
            validation_errors=[f"Missing file: {m}" for m in missing],
        )

    # Validate cost ledger
    cost_file = exp_path / "followup_cost_ledger.json"
    try:
        with open(cost_file) as f:
            cost_data = json.load(f)
        total_cost = float(cost_data.get("total_tokens_consumed") or cost_data.get("total_cost") or 0.0)
        configured = float(cost_data.get("configured_budget", 0.0))
        # discrepancy: overspend or total_cost - configured
        if "overspend" in cost_data:
            discrepancy = float(cost_data["overspend"])
        elif "discrepancy" in cost_data:
            discrepancy = float(cost_data["discrepancy"])
        else:
            discrepancy = float(total_cost - configured)
        metrics["total_cost"] = total_cost
        metrics["configured_budget"] = configured
        metrics["discrepancy"] = discrepancy

        if configured <= 0:
            errors.append(f"Invalid configured_budget in {cost_file.name}: {configured}")
        if discrepancy > 0:
            errors.append(f"Budget overspend detected: discrepancy = {discrepancy}")
    except Exception as exc:
        errors.append(f"Malformed {cost_file.name}: {exc}")

    # Validate results
    results_file = exp_path / "followup_results.json"
    try:
        with open(results_file) as f:
            res_data = json.load(f)
        hypotheses = res_data.get("hypotheses", {})
        if not hypotheses:
            errors.append(f"No hypotheses found in {results_file.name}")
        metrics["hypotheses_count"] = len(hypotheses)
    except Exception as exc:
        errors.append(f"Malformed {results_file.name}: {exc}")

    if errors:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.FOLLOWUP_JSON_V2,
            schema_version="v2.0-followup-json",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MALFORMED,
            required_files=required,
            found_files=found,
            missing_files=missing,
            validation_errors=errors,
            metrics=metrics,
            details="Follow-up JSON schema artifacts failed validation",
        )

    return SchemaDetectionResult(
        schema_type=ArtifactSchemaType.FOLLOWUP_JSON_V2,
        schema_version="v2.0-followup-json",
        experiment_id=exp_id,
        experiment_dir=str(exp_path),
        is_valid=True,
        status=ExperimentStatus.PASSED,
        required_files=required,
        found_files=found,
        missing_files=[],
        validation_errors=[],
        metrics=metrics,
        details="Follow-up JSON schema verified with valid budget ledger and results",
    )


def _validate_real_agent_json_schema(
    exp_path: Path, exp_id: str
) -> SchemaDetectionResult:
    """Validate Structured Real-Agent JSON (EXP003) artifact schema and numerical consistency."""
    required = [
        "real_agent_cost_ledger.json",
        "real_agent_results.json",
        "holdout_transfer_results.json",
    ]
    found: list[str] = []
    missing: list[str] = []
    errors: list[str] = []
    metrics: dict[str, Any] = {}

    for req in required:
        if (exp_path / req).exists():
            found.append(req)
        else:
            missing.append(req)

    if missing:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.REAL_AGENT_JSON_V3,
            schema_version="v3.0-real-agent-json",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MISSING_DATA,
            required_files=required,
            found_files=found,
            missing_files=missing,
            details=f"Real-agent JSON schema missing required files: {missing}",
            validation_errors=[f"Missing file: {m}" for m in missing],
        )

    # Validate cost ledger
    cost_file = exp_path / "real_agent_cost_ledger.json"
    try:
        with open(cost_file) as f:
            cost_data = json.load(f)
        total_cost = float(cost_data.get("total_tokens_consumed") or cost_data.get("total_cost") or 0.0)
        configured = float(cost_data.get("configured_budget", 0.0))
        if "overspend" in cost_data:
            discrepancy = float(cost_data["overspend"])
        elif "discrepancy" in cost_data:
            discrepancy = float(cost_data["discrepancy"])
        else:
            discrepancy = float(total_cost - configured)
        metrics["total_cost"] = total_cost
        metrics["configured_budget"] = configured
        metrics["discrepancy"] = discrepancy

        if configured <= 0:
            errors.append(f"Invalid configured_budget in {cost_file.name}: {configured}")
        if discrepancy > 0:
            errors.append(f"Budget overspend detected: discrepancy = {discrepancy}")
    except Exception as exc:
        errors.append(f"Malformed {cost_file.name}: {exc}")

    # Validate results
    results_file = exp_path / "real_agent_results.json"
    try:
        with open(results_file) as f:
            res_data = json.load(f)
        hypotheses = res_data.get("hypotheses", {})
        if not hypotheses:
            errors.append(f"No hypotheses found in {results_file.name}")
        metrics["hypotheses_count"] = len(hypotheses)
    except Exception as exc:
        errors.append(f"Malformed {results_file.name}: {exc}")

    if errors:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.REAL_AGENT_JSON_V3,
            schema_version="v3.0-real-agent-json",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MALFORMED,
            required_files=required,
            found_files=found,
            missing_files=missing,
            validation_errors=errors,
            metrics=metrics,
            details="Real-agent JSON schema artifacts failed validation",
        )

    return SchemaDetectionResult(
        schema_type=ArtifactSchemaType.REAL_AGENT_JSON_V3,
        schema_version="v3.0-real-agent-json",
        experiment_id=exp_id,
        experiment_dir=str(exp_path),
        is_valid=True,
        status=ExperimentStatus.PASSED,
        required_files=required,
        found_files=found,
        missing_files=[],
        validation_errors=[],
        metrics=metrics,
        details="Real-agent JSON schema verified with valid cost ledger and results",
    )


def _validate_replication_json_schema(
    exp_path: Path, exp_id: str
) -> SchemaDetectionResult:
    """Validate Structured Replication JSON (EXP004) artifact schema and numerical consistency."""
    required = [
        "exp004_cost_ledger.json",
        "exp004_replication_results.json",
        "holdout_transfer_results.json",
    ]
    found: list[str] = []
    missing: list[str] = []
    errors: list[str] = []
    metrics: dict[str, Any] = {}

    for req in required:
        if (exp_path / req).exists():
            found.append(req)
        else:
            missing.append(req)

    if missing:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.REPLICATION_JSON_V4,
            schema_version="v4.0-replication-json",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MISSING_DATA,
            required_files=required,
            found_files=found,
            missing_files=missing,
            details=f"Replication JSON schema missing required files: {missing}",
            validation_errors=[f"Missing file: {m}" for m in missing],
        )

    cost_file = exp_path / "exp004_cost_ledger.json"
    try:
        with open(cost_file) as f:
            cost_data = json.load(f)
        total_cost = float(cost_data.get("total_tokens_consumed") or cost_data.get("total_cost") or 0.0)
        configured = float(cost_data.get("configured_budget", 0.0))
        if "overspend" in cost_data:
            discrepancy = float(cost_data["overspend"])
        elif "discrepancy" in cost_data:
            discrepancy = float(cost_data["discrepancy"])
        else:
            discrepancy = float(total_cost - configured)
        metrics["total_cost"] = total_cost
        metrics["configured_budget"] = configured
        metrics["discrepancy"] = discrepancy

        if configured <= 0:
            errors.append(f"Invalid configured_budget in {cost_file.name}: {configured}")
        if discrepancy > 0:
            errors.append(f"Budget overspend detected: discrepancy = {discrepancy}")
    except Exception as exc:
        errors.append(f"Malformed {cost_file.name}: {exc}")

    results_file = exp_path / "exp004_replication_results.json"
    try:
        with open(results_file) as f:
            res_data = json.load(f)
        hypotheses = res_data.get("hypotheses", {})
        if not hypotheses:
            errors.append(f"No hypotheses found in {results_file.name}")
        metrics["hypotheses_count"] = len(hypotheses)
    except Exception as exc:
        errors.append(f"Malformed {results_file.name}: {exc}")

    if errors:
        return SchemaDetectionResult(
            schema_type=ArtifactSchemaType.REPLICATION_JSON_V4,
            schema_version="v4.0-replication-json",
            experiment_id=exp_id,
            experiment_dir=str(exp_path),
            is_valid=False,
            status=ExperimentStatus.MALFORMED,
            required_files=required,
            found_files=found,
            missing_files=missing,
            validation_errors=errors,
            metrics=metrics,
            details="Replication JSON schema artifacts failed validation",
        )

    return SchemaDetectionResult(
        schema_type=ArtifactSchemaType.REPLICATION_JSON_V4,
        schema_version="v4.0-replication-json",
        experiment_id=exp_id,
        experiment_dir=str(exp_path),
        is_valid=True,
        status=ExperimentStatus.PASSED,
        required_files=required,
        found_files=found,
        missing_files=[],
        validation_errors=[],
        metrics=metrics,
        details="Replication JSON schema verified with valid replication records",
    )
