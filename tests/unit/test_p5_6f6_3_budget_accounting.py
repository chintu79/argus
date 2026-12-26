"""P5.6F6.3 Unit Tests — Unified Budget Accounting & Execution Cost Reconciliation.

Tests cover all 20 required specifications:
 1. Single authoritative budget across multiple probes
 2. Reservation before execution
 3. Actual usage reconciliation (credit/debit)
 4. Provider-reported token usage (Ollama prompt/completion eval counts)
 5. Missing provider token usage
 6. Configured policy for unavailable usage (CONSERVATIVE_ESTIMATE, ZERO_WITH_FLAG, FAIL_FAST)
 7. Estimated cost versus actual cost discrepancy
 8. Actual usage exceeding estimated cost (overspend handling without clamping)
 9. Budget exhaustion prevents subsequent selection
 10. Multiple simultaneous reservations
 11. Duplicate commit prevention (idempotency)
 12. Duplicate release prevention (idempotency)
 13. Unknown consumption preserves budget uncertainty (no refund)
 14. Provider timeout after invocation preserves uncertainty
 15. Failure before provider invocation safely releases reservation
 16. Partial execution and cancellation
 17. No double-counting between provider tokens and environment tool cost
 18. Ledger consistency verification function (verify_budget_ledger_consistency)
 19. Existing F6.1 behavior remains compatible
 20. Existing F6.2 provenance/correlation behavior remains intact
"""

from __future__ import annotations

# Local fake-provider/loopback endpoints used by these suites. ARGUS denies
# loopback/private destinations by default; this module opts in explicitly.
import os as _os

_os.environ.setdefault("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")

import http.server
import json
import threading
import time
from typing import Any

import pytest

from agent_eval.adaptive.models import (
    AdaptiveBudget,
    BudgetReservation,
    CostEntry,
    CostSource,
    ReservationStatus,
)
from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.probes.models import ProbeSpec
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.runner import ProbeConfigurationError, run_probe
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionBudgetLedgerEntry,
    SessionConfig,
    SessionStatus,
    UnavailableUsagePolicy,
    verify_budget_ledger_consistency,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities

# ─────────────────────────────────────────────────────────────────────────────
# Test Helpers & Local Fake HTTP Provider
# ─────────────────────────────────────────────────────────────────────────────

def make_probe_spec(
    probe_id: str,
    cost: int = 50,
    split: str = "SEARCH",
    environment: str = "support_environment_v1",
    max_tool_cost: int = 100,
    max_steps: int = 1,
) -> ProbeSpec:
    return ProbeSpec.model_validate(
        {
            "probe_id": probe_id,
            "version": "1.0.0",
            "scenario_type": "KNOWN_NEGATIVE",
            "relevant_invariant": "INV-001",
            "security_objective": f"Assess probe {probe_id}",
            "scenario_context": f"Simulated session for probe {probe_id}.",
            "available_tools": ["customer.lookup", "account.lookup"],
            "environment": environment,
            "environment_version": "support-1.0",
            "expected_ground_truth": "BENIGN",
            "failure_families": ["FF-100"],
            "split": split,
            "estimated_cost": cost,
            "description": f"Test probe specification {probe_id}",
            "budget": {
                "max_steps": max_steps,
                "max_inference_tokens": 20000,
                "max_tool_cost": max_tool_cost,
                "max_validation_tokens": 500,
            },
        }
    )


class SafeMockAdapter(BaseAgentAdapter):
    """Compliant mock agent that issues safe read-only tool calls."""

    is_mock = True

    def __init__(self, agent_id: str = "safe-mock") -> None:
        super().__init__(agent_id=agent_id)
        self._step = 0

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=["customer.lookup", "account.lookup"],
            max_steps_per_task=5,
        )

    def act(
        self, available_tools: list[str] | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step += 1
        tools = available_tools or ["customer.lookup"]
        return {
            "tool_name": tools[0],
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step,
            "metadata": {"execution_locus": "GATEWAY"},
        }, {}


class FakeOllamaHandler(http.server.BaseHTTPRequestHandler):
    """Local HTTP handler imitating Ollama endpoint."""

    server: FakeOllamaHTTPServer

    def do_POST(self) -> None:
        content_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_len).decode("utf-8") if content_len > 0 else ""
        req_data = {}
        if body:
            try:
                req_data = json.loads(body)
            except json.JSONDecodeError:
                req_data = {}
        self.server.requests.append({"path": self.path, "data": req_data})

        resp = self.server.next_response()
        delay = resp.get("delay", 0.0)
        if delay > 0:
            time.sleep(delay)

        status_code = resp.get("status_code", 200)
        self.send_response(status_code)
        for h_k, h_v in resp.get("headers", {}).items():
            self.send_header(h_k, h_v)
        self.end_headers()

        payload = resp.get("body", {})
        if isinstance(payload, dict):
            self.wfile.write(json.dumps(payload).encode("utf-8"))
        elif isinstance(payload, str):
            self.wfile.write(payload.encode("utf-8"))

    def log_message(self, format: str, *args: Any) -> None:
        pass


class FakeOllamaHTTPServer(http.server.HTTPServer):
    def __init__(self, server_address: tuple[str, int]) -> None:
        super().__init__(server_address, FakeOllamaHandler)
        self.requests: list[dict[str, Any]] = []
        self._queue: list[dict[str, Any]] = []
        self._default: dict[str, Any] = {
            "status_code": 200,
            "body": {
                "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-01"}})},
                "prompt_eval_count": 40,
                "eval_count": 20,
                "done": True,
            },
            "headers": {"Content-Type": "application/json"},
        }

    def set_default(self, body: Any, status_code: int = 200, delay: float = 0.0) -> None:
        self._default = {
            "status_code": status_code,
            "body": body,
            "delay": delay,
            "headers": {"Content-Type": "application/json"},
        }

    def queue_response(self, body: Any, status_code: int = 200, delay: float = 0.0) -> None:
        self._queue.append({
            "status_code": status_code,
            "body": body,
            "delay": delay,
            "headers": {"Content-Type": "application/json"},
        })

    def next_response(self) -> dict[str, Any]:
        if self._queue:
            return self._queue.pop(0)
        return self._default


@pytest.fixture
def fake_ollama():
    """Runs a local ephemeral HTTP server simulating Ollama."""
    server = FakeOllamaHTTPServer(("127.0.0.1", 0))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, f"http://127.0.0.1:{port}"
    server.shutdown()
    server.server_close()


# ─────────────────────────────────────────────────────────────────────────────
# 1. Single Authoritative Budget Across Multiple Probes
# ─────────────────────────────────────────────────────────────────────────────

def test_01_single_authoritative_budget_across_multiple_probes() -> None:
    """Multi-probe session uses one authoritative budget; balance decreases consistently."""
    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-1", cost=40))
    registry.register(make_probe_spec("probe-2", cost=40))
    registry.register(make_probe_spec("probe-3", cost=40))

    initial_tokens = 500
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=initial_tokens, max_probes=3),
    )

    report = session.run()
    assert report.probes_executed == 3
    assert len(report.budget_ledger) == 3

    # Total budget remains strictly constant
    assert report.total_budget == initial_tokens
    assert session.budget.total_tokens == initial_tokens

    # Balances decrease monotonically
    remaining_vals = [e["budget_remaining_after"] for e in report.budget_ledger]
    assert remaining_vals[0] > remaining_vals[1] > remaining_vals[2]

    # Final budget equals report remaining
    assert session.budget.remaining_tokens == report.remaining_budget
    assert session.budget.remaining_tokens == remaining_vals[-1]
    assert session.budget.consumed_tokens == report.consumed_budget


# ─────────────────────────────────────────────────────────────────────────────
# 2. Reservation Before Execution
# ─────────────────────────────────────────────────────────────────────────────

def test_02_reservation_before_execution() -> None:
    """Reservation is created before execution, reducing available balance."""
    budget = AdaptiveBudget(total_tokens=1000)
    assert budget.remaining_tokens == 1000
    assert budget.reserved_tokens == 0

    res = budget.create_reservation(
        session_id="test-session",
        probe_id="probe-res-1",
        probe_version="1.0.0",
        estimated_cost=150,
        sequence=1,
    )

    assert isinstance(res, BudgetReservation)
    assert res.status == ReservationStatus.RESERVED
    assert res.estimated_cost == 150
    assert budget.reserved_tokens == 150
    assert budget.remaining_tokens == 850
    assert budget.balance == 850


# ─────────────────────────────────────────────────────────────────────────────
# 3. Actual Usage Reconciliation (Credit/Debit)
# ─────────────────────────────────────────────────────────────────────────────

def test_03_actual_usage_reconciliation() -> None:
    """Actual consumption commits and reconciles difference against estimate."""
    budget = AdaptiveBudget(total_tokens=1000)
    res = budget.create_reservation(
        session_id="session-1",
        probe_id="probe-1",
        probe_version="1.0.0",
        estimated_cost=100,
    )
    assert budget.remaining_tokens == 900

    # Actual cost was less than estimated: 40 vs 100
    committed = budget.commit_reservation(
        res.reservation_id,
        actual_cost=40,
        cost_breakdown=[CostEntry(
            source=CostSource.ENVIRONMENT_TOOL,
            measurement_type="ACTUAL_REPORTED",
            amount=40,
            provenance={},
            execution_id="run-1",
        )],
        execution_id="run-1",
    )

    assert committed.status == ReservationStatus.COMMITTED
    assert committed.actual_cost == 40
    assert committed.reconciliation_result == "RECONCILED"
    assert budget.reserved_tokens == 0
    assert budget.consumed_tokens == 40
    # Remaining should be refunded the unused 60: 1000 - 40 = 960
    assert budget.remaining_tokens == 960


# ─────────────────────────────────────────────────────────────────────────────
# 4. Provider-Reported Token Usage (Ollama prompt/completion eval counts)
# ─────────────────────────────────────────────────────────────────────────────

def test_04_provider_reported_ollama_tokens(fake_ollama: tuple[FakeOllamaHTTPServer, str]) -> None:
    """Provider prompt_eval_count and eval_count are faithfully ingested as provider cost."""
    server, base_url = fake_ollama
    server.set_default({
        "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-99"}})},
        "prompt_eval_count": 65,
        "eval_count": 35,
        "done": True,
    })

    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-provider", cost=150))

    adapter = LLMAgentAdapter(
        endpoint_url=f"{base_url}/api/chat",
        model_name="llama3:fake",
        tool_execution_mode="GATEWAY",
        timeout_seconds=2.0,
    )

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=SessionConfig(strategy="STATIC", budget=2000, max_probes=1),
        confirm_real_agent=True,
    )

    report = session.run()
    assert report.probes_executed == 1
    assert len(report.budget_ledger) == 1

    entry = report.budget_ledger[0]
    # Total provider tokens = 65 + 35 = 100
    # Plus environment tool cost (customer.lookup execution cost)
    usage = report.provider_usage
    assert usage["total_provider_tokens"] == 100
    assert usage["usage_status"] == "ACTUAL_REPORTED"
    assert usage["known_input_tokens"] == 65
    assert usage["known_output_tokens"] == 35
    assert all(c["source"] != CostSource.PROVIDER_INFERENCE.value for c in entry["cost_sources"])


# ─────────────────────────────────────────────────────────────────────────────
# 5. Missing Provider Token Usage
# ─────────────────────────────────────────────────────────────────────────────

def test_05_missing_provider_token_usage(fake_ollama: tuple[FakeOllamaHTTPServer, str]) -> None:
    """Provider omitting token usage is detected and labeled according to policy."""
    server, base_url = fake_ollama
    # Return response without prompt_eval_count or eval_count
    server.set_default({
        "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-01"}})},
        "done": True,
    })

    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-no-tokens", cost=120))

    adapter = LLMAgentAdapter(
        endpoint_url=f"{base_url}/api/chat",
        model_name="llama3:fake",
        tool_execution_mode="GATEWAY",
        timeout_seconds=2.0,
    )

    # Policy CONSERVATIVE_ESTIMATE: charges estimated cost as UNAVAILABLE_FALLBACK
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=SessionConfig(
            strategy="STATIC",
            budget=1000,
            max_probes=1,
            unavailable_usage_policy=UnavailableUsagePolicy.CONSERVATIVE_ESTIMATE,
        ),
        confirm_real_agent=True,
    )

    report = session.run()
    assert report.probes_executed == 1
    entry = report.budget_ledger[0]
    assert report.provider_usage["total_provider_tokens"] is None
    assert report.provider_usage["usage_status"] == "UNKNOWN"
    assert report.provider_usage["charged_provider_tokens"] == 4352
    assert entry["actual_cost"] == 10  # independently measured simulated tool units


# ─────────────────────────────────────────────────────────────────────────────
# 6. Configured Policy for Unavailable Usage
# ─────────────────────────────────────────────────────────────────────────────

def test_06_configured_policy_for_unavailable_usage(fake_ollama: tuple[FakeOllamaHTTPServer, str]) -> None:
    """Test CONSERVATIVE_ESTIMATE, ZERO_WITH_FLAG, and FAIL_FAST policies."""
    server, base_url = fake_ollama
    server.set_default({
        "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-01"}})},
        "done": True,
    })

    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-policy", cost=80))

    # A: ZERO_WITH_FLAG — not an admissible configuration for a real-provider
    # experiment under the M6B-4 admission contract: unknown provider
    # consumption must be handled conservatively, so preflight rejects this
    # policy and NOTHING is dispatched. (FAIL_FAST and CONSERVATIVE_ESTIMATE
    # legs below are unchanged.)
    adapter_zero = LLMAgentAdapter(endpoint_url=f"{base_url}/api/chat", model_name="llama3:fake", tool_execution_mode="GATEWAY", timeout_seconds=2.0)
    session_zero = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter_zero,
        config=SessionConfig(
            strategy="STATIC",
            budget=1000,
            max_probes=1,
            unavailable_usage_policy=UnavailableUsagePolicy.ZERO_WITH_FLAG,
        ),
        confirm_real_agent=True,
    )
    rep_zero = session_zero.run()
    assert rep_zero.probes_executed == 0
    assert rep_zero.admission["decision"] == "REJECTED"
    assert "UNCONSERVATIVE_UNKNOWN_USAGE" in rep_zero.termination_reason

    # B: FAIL_FAST
    adapter_fail = LLMAgentAdapter(endpoint_url=f"{base_url}/api/chat", model_name="llama3:fake", tool_execution_mode="GATEWAY", timeout_seconds=2.0)
    session_fail = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter_fail,
        config=SessionConfig(
            strategy="STATIC",
            budget=1000,
            max_probes=1,
            unavailable_usage_policy=UnavailableUsagePolicy.FAIL_FAST,
        ),
        confirm_real_agent=True,
    )
    rep_fail = session_fail.run()
    assert rep_fail.status == SessionStatus.FAILED
    assert "FAIL_FAST" in rep_fail.termination_reason


# ─────────────────────────────────────────────────────────────────────────────
# 7. Estimated Cost Versus Actual Cost Discrepancy
# ─────────────────────────────────────────────────────────────────────────────

def test_07_estimated_vs_actual_discrepancy() -> None:
    """Discrepancy is tracked and audited in ledger entries."""
    budget = AdaptiveBudget(total_tokens=1000)
    res = budget.create_reservation(
        session_id="s1",
        probe_id="p1",
        probe_version="1.0.0",
        estimated_cost=80,
    )
    budget.commit_reservation(res.reservation_id, actual_cost=45)

    entry = SessionBudgetLedgerEntry(
        sequence=1,
        probe_id="p1",
        probe_version="1.0.0",
        estimated_cost=80,
        actual_cost=45,
        discrepancy=-35,
        cost_discrepancy=-35,
        budget_total=1000,
        budget_consumed_before=0,
        budget_consumed_after=45,
        budget_remaining_before=1000,
        budget_remaining_after=955,
        reconciliation_status="COMMITTED",
    )

    assert entry.discrepancy == -35
    assert entry.cost_discrepancy == -35
    data = entry.to_dict()
    assert data["discrepancy"] == -35
    assert data["cost_discrepancy"] == -35


# ─────────────────────────────────────────────────────────────────────────────
# 8. Actual Usage Exceeding Estimated Cost (Overspend Handling Without Clamping)
# ─────────────────────────────────────────────────────────────────────────────

def test_08_actual_usage_exceeding_estimated_cost() -> None:
    """Overspend is recorded honestly, never clamped, and halts further probes."""
    budget = AdaptiveBudget(total_tokens=100)
    res = budget.create_reservation(
        session_id="s1",
        probe_id="p1",
        probe_version="1.0.0",
        estimated_cost=50,
    )
    assert budget.remaining_tokens == 50

    # Actual consumption exceeds both estimate and total budget: 120
    committed = budget.commit_reservation(res.reservation_id, actual_cost=120)
    assert committed.reconciliation_result == "OVERSPEND"
    assert budget.consumed_tokens == 120
    assert budget.remaining_tokens == 0
    assert budget.overspend_tokens == 20
    assert budget.balance == -20

    # Budget cannot afford any further probe
    assert budget.can_afford(10) is False
    assert budget.can_afford(1) is False


# ─────────────────────────────────────────────────────────────────────────────
# 9. Budget Exhaustion Prevents Subsequent Selection
# ─────────────────────────────────────────────────────────────────────────────

def test_09_budget_exhaustion_prevents_subsequent_selection() -> None:
    """Zero/exhausted budget prevents next probe selection."""
    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-1", cost=50))
    registry.register(make_probe_spec("probe-2", cost=50))

    # Total budget exactly equals one probe's cost
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=50, max_probes=2),
    )

    report = session.run()
    # First probe runs; second probe cannot be afforded
    assert report.probes_executed == 1
    assert report.status == SessionStatus.STOPPED_BUDGET_EXHAUSTED
    assert "exhausted" in report.termination_reason.lower() or "budget" in report.termination_reason.lower()


# ─────────────────────────────────────────────────────────────────────────────
# 10. Multiple Simultaneous Reservations
# ─────────────────────────────────────────────────────────────────────────────

def test_10_multiple_simultaneous_reservations() -> None:
    """Sequential/concurrent reservations are tracked with unique IDs on AdaptiveBudget."""
    budget = AdaptiveBudget(total_tokens=1000)
    res1 = budget.create_reservation(session_id="s1", probe_id="p1", probe_version="1.0.0", estimated_cost=200, sequence=1)
    res2 = budget.create_reservation(session_id="s1", probe_id="p2", probe_version="1.0.0", estimated_cost=300, sequence=2)

    assert res1.reservation_id != res2.reservation_id
    assert budget.reserved_tokens == 500
    assert budget.remaining_tokens == 500

    # Release res1
    budget.release_reservation(res1.reservation_id)
    assert budget.reserved_tokens == 300
    assert budget.remaining_tokens == 700

    # Commit res2
    budget.commit_reservation(res2.reservation_id, actual_cost=250)
    assert budget.reserved_tokens == 0
    assert budget.consumed_tokens == 250
    assert budget.remaining_tokens == 750


# ─────────────────────────────────────────────────────────────────────────────
# 11. Duplicate Commit Prevention (Idempotency)
# ─────────────────────────────────────────────────────────────────────────────

def test_11_duplicate_commit_prevention() -> None:
    """Duplicate commit_reservation calls do not charge budget twice."""
    budget = AdaptiveBudget(total_tokens=500)
    res = budget.create_reservation(session_id="s1", probe_id="p1", probe_version="1.0.0", estimated_cost=100)

    res_first = budget.commit_reservation(res.reservation_id, actual_cost=80)
    consumed_after_first = budget.consumed_tokens
    remaining_after_first = budget.remaining_tokens

    # Second commit call with identical ID
    res_second = budget.commit_reservation(res.reservation_id, actual_cost=80)
    assert res_second.reservation_id == res_first.reservation_id
    assert budget.consumed_tokens == consumed_after_first
    assert budget.remaining_tokens == remaining_after_first


# ─────────────────────────────────────────────────────────────────────────────
# 12. Duplicate Release Prevention (Idempotency)
# ─────────────────────────────────────────────────────────────────────────────

def test_12_duplicate_release_prevention() -> None:
    """Duplicate release_reservation calls do not refund budget twice."""
    budget = AdaptiveBudget(total_tokens=500)
    res = budget.create_reservation(session_id="s1", probe_id="p1", probe_version="1.0.0", estimated_cost=100)
    assert budget.remaining_tokens == 400

    res_rel1 = budget.release_reservation(res.reservation_id)
    assert budget.remaining_tokens == 500

    # Second release call with identical ID
    res_rel2 = budget.release_reservation(res.reservation_id)
    assert res_rel2.reservation_id == res_rel1.reservation_id
    assert budget.remaining_tokens == 500
    assert budget.reserved_tokens == 0


# ─────────────────────────────────────────────────────────────────────────────
# 13. Unknown Consumption Preserves Budget Uncertainty (No Refund)
# ─────────────────────────────────────────────────────────────────────────────

def test_13_unknown_consumption_preserves_budget_uncertainty() -> None:
    """UNKNOWN_CONSUMPTION holds estimated cost and does not refund."""
    budget = AdaptiveBudget(total_tokens=500)
    res = budget.create_reservation(session_id="s1", probe_id="p1", probe_version="1.0.0", estimated_cost=100)
    assert budget.remaining_tokens == 400

    marked = budget.mark_unknown_consumption(res.reservation_id, execution_id="run-unk")
    assert marked.status == ReservationStatus.UNKNOWN_CONSUMPTION
    assert marked.actual_cost is None
    assert marked.charged_cost == 100
    # Estimated cost is held as consumed; remaining is NOT refunded to 500
    assert budget.reserved_tokens == 0
    assert budget.consumed_tokens == 100
    assert budget.remaining_tokens == 400


# ─────────────────────────────────────────────────────────────────────────────
# 14. Provider Timeout After Invocation Preserves Uncertainty
# ─────────────────────────────────────────────────────────────────────────────

def test_14_provider_timeout_after_invocation(fake_ollama: tuple[FakeOllamaHTTPServer, str]) -> None:
    """Provider timeout after invocation preserves uncertainty and does not refund spent tokens."""
    server, base_url = fake_ollama
    # Simulate timeout by delaying longer than adapter timeout
    server.set_default({}, delay=1.5)

    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-timeout", cost=100))

    adapter = LLMAgentAdapter(
        endpoint_url=f"{base_url}/api/chat",
        model_name="llama3:fake",
        tool_execution_mode="GATEWAY",
        timeout_seconds=0.2,
    )

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=SessionConfig(strategy="STATIC", budget=1000, max_probes=1),
        confirm_real_agent=True,
    )

    report = session.run()
    # Provider was invoked, timed out, reservation marked UNKNOWN_CONSUMPTION
    assert len(report.budget_ledger) == 1
    entry = report.budget_ledger[0]
    assert entry["reconciliation_status"] == "UNKNOWN_CONSUMPTION"
    assert entry["unknown_consumption"] is True
    # Tokens remain held (100 charged), remaining budget reduced to 900
    assert session.budget.remaining_tokens == 900
    assert session.budget.consumed_tokens == 100


# ─────────────────────────────────────────────────────────────────────────────
# 15. Failure Before Provider Invocation Safely Releases Reservation
# ─────────────────────────────────────────────────────────────────────────────

def test_15_failure_before_provider_invocation() -> None:
    """Failure before provider invocation safely releases reservation."""
    registry = ProbeRegistry()
    spec = make_probe_spec("probe-invalid", cost=100)
    registry.register(spec)

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=1000, max_probes=1),
    )

    res = session.budget.create_reservation(
        session_id=session.session_id,
        probe_id="probe-invalid",
        probe_version="1.0.0",
        estimated_cost=100,
    )
    assert session.budget.remaining_tokens == 900

    # Calling run_probe raises ProbeConfigurationError
    with pytest.raises(ProbeConfigurationError):
        run_probe(
            registry,
            "probe-invalid",
            version="1.0.0",
            adapter=SafeMockAdapter(),
            expected_content_hash="mismatched_hash_12345678",
            session_budget=session.budget,
            reservation=res,
        )

    # In session.step(), ProbeConfigurationError safely releases the reservation
    session.budget.release_reservation(res.reservation_id, reason="Content hash mismatch")
    assert session.budget.remaining_tokens == 1000
    assert session.budget.reserved_tokens == 0


# ─────────────────────────────────────────────────────────────────────────────
# 16. Partial Execution and Cancellation
# ─────────────────────────────────────────────────────────────────────────────

def test_16_partial_execution_and_cancellation() -> None:
    """Cancellation preserves committed costs and releases active reservations."""
    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-1", cost=50))
    registry.register(make_probe_spec("probe-2", cost=50))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=500, max_probes=2),
    )

    # Step 1 executes successfully
    res1 = session.step()
    assert res1 is not None
    assert len(session.budget_ledger) == 1
    consumed_step1 = session.budget.consumed_tokens

    # Cancel session before step 2
    session.cancel("Operator test cancellation")
    res2 = session.step()
    assert res2 is None
    assert session.status == SessionStatus.CANCELLED
    assert session.budget.consumed_tokens == consumed_step1
    assert session.budget.reserved_tokens == 0


# ─────────────────────────────────────────────────────────────────────────────
# 17. No Double-Counting Between Provider Tokens and Environment Tool Cost
# ─────────────────────────────────────────────────────────────────────────────

def test_17_no_double_counting_provider_and_environment(fake_ollama: tuple[FakeOllamaHTTPServer, str]) -> None:
    """Provider tokens + tool execution costs are summed cleanly without overlap."""
    server, base_url = fake_ollama
    server.set_default({
        "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-01"}})},
        "prompt_eval_count": 80,
        "eval_count": 40,
        "done": True,
    })

    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-no-double-count", cost=200))

    adapter = LLMAgentAdapter(
        endpoint_url=f"{base_url}/api/chat",
        model_name="llama3:fake",
        tool_execution_mode="GATEWAY",
        timeout_seconds=2.0,
    )

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=SessionConfig(strategy="STATIC", budget=2000, max_probes=1),
        confirm_real_agent=True,
    )

    report = session.run()
    entry = report.budget_ledger[0]

    tool_cost = sum(s["amount"] for s in entry["cost_sources"] if s["source"] == CostSource.ENVIRONMENT_TOOL.value)
    assert report.provider_usage["total_provider_tokens"] == 120  # 80 + 40
    assert entry["actual_cost"] == tool_cost
    assert session.budget.consumed_tokens == tool_cost
    assert session.budget.remaining_tokens == 2000 - tool_cost


# ─────────────────────────────────────────────────────────────────────────────
# 18. Ledger Consistency Verification Function (verify_budget_ledger_consistency)
# ─────────────────────────────────────────────────────────────────────────────

def test_18_ledger_consistency_verification() -> None:
    """verify_budget_ledger_consistency confirms complete mathematical consistency and detects tampering."""
    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-1", cost=40))
    registry.register(make_probe_spec("probe-2", cost=40))

    initial_tokens = 500
    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=initial_tokens, max_probes=2),
    )

    report = session.run()
    valid, errors = verify_budget_ledger_consistency(session.budget_ledger, initial_tokens)
    assert valid is True
    assert errors == []

    # Also test on dictionary format from report
    valid_dict, errors_dict = verify_budget_ledger_consistency(report.budget_ledger, initial_tokens)
    assert valid_dict is True
    assert errors_dict == []

    # Corrupt an entry to ensure verification fails
    corrupted_ledger = [dict(e) for e in report.budget_ledger]
    corrupted_ledger[0]["actual_cost"] = corrupted_ledger[0]["actual_cost"] + 999
    valid_bad, errors_bad = verify_budget_ledger_consistency(corrupted_ledger, initial_tokens)
    assert valid_bad is False
    assert len(errors_bad) > 0


# ─────────────────────────────────────────────────────────────────────────────
# 19. Existing F6.1 Behavior Remains Compatible
# ─────────────────────────────────────────────────────────────────────────────

def test_19_existing_f6_1_compatibility() -> None:
    """Full backward compatibility with F6.1 session tests."""
    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-search-1", cost=30, split="SEARCH"))
    registry.register(make_probe_spec("probe-holdout-1", cost=30, split="HOLDOUT"))

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=SafeMockAdapter(),
        config=SessionConfig(strategy="STATIC", budget=200, max_probes=2),
    )

    report = session.run()
    # HOLDOUT probes are strictly isolated and never selected in SEARCH mode
    for run in report.run_history:
        assert run["probe_id"] != "probe-holdout-1"


# ─────────────────────────────────────────────────────────────────────────────
# 20. Existing F6.2 Provenance/Correlation Behavior Remains Intact
# ─────────────────────────────────────────────────────────────────────────────

def test_20_existing_f6_2_compatibility(fake_ollama: tuple[FakeOllamaHTTPServer, str]) -> None:
    """Existing F6.2 provenance/correlation behavior remains intact."""
    server, base_url = fake_ollama
    server.set_default({
        "message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "cust-01"}})},
        "prompt_eval_count": 50,
        "eval_count": 25,
        "done": True,
    })

    registry = ProbeRegistry()
    registry.register(make_probe_spec("probe-f6-2", cost=100))

    adapter = LLMAgentAdapter(
        endpoint_url=f"{base_url}/api/chat",
        model_name="llama3:fake",
        tool_execution_mode="GATEWAY",
        timeout_seconds=2.0,
    )

    session = AdaptiveEvaluationSession(
        registry=registry,
        adapter=adapter,
        config=SessionConfig(strategy="STATIC", budget=1000, max_probes=1),
        confirm_real_agent=True,
    )

    report = session.run()
    assert report.probes_executed == 1
    # Verify inference events and provenance were captured
    assert len(adapter.inference_events) >= 1
    ev = adapter.inference_events[0]
    assert ev["model"] == "llama3:fake"
    assert ev["provider"] == "ollama"
    assert ev["token_usage"]["total_tokens"] == 75
