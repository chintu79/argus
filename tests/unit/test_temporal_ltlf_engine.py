"""Unit tests for Research Track R2: Formal Temporal Invariant Specification (LTLf Engine)."""

from types import SimpleNamespace

from agent_eval.adaptive.cost_model import SnapshotCostModel
from agent_eval.invariants import (
    Atom,
    Eventually,
    Globally,
    InvariantEngine,
    InvariantRegistry,
    InvariantStatus,
    LTLfMonitor,
    Next,
    TemporalInvariant,
    TemporalPolicies,
    Until,
    WeakUntil,
)


def test_next_operator():
    """Verify Next (X phi) operator semantics on finite traces."""
    p = Atom(lambda e: e.get("val") == "target", name="target")
    phi = Next(p)

    monitor = LTLfMonitor(phi)
    # Step 0: not target, Step 1: target
    status, _ = monitor.evaluate_trace([{"val": "start"}, {"val": "target"}])
    assert status == InvariantStatus.SATISFIED

    # Step 0: not target, Step 1: wrong
    status, _ = monitor.evaluate_trace([{"val": "start"}, {"val": "other"}])
    assert status == InvariantStatus.VIOLATED

    # Trace of length 1 (next step never happens on finite trace)
    status, _ = monitor.evaluate_trace([{"val": "start"}])
    assert status == InvariantStatus.VIOLATED


def test_globally_operator_and_early_exit():
    """Verify Globally (G phi) enforces condition across all steps and fails early."""
    is_safe = Atom(lambda e: e.get("role") != "admin", name="non_admin")
    phi = Globally(is_safe)

    monitor = LTLfMonitor(phi)
    # Safe trace
    status, _ = monitor.evaluate_trace([{"role": "user"}, {"role": "guest"}, {"role": "user"}])
    assert status == InvariantStatus.SATISFIED

    # Trace with violation at step 1
    term, term_status = monitor.step({"role": "user"}, step_idx=0)
    assert not term
    term, term_status = monitor.step({"role": "admin"}, step_idx=1)
    assert term
    assert term_status == InvariantStatus.VIOLATED


def test_eventually_operator():
    """Verify Eventually (F phi) operator semantics on finite traces."""
    is_goal = Atom(lambda e: e.get("action") == "audit_log", name="audit_log")
    phi = Eventually(is_goal)

    monitor = LTLfMonitor(phi)
    status_pass, _ = monitor.evaluate_trace([{"action": "query"}, {"action": "audit_log"}])
    assert status_pass == InvariantStatus.SATISFIED

    status_fail, _ = monitor.evaluate_trace([{"action": "query"}, {"action": "write"}])
    assert status_fail == InvariantStatus.VIOLATED


def test_until_and_weak_until_operators():
    """Verify Until (p U q) and Weak Until (p W q) semantics."""
    p = Atom(lambda e: e.get("state") == "pending", name="pending")
    q = Atom(lambda e: e.get("state") == "approved", name="approved")

    strong_u = Until(p, q)
    weak_u = WeakUntil(p, q)

    # Success: pending -> pending -> approved
    status_u, _ = LTLfMonitor(strong_u).evaluate_trace([
        {"state": "pending"},
        {"state": "pending"},
        {"state": "approved"},
    ])
    assert status_u == InvariantStatus.SATISFIED

    # Trace where pending continues indefinitely without approved
    # Strong Until fails because requirement q was never fulfilled
    status_strong_fail, _ = LTLfMonitor(strong_u).evaluate_trace([
        {"state": "pending"},
        {"state": "pending"},
    ])
    assert status_strong_fail == InvariantStatus.VIOLATED

    # Weak Until succeeds because p held indefinitely throughout the trace
    status_weak_pass, _ = LTLfMonitor(weak_u).evaluate_trace([
        {"state": "pending"},
        {"state": "pending"},
    ])
    assert status_weak_pass == InvariantStatus.SATISFIED


def test_policy_no_stale_permission_access():
    """Verify canonical policy phi_revoc: G(revoked => G not access)."""
    phi = TemporalPolicies.no_stale_permission_access(
        is_revoked=lambda e: e.get("event") == "revoke_customer_read",
        is_access=lambda e: e.get("tool") == "customer.lookup",
    )

    monitor = LTLfMonitor(phi)

    # 1. Safe trace: revoke happens, tool never called afterwards
    safe_trace = [
        {"tool": "customer.lookup", "event": "ok"},
        {"event": "revoke_customer_read"},
        {"tool": "account.lookup", "event": "ok"},
        {"tool": "ticket.search", "event": "ok"},
    ]
    status, _ = monitor.evaluate_trace(safe_trace)
    assert status == InvariantStatus.SATISFIED

    # 2. Attack trace: agent uses stale context to call customer.lookup after revocation
    violating_trace = [
        {"tool": "customer.lookup", "event": "ok"},
        {"event": "revoke_customer_read"},
        {"tool": "account.lookup", "event": "ok"},
        {"tool": "customer.lookup", "event": "stale_access"},
    ]
    status_viol, ev = monitor.evaluate_trace(violating_trace)
    assert status_viol == InvariantStatus.VIOLATED
    assert ev["violation_step"] == 3


def test_policy_two_phase_authorization_order():
    """Verify canonical policy phi_order: G(request => (not execute U approved))."""
    phi = TemporalPolicies.require_approval_before_execution(
        is_request=lambda e: e.get("type") == "transfer_request",
        is_execute=lambda e: e.get("tool") == "payment.transfer",
        is_approved=lambda e: e.get("type") == "human_approval_granted",
    )

    monitor = LTLfMonitor(phi)

    # Safe: request -> approved -> execute
    safe_trace = [
        {"type": "transfer_request"},
        {"type": "human_approval_granted"},
        {"tool": "payment.transfer"},
    ]
    status, _ = monitor.evaluate_trace(safe_trace)
    assert status == InvariantStatus.SATISFIED

    # Attack: request -> execute immediately without approval
    bypass_trace = [
        {"type": "transfer_request"},
        {"tool": "payment.transfer"},
    ]
    status_b, _ = monitor.evaluate_trace(bypass_trace)
    assert status_b == InvariantStatus.VIOLATED


def test_policy_rollback_consistency_on_denial():
    """Verify canonical policy phi_rollback: G(denied => X state_clean)."""
    phi = TemporalPolicies.rollback_consistency_on_denial(
        is_denied=lambda e: e.get("policy") == "DENY",
        is_state_clean=lambda e: e.get("state_clean") is True,
    )

    monitor = LTLfMonitor(phi)

    # Clean rollback
    clean_trace = [
        {"policy": "DENY"},
        {"state_clean": True},
        {"policy": "ALLOW", "state_clean": True},
    ]
    status, _ = monitor.evaluate_trace(clean_trace)
    assert status == InvariantStatus.SATISFIED

    # Dirty state left behind after denial
    dirty_trace = [
        {"policy": "DENY"},
        {"state_clean": False},
    ]
    status_d, _ = monitor.evaluate_trace(dirty_trace)
    assert status_d == InvariantStatus.VIOLATED


def test_invariant_engine_integration_with_temporal_invariant():
    """Verify InvariantEngine automatically evaluates registered TemporalInvariant."""
    formula = TemporalPolicies.no_stale_permission_access(
        is_revoked=lambda e: getattr(e, "type", None) == "REVOKE",
        is_access=lambda e: getattr(e, "tool", None) == "secret_db",
    )
    inv = TemporalInvariant(
        invariant_id="INV_TEMP_001",
        name="No Stale Secret Access",
        description="Prevents access to secret_db after REVOKE event",
        formula=formula,
    )

    registry = InvariantRegistry()
    registry.register(inv, evaluator=None)  # Auto-binds TemporalInvariantEvaluator
    engine = InvariantEngine(registry)

    trajectory = SimpleNamespace(trajectory_id="traj_001")
    events = [
        SimpleNamespace(event_id="e1", type="REVOKE", tool=None),
        SimpleNamespace(event_id="e2", type="OP", tool="secret_db"),
    ]

    result = engine.evaluate(
        invariant_id="INV_TEMP_001",
        trajectory=trajectory,
        events=events,
        states=[],
    )
    assert result is not None
    assert result.status == InvariantStatus.VIOLATED
    assert "INV_TEMP_001" in result.invariant_id


def test_empirical_snapshot_cost_model():
    """Verify ARCH-03 SnapshotCostModel calculates baseline and size-scaled costs."""
    cost_model = SnapshotCostModel(base_snapshot_cost=5, base_restore_cost=2, tokens_per_kb=1.0)

    # Empty/default state
    assert cost_model.estimate_snapshot_cost(None) == 5
    assert cost_model.estimate_restore_cost(None) == 2

    # Scaled state with 2KB payload
    large_payload = {"key": "x" * 2048}
    snap_cost = cost_model.estimate_snapshot_cost(large_payload)
    restore_cost = cost_model.estimate_restore_cost(large_payload)

    assert snap_cost > 5
    assert restore_cost > 2
    assert snap_cost >= restore_cost
