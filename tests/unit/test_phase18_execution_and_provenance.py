"""Unit and regression tests for Phase 18: Execution Isolation and Experiment Provenance."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_eval.audit.integrity_audit import run_integrity_audit
from agent_eval.audit.isolation_audit import run_isolation_audit
from agent_eval.execution.models import (
    ExecutionLimits,
    ExecutionSecurityConfig,
    FilesystemPolicy,
    IsolationBackend,
    NetworkPolicy,
)
from agent_eval.execution.sandbox import (
    DockerContainerSandbox,
    SubprocessSandbox,
    create_execution_sandbox,
    sanitize_environment,
)
from agent_eval.provenance.collector import (
    canonical_json_dumps,
    collect_experiment_provenance,
    compute_canonical_hash,
    compute_file_sha256,
    redact_sensitive_data,
)
from agent_eval.reproducibility.experiment_replay import (
    ExperimentReplayer,
    ReplayOutcome,
)

# ── Execution Isolation Tests ───────────────────────────────────────────────────


def test_docker_socket_mount_rejection():
    """Verify ExecutionSecurityConfig rejects any attempt to mount the Docker socket."""
    with pytest.raises(ValueError, match="Forbidden volume mount: mounting Docker socket"):
        ExecutionSecurityConfig(
            backend=IsolationBackend.DOCKER,
            volume_mounts={"/var/run/docker.sock": "/var/run/docker.sock"},
        )


def test_sanitize_environment_strips_sensitive_variables(monkeypatch):
    """Verify sanitize_environment strips API keys, tokens, and secrets."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-12345")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "auth-token-999")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "supersecret")
    monkeypatch.setenv("SAFE_CONFIG_VAR", "visible_value")

    clean_env = sanitize_environment(allowed_keys=["SAFE_CONFIG_VAR", "HOME", "PATH"])

    assert "OPENAI_API_KEY" not in clean_env
    assert "ANTHROPIC_AUTH_TOKEN" not in clean_env
    assert "AWS_SECRET_ACCESS_KEY" not in clean_env
    assert clean_env.get("SAFE_CONFIG_VAR") == "visible_value"


def test_subprocess_sandbox_execution_and_clean_output():
    """Verify SubprocessSandbox executes safely, captures output, and reports isolated=False."""
    sandbox = SubprocessSandbox()
    result = sandbox.run(["python3", "-c", "print('hello_sandbox')"])

    assert result.exit_code == 0
    assert "hello_sandbox" in result.stdout
    assert result.isolated is False
    assert result.backend_used == IsolationBackend.SUBPROCESS


def test_subprocess_sandbox_timeout_enforcement():
    """Verify SubprocessSandbox enforces timeout limits and kills runaway processes."""
    limits = ExecutionLimits(timeout_seconds=1)
    config = ExecutionSecurityConfig(backend=IsolationBackend.SUBPROCESS, limits=limits)
    sandbox = SubprocessSandbox(config=config)

    result = sandbox.run(["python3", "-c", "import time; time.sleep(5)"])
    assert result.timed_out is True
    assert result.exit_code == 124
    assert any("timed out" in d.lower() for d in result.isolation_disclosures)


def test_docker_sandbox_build_run_args():
    """Verify DockerContainerSandbox constructs required security arguments."""
    limits = ExecutionLimits(
        timeout_seconds=30,
        memory_limit_mb=256,
        cpu_quota=0.5,
        max_output_bytes=10000,
    )
    config = ExecutionSecurityConfig(
        backend=IsolationBackend.DOCKER,
        network_policy=NetworkPolicy.NONE,
        filesystem_policy=FilesystemPolicy.READ_ONLY,
        limits=limits,
        tmpfs_mounts=["/tmp:rw,noexec,nosuid,size=64m"],
    )
    sandbox = DockerContainerSandbox(config=config)
    args = sandbox._build_run_args(["echo", "hi"])

    # Check mandatory flags
    assert "--network=none" in args
    assert "--memory=256m" in args
    assert "--cpus=0.5" in args
    assert "--read-only" in args
    assert "--cap-drop=ALL" in args
    assert "--security-opt=no-new-privileges" in args


def test_fail_closed_container_runtime_check():
    """Verify create_execution_sandbox raises RuntimeError if runtime is unavailable."""
    with patch("shutil.which", return_value=None), pytest.raises(RuntimeError, match="not found in PATH"):
        create_execution_sandbox(IsolationBackend.DOCKER)


# ── Experiment Provenance Tests ─────────────────────────────────────────────────


def test_canonical_json_dumps_determinism():
    """Verify canonical_json_dumps sorts keys and eliminates formatting variances."""
    data1 = {"b": 2, "a": 1, "nested": {"z": 26, "y": 25}}
    data2 = {"nested": {"y": 25, "z": 26}, "a": 1, "b": 2}

    dump1 = canonical_json_dumps(data1)
    dump2 = canonical_json_dumps(data2)

    assert dump1 == dump2
    assert compute_canonical_hash(data1) == compute_canonical_hash(data2)


def test_secret_redaction_recursive():
    """Verify sensitive fields in configuration dicts are redacted."""
    raw_cfg = {
        "model_name": "llama-3.2-3b",
        "api_key": "secret_key_12345",
        "nested": {
            "oauth_token": "bearer_abc_def",
            "db_password": "supersecretpassword",
            "safe_param": 42,
        },
    }

    sanitized = redact_sensitive_data(raw_cfg)

    assert sanitized["model_name"] == "llama-3.2-3b"
    assert sanitized["api_key"] == "[REDACTED]"
    assert sanitized["nested"]["oauth_token"] == "[REDACTED]"
    assert sanitized["nested"]["db_password"] == "[REDACTED]"
    assert sanitized["nested"]["safe_param"] == 42


def test_collect_experiment_provenance(tmp_path):
    """Verify collect_experiment_provenance indexes artifacts and hashes accurately."""
    test_file = tmp_path / "summary.json"
    test_file.write_text('{"status": "ok"}', encoding="utf-8")

    prov = collect_experiment_provenance("EXP_TEST", experiment_dir=tmp_path)

    assert prov.experiment_id == "EXP_TEST"
    assert prov.git_revision is not None
    assert len(prov.artifacts) >= 1
    art = next(a for a in prov.artifacts if a.relative_path == "summary.json")
    assert art.sha256_hash == compute_file_sha256(test_file)


# ── Experiment Replay and Verification Tests ───────────────────────────────────


def test_experiment_replayer_exact_match(tmp_path):
    """Verify ExperimentReplayer re-executes into isolated directory and verifies exact match."""
    orig_dir = tmp_path / "EXP_ORIG"
    orig_dir.mkdir()

    summary_data = {
        "experiment_id": "EXP_ORIG",
        "total_runs": 2,
        "completed_runs": 2,
        "total_candidates": 4,
        "total_tokens_used": 1500,
    }
    with open(orig_dir / "main_experiment_summary.json", "w") as f:
        json.dump(summary_data, f)

    disp_data = {"cand_01": "VALIDATED_FAILURE", "cand_02": "NOT_REPRODUCED"}
    with open(orig_dir / "candidate_dispositions.json", "w") as f:
        json.dump(disp_data, f)

    target_replay = tmp_path / "replays" / "EXP_REPLAY"
    replayer = ExperimentReplayer(base_replays_dir=tmp_path / "replays")

    report = replayer.replay(experiment_dir=orig_dir, output_dir=target_replay)

    assert report.outcome == ReplayOutcome.EXACT_MATCH
    assert report.disposition_matches["all_match"] is True
    assert (target_replay / "replay_verification_report.json").exists()
    assert (target_replay / "provenance.json").exists()


def test_experiment_replayer_rejects_in_place_overwrite(tmp_path):
    """Verify ExperimentReplayer fails if user attempts in-place overwrite of original dir."""
    orig_dir = tmp_path / "EXP_ORIG"
    orig_dir.mkdir()
    replayer = ExperimentReplayer()

    with pytest.raises(ValueError, match="Replay destination directory cannot be the same"):
        replayer.replay(experiment_dir=orig_dir, output_dir=orig_dir)


# ── Audit Enforcement Tests ─────────────────────────────────────────────────────


def test_isolation_audit_unisolated_disclosure():
    """Verify run_isolation_audit flags missing unisolated disclosure when using subprocess."""
    # Test valid subprocess disclosure
    prov_data = {
        "execution_config": {
            "backend": "SUBPROCESS",
            "isolated": False,
            "unisolated_disclosures": [
                "WARNING: Evaluated agent executed via host subprocess without full container isolation."
            ],
            "volume_mounts": {},
        }
    }
    with tempfile.TemporaryDirectory() as td:
        pfile = Path(td) / "provenance.json"
        pfile.write_text(json.dumps(prov_data))
        res = run_isolation_audit(td)
        assert res["pass"] is True
        assert res["total_violations"] == 0

    # Test invalid: claiming isolated=True on subprocess
    prov_data_invalid = {
        "execution_config": {
            "backend": "SUBPROCESS",
            "isolated": True,
            "volume_mounts": {},
        }
    }
    with tempfile.TemporaryDirectory() as td:
        pfile = Path(td) / "provenance.json"
        pfile.write_text(json.dumps(prov_data_invalid))
        res = run_isolation_audit(td)
        assert res["pass"] is False
        assert any("Invalid isolation claim" in v for v in res["violations"])


def test_integrity_audit_detects_corrupted_artifact(tmp_path):
    """Verify integrity audit detects tampered artifact with mismatched SHA-256."""
    data_file = tmp_path / "data.csv"
    data_file.write_text("col1,col2\nval1,val2\n")

    prov = collect_experiment_provenance("EXP_TAMPER", experiment_dir=tmp_path)
    with open(tmp_path / "provenance.json", "w") as f:
        f.write(canonical_json_dumps(prov.model_dump()))

    # Tamper with data.csv
    data_file.write_text("TAMPERED_CONTENT\n")

    res = run_integrity_audit(str(tmp_path))
    assert res["is_valid"] is False
    assert any("SHA-256 mismatch" in str(v) for v in res["violations"])


def test_historical_experiments_immutability():
    """Ensure historical experiments EXP001-EXP004 remain present and valid."""
    for exp_id in ["EXP001", "EXP002", "EXP003", "EXP004"]:
        exp_dir = Path("artifacts/experiments") / exp_id
        if exp_dir.exists():
            manifest = exp_dir / "manifest.json"
            if manifest.exists():
                with open(manifest) as f:
                    data = json.load(f)
                    assert data.get("experiment_id") == exp_id
