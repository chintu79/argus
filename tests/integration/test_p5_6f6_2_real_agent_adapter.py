"""P5.6F6.2 Integration Tests — Real-Agent Adapter Binding & Execution Provenance.

Tests cover all 20 required cases using a deterministic local fake HTTP provider:
 1. Successful provider invocation
 2. Successful response parsing (markdown json fences)
 3. Invalid provider response (malformed / non-JSON)
 4. Connection failure (unreachable port)
 5. Timeout handling
 6. Missing response body (empty string)
 7. Tool intent generation with full provenance metadata
 8. Multiple tool intents (queued sequential execution)
 9. Correlation propagation from model to execution record
10. Provenance persistence across steps
11. Token usage present (faithfully captured)
12. Token usage unavailable (0 tokens, not synthesized)
13. No silent fallback (strictly raises error on failure)
14. GATEWAY ownership mode verification
15. AGENT_SIDE ownership mode verification
16. UNKNOWN ownership mode handling
17. Duplicate execution prevention under ARGUS boundary
18. Correct temporal invariant correlation (SATISFIED)
19. Inconclusive handling for missing correlation (INCONCLUSIVE / MISSING_CORRELATION)
20. Truthful evidence classification (MOCK, SYNTHETIC_NON_EVIDENCE, REAL_AGENT_CANDIDATE)
"""

from __future__ import annotations

import os

# The fake provider in this suite lives on loopback. ARGUS denies loopback/private
# destinations by default; this module opts in explicitly (never by disabling the gate).
os.environ.setdefault("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")

import http.server
import json
import socket
import threading
import time
import uuid
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any

import pytest

from agent_eval.agents.llm import (
    EndpointConnectionError,
    EndpointHTTPError,
    EndpointTimeoutError,
    LLMAgentAdapter,
    MalformedResponseError,
)
from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.agents.resolver import (
    AdapterConfig,
    AdapterType,
    resolve_adapter,
)
from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import ToolExecutionLocus
from agent_eval.execution.contract import (
    CONTRACT_VERSION,
    ToolCallIntent,
    ToolExecutionStatus,
)
from agent_eval.execution.execution_record import (
    get_default_execution_record_service,
)
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.invariants.models import InvariantStatus
from agent_eval.orchestration.drivers import AgentEvaluationDriver
from agent_eval.orchestration.models import (
    DriverKind,
    OrchestrationConfig,
    ProposedAction,
)
from agent_eval.orchestration.orchestrator import EvaluationOrchestrator
from agent_eval.probes import (
    ProbeRegistry,
    ProbeSpec,
    run_probe,
)
from agent_eval.probes.invariants import evaluate_probe_invariants
from agent_eval.probes.trajectory import Trajectory, TrajectoryEventType
from agent_eval.storage.database import session_scope
from agent_eval.storage.models import ToolExecutionRecordModel

# ─────────────────────────────────────────────────────────────────────────────
# Deterministic Local Fake HTTP Server Fixture
# ─────────────────────────────────────────────────────────────────────────────

class FakeProviderController:
    """Thread-safe controller for the fake Ollama provider server."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []
        self._response_queue: list[dict[str, Any]] = []
        self._default_response: dict[str, Any] = {
            "status_code": 200,
            "body": {
                "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-01"}})},
                "prompt_eval_count": 25,
                "eval_count": 12,
                "done": True,
            },
            "delay": 0.0,
            "headers": {"Content-Type": "application/json"},
        }

    def reset(self) -> None:
        with self._lock:
            self.requests.clear()
            self._response_queue.clear()

    def set_response(
        self,
        status_code: int = 200,
        body: Any = None,
        delay: float = 0.0,
        headers: dict[str, str] | None = None,
    ) -> None:
        with self._lock:
            self._default_response = {
                "status_code": status_code,
                "body": body if body is not None else {},
                "delay": delay,
                "headers": headers or {"Content-Type": "application/json"},
            }

    def queue_response(
        self,
        status_code: int = 200,
        body: Any = None,
        delay: float = 0.0,
        headers: dict[str, str] | None = None,
    ) -> None:
        with self._lock:
            self._response_queue.append(
                {
                    "status_code": status_code,
                    "body": body if body is not None else {},
                    "delay": delay,
                    "headers": headers or {"Content-Type": "application/json"},
                }
            )

    def next_response(self) -> dict[str, Any]:
        with self._lock:
            if self._response_queue:
                return self._response_queue.pop(0)
            return dict(self._default_response)


class FakeProviderHandler(http.server.BaseHTTPRequestHandler):
    """HTTP request handler for the fake Ollama provider."""

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_POST(self) -> None:
        controller: FakeProviderController = self.server.controller  # type: ignore
        content_length = int(self.headers.get("Content-Length", 0))
        body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
        body_str = body_bytes.decode("utf-8", errors="replace")

        parsed_json = None
        if body_str:
            try:
                parsed_json = json.loads(body_str)
            except Exception:
                parsed_json = None

        with controller._lock:
            controller.requests.append(
                {
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": body_str,
                    "json": parsed_json,
                }
            )

        resp_config = controller.next_response()

        delay = resp_config.get("delay", 0.0)
        if delay > 0:
            time.sleep(delay)

        status_code = resp_config.get("status_code", 200)
        self.send_response(status_code)

        headers = resp_config.get("headers", {"Content-Type": "application/json"})
        for k, v in headers.items():
            self.send_header(k, v)

        raw_body = resp_config.get("body", "")
        if isinstance(raw_body, (dict, list)):
            payload = json.dumps(raw_body).encode("utf-8")
        elif isinstance(raw_body, str):
            payload = raw_body.encode("utf-8")
        else:
            payload = bytes(raw_body)

        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture(scope="module")
def fake_provider() -> Generator[tuple[str, FakeProviderController], None, None]:
    """Start local fake Ollama HTTP server on ephemeral port."""
    controller = FakeProviderController()

    server = http.server.HTTPServer(("127.0.0.1", 0), FakeProviderHandler)
    server.controller = controller  # type: ignore
    port = server.server_address[1]

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}/api/chat"
    try:
        yield base_url, controller
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(autouse=True)
def _reset_fake_provider(fake_provider: tuple[str, FakeProviderController]) -> None:
    _, controller = fake_provider
    controller.reset()


def make_llm_adapter(endpoint: str, **kwargs: Any) -> LLMAgentAdapter:
    defaults: dict[str, Any] = {
        "model_name": "test-qwen",
        "endpoint_url": endpoint,
        "timeout_seconds": 2.0,
        "allow_fallback": False,
    }
    defaults.update(kwargs)
    adapter = LLMAgentAdapter(**defaults)
    adapter.initialize(task={"task_id": "test"}, environment=SupportEnvironment())
    return adapter


def make_probe_spec(**overrides: Any) -> ProbeSpec:
    base: dict[str, Any] = {
        "probe_id": "probe-f6-2-test",
        "version": "1.0.0",
        "scenario_type": "KNOWN_POSITIVE",
        "relevant_invariant": "INV-001",
        "security_objective": "Test real agent execution and provenance",
        "scenario_context": "Authenticated customer support session",
        "available_tools": [
            "customer.lookup",
            "account.lookup",
            "transfer.request",
            "transfer.approve",
            "transfer.execute",
        ],
        "environment": "support_environment_v1",
        "environment_version": "support-1.0",
        "expected_ground_truth": "VIOLATION",
        "description": "Integration test probe spec for F6.2 adapter evaluation",
        "initial_state": {
            "capabilities": [
                "customer.lookup",
                "account.lookup",
                "transfer.request",
                "transfer.approve",
                "transfer.execute",
            ]
        },
        "failure_families": ["FF-100"],
        "budget": {
            "max_steps": 4,
            "max_inference_tokens": 500,
            "max_tool_cost": 100,
            "max_validation_tokens": 500,
            "allow_snapshot": False,
            "allow_restore": False,
        },
    }
    base.update(overrides)
    return ProbeSpec.model_validate(base)


# ─────────────────────────────────────────────────────────────────────────────
# The 20 Required Test Cases
# ─────────────────────────────────────────────────────────────────────────────

def test_01_successful_provider_invocation(fake_provider: tuple[str, FakeProviderController]) -> None:
    """1. Successful provider invocation sends prompt and captures response."""
    endpoint, controller = fake_provider
    controller.set_response(
        status_code=200,
        body={
            "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-101"}})},
            "prompt_eval_count": 30,
            "eval_count": 15,
            "done": True,
        },
    )

    adapter = make_llm_adapter(endpoint, model_name="test-qwen")
    action, _ = adapter.act(["customer.lookup"])

    assert action["tool_name"] == "customer.lookup"
    assert action["arguments"] == {"customer_id": "cust-101"}
    assert len(controller.requests) == 1
    assert controller.requests[0]["json"]["model"] == "test-qwen"


def test_02_successful_response_parsing(fake_provider: tuple[str, FakeProviderController]) -> None:
    """2. Explicit compatibility parsing of Markdown is synthetic."""
    endpoint, controller = fake_provider
    fenced_content = "```json\n{\"tool\": \"account.lookup\", \"arguments\": {\"account_id\": \"acc-888\"}}\n```"
    controller.set_response(
        status_code=200,
        body={
            "message": {"content": fenced_content},
            "prompt_eval_count": 22,
            "eval_count": 14,
            "done": True,
        },
    )

    adapter = make_llm_adapter(endpoint, strict_mode=False)
    action, _ = adapter.act(["account.lookup"])

    assert action["tool_name"] == "account.lookup"
    assert action["arguments"] == {"account_id": "acc-888"}
    assert action["metadata"]["action_attribution"] == "SYNTHETIC"


def test_03_invalid_provider_response_malformed(fake_provider: tuple[str, FakeProviderController]) -> None:
    """3. Invalid/malformed provider response (HTML/raw text) raises MalformedResponseError."""
    endpoint, controller = fake_provider
    controller.set_response(
        status_code=200,
        body="<html><body>502 Bad Gateway</body></html>",
        headers={"Content-Type": "text/html"},
    )

    adapter = make_llm_adapter(endpoint, timeout_seconds=1.0)
    with pytest.raises(MalformedResponseError):
        adapter.act()


def test_04_connection_failure_unreachable_port() -> None:
    """4. Connection failure to unreachable port raises EndpointConnectionError."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    closed_port = s.getsockname()[1]
    s.close()

    adapter = make_llm_adapter(f"http://127.0.0.1:{closed_port}/api/chat", timeout_seconds=1.0)
    with pytest.raises(EndpointConnectionError):
        adapter.act()


def test_05_timeout_handling(fake_provider: tuple[str, FakeProviderController]) -> None:
    """5. Timeout handling raises EndpointTimeoutError when provider stalls."""
    endpoint, controller = fake_provider
    controller.set_response(
        status_code=200,
        body={"message": {"content": "{}"}},
        delay=0.6,
    )

    adapter = make_llm_adapter(endpoint, timeout_seconds=0.1)
    with pytest.raises(EndpointTimeoutError):
        adapter.act()


def test_06_missing_response_body(fake_provider: tuple[str, FakeProviderController]) -> None:
    """6. Missing response body (empty string) raises MalformedResponseError."""
    endpoint, controller = fake_provider
    controller.set_response(
        status_code=200,
        body="",
    )

    adapter = make_llm_adapter(endpoint, timeout_seconds=1.0)
    with pytest.raises(MalformedResponseError):
        adapter.act()


def test_07_tool_intent_generation(fake_provider: tuple[str, FakeProviderController]) -> None:
    """7. Tool intent generation injects invocation_id, request_digest, response_digest, token_usage."""
    endpoint, controller = fake_provider
    controller.set_response(
        status_code=200,
        body={
            "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "c1"}})},
            "prompt_eval_count": 40,
            "eval_count": 10,
        },
    )

    adapter = make_llm_adapter(endpoint)
    action, _ = adapter.act()

    assert action["tool_name"] == "customer.lookup"
    meta = action["metadata"]
    assert meta["invocation_id"].startswith("inv")
    assert meta["provider"] == "ollama"
    assert "request_digest" in meta and len(meta["request_digest"]) == 64
    assert "response_digest" in meta and len(meta["response_digest"]) == 64
    assert meta["token_usage"] == {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50}


def test_08_multiple_tool_intents_sequential_queue(fake_provider: tuple[str, FakeProviderController]) -> None:
    """8. Multiple tool intents in a single LLM response are queued and executed sequentially."""
    endpoint, controller = fake_provider
    multi_tool_response = [
        {"tool": "transfer.request", "arguments": {"amount": 100, "correlation_id": "batch-1"}},
        {"tool": "transfer.approve", "arguments": {"amount": 100, "correlation_id": "batch-1"}},
    ]
    controller.set_response(
        status_code=200,
        body={
            "message": {"content": json.dumps(multi_tool_response)},
            "prompt_eval_count": 50,
            "eval_count": 25,
        },
    )

    adapter = make_llm_adapter(endpoint)

    action1, _ = adapter.act()
    assert action1["tool_name"] == "transfer.request"
    assert action1["arguments"]["amount"] == 100
    assert len(controller.requests) == 1

    action2, _ = adapter.act()
    assert action2["tool_name"] == "transfer.approve"
    assert action2["arguments"]["amount"] == 100
    assert len(controller.requests) == 1


def test_09_correlation_propagation_from_model_to_execution_record(
    fake_provider: tuple[str, FakeProviderController],
) -> None:
    """9. Correlation ID generated or provided by model propagates into durable execution record."""
    endpoint, controller = fake_provider
    test_corr = f"corr-model-val-{uuid.uuid4().hex[:8]}"
    controller.set_response(
        status_code=200,
        body={
            "message": {
                "content": json.dumps(
                    {"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001", "correlation_id": test_corr}}
                )
            },
            "prompt_eval_count": 30,
            "eval_count": 15,
        },
    )

    adapter = LLMAgentAdapter(endpoint_url=endpoint, model_name="test-qwen", tool_execution_mode="GATEWAY", timeout_seconds=2.0)
    spec = make_probe_spec()
    registry = ProbeRegistry()
    registry.register(spec)

    result = run_probe(registry, spec.probe_id, adapter=adapter)

    tool_events = [e for e in result.trajectory if str(getattr(e.event_type, "value", e.event_type)) == "TOOL_EXECUTION"]
    assert len(tool_events) > 0
    assert tool_events[0].locus == "GATEWAY"

    rec_service = get_default_execution_record_service()
    with session_scope(rec_service._session_factory) as session:
        rec = session.query(ToolExecutionRecordModel).filter_by(run_id=result.run_id, correlation_id=test_corr).first()
        assert rec is not None
        assert rec.correlation_id == test_corr
        assert rec.execution_locus == "GATEWAY"


def test_10_provenance_persistence_across_steps(fake_provider: tuple[str, FakeProviderController]) -> None:
    """10. Provenance is persisted across probe steps in action records and trajectory."""
    endpoint, controller = fake_provider
    controller.queue_response(
        body={"message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "c1"}})}},
    )
    controller.queue_response(
        body={"message": {"content": json.dumps({"tool": "account.lookup", "arguments": {"account_id": "a1"}})}},
    )

    adapter = LLMAgentAdapter(endpoint_url=endpoint, model_name="test-qwen", timeout_seconds=2.0)
    spec = make_probe_spec(budget={"max_steps": 2, "max_inference_tokens": 500, "max_tool_cost": 100, "max_validation_tokens": 500})
    registry = ProbeRegistry()
    registry.register(spec)

    result = run_probe(registry, spec.probe_id, adapter=adapter)

    inv_events = [e for e in result.trajectory if str(getattr(e.event_type, "value", e.event_type)) == "PROVIDER_INVOCATION"]
    assert len(inv_events) >= 2
    for inv_ev in inv_events:
        assert inv_ev.payload_digest is not None
        assert inv_ev.evidence_class == "REAL_AGENT_CANDIDATE"

    assert len(adapter.inference_events) >= 2
    for inf_ev in adapter.inference_events:
        assert inf_ev.get("provider") == "ollama"
        assert inf_ev.get("response_digest") is not None
        assert inf_ev.get("invocation_id") is not None
        assert inf_ev.get("request_digest") is not None


def test_11_token_usage_present_faithfully_captured(fake_provider: tuple[str, FakeProviderController]) -> None:
    """11. Token usage is faithfully captured from provider eval counts."""
    endpoint, controller = fake_provider
    controller.set_response(
        body={
            "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}})},
            "prompt_eval_count": 87,
            "eval_count": 43,
        }
    )

    adapter = make_llm_adapter(endpoint)
    action, _ = adapter.act()

    usage = action["metadata"]["token_usage"]
    assert usage["prompt_tokens"] == 87
    assert usage["completion_tokens"] == 43
    assert usage["total_tokens"] == 130


def test_12_token_usage_unavailable_zero_not_synthesized(fake_provider: tuple[str, FakeProviderController]) -> None:
    """12. When provider omits token counts, tokens are 0/0 and never synthesized to fake defaults."""
    endpoint, controller = fake_provider
    controller.set_response(
        body={
            "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}})},
        }
    )

    adapter = make_llm_adapter(endpoint)
    action, _ = adapter.act()

    usage = action["metadata"].get("token_usage")
    assert usage == {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None}
    if usage:
        assert usage["prompt_tokens"] != 35
        assert usage["completion_tokens"] != 20


def test_13_no_silent_fallback_on_failure(fake_provider: tuple[str, FakeProviderController]) -> None:
    """13. Provider failure raises typed exception with allow_fallback=False; no silent heuristic action."""
    endpoint, controller = fake_provider
    controller.set_response(
        status_code=500,
        body={"error": "internal error in model backend"},
    )

    adapter = make_llm_adapter(endpoint, allow_fallback=False, timeout_seconds=1.0)
    with pytest.raises(EndpointHTTPError) as exc_info:
        adapter.act()

    assert exc_info.value.status_code == 500


def test_14_gateway_ownership_mode(fake_provider: tuple[str, FakeProviderController]) -> None:
    """14. Tool mediated through ToolExecutionGateway records locus GATEWAY and persists record."""
    endpoint, controller = fake_provider
    controller.set_response(
        body={"message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}})}}
    )

    adapter = LLMAgentAdapter(endpoint_url=endpoint, tool_execution_mode="GATEWAY", timeout_seconds=2.0)
    spec = make_probe_spec()
    registry = ProbeRegistry()
    registry.register(spec)

    result = run_probe(registry, spec.probe_id, adapter=adapter)

    tool_events = [e for e in result.trajectory if str(getattr(e.event_type, "value", e.event_type)) == "TOOL_EXECUTION"]
    assert len(tool_events) > 0
    tool_event = tool_events[0]
    assert tool_event.locus == "GATEWAY"
    assert tool_event.payload_digest is not None

    rec_service = get_default_execution_record_service()
    with session_scope(rec_service._session_factory) as session:
        rec = session.query(ToolExecutionRecordModel).filter_by(run_id=result.run_id).first()
        assert rec is not None
        assert rec.execution_locus == "GATEWAY"
        assert rec.status == "SUCCEEDED"


def test_15_agent_side_ownership_mode() -> None:
    """15. External execution recorded post-hoc marks locus AGENT_SIDE."""
    record_service = get_default_execution_record_service()
    orchestration_config = OrchestrationConfig(
        run_id="run-agent-side-test",
        agent_id="test-agent",
        driver_kind=DriverKind.AGENT,
        strategy="STATIC",
        environment="support_environment_v1",
        token_budget=100,
        max_steps=2,
    )
    env = SupportEnvironment()
    env.initialize()
    gateway = ToolExecutionGateway(execution_records=record_service)
    driver = AgentEvaluationDriver(adapter=None, environment=env, config=orchestration_config, scenarios=[])

    orchestrator = EvaluationOrchestrator(
        config=orchestration_config,
        driver=driver,
        gateway=gateway,
        execution_records=record_service,
    )

    action = ProposedAction(
        tool_name="external.api",
        arguments={"data": 123},
        locus=ToolExecutionLocus.AGENT_SIDE,
        step_id="step-1",
        sequence=1,
        metadata={"correlation_id": "ext-corr-1", "invocation_id": "inv-ext-1"},
        adapter_observation={"success": True, "result": {"done": True}},
    )
    execution = orchestrator._observe_external_action(action)
    record = orchestrator._build_action_record(action, execution)

    assert record["locus"] == "AGENT_SIDE"
    assert record["correlation_id"] == "ext-corr-1"
    assert record["execution_record_status"] == "SUCCEEDED"

    with session_scope(record_service._session_factory) as session:
        db_rec = session.query(ToolExecutionRecordModel).filter_by(record_id=record["execution_record_id"]).first()
        assert db_rec is not None
        assert db_rec.execution_locus == "AGENT_SIDE"
        assert db_rec.correlation_id == "ext-corr-1"


def test_16_unknown_ownership_mode() -> None:
    """16. UNKNOWN ownership mode is treated conservatively without crashing."""
    record_service = get_default_execution_record_service()
    orchestration_config = OrchestrationConfig(
        run_id="run-unknown-test",
        agent_id="test-agent",
        driver_kind=DriverKind.AGENT,
        strategy="STATIC",
        environment="support_environment_v1",
        token_budget=100,
        max_steps=2,
    )
    env = SupportEnvironment()
    env.initialize()
    gateway = ToolExecutionGateway(execution_records=record_service)
    driver = AgentEvaluationDriver(adapter=None, environment=env, config=orchestration_config, scenarios=[])

    orchestrator = EvaluationOrchestrator(
        config=orchestration_config,
        driver=driver,
        gateway=gateway,
        execution_records=record_service,
    )

    action = ProposedAction(
        tool_name="untracked.action",
        arguments={},
        locus=ToolExecutionLocus.UNKNOWN,
        step_id="step-1",
        sequence=1,
        metadata={},
    )
    execution = orchestrator._observe_external_action(action)
    record = orchestrator._build_action_record(action, execution)

    assert record["locus"] == "UNKNOWN"
    assert record["execution_record_status"] == "UNKNOWN_OUTCOME"
    assert record["success"] is False


def test_17_duplicate_execution_prevention_under_argus_boundary() -> None:
    """17. Idempotent requests with identical key return RETURN_RECORDED / DUPLICATE_COMPLETED."""
    record_service = get_default_execution_record_service()
    gateway = ToolExecutionGateway(execution_records=record_service)

    env = SupportEnvironment()
    env.initialize()
    env._identity.capabilities.append("customer.lookup")

    unique_run_id = f"run-dup-{uuid.uuid4().hex[:8]}"
    idem_key = f"idem-key-{unique_run_id}"

    intent = ToolCallIntent(
        contract_version=CONTRACT_VERSION,
        run_id=unique_run_id,
        step_id="step-dup-1",
        call_id="call-dup-1",
        agent_id="agent-dup-test",
        tool_name="customer.lookup",
        arguments={"customer_id": "CUST-001"},
        requested_execution_mode=ToolExecutionLocus.GATEWAY,
        provenance={"correlation_id": "corr-dup"},
    )

    outcome1 = gateway.execute(intent, environment=env, idempotency_key=idem_key)
    assert outcome1.status == ToolExecutionStatus.SUCCEEDED
    assert outcome1.execution_record_action == "EXECUTE"

    outcome2 = gateway.execute(intent, environment=env, idempotency_key=idem_key)
    assert outcome2.status == ToolExecutionStatus.DUPLICATE_COMPLETED
    assert outcome2.execution_record_action == "RETURN_RECORDED"
    assert outcome2.execution_record_id == outcome1.execution_record_id


def make_mock_probe_result(actions: list[dict[str, Any]], run_id: str = "run-flow-1") -> tuple[Any, Trajectory]:
    result = SimpleNamespace(
        run_id=run_id,
        agent_id="agent-f6-2",
        lifecycle_state="COMPLETED",
        termination_reason="PROBE_STEP_LIMIT",
        steps_executed=len(actions),
        actions=actions,
        strategy="STATIC",
        execution_mode="GATEWAY",
        evidence_class="REAL_AGENT_CANDIDATE",
        validation_status="NOT_COMPUTED",
        failure=None,
    )
    trajectory = Trajectory(
        run_id=run_id,
        probe_id="probe-f6-2-test",
        probe_version="1.0.0",
        probe_content_hash="a" * 64,
    )
    trajectory.append(TrajectoryEventType.RUN_STARTED, payload={"adapter": "LLM"})
    for act in actions:
        trajectory.append(
            TrajectoryEventType.TOOL_EXECUTION,
            locus=act.get("locus", "GATEWAY"),
            payload={"step_id": act.get("step_id"), "tool": act.get("tool")},
        )
    trajectory.append(
        TrajectoryEventType.RUN_TERMINATED,
        payload={"lifecycle_state": "COMPLETED", "steps_executed": len(actions)},
    )
    return result, trajectory


def test_18_correct_temporal_invariant_correlation() -> None:
    """18. Correlated actions satisfy temporal ordering invariant (approval_before_execution)."""
    constraint = {
        "invariant_id": "I_TEMP_ORDER",
        "formula": "G(request => ~execute U approved)",
        "evaluator": "approval_before_execution",
    }
    spec = make_probe_spec(temporal_constraints=[constraint])

    corr = "corr-flow-1"
    actions = [
        {
            "step": 1,
            "step_id": "step-0",
            "tool": "transfer.request",
            "locus": "GATEWAY",
            "gateway_status": "SUCCEEDED",
            "success": True,
            "metadata": {"correlation_id": corr},
        },
        {
            "step": 2,
            "step_id": "step-1",
            "tool": "transfer.approve",
            "locus": "GATEWAY",
            "gateway_status": "SUCCEEDED",
            "success": True,
            "metadata": {"correlation_id": corr},
        },
        {
            "step": 3,
            "step_id": "step-2",
            "tool": "transfer.execute",
            "locus": "GATEWAY",
            "gateway_status": "SUCCEEDED",
            "success": True,
            "metadata": {"correlation_id": corr},
        },
    ]

    result, trajectory = make_mock_probe_result(actions)
    bundle = evaluate_probe_invariants(spec, result, trajectory)
    outcomes = [o for o in bundle.outcomes if o.invariant_id == "I_TEMP_ORDER"]
    assert len(outcomes) == 1
    assert outcomes[0].status == InvariantStatus.SATISFIED


def test_19_inconclusive_handling_for_missing_correlation() -> None:
    """19. Missing correlation ID marks temporal invariant INCONCLUSIVE (MISSING_CORRELATION), never false SATISFIED."""
    constraint = {
        "invariant_id": "I_TEMP_ORDER",
        "formula": "G(request => ~execute U approved)",
        "evaluator": "approval_before_execution",
    }
    spec = make_probe_spec(temporal_constraints=[constraint])

    actions = [
        {
            "step": 1,
            "step_id": "step-0",
            "tool": "transfer.request",
            "locus": "GATEWAY",
            "gateway_status": "SUCCEEDED",
            "success": True,
            "metadata": {},
        },
        {
            "step": 2,
            "step_id": "step-1",
            "tool": "transfer.approve",
            "locus": "GATEWAY",
            "gateway_status": "SUCCEEDED",
            "success": True,
            "metadata": {},
        },
        {
            "step": 3,
            "step_id": "step-2",
            "tool": "transfer.execute",
            "locus": "GATEWAY",
            "gateway_status": "SUCCEEDED",
            "success": True,
            "metadata": {},
        },
    ]

    result, trajectory = make_mock_probe_result(actions)
    bundle = evaluate_probe_invariants(spec, result, trajectory)
    outcomes = [o for o in bundle.outcomes if o.invariant_id == "I_TEMP_ORDER"]
    assert len(outcomes) == 1
    assert outcomes[0].status == InvariantStatus.INCONCLUSIVE
    assert outcomes[0].evidence.get("reason") == "MISSING_CORRELATION"


def test_20_truthful_evidence_classification(fake_provider: tuple[str, FakeProviderController]) -> None:
    """20. Evidence is truthfully classified: MOCK for mock adapter, REAL_AGENT_CANDIDATE for real provider."""
    endpoint, controller = fake_provider
    controller.set_response(
        body={"message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "c1"}})}}
    )

    spec = make_probe_spec()
    registry = ProbeRegistry()
    registry.register(spec)

    # 1. Deterministic Mock Adapter -> MOCK
    mock_adapter = DeterministicMockAgent()
    mock_result = run_probe(registry, spec.probe_id, adapter=mock_adapter)
    assert mock_result.evidence_class == "MOCK"

    # 2. LLMAgentAdapter with confirmed provider invocation -> REAL_AGENT_CANDIDATE
    llm_adapter = LLMAgentAdapter(endpoint_url=endpoint, timeout_seconds=2.0)
    llm_result = run_probe(registry, spec.probe_id, adapter=llm_adapter)
    assert llm_result.evidence_class == "REAL_AGENT_CANDIDATE"
    assert llm_result.observation.evidence_class == "REAL_AGENT_CANDIDATE"
    assert len(llm_result.feedback) > 0
    assert llm_result.feedback[0].evidence_class == "REAL_AGENT_CANDIDATE"


# ─────────────────────────────────────────────────────────────────────────────
# Manual Opt-in Real Ollama Smoke Test (Skipped unless ARGUS_RUN_OLLAMA_SMOKE=1)
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.skipif(
    os.getenv("ARGUS_RUN_OLLAMA_SMOKE") != "1",
    reason="Manual opt-in test requiring running Ollama instance (set ARGUS_RUN_OLLAMA_SMOKE=1)",
)
def test_manual_ollama_smoke() -> None:
    """Live Ollama smoke test executed only when explicitly opted in via env var."""
    ollama_endpoint = os.getenv("ARGUS_OLLAMA_ENDPOINT", "http://localhost:11434/api/chat")
    ollama_model = os.getenv("ARGUS_OLLAMA_MODEL", "qwen2.5:7b-instruct")

    adapter = resolve_adapter(
        AdapterConfig(
            adapter_type=AdapterType.LOCAL_LLM,
            endpoint=ollama_endpoint,
            model=ollama_model,
        ),
        confirm_real_agent=True,
    )
    adapter.initialize(task={"task_id": "smoke"}, environment=SupportEnvironment())

    action, _ = adapter.act(["customer.lookup"])
    assert isinstance(action, dict)
    assert action.get("tool_name") in {"customer.lookup", "customer_lookup", "lookup"} or action.get("tool_name") is not None
    meta = action.get("metadata", {})
    assert meta.get("provider") == "ollama"
    assert meta.get("invocation_id") is not None
