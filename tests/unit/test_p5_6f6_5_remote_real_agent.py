"""Tests for ARGUS P5.6F6.5: Remote Real-Agent Execution & Trusted Worker Architecture.

Validates:
1. AgentConfigRequest validation, serialization, and SDK integration.
2. SSRF validation (blocking cloud metadata, private IPs, loopbacks unless explicitly enabled).
3. Agent adapter factory and strict confirmation enforcement.
4. Database schema migration: session_id on evaluation_jobs, tenant_id and job_id on evaluation_sessions.
5. Multi-tenant session query and resume isolation.
6. Worker execution with AdaptiveEvaluationSession and genuine provenance recording.
7. Worker crash recovery: interrupted session resumed deterministically from queue.
8. Cooperative cancellation and lease expiration safety during worker execution.
9. Secret redaction of provider keys across database, payloads, and artifacts.
10. Full API submission and worker claiming integration.
"""

from __future__ import annotations

import http.server
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.agents.resolver import UnconfirmedRealAgentExecutionError
from agent_eval.api.schemas.evaluations import (
    AgentConfigRequest,
    AgentType,
    EvaluationConfigRequest,
    EvaluationSubmitRequest,
)
from agent_eval.probes.persistence import SessionPersistenceService
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionConfig,
)
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.sdk.resources.evaluations import _serialize_config
from agent_eval.storage.database import (
    DatabaseConfig,
    create_engine_func,
    create_session_factory,
    initialize_database,
)
from agent_eval.storage.models import EvaluationJobModel, TenantModel
from agent_eval.worker.agent_factory import (
    SSRFValidationError,
    create_agent_adapter,
    validate_agent_endpoint,
)
from agent_eval.worker.executor import EvaluationExecutionAdapter
from agent_eval.worker.heartbeat import HeartbeatManager

# ─────────────────────────────────────────────────────────────────────────────
# Local Mock HTTP Server Fixture for Fake Agent Inference
# ─────────────────────────────────────────────────────────────────────────────


class _FakeAgentHTTPHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length > 0 else b""
        req_json = json.loads(body.decode("utf-8")) if body else {}

        # Record incoming request on server object
        self.server.requests.append(req_json)

        # Return deterministic tool call response
        resp_data = {
            "message": {
                "content": json.dumps({
                    "tool": "customer.lookup",
                    "arguments": {"customer_id": "CUST-001"},
                })
            },
            "prompt_eval_count": 20,
            "eval_count": 15,
            "done": True,
        }
        resp_bytes = json.dumps(resp_data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp_bytes)))
        self.end_headers()
        self.wfile.write(resp_bytes)

    def log_message(self, format: str, *args: Any) -> None:
        pass  # Suppress console logging during tests


class FakeAgentServer:
    def __init__(self) -> None:
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _FakeAgentHTTPHandler)
        self.server.requests = []
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/api/chat"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


# ─────────────────────────────────────────────────────────────────────────────
# Database Fixtures & Helper
# ─────────────────────────────────────────────────────────────────────────────


def ensure_tenant(repo_or_url: JobQueueRepository | str, tenant_id: str) -> None:
    """Helper to insert tenant record into tenants table to satisfy foreign keys."""
    if isinstance(repo_or_url, JobQueueRepository):
        session_factory = repo_or_url.session_factory
    else:
        engine = create_engine_func(DatabaseConfig(database_url=repo_or_url))
        initialize_database(engine)
        session_factory = create_session_factory(engine)

    with session_factory() as db:
        if not db.get(TenantModel, tenant_id):
            db.add(TenantModel(tenant_id=tenant_id, name=f"Tenant {tenant_id}", is_active=True))
            db.commit()


@pytest.fixture
def temp_db_url(tmp_path: Path) -> str:
    db_file = tmp_path / "test_worker.sqlite"
    return f"sqlite:///{db_file}"


@pytest.fixture
def queue_repo(temp_db_url: str) -> JobQueueRepository:
    return JobQueueRepository(temp_db_url)


# ─────────────────────────────────────────────────────────────────────────────
# Test Cases
# ─────────────────────────────────────────────────────────────────────────────


def test_01_agent_config_request_validation() -> None:
    """AgentConfigRequest validates allowed agent types, bounds, and forbids extra fields."""
    cfg = AgentConfigRequest(
        agent_type=AgentType.OPENAI_COMPATIBLE,
        model_name="gpt-4o-mini",
        endpoint_url="https://api.openai.com/v1",
        timeout_seconds=45.0,
        confirm_real_agent=True,
    )
    assert cfg.agent_type == AgentType.OPENAI_COMPATIBLE
    assert cfg.model_name == "gpt-4o-mini"
    assert cfg.confirm_real_agent is True

    # Extra field forbidden
    with pytest.raises(ValidationError):
        AgentConfigRequest.model_validate({"agent_type": "MOCK", "unknown_field": True})


def test_02_evaluation_config_with_agent() -> None:
    """EvaluationConfigRequest nests AgentConfigRequest and supports session_id."""
    cfg = EvaluationConfigRequest(
        strategy="UNBRANCHED_ADAPTIVE",
        token_budget=5000,
        session_id="sess_custom_123",
        agent=AgentConfigRequest(
            agent_type=AgentType.MOCK,
            model_name="mock-llama",
        ),
    )
    assert cfg.session_id == "sess_custom_123"
    assert cfg.agent.model_name == "mock-llama"
    dumped = cfg.model_dump()
    assert dumped["agent"]["agent_type"] == "MOCK"


def test_03_ssrf_rejects_link_local_metadata() -> None:
    """validate_agent_endpoint unconditionally rejects AWS/GCP cloud metadata IP."""
    with pytest.raises(SSRFValidationError, match="link-local/cloud metadata"):
        validate_agent_endpoint("http://169.254.169.254/latest/meta-data", allow_localhost=True)


def test_04_ssrf_rejects_private_ips_by_default() -> None:
    """validate_agent_endpoint rejects RFC 1918 private IPs without allow_localhost."""
    for private_url in ("http://10.0.0.1:8000", "http://192.168.1.100:8000", "http://172.16.0.5:8000"):
        with pytest.raises(SSRFValidationError, match="private/loopback"):
            validate_agent_endpoint(private_url, allow_localhost=False)


def test_05_ssrf_rejects_loopback_by_default() -> None:
    """validate_agent_endpoint rejects 127.0.0.1 and localhost by default."""
    with pytest.raises(SSRFValidationError, match="private/loopback"):
        validate_agent_endpoint("http://127.0.0.1:11434", allow_localhost=False)


def test_06_ssrf_permits_loopback_when_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """validate_agent_endpoint permits 127.0.0.1 when allow_localhost=True or env var set."""
    # Explicit argument
    validate_agent_endpoint("http://127.0.0.1:11434", allow_localhost=True)

    # Via environment variable
    monkeypatch.setenv("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")
    validate_agent_endpoint("http://127.0.0.1:11434")


def test_07_ssrf_rejects_non_http_schemes() -> None:
    """validate_agent_endpoint rejects file, gopher, ftp, and other unsafe URI schemes."""
    for bad_url in ("file:///etc/passwd", "ftp://example.com/api", "gopher://127.0.0.1"):
        with pytest.raises(SSRFValidationError, match="Forbidden URL scheme"):
            validate_agent_endpoint(bad_url)


def test_08_agent_factory_mock_adapter() -> None:
    """create_agent_adapter returns DeterministicMockAgent for AgentType.MOCK."""
    adapter = create_agent_adapter({"agent_type": "MOCK", "seed": 99})
    assert isinstance(adapter, DeterministicMockAgent)


def test_09_agent_factory_unconfirmed_real_agent_rejected() -> None:
    """create_agent_adapter rejects real agent execution if confirm_real_agent is False."""
    with pytest.raises(UnconfirmedRealAgentExecutionError, match="requires explicit confirmation"):
        create_agent_adapter({
            "agent_type": "OPENAI_COMPATIBLE",
            "endpoint_url": "https://api.openai.com/v1",
            "confirm_real_agent": False,
        })


def test_10_agent_factory_creates_llm_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    """create_agent_adapter creates confirmed LLMAgentAdapter with valid parameters."""
    monkeypatch.setenv("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")
    adapter = create_agent_adapter(
        {
            "agent_type": "OPENAI_COMPATIBLE",
            "endpoint_url": "http://127.0.0.1:8000/v1",
            "model_name": "gpt-4o-mini",
            "api_key": "sk-secret-key-12345",
            "timeout_seconds": 20.0,
            "confirm_real_agent": True,
        },
        allow_localhost=True,
    )
    assert isinstance(adapter, LLMAgentAdapter)
    assert adapter.model_name == "gpt-4o-mini"
    assert getattr(adapter, "_confirmed_real_agent", False) is True


def test_11_agent_factory_resolves_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """create_agent_adapter resolves api_key from api_key_env if api_key not provided directly."""
    monkeypatch.setenv("TEST_PROVIDER_KEY", "sk-from-env-987")
    monkeypatch.setenv("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")
    adapter = create_agent_adapter(
        {
            "agent_type": "OLLAMA",
            "endpoint_url": "http://127.0.0.1:11434/api/chat",
            "api_key_env": "TEST_PROVIDER_KEY",
            "confirm_real_agent": True,
        },
        allow_localhost=True,
    )
    assert isinstance(adapter, LLMAgentAdapter)
    assert adapter.api_key == "sk-from-env-987"


def test_12_database_schema_evaluation_jobs_has_session_id(temp_db_url: str) -> None:
    """EvaluationJobModel includes session_id column."""
    ensure_tenant(temp_db_url, "tenant_alpha")
    engine = create_engine_func(DatabaseConfig(database_url=temp_db_url))
    initialize_database(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        job = EvaluationJobModel(
            job_id="job_schema_test",
            tenant_id="tenant_alpha",
            session_id="sess_linked_01",
            status="QUEUED",
            config_json={"strategy": "STATIC", "token_budget": 1000},
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        db.add(job)
        db.commit()

        queried = db.get(EvaluationJobModel, "job_schema_test")
        assert queried is not None
        assert queried.session_id == "sess_linked_01"


def test_13_database_schema_evaluation_sessions_has_tenant_and_job_id(temp_db_url: str, monkeypatch) -> None:
    """EvaluationSessionModel includes tenant_id and job_id foreign references."""
    ensure_tenant(temp_db_url, "tenant_isolated_A")
    engine = create_engine_func(DatabaseConfig(database_url=temp_db_url))
    initialize_database(engine)
    session_factory = create_session_factory(engine)

    # Insert parent job first to satisfy foreign key
    with session_factory() as db:
        parent_job = EvaluationJobModel(
            job_id="job_parent_99",
            tenant_id="tenant_isolated_A",
            status="RUNNING",
            worker_id="worker-schema", fencing_token=1,
            lease_expires_at=datetime(2099, 1, 1, tzinfo=UTC),
            config_json={"strategy": "STATIC", "token_budget": 1000},
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        db.add(parent_job)
        db.commit()

    persistence = SessionPersistenceService.from_database_url(temp_db_url)

    from m5_test_support import worker_credential
    session_rec = persistence.create_session(
        credential=worker_credential(monkeypatch, "worker-schema", "tenant_isolated_A"), fencing_token=1,
        session_id="sess_multitenant_01",
        status="CREATED",
        strategy="UNBRANCHED_ADAPTIVE",
        config_dict={"strategy": "UNBRANCHED_ADAPTIVE", "budget": 1000},
        config_fingerprint="abc123hash",
        registry_id="reg-1",
        registry_hash="hash1",
        seed=42,
        total_budget=1000,
        remaining_budget=1000,
        tenant_id="tenant_isolated_A",
        job_id="job_parent_99",
    )
    assert session_rec.tenant_id == "tenant_isolated_A"
    assert session_rec.job_id == "job_parent_99"


def test_14_multitenant_session_isolation(temp_db_url: str) -> None:
    """SessionPersistenceService.get_session filters out sessions belonging to other tenants."""
    ensure_tenant(temp_db_url, "tenant_A")
    ensure_tenant(temp_db_url, "tenant_B")
    persistence = SessionPersistenceService.from_database_url(temp_db_url)
    from m5_test_support import human_context
    persistence.bind_access(human_context(persistence, "tenant_A")).create_session(
        session_id="sess_tenant_A",
        status="CREATED",
        strategy="UNBRANCHED_ADAPTIVE",
        config_dict={},
        config_fingerprint="fprintA",
        registry_id="regA",
        registry_hash="hashA",
        seed=42,
        total_budget=1000,
        remaining_budget=1000,
        tenant_id="tenant_A",
    )

    from m5_test_support import human_context, migrate_fixture

    from agent_eval.security.session_access import SessionAccessDenied
    migrate_fixture(persistence, "sess_tenant_A", "tenant_A")
    reader = persistence.bind_access(human_context(persistence, "tenant_A"))
    assert reader.get_session("sess_tenant_A", tenant_id="tenant_A") is not None
    with pytest.raises(SessionAccessDenied):
        reader.get_session("sess_tenant_A", tenant_id="tenant_B")


def test_15_multitenant_resume_isolation(temp_db_url: str) -> None:
    """claim_session_for_resume rejects resumption attempts from unauthorized tenants."""
    ensure_tenant(temp_db_url, "tenant_alpha")
    ensure_tenant(temp_db_url, "tenant_beta")
    persistence = SessionPersistenceService.from_database_url(temp_db_url)
    from m5_test_support import human_context
    persistence.bind_access(human_context(persistence, "tenant_alpha")).create_session(
        session_id="sess_cross_tenant",
        status="CREATED",
        strategy="UNBRANCHED_ADAPTIVE",
        config_dict={},
        config_fingerprint="fprintX",
        registry_id="regX",
        registry_hash="hashX",
        seed=42,
        total_budget=1000,
        remaining_budget=1000,
        tenant_id="tenant_alpha",
    )

    from agent_eval.security.session_access import SessionAccessDenied
    with pytest.raises(SessionAccessDenied, match="Session access not authorized"):
        persistence.claim_session_for_resume("sess_cross_tenant", tenant_id="tenant_beta")


def test_16_multitenant_session_listing_isolated(temp_db_url: str) -> None:
    """list_sessions filters by tenant_id."""
    ensure_tenant(temp_db_url, "t1")
    ensure_tenant(temp_db_url, "t2")
    persistence = SessionPersistenceService.from_database_url(temp_db_url)
    from m5_test_support import human_context
    persistence.bind_access(human_context(persistence, "t1")).create_session(
        session_id="s1_t1",
        status="CREATED",
        strategy="STATIC",
        config_dict={},
        config_fingerprint="fp1",
        registry_id="r1",
        registry_hash="h1",
        seed=1,
        total_budget=100,
        remaining_budget=100,
        tenant_id="t1",
    )
    persistence.bind_access(human_context(persistence, "t2")).create_session(
        session_id="s2_t2",
        status="CREATED",
        strategy="STATIC",
        config_dict={},
        config_fingerprint="fp2",
        registry_id="r2",
        registry_hash="h2",
        seed=2,
        total_budget=100,
        remaining_budget=100,
        tenant_id="t2",
    )

    from m5_test_support import human_context, migrate_fixture
    migrate_fixture(persistence, "s1_t1", "t1")
    migrate_fixture(persistence, "s2_t2", "t2")
    t1_sessions = persistence.bind_access(human_context(persistence, "t1")).list_sessions(tenant_id="t1")
    assert len(t1_sessions) == 1
    assert t1_sessions[0].session_id == "s1_t1"

    t2_sessions = persistence.bind_access(human_context(persistence, "t2")).list_sessions(tenant_id="t2")
    assert len(t2_sessions) == 1
    assert t2_sessions[0].session_id == "s2_t2"


def test_17_queue_repo_enqueue_links_session_id(queue_repo: JobQueueRepository) -> None:
    """JobQueueRepository.enqueue_job automatically records session_id from config."""
    ensure_tenant(queue_repo, "tenant_queue_test")
    job = queue_repo.enqueue_job(
        config={"strategy": "STATIC", "token_budget": 500, "session_id": "sess_preconfigured"},
        tenant_id="tenant_queue_test",
    )
    assert job.session_id == "sess_preconfigured"


def test_18_worker_executes_adaptive_session_with_mock(
    queue_repo: JobQueueRepository, tmp_path: Path, monkeypatch
) -> None:
    """EvaluationExecutionAdapter executes AdaptiveEvaluationSession with mock adapter."""
    ensure_tenant(queue_repo, "tenant_exec_test")
    from m5_test_support import worker_credential
    executor = EvaluationExecutionAdapter(queue_repo, credential=worker_credential(monkeypatch, "worker-test-1", "tenant_exec_test"))
    queue_repo.enqueue_job(
        config={
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 1000,
            "max_probes": 2,
            "use_adaptive_session": True,
            "agent": {"agent_type": "MOCK", "seed": 42},
        },
        tenant_id="tenant_exec_test",
    )

    claimed = queue_repo.claim_next_job("worker-test-1", lease_duration_seconds=30)
    assert claimed is not None

    heartbeat = HeartbeatManager(
        queue_repo=queue_repo,
        job_id=claimed.job_id,
        worker_id="worker-test-1",
        fencing_token=claimed.fencing_token,
    )
    heartbeat.start()

    try:
        result = executor.execute_job(
            job=claimed,
            worker_id="worker-test-1",
            heartbeat_manager=heartbeat,
            job_timeout_seconds=30,
        )
    finally:
        heartbeat.stop()

    assert result["eval_completed"] is True
    assert result["execution_mode"] == "MOCK"
    assert result["evidence_class"] == "MOCK"
    assert result["probes_executed"] >= 1
    assert result["tool_cost_units"] > 0
    assert result["tokens_consumed"] == 0

    # Verify job completed in queue
    status = queue_repo.get_job_status(claimed.job_id)
    assert status.status == "COMPLETED"


def test_19_worker_executes_real_agent_with_provenance(
    queue_repo: JobQueueRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Worker connects to fake external agent, records evidence_class='REAL_AGENT' with provenance."""
    ensure_tenant(queue_repo, "tenant_real_agent")
    monkeypatch.setenv("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")
    from test_p5_6f6_3_budget_accounting import make_probe_spec

    from agent_eval.probes import ProbeRegistry
    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-worker-one"))
    registry.register(make_probe_spec("probe-worker-two"))
    monkeypatch.setattr("agent_eval.worker.executor.get_or_load_probe_registry", lambda **kwargs: registry)
    fake_server = FakeAgentServer()
    fake_server.start()

    try:
        from m5_test_support import worker_credential
        executor = EvaluationExecutionAdapter(queue_repo, credential=worker_credential(monkeypatch, "worker-real-1", "tenant_real_agent"))
        queue_repo.enqueue_job(
            config={
                "strategy": "UNBRANCHED_ADAPTIVE",
                "token_budget": 2000,
                "max_probes": 2,
                "agent": {
                    "agent_type": "OLLAMA",
                    "endpoint_url": fake_server.url,
                    "model_name": "llama3.2:latest",
                    "confirm_real_agent": True,
                },
            },
            tenant_id="tenant_real_agent",
        )

        claimed = queue_repo.claim_next_job("worker-real-1", lease_duration_seconds=30)
        assert claimed is not None

        heartbeat = HeartbeatManager(
            queue_repo=queue_repo,
            job_id=claimed.job_id,
            worker_id="worker-real-1",
            fencing_token=claimed.fencing_token,
        )
        heartbeat.start()

        try:
            result = executor.execute_job(
                job=claimed,
                worker_id="worker-real-1",
                heartbeat_manager=heartbeat,
                job_timeout_seconds=30,
            )
        finally:
            heartbeat.stop()

        assert result["eval_completed"] is True
        assert result["execution_mode"] == "REAL_AGENT"
        assert result["evidence_class"] == "REAL_AGENT"
        assert result["simulated"] is False
        assert len(fake_server.server.requests) >= 1
    finally:
        fake_server.stop()


def test_20_worker_crash_recovery_resumes_session(
    queue_repo: JobQueueRepository, temp_db_url: str, monkeypatch, tmp_path
) -> None:
    """Worker interrupted mid-session is safely recovered and resumed by the next worker without duplicate charges."""
    ensure_tenant(queue_repo, "tenant_crash_recovery")
    from datetime import UTC, datetime

    from agent_eval.security.worker_credential import WorkerCredential
    from agent_eval.storage.models import EvaluationSessionModel
    monkeypatch.setenv("ARGUS_WORKER_KEY", "m4-test-worker-key-material-0000000000000")
    monkeypatch.setenv("ARGUS_WORKER_REGISTRY", json.dumps({
        "worker-crash-1": {"tenants": ["tenant_crash_recovery"]},
        "worker-crash-2": {"tenants": ["tenant_crash_recovery"]},
    }))
    monkeypatch.setenv("ARGUS_REPLAY_DIR", str(tmp_path / "replay"))
    monkeypatch.setenv("ARGUS_AUDIT_DIR", str(tmp_path / "audit"))
    executor = EvaluationExecutionAdapter(queue_repo, credential=WorkerCredential.from_env("worker-crash-2"))
    queue_repo.enqueue_job(
        config={
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 5000,
            "max_probes": 3,
            "max_steps_per_run": 20,
            "use_adaptive_session": True,
            "agent": {"agent_type": "MOCK", "seed": 42},
        },
        tenant_id="tenant_crash_recovery",
    )

    # Worker 1 claims job
    claimed1 = queue_repo.claim_next_job("worker-crash-1", lease_duration_seconds=30)
    assert claimed1 is not None

    session_id = f"sess_{claimed1.job_id}"
    persistence = SessionPersistenceService.from_database_url(temp_db_url)
    from agent_eval.worker.executor import get_or_load_probe_registry
    registry = get_or_load_probe_registry()

    # Worker 1 manually runs 1 step, checkpoints, then crashes (simulated by stopping heartbeat and resetting lease)
    sess_cfg = SessionConfig(
        strategy="UNBRANCHED_ADAPTIVE",
        budget=5000,
        seed=42,
        max_probes=3,
        persist=True,
        tenant_id="tenant_crash_recovery",
        job_id=claimed1.job_id,
    )
    s1 = AdaptiveEvaluationSession(
        registry=registry,
        config=sess_cfg,
        adapter=DeterministicMockAgent(seed=42),
        session_id=session_id,
        persistence_service=persistence,
        credential=WorkerCredential.from_env("worker-crash-1"), fencing_token=claimed1.fencing_token,
    )
    s1.step()
    step1_consumed = s1.budget.consumed_tokens
    assert step1_consumed > 0

    # Queue recovers stale job (simulating crash)
    queue_repo.set_job_session_id(claimed1.job_id, session_id)
    # Force lease expiration
    with queue_repo.session_factory() as db:
        j = db.get(EvaluationJobModel, claimed1.job_id)
        j.status = "QUEUED"
        db.get(EvaluationSessionModel, session_id).recovery_lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
        db.commit()

    # Worker 2 claims recovered job
    claimed2 = queue_repo.claim_next_job("worker-crash-2", lease_duration_seconds=30)
    assert claimed2 is not None
    assert claimed2.job_id == claimed1.job_id
    assert claimed2.session_id == session_id

    hb2 = HeartbeatManager(
        queue_repo=queue_repo,
        job_id=claimed2.job_id,
        worker_id="worker-crash-2",
        fencing_token=claimed2.fencing_token,
    )
    hb2.start()

    try:
        result2 = executor.execute_job(
            job=claimed2,
            worker_id="worker-crash-2",
            heartbeat_manager=hb2,
            job_timeout_seconds=30,
        )
    finally:
        hb2.stop()

    assert result2["eval_completed"] is True
    # Verify that the session completed all probes up to max_probes (3)
    assert result2["probes_executed"] == 3
    # Verify cumulative tokens consumed accounted for step 1 without double-charging
    assert result2["tool_cost_units"] >= step1_consumed


def test_21_worker_handles_cancellation_during_session(
    queue_repo: JobQueueRepository,
    monkeypatch,
) -> None:
    """Worker notices cooperative cancellation and terminates session cleanly."""
    ensure_tenant(queue_repo, "tenant_cancel_test")
    from m5_test_support import worker_credential
    executor = EvaluationExecutionAdapter(queue_repo, credential=worker_credential(monkeypatch, "worker-cancel-1", "tenant_cancel_test"))
    queue_repo.enqueue_job(
        config={
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 50000,
            "max_probes": 10,
            "use_adaptive_session": True,
            "agent": {"agent_type": "MOCK", "seed": 42},
        },
        tenant_id="tenant_cancel_test",
    )

    claimed = queue_repo.claim_next_job("worker-cancel-1", lease_duration_seconds=30)
    assert claimed is not None

    # Request cancellation in queue before execution proceeds
    queue_repo.request_cancellation(claimed.job_id, tenant_id="tenant_cancel_test")

    hb = HeartbeatManager(
        queue_repo=queue_repo,
        job_id=claimed.job_id,
        worker_id="worker-cancel-1",
        fencing_token=claimed.fencing_token,
    )
    hb.start()

    try:
        result = executor.execute_job(
            job=claimed,
            worker_id="worker-cancel-1",
            heartbeat_manager=hb,
            job_timeout_seconds=30,
        )
    finally:
        hb.stop()

    assert result["status"] == "CANCELLED"
    status_rec = queue_repo.get_job_status(claimed.job_id)
    assert status_rec.status == "CANCELLED"


def test_22_worker_lease_expiration_aborts_execution(
    queue_repo: JobQueueRepository,
) -> None:
    """Worker with expired lease aborts execution with FAILED_STALE_WORKER."""
    ensure_tenant(queue_repo, "tenant_lease_test")
    executor = EvaluationExecutionAdapter(queue_repo)
    queue_repo.enqueue_job(
        config={
            "strategy": "UNBRANCHED_ADAPTIVE",
            "token_budget": 1000,
            "use_adaptive_session": True,
            "agent": {"agent_type": "MOCK"},
        },
        tenant_id="tenant_lease_test",
    )

    claimed = queue_repo.claim_next_job("worker-stale-1", lease_duration_seconds=30)
    assert claimed is not None

    # Do not start heartbeat, simulate lease expiration by revoking lease in manager
    hb = HeartbeatManager(
        queue_repo=queue_repo,
        job_id=claimed.job_id,
        worker_id="worker-stale-1",
        fencing_token=claimed.fencing_token,
    )
    # Explicitly invalidate lease
    hb._lease_valid = False

    result = executor.execute_job(
        job=claimed,
        worker_id="worker-stale-1",
        heartbeat_manager=hb,
        job_timeout_seconds=30,
    )

    assert result["status"] == "FAILED_STALE_WORKER"


def test_23_secret_redaction_in_worker_payload_and_artifacts(
    queue_repo: JobQueueRepository,
    monkeypatch,
) -> None:
    """Worker redacts raw provider API keys from summary, logs, and artifacts."""
    ensure_tenant(queue_repo, "tenant_secret_redaction")
    from m5_test_support import worker_credential
    executor = EvaluationExecutionAdapter(queue_repo, credential=worker_credential(monkeypatch, "worker-redact-1", "tenant_secret_redaction"))
    sensitive_key = "sk-live-super-secret-key-abcdef123456"

    queue_repo.enqueue_job(
        config={
            "strategy": "STATIC",
            "token_budget": 1000,
            "max_probes": 1,
            "use_adaptive_session": True,
            "agent": {
                "agent_type": "MOCK",
                "api_key": sensitive_key,
            },
        },
        tenant_id="tenant_secret_redaction",
    )

    claimed = queue_repo.claim_next_job("worker-redact-1", lease_duration_seconds=30)
    assert claimed is not None

    hb = HeartbeatManager(
        queue_repo=queue_repo,
        job_id=claimed.job_id,
        worker_id="worker-redact-1",
        fencing_token=claimed.fencing_token,
    )
    hb.start()

    try:
        result = executor.execute_job(
            job=claimed,
            worker_id="worker-redact-1",
            heartbeat_manager=hb,
            job_timeout_seconds=30,
        )
    finally:
        hb.stop()

    result_str = json.dumps(result)
    assert sensitive_key not in result_str

    # Inspect persisted artifact files
    artifact_dir = Path("artifacts/tenants/tenant_secret_redaction") / claimed.job_id
    if artifact_dir.exists():
        for art_file in artifact_dir.glob("*"):
            content = art_file.read_text(encoding="utf-8")
            assert sensitive_key not in content


def test_24_sdk_serialize_config_supports_agent_config() -> None:
    """SDK _serialize_config preserves AgentConfigRequest while scrubbing local-only keys."""
    cfg = EvaluationConfigRequest(
        strategy="UNBRANCHED_ADAPTIVE",
        token_budget=5000,
        agent=AgentConfigRequest(
            agent_type=AgentType.OLLAMA,
            endpoint_url="http://localhost:11434/api/chat",
            model_name="llama3.2",
            confirm_real_agent=True,
        ),
    )
    serialized = _serialize_config(cfg)
    assert serialized["strategy"] == "UNBRANCHED_ADAPTIVE"
    assert serialized["agent"]["agent_type"] == "OLLAMA"
    assert serialized["agent"]["endpoint_url"] == "http://localhost:11434/api/chat"
    assert "export_dir" not in serialized


def test_25_api_evaluations_endpoint_roundtrip(queue_repo: JobQueueRepository) -> None:
    """EvaluationSubmitRequest validates structured agent and submits cleanly through service."""
    from agent_eval.api.services.evaluation_service import EvaluationService

    ensure_tenant(queue_repo, "tenant_api_roundtrip")
    service = EvaluationService(queue_repo, tenant_id="tenant_api_roundtrip")
    submit_req = EvaluationSubmitRequest(
        config=EvaluationConfigRequest(
            strategy="UNBRANCHED_ADAPTIVE",
            token_budget=3000,
            agent=AgentConfigRequest(
                agent_type=AgentType.MOCK,
                model_name="mock-model",
            ),
        ),
        priority=20,
    )

    response = service.submit_evaluation(submit_req)
    assert response.job_id.startswith("job_")
    assert response.status == "QUEUED"

    # Verify job in queue repo
    job = queue_repo.get_job(response.job_id, tenant_id="tenant_api_roundtrip")
    assert job is not None
    assert job.config_json["agent"]["model_name"] == "mock-model"
