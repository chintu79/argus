"""Integration tests for ARGUS P5.5 Remote Python SDK.

Verifies:
1. End-to-end sync SDK submission -> queue -> background worker execution -> SDK wait -> results, evidence, and artifact download.
2. End-to-end async SDK equivalent using AsyncArgusClient.
3. Cooperative cancellation flow via SDK.
4. Tenant isolation and IDOR defense through the SDK (foreign tenant gets NotFoundError).
5. RBAC enforcement through the SDK (Developer denied credential management with PermissionDeniedError).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from agent_eval.api.app import create_app
from agent_eval.api.config import APISettings
from agent_eval.api.rate_limiting import default_rate_limiter
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.sdk import (
    ArgusClient,
    ArtifactDownloadError,
    AsyncArgusClient,
    EvaluationCancelledError,
    EvaluationConfig,
    IdempotencyConflictError,
    IncompleteEvaluationError,
    NotFoundError,
    PermissionDeniedError,
)
from agent_eval.security.auth import Role, generate_api_key
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import APICredentialModel, TenantModel
from agent_eval.worker.models import WorkerConfig
from agent_eval.worker.worker import Worker


@pytest.fixture
def temp_db(tmp_path: Any) -> str:
    """Fixture providing a temporary SQLite database URL."""
    db_file = tmp_path / "sdk_pipeline_test.sqlite"
    return f"sqlite:///{db_file}"


@pytest.fixture
def queue_repo(temp_db: str) -> JobQueueRepository:
    """Fixture providing an initialized JobQueueRepository."""
    return JobQueueRepository(temp_db)


@pytest.fixture
def setup_tenants(queue_repo: JobQueueRepository) -> dict[str, dict[str, str]]:
    """Fixture provisioning Tenant Alpha (Admin + Developer) and Tenant Beta."""
    credentials: dict[str, dict[str, str]] = {}

    with session_scope(queue_repo.session_factory) as session:
        session.add(TenantModel(tenant_id="tenant_alpha", name="Alpha Corp", is_active=True))
        session.add(TenantModel(tenant_id="tenant_beta", name="Beta Corp", is_active=True))

        # Alpha Admin
        k_admin, p_admin, h_admin = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id=f"cred_{p_admin}",
                tenant_id="tenant_alpha",
                key_prefix=p_admin,
                key_hash=h_admin,
                role=Role.ADMIN.value,
                name="Alpha Admin",
                is_active=True,
                is_dev=True,
            )
        )
        credentials["alpha_admin"] = {"key": k_admin, "tenant_id": "tenant_alpha"}

        # Alpha Developer
        k_dev, p_dev, h_dev = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id=f"cred_{p_dev}",
                tenant_id="tenant_alpha",
                key_prefix=p_dev,
                key_hash=h_dev,
                role=Role.DEVELOPER.value,
                name="Alpha Dev",
                is_active=True,
                is_dev=True,
            )
        )
        credentials["alpha_dev"] = {"key": k_dev, "tenant_id": "tenant_alpha"}

        # Beta Developer
        k_beta, p_beta, h_beta = generate_api_key(is_dev=True)
        session.add(
            APICredentialModel(
                credential_id=f"cred_{p_beta}",
                tenant_id="tenant_beta",
                key_prefix=p_beta,
                key_hash=h_beta,
                role=Role.DEVELOPER.value,
                name="Beta Dev",
                is_active=True,
                is_dev=True,
            )
        )
        credentials["beta_dev"] = {"key": k_beta, "tenant_id": "tenant_beta"}

    return credentials


@pytest.fixture
def app_instance(temp_db: str, queue_repo: JobQueueRepository) -> Any:
    """Fixture providing initialized FastAPI app."""
    default_rate_limiter.reset()
    settings = APISettings(database_url=temp_db)
    return create_app(settings=settings, queue_repo=queue_repo)


def teardown_artifacts() -> None:
    """Cleanup artifacts created during testing."""
    target = Path("artifacts/tenants")
    if target.exists():
        for t_dir in ["tenant_alpha", "tenant_beta"]:
            p = target / t_dir
            if p.exists():
                shutil.rmtree(p, ignore_errors=True)


# ── Test 1: Full Synchronous SDK Pipeline End-to-End ────────────────────────


def test_sdk_to_worker_pipeline_e2e(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
    temp_db: str,
    queue_repo: JobQueueRepository,
    tmp_path: Any,
) -> None:
    """Verify SDK submit -> Worker execute -> SDK wait -> SDK results/evidence/artifacts."""
    teardown_artifacts()
    api_key = setup_tenants["alpha_dev"]["key"]

    with ArgusClient(base_url="http://test-argus", api_key=api_key, app=app_instance) as client:
        # 1. Health check
        health = client.health.check()
        assert health.status == "ok"

        # 2. Submit evaluation
        submit = client.evaluations.create(
            config={
                "strategy": "STATE_BRANCHED_ADAPTIVE",
                "token_budget": 3000,
                "environment": "support_environment_v1",
                "max_steps_per_run": 3,
            },
            idempotency_key="sdk-pipeline-001",
            priority=15,
        )
        assert submit.status == "QUEUED"
        job_id = submit.job_id

        # 3. Worker claims and executes job
        worker = Worker(
            WorkerConfig(
                database_url=temp_db,
                worker_id="sdk-test-worker",
                poll_interval_seconds=0.02,
                lease_duration_seconds=5.0,
            ),
            queue_repo=queue_repo,
        )
        ran = worker.run_once()
        assert ran is True

        # 4. SDK polls and waits for completion
        job = client.evaluations.wait(job_id, poll_interval=0.01, timeout=5.0)
        assert job.is_completed is True
        assert job.status == "COMPLETED"

        # 5. Retrieve results
        results = client.evaluations.results(job_id)
        assert results.job_id == job_id
        assert results.status == "COMPLETED"
        assert "eval_completed" in results.summary
        assert results.summary["eval_completed"] is True

        # 6. Retrieve evidence
        evidence = client.evaluations.evidence(job_id)
        assert evidence.job_id == job_id
        assert evidence.evidence_metadata["strategy"] == "STATE_BRANCHED_ADAPTIVE"

        # 7. Download artifact as bytes
        raw_report = client.evaluations.download_artifact(job_id, "report.json")
        assert isinstance(raw_report, bytes)
        report_data = json.loads(raw_report.decode("utf-8"))
        assert report_data["job_id"] == job_id
        assert "summary" in report_data

        # 8. Download artifact to file destination
        dest_file = tmp_path / "downloaded_report.json"
        saved_path = client.evaluations.download_artifact(job_id, "report.json", dest_path=dest_file)
        assert saved_path == dest_file
        assert dest_file.exists()

    teardown_artifacts()


# ── Test 2: Full Asynchronous SDK Pipeline End-to-End ───────────────────────


@pytest.mark.anyio
async def test_async_sdk_pipeline_e2e(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
    temp_db: str,
    queue_repo: JobQueueRepository,
) -> None:
    """Verify AsyncArgusClient submits, monitors, and retrieves evaluation results."""
    teardown_artifacts()
    api_key = setup_tenants["alpha_dev"]["key"]

    async with AsyncArgusClient(base_url="http://test-argus", api_key=api_key, app=app_instance) as client:
        # Submit
        submit = await client.evaluations.create(
            config={
                "strategy": "STATIC",
                "token_budget": 1000,
                "max_steps_per_run": 2,
            },
            idempotency_key="async-pipeline-001",
        )
        assert submit.status == "QUEUED"
        job_id = submit.job_id

        # Worker executes
        worker = Worker(
            WorkerConfig(database_url=temp_db, worker_id="async-test-worker", poll_interval_seconds=0.02),
            queue_repo=queue_repo,
        )
        worker.run_once()

        # Wait
        job = await client.evaluations.wait(job_id, poll_interval=0.01, timeout=5.0)
        assert job.is_completed is True

        # Results & Evidence
        results = await client.evaluations.results(job_id)
        assert results.status == "COMPLETED"
        evidence = await client.evaluations.evidence(job_id)
        assert evidence.job_id == job_id

        # Artifact download
        raw_bytes = await client.evaluations.download_artifact(job_id, "report.json")
        assert isinstance(raw_bytes, bytes)

        # Cancellation request on a terminal job
        cancel = await client.evaluations.cancel(job_id)
        assert cancel.cancellation_status == "already_completed"

    teardown_artifacts()


# ── Test 3: SDK Cooperative Cancellation Flow ───────────────────────────────


def test_sdk_cooperative_cancellation_flow(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
    temp_db: str,
    queue_repo: JobQueueRepository,
) -> None:
    """Verify cancellation requested via SDK is cooperatively handled by worker and caught by wait()."""
    api_key = setup_tenants["alpha_dev"]["key"]

    with ArgusClient(base_url="http://test-argus", api_key=api_key, app=app_instance) as client:
        submit = client.evaluations.create(
            config={
                "strategy": "STATE_BRANCHED_ADAPTIVE",
                "token_budget": 50000,
                "max_steps_per_run": 50,
            },
        )
        job_id = submit.job_id

        # Worker claims job -> RUNNING
        claimed = queue_repo.claim_next_job("cancel-worker", lease_duration_seconds=30.0)
        assert claimed is not None
        assert claimed.job_id == job_id

        # SDK initiates cancellation while running
        cancel_res = client.evaluations.cancel(job_id)
        assert cancel_res.cancellation_status == "accepted"
        assert cancel_res.status == "RUNNING"

        # Worker steps and acknowledges cancellation
        worker = Worker(
            WorkerConfig(database_url=temp_db, worker_id="cancel-worker"),
            queue_repo=queue_repo,
        )
        worker._execute_claimed_job(claimed)

        # SDK wait() should raise EvaluationCancelledError
        with pytest.raises(EvaluationCancelledError) as exc_info:
            client.evaluations.wait(job_id, poll_interval=0.01, timeout=2.0)
        assert exc_info.value.job_id == job_id
        assert exc_info.value.status == "CANCELLED"

        # When raise_on_failure=False, returns terminal job directly
        job = client.evaluations.wait(job_id, poll_interval=0.01, timeout=2.0, raise_on_failure=False)
        assert job.is_cancelled is True
        assert job.status == "CANCELLED"


# ── Test 4: Tenant Isolation & IDOR Protection via SDK ──────────────────────


def test_sdk_tenant_isolation_and_idor_protection(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
    temp_db: str,
    queue_repo: JobQueueRepository,
) -> None:
    """Verify Tenant Beta SDK client receives NotFoundError (404) for Tenant Alpha resources."""
    alpha_key = setup_tenants["alpha_dev"]["key"]
    beta_key = setup_tenants["beta_dev"]["key"]

    with ArgusClient(base_url="http://test-argus", api_key=alpha_key, app=app_instance) as alpha_client:
        submit = alpha_client.evaluations.create(
            config={"strategy": "STATIC", "token_budget": 1000},
        )
        alpha_job_id = submit.job_id

        worker = Worker(WorkerConfig(database_url=temp_db, worker_id="iso-worker"), queue_repo=queue_repo)
        worker.run_once()

        # Alpha can read results
        alpha_res = alpha_client.evaluations.results(alpha_job_id)
        assert alpha_res.status == "COMPLETED"

    # Tenant Beta attempts access
    with ArgusClient(base_url="http://test-argus", api_key=beta_key, app=app_instance) as beta_client:
        with pytest.raises(NotFoundError):
            beta_client.evaluations.get(alpha_job_id)

        with pytest.raises(NotFoundError):
            beta_client.evaluations.results(alpha_job_id)

        with pytest.raises(NotFoundError):
            beta_client.evaluations.evidence(alpha_job_id)

        with pytest.raises(ArtifactDownloadError):
            beta_client.evaluations.download_artifact(alpha_job_id, "report.json")


# ── Test 5: RBAC Authorization Enforcement via SDK ──────────────────────────


def test_sdk_rbac_enforcement(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
) -> None:
    """Verify Developer role is rejected with PermissionDeniedError on credential management."""
    dev_key = setup_tenants["alpha_dev"]["key"]
    admin_key = setup_tenants["alpha_admin"]["key"]

    # Developer cannot provision credentials
    with ArgusClient(base_url="http://test-argus", api_key=dev_key, app=app_instance) as dev_client:
        with pytest.raises(PermissionDeniedError) as exc_info:
            dev_client.credentials.create(name="Sub Token", role="DEVELOPER")
        assert exc_info.value.status_code == 403

    # Admin can provision credentials
    with ArgusClient(base_url="http://test-argus", api_key=admin_key, app=app_instance) as admin_client:
        cred = admin_client.credentials.create(name="New Token", role="DEVELOPER")
        assert cred.credential_id.startswith("cred_")
        assert cred.raw_api_key.startswith("argus_")


# ── Test 6: Listing, Dataclass Config, and Incomplete Results ───────────────


def test_sdk_listing_dataclass_config_and_incomplete_results(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
    temp_db: str,
    queue_repo: JobQueueRepository,
) -> None:
    """Verify limit/offset listing, EvaluationConfig submission, and 409 mapping."""
    teardown_artifacts()
    api_key = setup_tenants["alpha_dev"]["key"]

    with ArgusClient(base_url="http://test-argus", api_key=api_key, app=app_instance) as client:
        first = client.evaluations.create(
            config=EvaluationConfig(token_budget=1500, max_steps_per_run=2),
            idempotency_key="list-first",
        )
        second = client.evaluations.create(
            config={"strategy": "STATIC", "token_budget": 1000},
            idempotency_key="list-second",
        )

        # Results before completion map to IncompleteEvaluationError
        with pytest.raises(IncompleteEvaluationError):
            client.evaluations.results(first.job_id)

        worker = Worker(
            WorkerConfig(database_url=temp_db, worker_id="list-worker", poll_interval_seconds=0.02),
            queue_repo=queue_repo,
        )
        assert worker.run_once() is True
        assert worker.run_once() is True

        page_1 = client.evaluations.list(limit=1, offset=0)
        page_2 = client.evaluations.list(limit=1, offset=1)
        assert page_1.total == 2
        assert page_1.limit == 1
        assert page_1.offset == 0
        assert len(page_1.items) == 1
        assert len(page_2.items) == 1
        assert {page_1.items[0].job_id, page_2.items[0].job_id} == {first.job_id, second.job_id}

        completed = client.evaluations.list(status="COMPLETED", limit=10, offset=0)
        assert completed.total == 2
        assert all(job.status == "COMPLETED" for job in completed.items)

        # Dataclass config was accepted and persisted
        assert client.evaluations.get(first.job_id).status == "COMPLETED"

    teardown_artifacts()


# ── Test 7: Idempotent Submission Semantics ─────────────────────────────────


def test_sdk_idempotent_submission(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
) -> None:
    """Verify duplicate keys reuse the job and conflicting configs are rejected."""
    api_key = setup_tenants["alpha_dev"]["key"]

    with ArgusClient(base_url="http://test-argus", api_key=api_key, app=app_instance) as client:
        first = client.evaluations.create(
            config={"strategy": "STATIC", "token_budget": 1000},
            idempotency_key="idem-same",
        )
        duplicate = client.evaluations.create(
            config={"strategy": "STATIC", "token_budget": 1000},
            idempotency_key="idem-same",
        )
        assert duplicate.job_id == first.job_id
        assert duplicate.idempotency_key == "idem-same"

        with pytest.raises(IdempotencyConflictError):
            client.evaluations.create(
                config={"strategy": "RANDOM", "token_budget": 1000},
                idempotency_key="idem-same",
            )


# ── Test 8: Asynchronous Listing ────────────────────────────────────────────


@pytest.mark.anyio
async def test_async_sdk_listing(
    app_instance: Any,
    setup_tenants: dict[str, dict[str, str]],
    temp_db: str,
    queue_repo: JobQueueRepository,
) -> None:
    """Verify async list() uses the API pagination contract."""
    teardown_artifacts()
    api_key = setup_tenants["alpha_dev"]["key"]

    async with AsyncArgusClient(base_url="http://test-argus", api_key=api_key, app=app_instance) as client:
        submit = await client.evaluations.create(
            config={"strategy": "STATIC", "token_budget": 1000},
            idempotency_key="async-list-1",
        )

        worker = Worker(
            WorkerConfig(database_url=temp_db, worker_id="async-list-worker"),
            queue_repo=queue_repo,
        )
        worker.run_once()

        page = await client.evaluations.list(status="COMPLETED", limit=10, offset=0)
        assert page.total == 1
        assert page.limit == 10
        assert page.offset == 0
        assert page.items[0].job_id == submit.job_id

    teardown_artifacts()
