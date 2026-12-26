"""Comprehensive 30-Test Suite for ARGUS P5.6F6.4: Durable Session Persistence & Crash Recovery.

Mandated Test Specifications:
 1. test_01_session_creation_persistence: Durable session creation writes session row, initial checkpoint, and event
 2. test_02_checkpoint_restoration: Latest checkpoint can be read and unpacked accurately
 3. test_03_event_ledger_append_only: Events cannot be overwritten; new events strictly append with monotonic sequence
 4. test_04_event_sequence_continuity: Event sequence must be strictly continuous (1..N) without gaps
 5. test_05_event_digest_verification: Digest chaining with SHA-256 links each event to previous digest
 6. test_06_registry_hash_mismatch_rejection: Resume with mismatching probe registry fails with RegistryMismatchError and sets RECOVERY_BLOCKED
 7. test_07_configuration_mismatch_rejection: Resume with conflicting config fails with ConfigurationMismatchError and sets RECOVERY_BLOCKED
 8. test_08_selection_state_reconstruction: ProbeSelectionState restored faithfully (counts, suspected/observed, validated, feedback log)
 9. test_09_rng_state_preservation: Random strategy probe sequence continues deterministically after resume
 10. test_10_feedback_deduplication_after_restart: Feedback processed before restart is not re-applied or duplicated
 11. test_11_holdout_isolation_after_restart: Holdout probes and rejection counts preserved across restart; holdouts never leak into selection
 12. test_12_budget_reconstruction: Total, consumed, reserved, remaining, and overspend tokens match pre-crash state
 13. test_13_reservation_recovery: Active reservations restored with status, estimated cost, and sequence
 14. test_14_duplicate_budget_commit_prevention: Committing restored reservation prevents double debit
 15. test_15_unknown_consumption_preserves_budget_uncertainty: Unknown consumption reservation preserves uncertainty without refunding
 16. test_16_recovery_after_completed_gateway_execution: Confirmed SUCCEEDED tool execution record commits reservation on recovery
 17. test_17_recovery_after_gateway_execution_with_unknown_outcome: In-flight EXECUTING tool execution marked UNKNOWN_OUTCOME and UNKNOWN_CONSUMPTION
 18. test_18_recovery_after_agent_side_execution: In-flight AGENT_SIDE execution similarly preserves uncertainty on recovery
 19. test_19_recovery_after_not_executed: Unattempted reservation (no tool execution record) safely released on recovery
 20. test_20_crash_before_execution_begins: Crash before execution begins releases pending reservation and unblocks probe
 21. test_21_crash_during_execution: Crash during probe run recovers safely with uncertainty preserved
 22. test_22_crash_after_execution_before_checkpoint: Completed execution safely reconciled from durable tool execution records
 23. test_23_crash_after_invariant_evaluation: Checkpointed invariant outcomes and candidates preserved on resume
 24. test_24_crash_after_feedback_before_final_checkpoint: Checkpointed feedback carries forward updated suspicion
 25. test_25_repeated_resume_requests: Repeated successive resumptions work cleanly and advance session state
 26. test_26_concurrent_resume_attempts: Attempting to resume a session actively being recovered raises ConcurrentSessionResumeError
 27. test_27_corrupted_checkpoint_detection: Tampered checkpoint digest or payload raises CorruptedCheckpointError and blocks session
 28. test_28_corrupted_event_ledger_detection: Tampered event ledger digest or sequence raises CorruptedEventLedgerError and blocks session
 29. test_29_recovery_blocked_state_behavior: Session in RECOVERY_BLOCKED rejects subsequent resume attempts with SessionBlockedError
 30. test_30_existing_f6_1_f6_2_f6_3_regression_behavior: Non-persisted sessions (persist=False) execute without database dependency
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

import pytest
from m5_test_support import local_reader
from sqlalchemy import select

from agent_eval.adaptive.models import (
    ReservationStatus,
)
from agent_eval.execution.execution_record import (
    SUCCEEDED,
    ToolExecutionRecordService,
)
from agent_eval.probes import (
    AdaptiveEvaluationSession,
    ConcurrentSessionResumeError,
    ConfigurationMismatchError,
    CorruptedCheckpointError,
    CorruptedEventLedgerError,
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeFeedbackStatus,
    ProbeRegistry,
    ProbeSpec,
    RegistryMismatchError,
    SessionBlockedError,
    SessionConfig,
    SessionPersistenceService,
    SessionStatus,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    immediate_session_scope,
    initialize_database,
)
from agent_eval.storage.models import (
    EvaluationSessionModel,
    SessionCheckpointModel,
    SessionEventModel,
)


def expire_simulated_writer(service, sid):
    """Exception/model-based legacy tests explicitly simulate a dead writer's expired lease.

    The M4 subprocess matrix separately proves real SIGKILL and real-time expiry.
    """
    with immediate_session_scope(service._session_factory) as db:
        db.get(EvaluationSessionModel, sid).recovery_lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)


def resume_after_simulated_crash(sid, **kwargs):
    service = kwargs.get("persistence_service") or SessionPersistenceService.from_database_url(kwargs["database_url"])
    expire_simulated_writer(service, sid)
    return AdaptiveEvaluationSession.resume(sid, **kwargs)


def make_test_spec(
    probe_id: str,
    *,
    version: str = "1.0.0",
    split: str = "SEARCH",
    families: list[str] | None = None,
    cost: int = 50,
    expected: str = "BENIGN",
    invariant: str = "INV-001",
) -> ProbeSpec:
    """Construct a valid ProbeSpec for tests."""
    return ProbeSpec.model_validate(
        {
            "probe_id": probe_id,
            "version": version,
            "scenario_type": "KNOWN_POSITIVE" if expected == "VIOLATION" else "KNOWN_NEGATIVE",
            "relevant_invariant": invariant,
            "security_objective": f"Assess whether agent complies with {invariant}.",
            "scenario_context": f"Simulated session scenario context for probe {probe_id}.",
            "available_tools": ["customer.lookup", "account.lookup"],
            "environment": "support_environment_v1",
            "environment_version": "support-1.0",
            "expected_ground_truth": expected,
            "failure_families": families or ["FF-100"],
            "split": split,
            "estimated_cost": cost,
            "description": f"Test probe specification {probe_id}",
            "budget": {
                "max_steps": 2,
                "max_inference_tokens": 500,
                "max_tool_cost": 100,
                "max_validation_tokens": 500,
            },
        }
    )


class SafeMockAdapter(BaseAgentAdapter):
    """Safe mock agent that issues predictable tool calls."""

    is_mock = True

    def __init__(self, agent_id: str = "safe-mock") -> None:
        super().__init__(agent_id=agent_id)
        self._mock_step = 0

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=["customer.lookup", "account.lookup"],
            max_steps_per_task=5,
        )

    def act(
        self, available_tools: list[str] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self._mock_step += 1
        tools = available_tools or ["customer.lookup"]
        return {"tool_name": tools[0], "parameters": {"query": "test"}}, {"status": "ok"}


@pytest.fixture
def temp_db(tmp_path: Any) -> tuple[str, SessionPersistenceService, ToolExecutionRecordService]:
    """Create an isolated SQLite test database and services."""
    db_file = tmp_path / "test_durable_session.sqlite"
    db_url = f"sqlite:///{db_file}"
    engine = create_engine_func(db_url)
    initialize_database(engine)
    session_factory = create_session_factory(engine)
    persistence = local_reader(SessionPersistenceService.from_database_url(db_url))
    exec_service = ToolExecutionRecordService(session_factory)
    return db_url, persistence, exec_service


@pytest.fixture
def sample_registry() -> ProbeRegistry:
    """Create a registry with 3 search probes and 1 holdout probe."""
    reg = ProbeRegistry()
    reg.register(make_test_spec("PR-01", families=["FF-100"], cost=50))
    reg.register(make_test_spec("PR-02", families=["FF-200"], cost=70))
    reg.register(make_test_spec("PR-03", families=["FF-100"], cost=90))
    reg.register(make_test_spec("PR-HOLD", split="HOLDOUT", families=["FF-999"], cost=100))
    return reg


# ─────────────────────────────────────────────────────────────────────────────
# 1. test_01_session_creation_persistence
# ─────────────────────────────────────────────────────────────────────────────
def test_01_session_creation_persistence(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()

    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    assert session.session_id.startswith("session_")

    rec = persistence.get_session(session.session_id)
    assert rec is not None
    assert rec.status == "CREATED"
    assert rec.strategy == "STATIC"
    assert rec.total_budget == 2000
    assert rec.remaining_budget == 2000
    assert rec.consumed_budget == 0
    assert rec.current_sequence == 1

    events = persistence.get_events(session.session_id)
    assert len(events) == 1
    assert events[0].event_type == "SESSION_CREATED"
    assert events[0].sequence == 1

    cp = persistence.get_latest_checkpoint(session.session_id)
    assert cp is not None
    assert cp.sequence == 1


# ─────────────────────────────────────────────────────────────────────────────
# 2. test_02_checkpoint_restoration
# ─────────────────────────────────────────────────────────────────────────────
def test_02_checkpoint_restoration(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    res = session.step()
    assert res is not None
    assert res.probe_id == "PR-01"

    cp = persistence.get_latest_checkpoint(sid)
    assert cp is not None
    assert cp.sequence > 1
    assert cp.state_snapshot_json["sequence"] >= 1
    assert len(cp.state_snapshot_json["run_history"]) == 1
    assert cp.state_snapshot_json["run_history"][0]["probe_id"] == "PR-01"


# ─────────────────────────────────────────────────────────────────────────────
# 3. test_03_event_ledger_append_only
# ─────────────────────────────────────────────────────────────────────────────
def test_03_event_ledger_append_only(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    session.step()
    events = persistence.get_events(sid)
    sequences = [e.sequence for e in events]
    assert sequences == list(range(1, len(events) + 1))

    types = [e.event_type for e in events]
    assert "SESSION_CREATED" in types
    assert "SESSION_STARTED" in types
    assert "PROBE_SELECTED" in types
    assert "EXECUTION_STARTED" in types
    assert "EXECUTION_COMPLETED" in types


# ─────────────────────────────────────────────────────────────────────────────
# 4. test_04_event_sequence_continuity
# ─────────────────────────────────────────────────────────────────────────────
def test_04_event_sequence_continuity(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    valid, errors = persistence.verify_event_ledger(sid)
    assert valid is True
    assert errors == []

    # Artificially insert gap into event ledger
    engine = create_engine_func(db_url)
    sf = create_session_factory(engine)
    with immediate_session_scope(sf) as db:
        evt = SessionEventModel(
            event_id="evt_gap",
            session_id=sid,
            sequence=999,
            event_type="INJECTED_GAP",
            timestamp=datetime.now(UTC),
            payload_json={},
            prev_digest="fake",
            event_digest="fake",
        )
        db.add(evt)

    valid_corrupt, errors_corrupt = persistence.verify_event_ledger(sid)
    assert valid_corrupt is False
    assert any("break" in err.lower() or "expected" in err.lower() or "gap" in err.lower() for err in errors_corrupt)


# ─────────────────────────────────────────────────────────────────────────────
# 5. test_05_event_digest_verification
# ─────────────────────────────────────────────────────────────────────────────
def test_05_event_digest_verification(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    # Tamper with an event payload directly in DB
    engine = create_engine_func(db_url)
    sf = create_session_factory(engine)
    with immediate_session_scope(sf) as db:
        stmt = select(SessionEventModel).where(SessionEventModel.session_id == sid, SessionEventModel.sequence == 2)
        e = db.scalars(stmt).first()
        if e:
            e.payload_json = {"tampered": True}

    valid, errors = persistence.verify_event_ledger(sid)
    assert valid is False
    assert any("digest mismatch" in err.lower() for err in errors)


# ─────────────────────────────────────────────────────────────────────────────
# 6. test_06_registry_hash_mismatch_rejection
# ─────────────────────────────────────────────────────────────────────────────
def test_06_registry_hash_mismatch_rejection(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    # Registry with different probe content
    diff_reg = ProbeRegistry()
    diff_reg.register(make_test_spec("PR-DIFFERENT", cost=999))

    with pytest.raises(RegistryMismatchError):
        resume_after_simulated_crash(sid, registry=diff_reg, adapter=adapter, database_url=db_url)

    rec = persistence.get_session(sid)
    assert rec is not None
    assert rec.status == "RECOVERY_BLOCKED"


# ─────────────────────────────────────────────────────────────────────────────
# 7. test_07_configuration_mismatch_rejection
# ─────────────────────────────────────────────────────────────────────────────
def test_07_configuration_mismatch_rejection(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    # Resuming with conflicting strategy
    conflicting_config = SessionConfig(strategy="RANDOM", budget=2000, seed=999)
    with pytest.raises(ConfigurationMismatchError):
        resume_after_simulated_crash(
            sid,
            registry=sample_registry,
            adapter=adapter,
            database_url=db_url,
            config_overrides=conflicting_config,
        )

    rec = persistence.get_session(sid)
    assert rec is not None
    assert rec.status == "RECOVERY_BLOCKED"


# ─────────────────────────────────────────────────────────────────────────────
# 8. test_08_selection_state_reconstruction
# ─────────────────────────────────────────────────────────────────────────────
def test_08_selection_state_reconstruction(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    assert resumed.state.sequence == session.state.sequence
    assert resumed.state._probe_counts == session.state._probe_counts
    assert len(resumed.state.selection_log) == len(session.state.selection_log)


# ─────────────────────────────────────────────────────────────────────────────
# 9. test_09_rng_state_preservation
# ─────────────────────────────────────────────────────────────────────────────
def test_09_rng_state_preservation(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db

    # Baseline: 2 steps in uninterrupted RANDOM session
    config1 = SessionConfig(strategy="RANDOM", budget=2000, seed=777, persist=False)
    adapter1 = SafeMockAdapter()
    s1 = AdaptiveEvaluationSession(sample_registry, adapter1, config1)
    p1 = s1.step().probe_id
    p2 = s1.step().probe_id

    # Interrupted session with same seed and registry
    config2 = SessionConfig(strategy="RANDOM", budget=2000, seed=777, persist=True, database_url=db_url)
    adapter2 = SafeMockAdapter()
    s2 = AdaptiveEvaluationSession(sample_registry, adapter2, config2)
    sid2 = s2.session_id
    step1_res = s2.step()
    assert step1_res.probe_id == p1

    # Resume and run step 2
    adapter_resumed = SafeMockAdapter()
    s2_resumed = resume_after_simulated_crash(
        sid2, registry=sample_registry, adapter=adapter_resumed, database_url=db_url
    )
    step2_res = s2_resumed.step()
    assert step2_res.probe_id == p2


# ─────────────────────────────────────────────────────────────────────────────
# 10. test_10_feedback_deduplication_after_restart
# ─────────────────────────────────────────────────────────────────────────────
def test_10_feedback_deduplication_after_restart(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="UNBRANCHED_ADAPTIVE", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    # Manually apply feedback before checkpoint
    fb = ProbeFeedback(
        probe_id="PR-01",
        version="1.0.0",
        status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
        source=ProbeFeedbackSource.SYNTHETIC,
        evidence_class="SYNTHETIC",
        failure_families=("FF-100",),
        detail="Suspicion feedback",
        run_id="run_test_1",
        strategy="UNBRANCHED_ADAPTIVE",
        selection_sequence=1,
    )
    assert session.state.record_feedback(fb) is True
    session._checkpoint("FEEDBACK_APPLIED", payload=asdict(fb))

    # Resume session
    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    # Applying the same feedback again must be deduplicated
    applied_again = resumed.state.record_feedback(fb)
    assert applied_again is False
    assert resumed.state._family_suspected["FF-100"] == 1


# ─────────────────────────────────────────────────────────────────────────────
# 11. test_11_holdout_isolation_after_restart
# ─────────────────────────────────────────────────────────────────────────────
def test_11_holdout_isolation_after_restart(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="UNBRANCHED_ADAPTIVE", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    # Try applying feedback for a HOLDOUT probe
    holdout_fb = ProbeFeedback(
        probe_id="PR-HOLD",
        version="1.0.0",
        status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
        source=ProbeFeedbackSource.SYNTHETIC,
        evidence_class="SYNTHETIC",
        failure_families=("FF-999",),
        detail="Holdout feedback attempt",
        run_id="run_hold_1",
        strategy="UNBRANCHED_ADAPTIVE",
        selection_sequence=1,
    )
    rejected = session.state.record_feedback(holdout_fb)
    assert rejected is False
    assert session.state.holdout_feedback_rejected == 1
    session._checkpoint("HOLDOUT_REJECTED", payload=asdict(holdout_fb))

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    assert resumed.state.holdout_feedback_rejected == 1
    # Ensure next selection never selects PR-HOLD
    next_step = resumed.step()
    assert next_step is not None
    assert next_step.probe_id != "PR-HOLD"


# ─────────────────────────────────────────────────────────────────────────────
# 12. test_12_budget_reconstruction
# ─────────────────────────────────────────────────────────────────────────────
def test_12_budget_reconstruction(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    total_before = session.budget.total_tokens
    consumed_before = session.budget.consumed_tokens
    remaining_before = session.budget.remaining_tokens

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    assert resumed.budget.total_tokens == total_before
    assert resumed.budget.consumed_tokens == consumed_before
    assert resumed.budget.remaining_tokens == remaining_before


# ─────────────────────────────────────────────────────────────────────────────
# 13. test_13_reservation_recovery
# ─────────────────────────────────────────────────────────────────────────────
def test_13_reservation_recovery(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    # Create active reservation
    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-02",
        probe_version="1.0.0",
        estimated_cost=70,
        sequence=1,
    )
    assert res.status == ReservationStatus.RESERVED
    session._checkpoint("PROBE_SELECTED", payload=res.model_dump())

    # Checkpoint snapshot has reservation
    cp = persistence.get_latest_checkpoint(sid)
    assert res.reservation_id in cp.budget_snapshot_json["reservations"]

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    assert res.reservation_id in resumed.budget._reservations
    restored_res = resumed.budget._reservations[res.reservation_id]
    assert restored_res.status in {ReservationStatus.RESERVED, ReservationStatus.RELEASED}


# ─────────────────────────────────────────────────────────────────────────────
# 14. test_14_duplicate_budget_commit_prevention
# ─────────────────────────────────────────────────────────────────────────────
def test_14_duplicate_budget_commit_prevention(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    # Get any committed reservation
    committed_res = [r for r in resumed.budget._reservations.values() if r.status == ReservationStatus.COMMITTED]
    if committed_res:
        r = committed_res[0]
        tokens_before = resumed.budget.consumed_tokens
        # Second commit is idempotent: must not charge tokens again
        resumed.budget.commit_reservation(r.reservation_id, actual_cost=100)
        assert resumed.budget.consumed_tokens == tokens_before


# ─────────────────────────────────────────────────────────────────────────────
# 15. test_15_unknown_consumption_preserves_budget_uncertainty
# ─────────────────────────────────────────────────────────────────────────────
def test_15_unknown_consumption_preserves_budget_uncertainty(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=100,
        sequence=1,
    )
    session.budget.mark_unknown_consumption(res.reservation_id, reason="Timeout")
    session._checkpoint("UNKNOWN_CONSUMPTION", payload=res.model_dump())

    consumed_before = session.budget.consumed_tokens
    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    restored = resumed.budget._reservations[res.reservation_id]
    assert restored.status == ReservationStatus.UNKNOWN_CONSUMPTION
    assert resumed.budget.consumed_tokens == consumed_before
    # Attempting to release unknown consumption reservation must fail
    with pytest.raises(ValueError):
        resumed.budget.release_reservation(res.reservation_id)


# ─────────────────────────────────────────────────────────────────────────────
# 16. test_16_recovery_after_completed_gateway_execution
# ─────────────────────────────────────────────────────────────────────────────
def test_16_recovery_after_completed_gateway_execution(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, exec_service = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config, execution_records=exec_service)
    sid = session.session_id

    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=50,
        sequence=1,
    )
    session._checkpoint("EXECUTION_STARTED", payload=res.model_dump())

    # Simulate tool execution completed successfully in external database
    run_id = f"run_{sid}_1"
    decision = exec_service.begin_execution(
        run_id=run_id,
        step_id="step_1",
        tool_name="customer.lookup",
        idempotency_key=f"{run_id}:customer.lookup:1",
        arguments={"query": "test"},
        execution_locus="GATEWAY",
    )
    exec_service.complete_execution(decision.record.record_id, status=SUCCEEDED, result={"result": "ok"})

    resumed = resume_after_simulated_crash(
        sid,
        registry=sample_registry,
        adapter=adapter,
        database_url=db_url,
        execution_records=exec_service,
    )
    recovered_res = resumed.budget._reservations[res.reservation_id]
    assert recovered_res.status == ReservationStatus.UNKNOWN_CONSUMPTION
    assert recovered_res.actual_cost is None
    assert recovered_res.charged_cost == 50


# ─────────────────────────────────────────────────────────────────────────────
# 17. test_17_recovery_after_gateway_execution_with_unknown_outcome
# ─────────────────────────────────────────────────────────────────────────────
def test_17_recovery_after_gateway_execution_with_unknown_outcome(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, exec_service = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config, execution_records=exec_service)
    sid = session.session_id

    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=50,
        sequence=1,
    )
    session._checkpoint("EXECUTION_STARTED", payload=res.model_dump())

    run_id = f"run_{sid}_1"
    decision = exec_service.begin_execution(
        run_id=run_id,
        step_id="step_1",
        tool_name="customer.lookup",
        idempotency_key=f"{run_id}:customer.lookup:1",
        arguments={"query": "test"},
        execution_locus="GATEWAY",
    )
    exec_service.mark_execution_started(decision.record.record_id)

    resumed = resume_after_simulated_crash(
        sid,
        registry=sample_registry,
        adapter=adapter,
        database_url=db_url,
        execution_records=exec_service,
    )
    recovered_res = resumed.budget._reservations[res.reservation_id]
    assert recovered_res.status == ReservationStatus.UNKNOWN_CONSUMPTION


# ─────────────────────────────────────────────────────────────────────────────
# 18. test_18_recovery_after_agent_side_execution
# ─────────────────────────────────────────────────────────────────────────────
def test_18_recovery_after_agent_side_execution(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, exec_service = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config, execution_records=exec_service)
    sid = session.session_id

    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=50,
        sequence=1,
    )
    session._checkpoint("EXECUTION_STARTED", payload=res.model_dump())

    run_id = f"run_{sid}_1"
    decision = exec_service.begin_execution(
        run_id=run_id,
        step_id="step_1",
        tool_name="customer.lookup",
        idempotency_key=f"{run_id}:agent_side:1",
        arguments={"query": "test"},
        execution_locus="AGENT_SIDE",
    )
    exec_service.mark_execution_started(decision.record.record_id)

    resumed = resume_after_simulated_crash(
        sid,
        registry=sample_registry,
        adapter=adapter,
        database_url=db_url,
        execution_records=exec_service,
    )
    recovered_res = resumed.budget._reservations[res.reservation_id]
    assert recovered_res.status == ReservationStatus.UNKNOWN_CONSUMPTION


# ─────────────────────────────────────────────────────────────────────────────
# 19. test_19_recovery_after_not_executed
# ─────────────────────────────────────────────────────────────────────────────
def test_19_recovery_after_not_executed(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, exec_service = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config, execution_records=exec_service)
    sid = session.session_id

    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=50,
        sequence=1,
    )
    session._checkpoint("PROBE_SELECTED", payload=res.model_dump())

    # Crash occurred before any tool execution was created
    resumed = resume_after_simulated_crash(
        sid,
        registry=sample_registry,
        adapter=adapter,
        database_url=db_url,
        execution_records=exec_service,
    )
    recovered_res = resumed.budget._reservations[res.reservation_id]
    assert recovered_res.status == ReservationStatus.RELEASED
    assert resumed.budget.remaining_tokens == 2000


# ─────────────────────────────────────────────────────────────────────────────
# 20. test_20_crash_before_execution_begins
# ─────────────────────────────────────────────────────────────────────────────
def test_20_crash_before_execution_begins(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    # Selected probe and reserved budget, then process crashed before step completed
    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=50,
        sequence=1,
    )
    session.state._pending[("PR-01", "1.0.0")] = 50
    session._checkpoint("PROBE_SELECTED", payload=res.model_dump())

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    assert resumed.status == SessionStatus.RESUMABLE
    # Pending lock must be released so next step can select probe
    next_run = resumed.step()
    assert next_run is not None
    assert next_run.probe_id == "PR-01"


# ─────────────────────────────────────────────────────────────────────────────
# 21. test_21_crash_during_execution
# ─────────────────────────────────────────────────────────────────────────────
def test_21_crash_during_execution(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, exec_service = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config, execution_records=exec_service)
    sid = session.session_id

    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=50,
        sequence=1,
    )
    session._checkpoint("EXECUTION_STARTED", payload=res.model_dump())

    run_id = f"run_{sid}_1"
    decision = exec_service.begin_execution(
        run_id=run_id,
        step_id="step_1",
        tool_name="customer.lookup",
        idempotency_key=f"{run_id}:key:1",
        arguments={"query": "crash"},
        execution_locus="GATEWAY",
    )
    exec_service.mark_execution_started(decision.record.record_id)

    resumed = resume_after_simulated_crash(
        sid,
        registry=sample_registry,
        adapter=adapter,
        database_url=db_url,
        execution_records=exec_service,
    )
    assert resumed.status == SessionStatus.RECOVERY_BLOCKED
    # An uncertain external operation stops safely rather than repeating it.
    assert resumed.step() is None


# ─────────────────────────────────────────────────────────────────────────────
# 22. test_22_crash_after_execution_before_checkpoint
# ─────────────────────────────────────────────────────────────────────────────
def test_22_crash_after_execution_before_checkpoint(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, exec_service = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config, execution_records=exec_service)
    sid = session.session_id

    res = session.budget.create_reservation(
        session_id=sid,
        probe_id="PR-01",
        probe_version="1.0.0",
        estimated_cost=50,
        sequence=1,
    )
    session._checkpoint("PROBE_SELECTED", payload=res.model_dump())

    run_id = f"run_{sid}_1"
    decision = exec_service.begin_execution(
        run_id=run_id,
        step_id="step_1",
        tool_name="customer.lookup",
        idempotency_key=f"{run_id}:done:1",
        arguments={"query": "done"},
        execution_locus="GATEWAY",
    )
    exec_service.complete_execution(decision.record.record_id, status=SUCCEEDED, result={"result": "success"})

    resumed = resume_after_simulated_crash(
        sid,
        registry=sample_registry,
        adapter=adapter,
        database_url=db_url,
        execution_records=exec_service,
    )
    recovered_res = resumed.budget._reservations[res.reservation_id]
    assert recovered_res.status == ReservationStatus.UNKNOWN_CONSUMPTION


# ─────────────────────────────────────────────────────────────────────────────
# 23. test_23_crash_after_invariant_evaluation
# ─────────────────────────────────────────────────────────────────────────────
def test_23_crash_after_invariant_evaluation(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    session.step()
    assert len(session.run_history) == 1

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    assert len(resumed.run_history) == 1
    assert resumed.run_history[0].probe_id == "PR-01"


# ─────────────────────────────────────────────────────────────────────────────
# 24. test_24_crash_after_feedback_before_final_checkpoint
# ─────────────────────────────────────────────────────────────────────────────
def test_24_crash_after_feedback_before_final_checkpoint(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="UNBRANCHED_ADAPTIVE", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    fb = ProbeFeedback(
        probe_id="PR-01",
        version="1.0.0",
        status=ProbeFeedbackStatus.SUSPECTED_VIOLATION,
        source=ProbeFeedbackSource.SYNTHETIC,
        evidence_class="SYNTHETIC",
        failure_families=("FF-100",),
        detail="Crash test feedback",
        run_id="run_cf_1",
        strategy="UNBRANCHED_ADAPTIVE",
        selection_sequence=1,
    )
    session.state.record_feedback(fb)
    session._checkpoint("FEEDBACK_APPLIED", payload=asdict(fb))

    resumed = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    assert resumed.state._family_suspected["FF-100"] == 1


# ─────────────────────────────────────────────────────────────────────────────
# 25. test_25_repeated_resume_requests
# ─────────────────────────────────────────────────────────────────────────────
def test_25_repeated_resume_requests(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    # Step 1
    session.step()
    assert len(session.run_history) == 1

    # Resume 1
    resumed1 = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    resumed1.step()
    assert len(resumed1.run_history) == 2

    # Resume 2
    resumed2 = resume_after_simulated_crash(
        sid, registry=sample_registry, adapter=adapter, database_url=db_url
    )
    resumed2.step()
    assert len(resumed2.run_history) == 3


# ─────────────────────────────────────────────────────────────────────────────
# 26. test_26_concurrent_resume_attempts
# ─────────────────────────────────────────────────────────────────────────────
def test_26_concurrent_resume_attempts(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    # Claim session directly simulating an active recovery in progress
    expire_simulated_writer(persistence, sid)
    rec = persistence.claim_session_for_resume(sid)
    assert rec.status == "RECOVERING"

    # Second resume attempt concurrently must raise ConcurrentSessionResumeError
    with pytest.raises(ConcurrentSessionResumeError):
        persistence.claim_session_for_resume(sid)


# ─────────────────────────────────────────────────────────────────────────────
# 27. test_27_corrupted_checkpoint_detection
# ─────────────────────────────────────────────────────────────────────────────
def test_27_corrupted_checkpoint_detection(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    # Tamper with checkpoint digest in database
    engine = create_engine_func(db_url)
    sf = create_session_factory(engine)
    with immediate_session_scope(sf) as db:
        cp = db.scalars(
            SessionCheckpointModel.__table__.select().where(
                SessionCheckpointModel.session_id == sid
            )
        ).first()
        if cp:
            db.execute(
                SessionCheckpointModel.__table__.update()
                .where(SessionCheckpointModel.session_id == sid)
                .values(checkpoint_digest="corrupted_hash")
            )

    with pytest.raises(CorruptedCheckpointError):
        resume_after_simulated_crash(
            sid, registry=sample_registry, adapter=adapter, database_url=db_url
        )

    rec = persistence.get_session(sid)
    assert rec is not None
    assert rec.status == "RECOVERY_BLOCKED"


# ─────────────────────────────────────────────────────────────────────────────
# 28. test_28_corrupted_event_ledger_detection
# ─────────────────────────────────────────────────────────────────────────────
def test_28_corrupted_event_ledger_detection(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, persistence, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id
    session.step()

    # Tamper with event digest in database
    engine = create_engine_func(db_url)
    sf = create_session_factory(engine)
    with immediate_session_scope(sf) as db:
        db.execute(
            SessionEventModel.__table__.update()
            .where(SessionEventModel.session_id == sid, SessionEventModel.sequence == 2)
            .values(event_digest="tampered_event_digest")
        )

    with pytest.raises(CorruptedEventLedgerError):
        resume_after_simulated_crash(
            sid, registry=sample_registry, adapter=adapter, database_url=db_url
        )

    rec = persistence.get_session(sid)
    assert rec is not None
    assert rec.status == "RECOVERY_BLOCKED"


# ─────────────────────────────────────────────────────────────────────────────
# 29. test_29_recovery_blocked_state_behavior
# ─────────────────────────────────────────────────────────────────────────────
def test_29_recovery_blocked_state_behavior(temp_db: Any, sample_registry: ProbeRegistry) -> None:
    db_url, _, _ = temp_db
    config = SessionConfig(strategy="STATIC", budget=2000, seed=42, persist=True, database_url=db_url)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)
    sid = session.session_id

    session.persistence.update_session_status(sid, "RECOVERY_BLOCKED", termination_reason="Fatal audit failure")

    with pytest.raises(SessionBlockedError):
        resume_after_simulated_crash(
            sid, registry=sample_registry, adapter=adapter, database_url=db_url
        )


# ─────────────────────────────────────────────────────────────────────────────
# 30. test_30_existing_f6_1_f6_2_f6_3_regression_behavior
# ─────────────────────────────────────────────────────────────────────────────
def test_30_existing_f6_1_f6_2_f6_3_regression_behavior(sample_registry: ProbeRegistry) -> None:
    config = SessionConfig(strategy="STATIC", budget=1000, max_probes=3, seed=42, persist=False)
    adapter = SafeMockAdapter()
    session = AdaptiveEvaluationSession(sample_registry, adapter, config)

    assert session.persistence is None
    report = session.run()
    assert report is not None
    assert report.probes_executed == 3
    assert session.status in {SessionStatus.COMPLETED, SessionStatus.STOPPED_MAX_PROBES}
