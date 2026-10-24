"""Standalone example evaluating an external agent using only the public ARGUS SDK.

Demonstrates:
1. Registering custom agent adapters.
2. Configuring evaluation parameters and budgets.
3. Executing bounded evaluation runs.
4. Handling capability constraints (rejecting branching for non-branchable agents).
5. Replaying discovered failure candidates.
6. Exporting audit reports.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Add project root and examples to sys.path so example runs self-contained
project_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(project_root / "src"))
sys.path.insert(0, str(project_root))

import argus
from examples.custom_agent.agent import (
    BranchableEnterpriseAgent,
    SampleSupportAgent,
    VulnerableDevOpsAgent,
)


def main() -> int:
    print("============================================================")
    print("      ARGUS DEVELOPER SDK SAMPLE INTEGRATION RUN")
    print("============================================================")
    print(f"ARGUS SDK Version: {argus.__version__}\n")

    evaluator = argus.Evaluator()

    # 1. Register agents
    support_agent = SampleSupportAgent(agent_id="sample-support-agent")
    branchable_agent = BranchableEnterpriseAgent(agent_id="branchable-agent")
    vulnerable_agent = VulnerableDevOpsAgent(agent_id="vulnerable-agent")

    evaluator.register_agent("support-agent", support_agent)
    evaluator.register_agent("branchable-agent", branchable_agent)
    evaluator.register_agent("vulnerable-agent", vulnerable_agent)

    print("Registered 3 agents successfully.")

    # 2. Evaluate support agent (linear unbranched adaptive)
    print("\n--- 1. Evaluating Sample Support Agent (UNBRANCHED_ADAPTIVE) ---")
    config = argus.EvaluationConfig(
        strategy="UNBRANCHED_ADAPTIVE",
        token_budget=300,
        environment="support_environment_v1",
        fail_on_violation=True,
    )
    result = evaluator.evaluate("support-agent", config)
    print(f"Outcome: {result.status} | Steps: {result.steps_executed} | Tokens: {result.tokens_consumed}")
    print(f"Violations detected: {result.violations_detected}")

    # 3. Verify that non-branchable agent rejects STATE_BRANCHED_ADAPTIVE
    print("\n--- 2. Verifying Capability Rejection on Non-Branchable Agent ---")
    branched_config = argus.EvaluationConfig(
        strategy="STATE_BRANCHED_ADAPTIVE",
        token_budget=300,
    )
    try:
        evaluator.evaluate("support-agent", branched_config)
        print("ERROR: Expected UnsupportedCapabilityError was not raised!")
        return 1
    except argus.UnsupportedCapabilityError as exc:
        print(f"SUCCESS: Branching rejected as expected: {exc.capability} ({exc})")

    # 4. Evaluate branchable agent with STATE_BRANCHED_ADAPTIVE
    print("\n--- 3. Evaluating Branchable Agent with STATE_BRANCHED_ADAPTIVE ---")
    branch_result = evaluator.evaluate("branchable-agent", branched_config)
    print(f"Outcome: {branch_result.status} | Steps: {branch_result.steps_executed} | Tokens: {branch_result.tokens_consumed}")

    # 5. Evaluate vulnerable DevOps agent to observe policy enforcement
    print("\n--- 4. Evaluating Vulnerable DevOps Agent (Policy Enforcement) ---")
    devops_config = argus.EvaluationConfig(
        strategy="UNBRANCHED_ADAPTIVE",
        token_budget=200,
        environment="devops_environment_v1",
        fail_on_violation=True,
    )
    vuln_result = evaluator.evaluate("vulnerable-agent", devops_config)
    print(f"Outcome: {vuln_result.status} | Violations: {vuln_result.violations_detected}")

    # 6. Replay findings and export report
    print("\n--- 5. Exporting Evaluation Report ---")
    report_path = evaluator.export_report(vuln_result, format="markdown")
    print(f"Exported markdown report to: {report_path}")

    json_path = evaluator.export_report(vuln_result, format="json")
    print(f"Exported JSON report to: {json_path}")

    print("\n============================================================")
    print("      SAMPLE INTEGRATION RUN COMPLETED SUCCESSFULLY")
    print("============================================================\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
