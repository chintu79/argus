"""M6B-3: versioned evidence-bundle export, verification, and reconstruction."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
import test_m6b2_resources as m6b2
import test_p5_6f6_6b_m1_validation as m1

from agent_eval.cli import cli
from agent_eval.evidence_bundle import (
    BundleVerificationError,
    EvidenceBundleError,
    UnsafeBundlePath,
    export_evidence_bundle,
    reconstruct_evidence_bundle,
    verify_evidence_bundle,
)
from agent_eval.evidence_bundle.canonical import (
    canonical_json_bytes,
    sha256_bytes,
    sha256_json,
)
from agent_eval.evidence_bundle.redaction import RedactionCollector
from agent_eval.probes.access import SessionAccessService
from agent_eval.probes.persistence import SessionPersistenceService
from agent_eval.probes.session import SessionConfig
from agent_eval.security.session_access import authenticate_cli


def access_for(db_url: str) -> SessionAccessService:
    persistence = SessionPersistenceService.from_database_url(db_url)
    return SessionAccessService(
        persistence._session_factory,
        authenticate_cli(persistence._session_factory),
    )


def export(access: SessionAccessService, session_id: str, target: Path, **kwargs):
    return export_evidence_bundle(access, session_id, target, **kwargs)


@pytest.fixture
def provider_session(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path}/session.sqlite"

    def transport(*args, **kwargs):
        return m6b2.response(prompt_eval_count=40, eval_count=10)

    monkeypatch.setattr("agent_eval.agents.llm.post_json_dict", transport)
    session = m6b2.session_for(tmp_path, persist=True)
    session.run()
    return session, access_for(db_url)


@pytest.fixture
def provider_bundle(tmp_path, provider_session):
    session, access = provider_session
    target = tmp_path / "provider-bundle"
    result = export(access, session.session_id, target)
    return target, result, session


@pytest.fixture
def validated_bundle(tmp_path):
    db_url = f"sqlite:///{tmp_path}/validated.sqlite"
    persistence = SessionPersistenceService.from_database_url(db_url)
    config = SessionConfig(
        strategy="STATIC",
        budget=20_000,
        max_probes=1,
        seed=42,
        persist=True,
        database_url=db_url,
        validate_candidates=True,
        validation_root=str(tmp_path / "validation"),
    )
    session = m1._run_session(tmp_path, config=config, persistence=persistence)
    session.run()
    target = tmp_path / "validated-bundle"
    result = export(access_for(db_url), session.session_id, target)
    return target, result, session


@pytest.fixture
def historical_bundle(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path}/session.sqlite"
    monkeypatch.setattr(
        "agent_eval.agents.llm.post_json_dict",
        lambda *args, **kwargs: m6b2.response(prompt_eval_count=40, eval_count=10),
    )
    session = m6b2.session_for(tmp_path, persist=True)
    checkpoint = session.persistence.get_latest_checkpoint(session.session_id)
    state = dict(checkpoint.state_snapshot_json)
    state.pop("experiment_manifest")
    state.pop("manifest_fingerprint")
    budget = dict(checkpoint.budget_snapshot_json)
    budget.pop("resources")
    session.persistence.append_event_and_checkpoint(
        session_id=session.session_id,
        event_type="HISTORICAL_FIXTURE",
        payload={},
        state_snapshot=state,
        budget_snapshot=budget,
        ledger_snapshot=checkpoint.ledger_snapshot_json,
        selection_snapshot=checkpoint.selection_snapshot_json,
    )
    session.persistence.release_owner(session.session_id)
    target = tmp_path / "historical-bundle"
    result = export(access_for(db_url), session.session_id, target)
    return target, result, session


def reseal(root: Path) -> None:
    """Recompute the in-bundle integrity manifest after a deliberate edit.

    An in-bundle manifest is not a signature. Resealing lets tests prove that
    semantic checks still detect reordering, duplication, and forged promotion
    after an attacker has recomputed every hash.
    """
    integrity_file = root / "integrity.json"
    integrity = json.loads(integrity_file.read_text(encoding="utf-8"))
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for item in integrity["artifacts"]:
        data = (root / item["path"]).read_bytes()
        item["bytes"] = len(data)
        item["sha256"] = sha256_bytes(data)
        item["record_count"] = len(data.splitlines()) if item["format"] == "jsonl" else 1
    records = sorted(
        (
            {
                "section": item["section"],
                "path": item["path"],
                "format": item["format"],
                "bytes": item["bytes"],
                "sha256": item["sha256"],
                "record_count": item["record_count"],
            }
            for item in integrity["artifacts"]
        ),
        key=lambda item: item["path"],
    )
    integrity["manifest_sha256"] = sha256_json(manifest)
    integrity["bundle_digest"] = sha256_json(
        {
            "schema_version": manifest["schema_version"],
            "experiment_identity": integrity["experiment_identity"],
            "manifest_sha256": integrity["manifest_sha256"],
            "artifacts": records,
        }
    )
    integrity_file.write_bytes(canonical_json_bytes(integrity))


def rewrite_jsonl(path: Path, records: list[dict]) -> None:
    path.write_bytes(b"".join(canonical_json_bytes(record) for record in records))


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def error_codes(report: dict) -> set[str]:
    return {error["code"] for error in report["errors"]}


# ── Export, layered verification, offline reconstruction ─────────────────────


def test_export_verify_reconstruct_roundtrip(provider_bundle):
    root, result, session = provider_bundle
    assert result["bundle_digest"]
    assert result["sections"]["events"] > 0
    report = verify_evidence_bundle(root)
    assert report["valid"] is True, report["errors"]
    assert report["bundle_schema_version"] == "argus.experiment-evidence/1"
    assert report["experiment_id"] == session.session_id
    assert report["checks"]["integrity"]["status"] == "PASS"
    assert report["checks"]["internal_consistency"]["status"] == "PASS"
    assert report["checks"]["provider_authenticity"]["status"] == "NOT_ESTABLISHED"
    assert (
        report["checks"]["provider_authenticity"]["provider_authenticated"] is False
    )
    assert report["checks"]["independent_validation"]["status"] == (
        "NO_VALIDATION_RECORDS"
    )
    reconstruction = reconstruct_evidence_bundle(root)
    assert reconstruction["mode"] == "OFFLINE_BUNDLE_ONLY"
    assert reconstruction["database_access"] is False
    assert reconstruction["network_access"] is False
    assert reconstruction["replayed_observations"] is False
    assert reconstruction["provider_usage"]["total_provider_tokens"] == 150
    assert len(reconstruction["provider_invocations"]) == 3
    assert len(reconstruction["probe_executions"]) == 1
    assert len(reconstruction["events"]) == report["checks"]["internal_consistency"]["event_count"]
    absent = {item["section"] for item in reconstruction["absent_data"]}
    assert {"validation_records", "provider_authenticity"} <= absent


def test_verification_and_reconstruction_are_offline(provider_bundle, monkeypatch):
    root, _result, _session = provider_bundle

    def refuse(*args, **kwargs):
        raise AssertionError("offline bundle operation opened an external resource")

    monkeypatch.setattr(SessionPersistenceService, "from_database_url", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert verify_evidence_bundle(root)["valid"] is True
    assert reconstruct_evidence_bundle(root)["mode"] == "OFFLINE_BUNDLE_ONLY"


# ── Integrity and internal-consistency attacks ───────────────────────────────


def test_modified_artifact_is_detected(provider_bundle):
    root, _result, _session = provider_bundle
    path = root / "probes/probes.jsonl"
    path.write_bytes(path.read_bytes() + b"\n")
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert {"ARTIFACT_HASH_MISMATCH", "ARTIFACT_RECORD_COUNT_MISMATCH"} & error_codes(
        report
    )


def test_missing_artifact_is_detected(provider_bundle):
    root, _result, _session = provider_bundle
    (root / "summary.json").unlink()
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "ARTIFACT_MISSING" in error_codes(report)


def test_duplicate_artifact_declaration_is_detected(provider_bundle):
    root, _result, _session = provider_bundle
    integrity_file = root / "integrity.json"
    integrity = json.loads(integrity_file.read_text(encoding="utf-8"))
    integrity["artifacts"].append(dict(integrity["artifacts"][0]))
    integrity_file.write_bytes(canonical_json_bytes(integrity))
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "DUPLICATE_ARTIFACT_DECLARATION" in error_codes(report)


def test_reordered_records_are_detected_after_reseal(provider_bundle):
    root, _result, _session = provider_bundle
    path = root / "events/events.jsonl"
    events = read_jsonl(path)
    events[0], events[1] = events[1], events[0]
    rewrite_jsonl(path, events)
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "EVENT_SEQUENCE_INVALID" in error_codes(report)


def test_duplicated_records_are_detected_after_reseal(provider_bundle):
    root, _result, _session = provider_bundle
    path = root / "events/events.jsonl"
    events = read_jsonl(path)
    rewrite_jsonl(path, [*events, dict(events[0])])
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert {"EVENT_DUPLICATE", "EVENT_SEQUENCE_INVALID"} & error_codes(report)


def test_missing_record_is_detected_after_reseal(provider_bundle):
    root, _result, _session = provider_bundle
    path = root / "events/events.jsonl"
    events = read_jsonl(path)
    rewrite_jsonl(path, [events[0], *events[2:]])
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "EVENT_SEQUENCE_INVALID" in error_codes(report)


def test_modified_event_payload_breaks_the_digest_chain(provider_bundle):
    root, _result, _session = provider_bundle
    path = root / "events/events.jsonl"
    events = read_jsonl(path)
    target = next(event for event in events if not event["payload_redacted"])
    target["payload"]["tampered"] = True
    rewrite_jsonl(path, events)
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "EVENT_DIGEST_MISMATCH" in error_codes(report)


def test_malformed_artifact_type_fails_closed(provider_bundle):
    root, _result, _session = provider_bundle
    (root / "summary.json").write_text("[]\n", encoding="utf-8")
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "ARTIFACT_TYPE_INVALID" in error_codes(report)
    assert report["checks"]["internal_consistency"]["status"] == "FAIL"


# ── Digest pinning, determinism, and safe atomic output ─────────────────────


def test_expected_digest_pins_an_external_anchor(provider_bundle):
    root, result, _session = provider_bundle
    matching = verify_evidence_bundle(root, expected_digest=result["bundle_digest"])
    assert matching["valid"] is True
    assert matching["expected_digest_match"] is True
    wrong = verify_evidence_bundle(root, expected_digest="0" * 64)
    assert wrong["valid"] is False
    assert "EXPECTED_DIGEST_MISMATCH" in error_codes(wrong)
    malformed = verify_evidence_bundle(root, expected_digest="not-a-digest")
    assert malformed["valid"] is False
    assert "EXPECTED_DIGEST_INVALID" in error_codes(malformed)


def test_repeated_export_is_deterministic_outside_declared_metadata(
    tmp_path, provider_session
):
    session, access = provider_session
    first = tmp_path / "first"
    second = tmp_path / "second"
    export(access, session.session_id, first)
    export(access, session.session_id, second)
    stable = [
        "summary.json",
        "conditions/experiment-manifest.json",
        "probes/probes.jsonl",
        "invocations/invocations.jsonl",
        "tool-executions/tool-executions.jsonl",
        "candidates/candidates.jsonl",
        "validations/validations.jsonl",
        "events/events.jsonl",
        "checkpoints/checkpoints.jsonl",
        "checkpoints/latest.json",
        "redaction.json",
    ]
    for relative in stable:
        assert (first / relative).read_bytes() == (second / relative).read_bytes()
    first_manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    second_manifest = json.loads((second / "manifest.json").read_text(encoding="utf-8"))
    first_metadata = first_manifest.pop("export_metadata")
    second_metadata = second_manifest.pop("export_metadata")
    assert first_manifest == second_manifest
    assert (
        first_metadata["export_id"] != second_metadata["export_id"]
        or first_metadata["exported_at"] != second_metadata["exported_at"]
    )


def test_export_is_atomic_and_path_safe(tmp_path, provider_session, monkeypatch):
    session, access = provider_session
    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export(access, session.session_id, existing)
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "keep"

    target_file = tmp_path / "not-a-directory"
    target_file.write_text("x", encoding="utf-8")
    with pytest.raises(EvidenceBundleError):
        export(access, session.session_id, target_file)

    symlink = tmp_path / "symlink"
    symlink.symlink_to(existing)
    with pytest.raises(UnsafeBundlePath):
        export(access, session.session_id, symlink)

    import agent_eval.evidence_bundle.export as export_module

    original_write = export_module.write_atomic

    def broken_write(path, data):
        raise RuntimeError("simulated disk failure")

    monkeypatch.setattr(export_module, "write_atomic", broken_write)
    with pytest.raises(RuntimeError):
        export(access, session.session_id, existing, overwrite=True)
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "keep"

    monkeypatch.setattr(export_module, "write_atomic", original_write)
    export(access, session.session_id, existing, overwrite=True)
    assert verify_evidence_bundle(existing)["valid"] is True


# ── Redaction ────────────────────────────────────────────────────────────────


def test_redaction_covers_nested_metadata_errors_and_endpoints():
    secret = "sk-" + "a" * 32
    payload = {
        "metadata": {
            "api_key": "hunter2",
            "nested": {"authorization": f"Bearer {secret}"},
        },
        "error": {"error_message": f"provider rejected {secret}"},
        "endpoint": "http://127.0.0.1:11434/api/chat",
        "endpoint_fingerprint": "a" * 64,
    }
    collector = RedactionCollector()
    redacted, paths = collector.redact(
        "tool-executions/tool-executions.jsonl", 1, payload
    )
    rendered = json.dumps(redacted)
    receipt = json.dumps(collector.as_dict())
    assert secret not in rendered
    assert "hunter2" not in rendered
    assert secret not in receipt
    assert "hunter2" not in receipt
    assert redacted["endpoint"] == "http://[REDACTED_PRIVATE_HOST]:11434/api/chat"
    assert redacted["endpoint_fingerprint"] == "a" * 64
    assert paths
    assert collector.as_dict()["schema_version"] == (
        "argus.experiment-evidence.redaction/1"
    )


def test_export_declares_redaction_honestly(provider_bundle):
    root, result, _session = provider_bundle
    report = verify_evidence_bundle(root)
    assert result["redactions"] > 0
    redaction = json.loads((root / "redaction.json").read_text(encoding="utf-8"))
    assert redaction["total_redactions"] == result["redactions"]
    codes = {warning["code"] for warning in report["warnings"]}
    assert "PARTIAL_REDACTION" in codes
    events = read_jsonl(root / "events/events.jsonl")
    redacted_events = [event for event in events if event["payload_redacted"]]
    assert redacted_events
    assert all(event["redacted_paths"] for event in redacted_events)
    latest = json.loads((root / "checkpoints/latest.json").read_text(encoding="utf-8"))
    if latest["redacted_paths"]:
        assert latest["checkpoint_digest_recomputable"] is False
        assert "PARTIAL_REDACTION" in codes


# ── Validation, promotion, provider claims, history ─────────────────────────


def test_validation_records_and_promotion_are_rechecked(validated_bundle):
    root, _result, _session = validated_bundle
    report = verify_evidence_bundle(root)
    assert report["valid"] is True, report["errors"]
    summary = report["checks"]["independent_validation"]
    assert summary["validation_records"] == 1
    assert summary["attempts"] > 0
    assert summary["promotion_rules_recomputed"] is True
    assert summary["promotion_mismatches"] == 0
    reconstruction = reconstruct_evidence_bundle(root)
    assert len(reconstruction["validations"]) == 1
    assert reconstruction["candidates"][0]["validation_id"]


def test_forged_promotion_is_detected_after_reseal(validated_bundle):
    root, _result, _session = validated_bundle
    path = root / "validations/validations.jsonl"
    validations = read_jsonl(path)
    previous = validations[0]["evidence_class_after"]
    validations[0]["evidence_class_after"] = (
        "REAL_AGENT_REPRODUCED"
        if previous != "REAL_AGENT_REPRODUCED"
        else "REAL_AGENT_VALIDATED"
    )
    rewrite_jsonl(path, validations)
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "PROMOTION_RULE_MISMATCH" in error_codes(report)


def test_provider_authentication_claim_is_rejected(provider_bundle):
    root, _result, _session = provider_bundle
    path = root / "conditions/experiment-manifest.json"
    wrapper = json.loads(path.read_text(encoding="utf-8"))
    wrapper["manifest"]["provider_authenticated"] = True
    path.write_bytes(canonical_json_bytes(wrapper))
    reseal(root)
    report = verify_evidence_bundle(root)
    assert report["valid"] is False
    assert "UNSUPPORTED_PROVIDER_AUTHENTICATION_CLAIM" in error_codes(report)
    assert report["checks"]["provider_authenticity"]["status"] == "NOT_ESTABLISHED"


def test_historical_session_absence_is_explicit(historical_bundle):
    root, _result, _session = historical_bundle
    report = verify_evidence_bundle(root)
    assert report["valid"] is True, report["errors"]
    reconstruction = reconstruct_evidence_bundle(root)
    assert (
        reconstruction["historical_compatibility"]["status"] == "PRE_M6B2_SESSION"
    )
    assert reconstruction["conditions"]["status"] == "ABSENT"
    assert "manifest" not in reconstruction["conditions"]
    assert reconstruction["provider_usage"]["status"] == "ABSENT"
    assert reconstruction["provider_invocations"] == []
    absent = {item["section"] for item in reconstruction["absent_data"]}
    assert {"condition_manifest", "provider_invocations"} <= absent
    assert report["checks"]["provider_authenticity"]["status"] == "NOT_ESTABLISHED"


# ── SDK and CLI contracts ────────────────────────────────────────────────────


def test_sdk_and_cli_contracts(tmp_path, provider_bundle, monkeypatch):
    from click.testing import CliRunner

    from agent_eval.sdk import (
        EvidenceBundleError as SdkEvidenceBundleError,
    )
    from agent_eval.sdk import verify_evidence_bundle as sdk_verify

    root, result, session = provider_bundle
    assert sdk_verify(root)["valid"] is True
    assert SdkEvidenceBundleError is EvidenceBundleError
    runner = CliRunner()
    verified = runner.invoke(cli, ["evidence", "verify", str(root)])
    assert verified.exit_code == 0, verified.output
    assert json.loads(verified.output)["valid"] is True
    rejected = runner.invoke(
        cli,
        ["evidence", "verify", str(root), "--expected-digest", "0" * 64],
    )
    assert rejected.exit_code == 1
    output = tmp_path / "reconstruction.json"
    rebuilt = runner.invoke(
        cli, ["evidence", "reconstruct", str(root), "--output", str(output)]
    )
    assert rebuilt.exit_code == 0, rebuilt.output
    assert json.loads(output.read_text(encoding="utf-8"))["mode"] == (
        "OFFLINE_BUNDLE_ONLY"
    )

    monkeypatch.setenv("ARGUS_DATABASE_URL", f"sqlite:///{tmp_path}/session.sqlite")
    exported = tmp_path / "cli-bundle"
    command = runner.invoke(
        cli,
        ["evidence", "export", session.session_id, "--output", str(exported)],
    )
    assert command.exit_code == 0, command.output
    assert verify_evidence_bundle(exported)["valid"] is True

    (exported / "summary.json").write_text("{}", encoding="utf-8")
    with pytest.raises(BundleVerificationError):
        reconstruct_evidence_bundle(exported)
    assert result["bundle_digest"]
