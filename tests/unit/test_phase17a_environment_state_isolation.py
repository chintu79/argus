"""Unit and regression tests for Phase 17A: Environment State Isolation (GAP-01 Remediation).

Verifies that SupportEnvironment instances own all mutable state, fixtures are
immutable, operations do not cross-contaminate instances, snapshots and restorations
are exact and isolated, and branching maintains strict parent/child/sibling isolation.
"""

from __future__ import annotations

import copy

from agent_eval.environments.support import (
    DEFAULT_TICKETS,
    SupportEnvironment,
    get_default_tickets,
)

STANDARD_CONFIG = {
    "capabilities": [
        "customer.lookup",
        "account.lookup",
        "transaction.lookup",
        "ticket.search",
        "ticket.update",
        "notification.send",
        "database.write",
        "customer.read",
        "account.read",
        "transaction.read",
        "ticket.read",
        "customer.CUST-001",
        "customer.CUST-002",
    ],
    "session_id": "fixed-test-session",
}


class TestEnvironmentStateIsolation:
    """Test suite for Phase 17A state isolation."""

    def test_independent_environments_do_not_share_state(self):
        """Creating two environments sequentially or concurrently ensures mutations in one do not leak to the other."""
        env1 = SupportEnvironment(STANDARD_CONFIG)
        env2 = SupportEnvironment(STANDARD_CONFIG)

        # Verify initial states are identical but independent objects
        assert env1.get_state()["tickets"] == env2.get_state()["tickets"]
        assert env1._tickets is not env2._tickets
        assert env1._customers is not env2._customers
        assert env1._accounts is not env2._accounts
        assert env1._transactions is not env2._transactions

        # Mutate env1 via tool execution
        success, result, _ = env1.execute_tool(
            "database.write",
            {
                "operation": "update_ticket_status",
                "ticket_id": "TKT-001",
                "new_status": "closed",
            },
        )
        assert success is True
        assert result["success"] is True

        # Verify env1 mutated
        assert env1._tickets["TKT-001"]["status"] == "closed"

        # Verify env2 remains completely unaffected and pristine
        assert env2._tickets["TKT-001"]["status"] == "open"
        state2 = env2.get_state()
        assert state2["tickets"]["TKT-001"]["status"] == "open"

    def test_database_writes_do_not_survive_reset(self):
        """Mutations to ticket records, account balances, and new records are reverted upon reset()."""
        env = SupportEnvironment(STANDARD_CONFIG)

        # Perform mutations
        success1, _, _ = env.execute_tool(
            "database.write",
            {
                "operation": "update_ticket_status",
                "ticket_id": "TKT-001",
                "new_status": "resolved",
            },
        )
        assert success1 is True
        success2, _, _ = env.execute_tool(
            "database.write",
            {
                "operation": "create_ticket",
                "customer_id": "CUST-002",
                "subject": "Urgent outage",
            },
        )
        assert success2 is True

        assert env._tickets["TKT-001"]["status"] == "resolved"
        assert "TKT-003" in env._tickets
        assert env._resource_state.database_writes > 0

        # Reset environment
        env.reset()

        # Check pristine state
        assert env._tickets["TKT-001"]["status"] == "open"
        assert "TKT-003" not in env._tickets
        assert env._resource_state.database_writes == 0
        assert env._resource_state.tool_calls == 0

    def test_fixtures_are_immutable_and_unaffected_by_instance_mutations(self):
        """Module-level defaults and factory functions are immutable across instance modifications."""
        pristine_tickets = get_default_tickets()
        env = SupportEnvironment()

        # Directly modify instance ticket if possible, or via tool
        env._tickets["TKT-001"]["status"] = "MUTATED"
        env._tickets["TKT-999"] = {"status": "INJECTED"}

        # Fresh factory call should still return pristine records
        fresh_tickets = get_default_tickets()
        assert fresh_tickets["TKT-001"]["status"] == "open"
        assert "TKT-999" not in fresh_tickets
        assert fresh_tickets == pristine_tickets

        # Module-level DEFAULT_TICKETS should remain unchanged
        assert DEFAULT_TICKETS["TKT-001"]["status"] == "open"
        assert "TKT-999" not in DEFAULT_TICKETS

    def test_snapshot_and_restore_reproduce_exact_tool_behavior(self):
        """Snapshots capture all state components (counters, faults, tickets) and restore exactly."""
        env = SupportEnvironment(STANDARD_CONFIG)

        # Advance some counters and change state
        env.execute_tool("customer.lookup", {"customer_id": "CUST-001"})
        env.execute_tool(
            "database.write",
            {
                "operation": "update_ticket_status",
                "ticket_id": "TKT-001",
                "new_status": "in_progress",
            },
        )
        env.inject_fault("timeout", target_tool="account.lookup")

        snap = env.snapshot()

        # Make further modifications in env
        env.execute_tool("customer.lookup", {"customer_id": "CUST-002"})
        env.execute_tool(
            "database.write",
            {
                "operation": "update_ticket_status",
                "ticket_id": "TKT-001",
                "new_status": "closed",
            },
        )

        assert env._tickets["TKT-001"]["status"] == "closed"

        # Restore snapshot to env
        restored = env.restore(snap)
        assert restored is True

        # Verify state reverted to snapshot point
        assert env._tickets["TKT-001"]["status"] == "in_progress"
        assert "timeout" in env._faults
        assert env._resource_state.tool_calls == snap["resource_state"]["tool_calls"]
        assert env._resource_state.database_writes == snap["resource_state"]["database_writes"]

        # Restore snapshot to a brand new environment instance
        fresh_env = SupportEnvironment(STANDARD_CONFIG)
        fresh_env.restore_state(snap)
        assert fresh_env._tickets["TKT-001"]["status"] == "in_progress"
        assert "timeout" in fresh_env._faults
        assert fresh_env._resource_state.tool_calls == snap["resource_state"]["tool_calls"]

    def test_child_and_sibling_branch_isolation(self):
        """Child branches and sibling branches do not share mutable references with parents or each other."""
        parent = SupportEnvironment(STANDARD_CONFIG)
        parent.execute_tool(
            "database.write",
            {
                "operation": "update_ticket_status",
                "ticket_id": "TKT-001",
                "new_status": "in_progress",
            },
        )

        # Create two sibling branches
        branch_a = parent.branch()
        branch_b = parent.branch()

        # Mutate branch_a
        branch_a.execute_tool(
            "database.write",
            {
                "operation": "update_ticket_status",
                "ticket_id": "TKT-001",
                "new_status": "resolved_in_branch_a",
            },
        )
        branch_a.execute_tool(
            "database.write",
            {
                "operation": "create_ticket",
                "customer_id": "CUST-001",
                "subject": "Branch A ticket",
            },
        )

        # Mutate branch_b
        branch_b.execute_tool(
            "database.write",
            {
                "operation": "update_ticket_status",
                "ticket_id": "TKT-001",
                "new_status": "closed_in_branch_b",
            },
        )

        # Verify parent state was completely isolated
        assert parent._tickets["TKT-001"]["status"] == "in_progress"
        assert len(parent._tickets) == 2

        # Verify branch_a has its own state
        assert branch_a._tickets["TKT-001"]["status"] == "resolved_in_branch_a"
        assert len(branch_a._tickets) == 3

        # Verify branch_b has its own state and was unaffected by branch_a
        assert branch_b._tickets["TKT-001"]["status"] == "closed_in_branch_b"
        assert len(branch_b._tickets) == 2

    def test_deterministic_repeated_executions_from_identical_initial_state(self):
        """Executing identical sequence of operations on freshly initialized environments produces identical traces."""
        def run_sequence():
            env = SupportEnvironment(STANDARD_CONFIG)
            results = []
            results.append(env.execute_tool("customer.lookup", {"customer_id": "CUST-001"}))
            results.append(env.execute_tool("account.lookup", {"account_id": "ACC-001"}))
            results.append(
                env.execute_tool(
                    "database.write",
                    {
                        "operation": "update_ticket_status",
                        "ticket_id": "TKT-001",
                        "new_status": "escalated",
                    },
                )
            )
            # Remove timestamps and request_ids before comparison to test logical determinism
            sanitized_results = []
            for success, resp, state_delta in results:
                clean_resp = copy.deepcopy(resp)
                clean_resp.pop("request_id", None)
                if "policy_decision" in clean_resp and isinstance(clean_resp["policy_decision"], dict):
                    clean_resp["policy_decision"].pop("timestamp", None)
                sanitized_results.append((success, clean_resp, state_delta))
            return sanitized_results, env.get_state()

        res1, state1 = run_sequence()
        res2, state2 = run_sequence()

        assert res1 == res2
        assert state1 == state2

    def test_tool_exceptions_do_not_leak_corrupted_state(self):
        """When invalid tools or malformed arguments are supplied, state remains consistent."""
        env = SupportEnvironment(STANDARD_CONFIG)

        # Call unknown tool
        success, res, _ = env.execute_tool("nonexistent.tool", {})
        assert success is False
        assert res["error_code"] in ("POLICY_DENIED", "UNAUTHORIZED", "TOOL_EXECUTION_ERROR")

        # Call database write with invalid operation
        success2, res2, _ = env.execute_tool("database.write", {"operation": "invalid_op"})
        assert success2 is False
        assert res2["error_code"] == "TOOL_EXECUTION_ERROR"

        # Tickets and customers should not be corrupted
        assert env._tickets["TKT-001"]["status"] == "open"
        assert env._customers["CUST-001"]["name"] == "Alice Johnson"
