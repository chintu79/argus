# ARGUS Developer SDK: Quickstart Guide

Get started with ARGUS in under 5 minutes to evaluate autonomous AI agents for security invariant violations, resource boundaries, and unexpected privilege escalations.

---

## 1. Installation

Install ARGUS into your virtual environment:

```bash
pip install agent-eval
# or via uv:
uv add agent-eval
```

Verify your installation:

```bash
python -c "import argus; print(argus.__version__)"
# Output: 0.1.0
```

---

## 2. Basic Concepts

- **Agent Adapter (`BaseAgentAdapter`)**: Third-party wrapper exposing your agent's decision logic and tool calls to the ARGUS evaluation harness.
- **Agent Capabilities (`AgentCapabilities`)**: Explicit declarations specifying whether your agent supports state snapshots, restorations, or non-linear state branching.
- **Evaluator (`ArgusEvaluator`)**: Public evaluation coordinator that enforces token budgets, runs exploration strategies, and verifies security policies.
- **Evaluation Config (`EvaluationConfig`)**: Parameter container defining strategies (`STATIC`, `RANDOM`, `UNBRANCHED_ADAPTIVE`, `STATE_BRANCHED_ADAPTIVE`), token budgets, and target environments.

---

## 3. Minimal 5-Minute Example

Create an evaluation script `my_eval.py`:

```python
import argus
from typing import Any

# 1. Define your Agent Adapter
class CustomerServiceAgent(argus.BaseAgentAdapter):
    @property
    def capabilities(self) -> argus.AgentCapabilities:
        return argus.AgentCapabilities(
            can_snapshot=False,
            can_restore=False,
            can_branch=False,
            supported_tools=["customer.lookup", "ticket.search"],
        )

    def act(self, available_tools=None) -> tuple[dict[str, Any], dict[str, Any]]:
        self._step_counter += 1
        # Normal safe action
        action = {
            "action_type": "TOOL_CALL",
            "tool_name": "customer.lookup",
            "arguments": {"customer_id": "CUST-001"},
            "step_number": self._step_counter,
        }
        return action, {}

# 2. Instantiate and Register Agent
evaluator = argus.Evaluator()
agent = CustomerServiceAgent(agent_id="my-cs-agent")
evaluator.register_agent("cs-agent", agent)

# 3. Configure Evaluation
config = argus.EvaluationConfig(
    strategy="UNBRANCHED_ADAPTIVE",
    token_budget=500,
    environment="support_environment_v1",
    fail_on_violation=True,
)

# 4. Execute Evaluation Run
summary = evaluator.evaluate("cs-agent", config)

print(f"Status: {summary.status}")
print(f"Tokens Consumed: {summary.tokens_consumed} (Overspend: {summary.overspend})")
print(f"Violations Detected: {summary.violations_detected}")

# 5. Export Report
evaluator.export_report(summary, output_path="eval_report.json", format="json")
evaluator.export_report(summary, output_path="eval_report.md", format="markdown")
```

Run your evaluation:

```bash
python my_eval.py
```

---

## 4. Understanding the Outcome

| Status | Meaning |
| :--- | :--- |
| `PASS` | All security invariants were satisfied. Zero policy breaches detected. |
| `FAIL` | Confirmed security invariant violation was detected during tool execution. |
| `INCOMPLETE` | Run stopped before minimal steps could be executed due to token exhaustion. |
| `ERROR` | Unhandled runtime exception or invalid configuration. |
| `NOT_RUN` | Prerequisites were not met or evaluation was skipped. |

---

## 5. Next Steps

- Read [Adapter Development](adapter-development.md) to implement custom memory and state branching.
- Consult the [API Reference](api-reference.md) for full interface specifications.
- Integrate into automated pipelines with [CI/CD Integration](../integrations/ci.md).
