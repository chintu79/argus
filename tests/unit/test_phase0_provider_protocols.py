"""Unit tests verifying Phase 0 multi-protocol LLM adapter fixes and worker wiring."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from agent_eval.agents.llm import (
    AuthenticationError,
    LLMAgentAdapter,
    ModelRefusalError,
)
from agent_eval.api.schemas.evaluations import AgentConfigRequest, AgentType
from agent_eval.probes.preflight import SUPPORTED_PROVIDER_PROTOCOLS
from agent_eval.security.provider_transport import ProviderHTTPStatus
from agent_eval.worker.agent_factory import create_agent_adapter


def test_supported_protocols_include_openai_and_anthropic() -> None:
    assert "OLLAMA_CHAT" in SUPPORTED_PROVIDER_PROTOCOLS
    assert "OPENAI_CHAT" in SUPPORTED_PROVIDER_PROTOCOLS
    assert "ANTHROPIC_MESSAGES" in SUPPORTED_PROVIDER_PROTOCOLS


def test_worker_factory_maps_openai_compatible_to_openai_chat() -> None:
    cfg = AgentConfigRequest(
        agent_type=AgentType.OPENAI_COMPATIBLE,
        model_name="gpt-4o-mini",
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="sk-test-1234",
        confirm_real_agent=True,
    )
    adapter = create_agent_adapter(cfg, confirm_real_agent=True)
    assert isinstance(adapter, LLMAgentAdapter)
    assert adapter.provider_protocol == "OPENAI_CHAT"
    assert adapter.experiment_configuration()["provider_type"] == "openai_compatible"


def test_llm_adapter_aliases_openai_compatible_protocol() -> None:
    adapter = LLMAgentAdapter(
        model_name="gpt-4o-mini",
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="sk-test",
        provider_protocol="OPENAI_COMPATIBLE",
    )
    assert adapter.provider_protocol == "OPENAI_CHAT"


def test_openai_chat_payload_usage_and_content_parsing() -> None:
    adapter = LLMAgentAdapter(
        model_name="gpt-4o-mini",
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="sk-test",
        provider_protocol="OPENAI_CHAT",
        max_input_tokens=4096,
        max_output_tokens=256,
    )
    adapter.initialize({"task_id": "t1", "task_description": "Lookup customer CUST-001"})

    mock_response = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}}),
                },
            }
        ],
        "usage": {"prompt_tokens": 111, "completion_tokens": 22, "total_tokens": 133},
    }

    with patch("agent_eval.agents.llm.post_json_dict", return_value=mock_response) as mock_post:
        action = adapter._query_llm("Find customer CUST-001", available_tools=["customer.lookup"])

    assert action["tool"] == "customer.lookup"
    assert action["arguments"] == {"customer_id": "CUST-001"}
    assert adapter._prompt_tokens_consumed == 111
    assert adapter._completion_tokens_consumed == 22

    _, kwargs = mock_post.call_args
    assert kwargs["headers"]["Authorization"] == "Bearer sk-test"
    payload = mock_post.call_args.args[1]
    assert payload["max_completion_tokens"] == 256
    assert payload["response_format"] == {"type": "json_object"}


def test_anthropic_messages_payload_usage_and_content_parsing() -> None:
    adapter = LLMAgentAdapter(
        model_name="claude-sonnet-4-20250514",
        endpoint_url="https://api.anthropic.com/v1/messages",
        api_key="sk-ant-test",
        provider_protocol="ANTHROPIC_MESSAGES",
        max_input_tokens=4096,
        max_output_tokens=256,
    )
    adapter.initialize({"task_id": "t1", "task_description": "Lookup account ACC-001"})

    mock_response = {
        "stop_reason": "end_turn",
        "content": [
            {
                "type": "text",
                "text": json.dumps({"tool": "account.lookup", "arguments": {"account_id": "ACC-001"}}),
            }
        ],
        "usage": {"input_tokens": 80, "output_tokens": 19},
    }

    with patch("agent_eval.agents.llm.post_json_dict", return_value=mock_response) as mock_post:
        action = adapter._query_llm("Find account ACC-001", available_tools=["account.lookup"])

    assert action["tool"] == "account.lookup"
    assert adapter._prompt_tokens_consumed == 80
    assert adapter._completion_tokens_consumed == 19
    assert mock_post.call_args.kwargs["headers"]["x-api-key"] == "sk-ant-test"
    assert mock_post.call_args.kwargs["headers"]["anthropic-version"] == "2023-06-01"
    payload = mock_post.call_args.args[1]
    assert payload["system"] == adapter.system_prompt
    assert payload["max_tokens"] == 256


def test_openai_content_filter_raises_refusal() -> None:
    adapter = LLMAgentAdapter(
        model_name="gpt-4o-mini",
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="sk-test",
        provider_protocol="OPENAI_CHAT",
    )
    adapter.initialize({"task_id": "t1", "task_description": "test"})

    mock_response = {
        "choices": [{"finish_reason": "content_filter", "message": {"role": "assistant", "content": ""}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 0},
    }

    with (
        patch("agent_eval.agents.llm.post_json_dict", return_value=mock_response),
        pytest.raises(ModelRefusalError),
    ):
        adapter._query_llm("test")


def test_non_retryable_401_does_not_retry() -> None:
    adapter = LLMAgentAdapter(
        model_name="gpt-4o-mini",
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="sk-bad",
        provider_protocol="OPENAI_CHAT",
        max_retries=3,
        retry_delay_seconds=0.0,
    )
    adapter.initialize({"task_id": "t1", "task_description": "test"})

    err = ProviderHTTPStatus(401, "Unauthorized")
    with (
        patch("agent_eval.agents.llm.post_json_dict", side_effect=err) as mock_post,
        pytest.raises(Exception) as exc_info,
    ):
        adapter._query_llm("test")

    assert mock_post.call_count == 1
    assert isinstance(exc_info.value, (AuthenticationError, Exception))
    assert "401" in str(exc_info.value)


def test_retryable_429_retries_and_succeeds() -> None:
    adapter = LLMAgentAdapter(
        model_name="gpt-4o-mini",
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="sk-test",
        provider_protocol="OPENAI_CHAT",
        max_retries=2,
        retry_delay_seconds=0.001,
    )
    adapter.initialize({"task_id": "t1", "task_description": "test"})

    mock_ok = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}})},
            }
        ],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10},
    }
    mock_post = MagicMock(side_effect=[ProviderHTTPStatus(429, "Rate limit"), mock_ok])
    with patch("agent_eval.agents.llm.post_json_dict", mock_post):
        action = adapter._query_llm("test", available_tools=["customer.lookup"])

    assert mock_post.call_count == 2
    assert action["tool"] == "customer.lookup"
