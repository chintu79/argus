"""Unit tests for ARGUS P5.5 Remote Python SDK.

Verifies:
1. Client initialization via explicit arguments and environment variables.
2. Secret redaction in client string representations and exception messages.
3. ProblemDetail error translation into typed SDK exceptions.
4. Retry logic with exponential backoff, Retry-After header parsing, and idempotency protection.
5. Synchronous evaluation resource operations and polling state machine.
6. Asynchronous client operations and async wait polling.
"""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from agent_eval.sdk import (
    APITimeoutError,
    APIUnavailableError,
    ArgusClient,
    ArgusError,
    ArtifactDownloadError,
    AsyncArgusClient,
    AuthenticationError,
    ConflictError,
    EvaluationCancelledError,
    EvaluationConfig,
    EvaluationFailedError,
    EvaluationJob,
    EvaluationTimedOutError,
    IdempotencyConflictError,
    IncompleteEvaluationError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitExceededError,
    ValidationError,
    WaitingTimeoutError,
)
from agent_eval.sdk.errors import error_from_response
from agent_eval.sdk.transport import SyncTransport

# ── 1. Client Initialization Tests ──────────────────────────────────────────


def test_client_init_explicit_and_defaults() -> None:
    """Verify client initialization with explicit parameters and default fallbacks."""
    client = ArgusClient(
        base_url="https://argus.internal:8443/",
        api_key="argus_live_abcdef1234567890abcdef1234567890",
        use_x_api_key=True,
        timeout=45.0,
        max_retries=5,
    )
    assert client.base_url == "https://argus.internal:8443"
    assert client.api_key == "argus_live_abcdef1234567890abcdef1234567890"
    assert client.use_x_api_key is True
    assert client.timeout == 45.0
    assert client.max_retries == 5
    client.close()


def test_client_init_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify client picks up ARGUS_API_URL and ARGUS_API_KEY from environment."""
    monkeypatch.setenv("ARGUS_API_URL", "http://env-host:9000/")
    monkeypatch.setenv("ARGUS_API_KEY", "argus_dev_envkey12345678901234567890")

    client = ArgusClient()
    assert client.base_url == "http://env-host:9000"
    assert client.api_key == "argus_dev_envkey12345678901234567890"
    client.close()


# ── 2. Secret Redaction Tests ───────────────────────────────────────────────


def test_secret_redaction_in_repr_and_exceptions() -> None:
    """Verify raw API keys are never exposed in string outputs or exception messages."""
    raw_key = "argus_live_secretkey98765432109876543210"
    client = ArgusClient(api_key=raw_key)

    rep = repr(client)
    assert raw_key not in rep
    assert "argus_live_***" in rep or "..." in rep

    async_client = AsyncArgusClient(api_key=raw_key)
    async_rep = repr(async_client)
    assert raw_key not in async_rep

    # Verify exception message redaction
    err = ArgusError(f"Failed request with token {raw_key}")
    assert raw_key not in str(err)
    assert raw_key not in repr(err)
    assert "argus_live_***" in str(err)


# ── 3. ProblemDetail and Status Code Mapping Tests ──────────────────────────


def test_exception_mapping_from_problem_details() -> None:
    """Verify mapping of HTTP status codes and RFC 7807 problem payloads to SDK errors."""
    # 401
    err_401 = error_from_response(401, {"title": "Unauthorized", "detail": "Missing bearer token"})
    assert isinstance(err_401, AuthenticationError)
    assert err_401.status_code == 401

    # 403
    err_403 = error_from_response(403, {"title": "Forbidden", "detail": "Role DEVELOPER required"})
    assert isinstance(err_403, PermissionDeniedError)

    # 404
    err_404 = error_from_response(404, {"title": "Not Found", "detail": "Job not found"})
    assert isinstance(err_404, NotFoundError)

    # 409 - Idempotency conflict
    err_409_idem = error_from_response(409, {"title": "Conflict", "detail": "Idempotency key payload mismatch"})
    assert isinstance(err_409_idem, IdempotencyConflictError)

    # 409 - Incomplete results
    err_409_inc = error_from_response(409, {"title": "Conflict", "detail": "Evaluation is still running and not completed"})
    assert isinstance(err_409_inc, IncompleteEvaluationError)

    # 409 - Results not ready
    err_409_ready = error_from_response(
        409,
        {
            "title": "Results Not Ready",
            "detail": (
                "Evaluation job 'job_1' is in status 'QUEUED'. Results are only "
                "available once the evaluation reaches COMPLETED status."
            ),
        },
    )
    assert isinstance(err_409_ready, IncompleteEvaluationError)

    # 409 - Generic conflict
    err_409_gen = error_from_response(409, {"title": "Conflict", "detail": "Resource state conflict"})
    assert isinstance(err_409_gen, ConflictError)

    # 422
    err_422 = error_from_response(422, {"title": "Unprocessable", "detail": "Validation failure", "invalid_params": [{"name": "budget"}]})
    assert isinstance(err_422, ValidationError)
    assert len(err_422.invalid_params) == 1

    # 429
    err_429 = error_from_response(429, {"title": "Too Many Requests", "detail": "Rate limit exceeded"}, headers={"retry-after": "5.0"})
    assert isinstance(err_429, RateLimitExceededError)
    assert err_429.retry_after == 5.0

    # 503
    err_503 = error_from_response(503, {"title": "Service Unavailable", "detail": "Database unavailable"})
    assert isinstance(err_503, APIUnavailableError)

    # 504
    err_504 = error_from_response(504, {"title": "Gateway Timeout", "detail": "Upstream timeout"})
    assert isinstance(err_504, APITimeoutError)


# ── 4. Retry and Idempotency Rules Tests ────────────────────────────────────


def test_retry_on_429_with_retry_after() -> None:
    """Verify transport sleeps for Retry-After duration and successfully retries."""
    transport = SyncTransport(base_url="http://test-server", max_retries=2)

    resp_429 = httpx.Response(429, headers={"retry-after": "0.01"}, json={"detail": "Slow down"})
    resp_200 = httpx.Response(200, json={"status": "OK"})

    with patch.object(transport._client, "request", side_effect=[resp_429, resp_200]) as mock_req:
        res = transport.request("GET", "/healthz")
        assert res.status_code == 200
        assert mock_req.call_count == 2
    transport.close()


def test_retry_on_503_for_safe_get_method() -> None:
    """Verify safe GET requests are retried upon transient 503."""
    transport = SyncTransport(base_url="http://test-server", max_retries=2)

    resp_503 = httpx.Response(503, json={"detail": "Busy"})
    resp_200 = httpx.Response(200, json={"status": "READY"})

    with patch.object(transport._client, "request", side_effect=[resp_503, resp_200]):
        res = transport.request("GET", "/readyz")
        assert res.status_code == 200
    transport.close()


def test_no_blind_retry_on_unsafe_post_without_idempotency_key() -> None:
    """Verify unsafe POST without idempotency key is NOT retried on 503."""
    transport = SyncTransport(base_url="http://test-server", max_retries=2)

    resp_503 = httpx.Response(503, json={"title": "Error", "detail": "Database fail"})

    with patch.object(transport._client, "request", return_value=resp_503) as mock_req:
        with pytest.raises(APIUnavailableError):
            transport.request("POST", "/api/v1/evaluations", json={"some": "payload"})
        assert mock_req.call_count == 1  # No retry!
    transport.close()


def test_retry_on_post_with_idempotency_key_preserved() -> None:
    """Verify POST with idempotency key IS retried and preserves the same key header."""
    transport = SyncTransport(base_url="http://test-server", max_retries=2)

    resp_503 = httpx.Response(503, json={"title": "Error", "detail": "Transient fail"})
    resp_202 = httpx.Response(202, json={"job_id": "job_retry_1", "status": "QUEUED"})

    with patch.object(transport._client, "request", side_effect=[resp_503, resp_202]) as mock_req:
        res = transport.request(
            "POST",
            "/api/v1/evaluations",
            json={"strategy": "STATIC"},
            idempotency_key="unique-idem-token-123",
        )
        assert res.status_code == 202
        assert mock_req.call_count == 2
        # Verify Idempotency-Key header was passed in both attempts
        call_headers_1 = mock_req.call_args_list[0].kwargs["headers"]
        call_headers_2 = mock_req.call_args_list[1].kwargs["headers"]
        assert call_headers_1.get("Idempotency-Key") == "unique-idem-token-123"
        assert call_headers_2.get("Idempotency-Key") == "unique-idem-token-123"
    transport.close()


# ── 5. Polling and Waiting Lifecycle Tests ──────────────────────────────────


def test_wait_successful_completion() -> None:
    """Verify client.evaluations.wait polls until COMPLETED status."""
    client = ArgusClient(base_url="http://test-server")

    job_running = EvaluationJob(
        job_id="job_wait_test",
        status="RUNNING",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:01Z",
        attempt_count=1,
        max_attempts=3,
        priority=10,
        cancellation_requested=False,
    )
    job_completed = EvaluationJob(
        job_id="job_wait_test",
        status="COMPLETED",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:02Z",
        completed_at="2026-11-09T10:00:02Z",
        attempt_count=1,
        max_attempts=3,
        priority=10,
        cancellation_requested=False,
    )

    progress_log = []

    def on_progress(job: EvaluationJob) -> None:
        progress_log.append(job.status)

    with patch.object(client.evaluations, "get", side_effect=[job_running, job_completed]):
        final_job = client.evaluations.wait("job_wait_test", poll_interval=0.01, timeout=2.0, on_progress=on_progress)
        assert final_job.is_completed is True
        assert final_job.status == "COMPLETED"
        assert progress_log == ["RUNNING", "COMPLETED"]
    client.close()


def test_wait_failure_handling() -> None:
    """Verify client.evaluations.wait raises EvaluationFailedError on FAILED status."""
    client = ArgusClient(base_url="http://test-server")

    job_failed = EvaluationJob(
        job_id="job_fail_test",
        status="FAILED",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:01Z",
        attempt_count=1,
        max_attempts=3,
        priority=10,
        cancellation_requested=False,
        error_message="Environment crashed",
    )

    with patch.object(client.evaluations, "get", return_value=job_failed):
        with pytest.raises(EvaluationFailedError) as exc_info:
            client.evaluations.wait("job_fail_test", poll_interval=0.01, timeout=1.0)
        assert "Environment crashed" in str(exc_info.value)

        # When raise_on_failure=False, returns the job instead of raising
        job = client.evaluations.wait("job_fail_test", poll_interval=0.01, timeout=1.0, raise_on_failure=False)
        assert job.is_failed is True
    client.close()


def test_wait_cancellation_handling() -> None:
    """Verify client.evaluations.wait raises EvaluationCancelledError on CANCELLED status."""
    client = ArgusClient(base_url="http://test-server")

    job_cancelled = EvaluationJob(
        job_id="job_cancel_test",
        status="CANCELLED",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:01Z",
        attempt_count=1,
        max_attempts=3,
        priority=10,
        cancellation_requested=True,
    )

    with patch.object(client.evaluations, "get", return_value=job_cancelled), pytest.raises(EvaluationCancelledError):
        client.evaluations.wait("job_cancel_test", poll_interval=0.01, timeout=1.0)
    client.close()


def test_wait_client_timeout_handling() -> None:
    """Verify client.evaluations.wait raises WaitingTimeoutError when timeout expires."""
    client = ArgusClient(base_url="http://test-server")

    job_running = EvaluationJob(
        job_id="job_slow_test",
        status="RUNNING",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:01Z",
        attempt_count=1,
        max_attempts=3,
        priority=10,
        cancellation_requested=False,
    )

    with patch.object(client.evaluations, "get", return_value=job_running):
        with pytest.raises(WaitingTimeoutError) as exc_info:
            client.evaluations.wait("job_slow_test", poll_interval=0.02, timeout=0.05)
        assert "Timed out waiting" in str(exc_info.value)
    client.close()


# ── 6. Asynchronous Client Operations Tests ─────────────────────────────────


@pytest.mark.anyio
async def test_async_client_context_and_wait() -> None:
    """Verify AsyncArgusClient operates asynchronously with context manager and polling."""
    job_completed = EvaluationJob(
        job_id="job_async_test",
        status="COMPLETED",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:02Z",
        completed_at="2026-11-09T10:00:02Z",
        attempt_count=1,
        max_attempts=3,
        priority=10,
        cancellation_requested=False,
    )

    async with AsyncArgusClient(base_url="http://async-server") as client:
        with patch.object(client.evaluations, "get", return_value=job_completed):
            res = await client.evaluations.wait("job_async_test", poll_interval=0.01, timeout=1.0)
            assert res.is_completed is True
            assert res.status == "COMPLETED"

    assert client._transport._client.is_closed is True


# ── 7. API Contract and Packaging Tests ─────────────────────────────────────


def _job_payload(job_id: str = "job_list_1", status: str = "COMPLETED") -> dict:
    return {
        "job_id": job_id,
        "status": status,
        "created_at": "2026-11-09T10:00:00Z",
        "updated_at": "2026-11-09T10:00:02Z",
        "attempt_count": 1,
        "max_attempts": 3,
        "priority": 10,
        "cancellation_requested": False,
    }


def test_auth_headers_bearer_and_x_api_key() -> None:
    """Verify bearer and X-API-Key authentication headers are applied exclusively."""
    bearer = ArgusClient(base_url="http://test-server", api_key="argus_live_bearer_key")
    assert bearer._transport._client.headers["authorization"] == "Bearer argus_live_bearer_key"
    assert "x-api-key" not in bearer._transport._client.headers
    bearer.close()

    x_api_key = ArgusClient(
        base_url="http://test-server",
        api_key="argus_live_xkey_key",
        use_x_api_key=True,
    )
    assert x_api_key._transport._client.headers["x-api-key"] == "argus_live_xkey_key"
    assert "authorization" not in x_api_key._transport._client.headers
    x_api_key.close()


def test_invalid_evaluation_config_validation() -> None:
    """Verify invalid evaluation configuration is rejected before submission."""
    with pytest.raises(ValueError, match="token_budget"):
        EvaluationConfig(token_budget=0).validate()

    with pytest.raises(ValueError, match="Invalid strategy"):
        EvaluationConfig(strategy="NOT_A_STRATEGY").validate()


def test_create_serializes_dataclass_and_drops_export_dir() -> None:
    """Verify EvaluationConfig is serialized to API-accepted fields only."""
    client = ArgusClient(base_url="http://test-server")
    response = httpx.Response(
        202,
        json={
            "job_id": "job_cfg_1",
            "status": "QUEUED",
            "created_at": "2026-11-09T10:00:00Z",
        },
    )

    with patch.object(client._transport, "request", return_value=response) as mock_req:
        submit = client.evaluations.create(
            config=EvaluationConfig(token_budget=2500, max_steps_per_run=4),
            idempotency_key="cfg-key-1",
            priority=20,
            max_attempts=2,
        )

    assert submit.job_id == "job_cfg_1"
    payload = mock_req.call_args.kwargs["json"]
    assert "export_dir" not in payload["config"]
    assert payload["config"]["token_budget"] == 2500
    assert payload["config"]["max_steps_per_run"] == 4
    assert payload["idempotency_key"] == "cfg-key-1"
    assert payload["priority"] == 20
    assert payload["max_attempts"] == 2
    client.close()


def test_list_uses_limit_offset_contract() -> None:
    """Verify list() uses API limit/offset pagination and the documented response shape."""
    client = ArgusClient(base_url="http://test-server")
    response = httpx.Response(
        200,
        json={"items": [_job_payload()], "total": 3, "limit": 5, "offset": 2},
    )

    with patch.object(client._transport, "request", return_value=response) as mock_req:
        page = client.evaluations.list(status="COMPLETED", limit=5, offset=2)

    assert mock_req.call_args.kwargs["params"] == {
        "limit": 5,
        "offset": 2,
        "status": "COMPLETED",
    }
    assert page.total == 3
    assert page.limit == 5
    assert page.offset == 2
    assert page.items[0].job_id == "job_list_1"
    client.close()


@pytest.mark.anyio
async def test_async_list_uses_limit_offset_contract() -> None:
    """Verify async list() mirrors sync pagination semantics."""
    client = AsyncArgusClient(base_url="http://async-server")
    response = httpx.Response(
        200,
        json={"items": [_job_payload("job_async_list")], "total": 1, "limit": 10, "offset": 0},
    )

    with patch.object(client._transport, "request", return_value=response) as mock_req:
        page = await client.evaluations.list(limit=10, offset=0)

    assert mock_req.call_args.kwargs["params"] == {"limit": 10, "offset": 0}
    assert page.total == 1
    assert page.items[0].job_id == "job_async_list"
    await client.aclose()


def test_artifact_download_error_preserves_http_status() -> None:
    """Verify artifact failures remain ArtifactDownloadError while retaining HTTP status."""
    client = ArgusClient(base_url="http://test-server")
    api_error = NotFoundError(404, "Not Found", "Job not found")

    with (
        patch.object(client._transport, "request", side_effect=api_error),
        pytest.raises(ArtifactDownloadError) as exc_info,
    ):
        client.evaluations.download_artifact("job_missing", "report.json")

    assert exc_info.value.status_code == 404
    assert "job_missing" in str(exc_info.value)
    client.close()


def test_wait_survives_transient_network_error() -> None:
    """Verify wait() retries transient network failures instead of aborting immediately."""
    client = ArgusClient(base_url="http://test-server")
    job_completed = EvaluationJob(
        job_id="job_network_retry",
        status="COMPLETED",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:02Z",
        completed_at="2026-11-09T10:00:02Z",
        attempt_count=1,
        max_attempts=3,
        priority=10,
        cancellation_requested=False,
    )

    with patch.object(
        client.evaluations,
        "get",
        side_effect=[
            APITimeoutError(504, "Gateway Timeout", "temporary network failure"),
            job_completed,
        ],
    ):
        job = client.evaluations.wait("job_network_retry", poll_interval=0.01, timeout=1.0)
    assert job.is_completed is True
    client.close()


def test_wait_server_side_timeout_handling() -> None:
    """Verify server-side TIMED_OUT status raises EvaluationTimedOutError."""
    client = ArgusClient(base_url="http://test-server")
    job_timed_out = EvaluationJob(
        job_id="job_timed_out",
        status="TIMED_OUT",
        created_at="2026-11-09T10:00:00Z",
        updated_at="2026-11-09T10:00:10Z",
        completed_at="2026-11-09T10:00:10Z",
        attempt_count=3,
        max_attempts=3,
        priority=10,
        cancellation_requested=False,
    )

    with (
        patch.object(client.evaluations, "get", return_value=job_timed_out),
        pytest.raises(EvaluationTimedOutError) as exc_info,
    ):
        client.evaluations.wait("job_timed_out", poll_interval=0.01, timeout=1.0)
    assert exc_info.value.status == "TIMED_OUT"
    client.close()
