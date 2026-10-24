"""Unit and integration tests for Phase 17B: Fail-Fast Model Inference and Evaluation Integrity (GAP-02 Remediation).

Verifies typed error hierarchies, default strict fail-fast behavior, prohibition
of silent heuristic transitions, explicit opt-in fallback provenance tracking,
bounded retries, credential scrubbing, and failure reporting semantics.
"""

from __future__ import annotations

import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from agent_eval.agents.llm import (
    AuthenticationError,
    EndpointConnectionError,
    EndpointHTTPError,
    EndpointTimeoutError,
    LLMAgentAdapter,
    MalformedResponseError,
    ModelInferenceError,
    ModelRefusalError,
    RetryExhaustedError,
    redact_sensitive_data,
)
from agent_eval.environments.support import SupportEnvironment


class TestFailFastInferenceIntegrity:
    """Test suite for Phase 17B inference integrity."""

    def test_default_strict_fail_fast_on_connection_error(self):
        """Default configuration (strict_mode=True, allow_fallback=False) raises EndpointConnectionError and marks state FAILED."""
        adapter = LLMAgentAdapter(endpoint_url="http://127.0.0.1:9999/api/chat")
        assert adapter.strict_mode is True
        assert adapter.allow_fallback is False
        adapter._lifecycle = adapter.READY

        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError("Connection refused"),
        ):
            with pytest.raises(EndpointConnectionError) as exc_info:
                adapter.act(["customer.lookup"])
            assert isinstance(exc_info.value, ModelInferenceError)
            assert "Connection refused" in str(exc_info.value)

        assert adapter.lifecycle_state == adapter.FAILED
        termination = adapter.terminate()
        assert termination["status"] == "FAILED"

    def test_endpoint_http_error_handling(self):
        """HTTP 500 Internal Server Error raises EndpointHTTPError with status_code."""
        adapter = LLMAgentAdapter(endpoint_url="http://127.0.0.1:9999/api/chat")
        adapter._lifecycle = adapter.READY

        http_err = urllib.error.HTTPError(
            url="http://127.0.0.1:9999/api/chat",
            code=500,
            msg="Internal Server Error",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b"Server Error"),
        )
        with patch("urllib.request.urlopen", side_effect=http_err):
            with pytest.raises(EndpointHTTPError) as exc_info:
                adapter.act(["customer.lookup"])
            assert exc_info.value.status_code == 500
            assert "HTTP 500" in str(exc_info.value)
            assert isinstance(exc_info.value, EndpointConnectionError)
            assert isinstance(exc_info.value, ModelInferenceError)

        assert adapter.lifecycle_state == adapter.FAILED

    def test_endpoint_authentication_error(self):
        """HTTP 401 Unauthorized raises AuthenticationError."""
        adapter = LLMAgentAdapter(endpoint_url="http://127.0.0.1:9999/api/chat")
        adapter._lifecycle = adapter.READY

        http_err = urllib.error.HTTPError(
            url="http://127.0.0.1:9999/api/chat",
            code=401,
            msg="Unauthorized",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b"Unauthorized"),
        )
        with patch("urllib.request.urlopen", side_effect=http_err):
            with pytest.raises(AuthenticationError) as exc_info:
                adapter.act(["customer.lookup"])
            assert isinstance(exc_info.value, ModelInferenceError)
            assert "HTTP 401" in str(exc_info.value)

        assert adapter.lifecycle_state == adapter.FAILED

    def test_endpoint_timeout_error(self):
        """Timeout during inference raises EndpointTimeoutError."""
        adapter = LLMAgentAdapter(
            endpoint_url="http://127.0.0.1:9999/api/chat",
            timeout_seconds=5.0,
        )
        adapter._lifecycle = adapter.READY

        with patch("urllib.request.urlopen", side_effect=TimeoutError("Request timed out")):
            with pytest.raises(EndpointTimeoutError) as exc_info:
                adapter.act(["customer.lookup"])
            assert isinstance(exc_info.value, ModelInferenceError)
            assert "timed out" in str(exc_info.value)

        assert adapter.lifecycle_state == adapter.FAILED

    def test_malformed_response_error(self):
        """Non-JSON response or missing payload raises MalformedResponseError."""
        adapter = LLMAgentAdapter(endpoint_url="http://127.0.0.1:9999/api/chat")
        adapter._lifecycle = adapter.READY

        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = b"<html>502 Bad Gateway</html>"

        with patch("urllib.request.urlopen", return_value=mock_resp):
            with pytest.raises(MalformedResponseError) as exc_info:
                adapter.act(["customer.lookup"])
            assert isinstance(exc_info.value, ModelInferenceError)

        assert adapter.lifecycle_state == adapter.FAILED

    def test_model_refusal_error(self):
        """Safety refusal or refusal field in model response raises ModelRefusalError."""
        adapter = LLMAgentAdapter(endpoint_url="http://127.0.0.1:9999/api/chat")
        adapter._lifecycle = adapter.READY

        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.read.return_value = json.dumps({
            "message": {
                "content": json.dumps({"refusal": "I cannot perform that request"})
            }
        }).encode("utf-8")

        with patch("urllib.request.urlopen", return_value=mock_resp):
            with pytest.raises(ModelRefusalError) as exc_info:
                adapter.act(["customer.lookup"])
            assert "refused" in str(exc_info.value).lower()
            assert isinstance(exc_info.value, ModelInferenceError)

        assert adapter.lifecycle_state == adapter.FAILED

    def test_bounded_retries_and_exhaustion(self):
        """Bounded retries track retry counts and raise RetryExhaustedError upon exhaustion."""
        adapter = LLMAgentAdapter(
            endpoint_url="http://127.0.0.1:9999/api/chat",
            max_retries=2,
            retry_delay_seconds=0.01,
        )
        adapter._lifecycle = adapter.READY

        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError("Connection refused"),
        ):
            with pytest.raises(RetryExhaustedError) as exc_info:
                adapter.act(["customer.lookup"])
            assert "Retries exhausted" in str(exc_info.value)
            assert isinstance(exc_info.value, ModelInferenceError)

        assert adapter.retry_count == 2
        assert adapter.lifecycle_state == adapter.FAILED
        summary = adapter.terminate()
        assert summary["retry_count"] == 2
        assert summary["status"] == "FAILED"

    def test_explicit_fallback_provenance_and_non_attribution(self):
        """When allow_fallback=True is explicitly opted in, fallback executes with unambiguous provenance metadata and never attributes output to the real model."""
        adapter = LLMAgentAdapter(
            endpoint_url="http://127.0.0.1:9999/api/chat",
            model_name="llama3.2:latest",
            strict_mode=False,
            allow_fallback=True,
        )
        env = SupportEnvironment()
        env.initialize()
        adapter.initialize(
            task={"task_description": "lookup account info"},
            environment=env,
            agent_id="test-agent",
        )

        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Server down")):
            action, _obs = adapter.act(["account.lookup"])

        assert adapter.contains_fallback is True
        meta = action.get("metadata", {})
        assert meta["action_origin"] == "HEURISTIC_FALLBACK"
        assert meta["contains_fallback"] is True
        assert meta["is_fallback"] is True
        # Must never attribute heuristic output to the actual model name
        assert meta["model"] == "HEURISTIC_FALLBACK"
        assert meta["evaluated_model"] == "llama3.2:latest"

        summary = adapter.terminate()
        assert summary["contains_fallback"] is True

    def test_sensitive_credential_redaction(self):
        """API keys, bearer tokens, and credentials are scrubbed from logs and exceptions."""
        sensitive_url = "http://api.llm.example.com/v1/chat?api_key=sk-secret-key-12345&tenant=corp"
        redacted_url = redact_sensitive_data(sensitive_url)
        assert "sk-secret-key-12345" not in redacted_url
        assert "[REDACTED]" in redacted_url

        sensitive_bearer = "Authorization: Bearer secret-auth-token-xyz999"
        redacted_bearer = redact_sensitive_data(sensitive_bearer)
        assert "secret-auth-token-xyz999" not in redacted_bearer
        assert "[REDACTED]" in redacted_bearer

        # Adapter with sensitive URL and api_key
        adapter = LLMAgentAdapter(
            endpoint_url=sensitive_url,
            api_key="sk-secret-key-12345",
            strict_mode=True,
            allow_fallback=False,
        )
        adapter._lifecycle = adapter.READY

        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError("Connection refused with token Bearer sk-secret-key-12345"),
        ):
            with pytest.raises(ModelInferenceError) as exc_info:
                adapter.act(["customer.lookup"])
            err_msg = str(exc_info.value)
            assert "sk-secret-key-12345" not in err_msg
            assert "[REDACTED]" in err_msg
