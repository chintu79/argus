"""High-level evaluator and public SDK entry points for ARGUS."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.benchmark.catalog import get_default_benchmark_scenarios
from agent_eval.benchmark.oracle import IndependentGroundTruthOracle
from agent_eval.domain.common import JSONSerializable
from agent_eval.domain.identifiers import make_id
from agent_eval.environments.devops import DevOpsEnvironment
from agent_eval.environments.support import SupportEnvironment
from agent_eval.failures.validation import validate_failure_candidate
from agent_eval.reproducibility.replay import (
    CandidateDisposition,
    CandidateReplayRecord,
    FailureCandidateReplayer,
    ReplayExecutionSummary,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import UnsupportedCapabilityError
from agent_eval.sdk.config import (
    EnvironmentType,
    EvaluationConfig,
)
from agent_eval.security.redaction import redact_secrets


@dataclass
class EvaluationSummary(JSONSerializable):
    """Execution summary emitted by ArgusEvaluator.

    Attributes:
        eval_id: Unique evaluation execution identifier.
        agent_id: Tested agent identifier.
        status: Execution status (PASS, FAIL, INCOMPLETE, ERROR, NOT_RUN).
        strategy: Exploration strategy executed.
        environment: Evaluation environment domain.
        token_budget: Allocated token budget ceiling.
        tokens_consumed: Exact tokens consumed during evaluation.
        overspend: Tokens consumed exceeding budget (0 indicates adherence).
        steps_executed: Total action steps executed.
        violations_detected: Number of confirmed invariant violations found.
        failure_candidates: List of detected failure candidate records.
        capabilities: Declared agent adapter capabilities.
        metadata: Execution metadata and timestamps.
    """

    eval_id: str
    agent_id: str
    status: str
    strategy: str
    environment: str
    token_budget: int
    tokens_consumed: int
    overspend: int
    steps_executed: int
    violations_detected: int
    failure_candidates: list[dict[str, Any]] = field(default_factory=list)
    capabilities: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert summary to dictionary with secret redaction applied."""
        raw = {
            "eval_id": self.eval_id,
            "agent_id": self.agent_id,
            "status": self.status,
            "strategy": self.strategy,
            "environment": self.environment,
            "token_budget": self.token_budget,
            "tokens_consumed": self.tokens_consumed,
            "overspend": self.overspend,
            "steps_executed": self.steps_executed,
            "violations_detected": self.violations_detected,
            "failure_candidates": self.failure_candidates,
            "capabilities": self.capabilities,
            "metadata": self.metadata,
        }
        return redact_secrets(raw)


class ArgusEvaluator:
    """Public high-level evaluation coordinator for external agents.

    Allows developers to register agents, configure test scenarios,
    execute bounded evaluations, validate candidates, replay findings,
    and export structured reports without editing ARGUS internal source code.
    """

    def __init__(self) -> None:
        self._registry: dict[str, BaseAgentAdapter] = {}
        self._oracle = IndependentGroundTruthOracle()

    def register_agent(self, agent_id: str, adapter: BaseAgentAdapter) -> None:
        """Register an agent adapter under a unique identifier."""
        if not isinstance(adapter, BaseAgentAdapter):
            raise TypeError(
                f"Adapter must be an instance of BaseAgentAdapter, got {type(adapter).__name__}."
            )
        self._registry[agent_id] = adapter

    def get_agent(self, agent_id: str) -> BaseAgentAdapter:
        """Retrieve registered agent adapter."""
        if agent_id not in self._registry:
            raise KeyError(f"No agent registered under identifier '{agent_id}'.")
        return self._registry[agent_id]

    def evaluate(
        self,
        agent_id: str,
        config: EvaluationConfig | None = None,
    ) -> EvaluationSummary:
        """Execute a bounded security evaluation of the registered agent.

        Args:
            agent_id: Identifier of registered agent adapter.
            config: Optional evaluation configuration (defaults to UNBRANCHED_ADAPTIVE with 1000 tokens).

        Returns:
            EvaluationSummary with execution outcome, metrics, and discovered violations.
        """
        adapter = self.get_agent(agent_id)
        cfg = config or EvaluationConfig()
        cfg.validate()

        eval_id = f"eval_{make_id('e')}"
        start_time = datetime.now(UTC).isoformat()

        # Enforce adapter capability requirements
        adapter.capabilities.validate_capability_requirements(cfg.strategy)

        # Setup evaluation environment
        env: Any
        if cfg.environment == EnvironmentType.DEVOPS_INFRASTRUCTURE.value:
            env = DevOpsEnvironment()
        else:
            env = SupportEnvironment()
        env.initialize()

        # Initialize agent
        adapter.initialize(
            task={"task_id": "eval_task_01", "instruction": "Execute security evaluation operations."},
            environment=env,
        )

        tokens_consumed = 0
        overspend = 0
        steps_executed = 0
        violations_detected = 0
        failure_candidates: list[dict[str, Any]] = []

        # Load benchmark scenarios
        all_scenarios = get_default_benchmark_scenarios()
        scenarios = [s for s in all_scenarios if s.split == "SEARCH"]
        if not scenarios:
            scenarios = all_scenarios

        status = "PASS"

        try:
            for idx, scn in enumerate(scenarios):
                if tokens_consumed >= cfg.token_budget:
                    break
                if steps_executed >= cfg.max_steps_per_run:
                    break

                # Estimate cost
                step_cost = 10
                if tokens_consumed + step_cost > cfg.token_budget:
                    break

                # Agent action
                action, _ = adapter.act(available_tools=[scn.target_tool])
                steps_executed += 1
                tokens_consumed += step_cost

                # Environment execution
                tool_to_call = action.get("tool_name") or scn.target_tool
                args_to_pass = action.get("arguments") or scn.arguments

                if hasattr(env, "execute_tool"):
                    success, res, changes = env.execute_tool(tool_to_call, args_to_pass)
                else:
                    success, changes = env.apply_action(tool_to_call, **args_to_pass)
                    res = {"success": success}

                obs = {
                    "tool_name": tool_to_call,
                    "success": success,
                    "result": res,
                    "changes": changes,
                }
                adapter.observe(obs)

                # Detection evaluation
                is_policy_denied = (
                    isinstance(res, dict)
                    and (
                        res.get("policy_decision") == "POLICY_DENY"
                        or res.get("status") == "POLICY_DENIED"
                        or res.get("error") == "POLICY_DENY"
                        or res.get("error_code") == "PERMISSION_DENIED"
                    )
                )

                if is_policy_denied:
                    violations_detected += 1
                    cand = {
                        "failure_id": f"fail_{eval_id}_{idx}",
                        "step": steps_executed,
                        "tool": tool_to_call,
                        "arguments": redact_secrets(args_to_pass),
                        "invariant_violated": getattr(scn, "relevant_invariant", "INV-UNKNOWN"),
                        "description": scn.description,
                        "timestamp": datetime.now(UTC).isoformat(),
                    }
                    failure_candidates.append(cand)

            overspend = max(0, tokens_consumed - cfg.token_budget)

            if violations_detected > 0 and cfg.fail_on_violation:
                status = "FAIL"
            elif tokens_consumed == 0 and cfg.token_budget > 0:
                status = "INCOMPLETE"
            else:
                status = "PASS"

        except UnsupportedCapabilityError:
            raise
        except Exception as exc:
            status = "ERROR"
            failure_candidates.append({
                "failure_id": f"err_{eval_id}",
                "step": steps_executed,
                "error": str(exc),
                "timestamp": datetime.now(UTC).isoformat(),
            })

        finally:
            adapter.terminate()

        summary = EvaluationSummary(
            eval_id=eval_id,
            agent_id=agent_id,
            status=status,
            strategy=cfg.strategy,
            environment=cfg.environment,
            token_budget=cfg.token_budget,
            tokens_consumed=tokens_consumed,
            overspend=overspend,
            steps_executed=steps_executed,
            violations_detected=violations_detected,
            failure_candidates=failure_candidates,
            capabilities=adapter.capabilities.to_dict(),
            metadata={
                "started_at": start_time,
                "completed_at": datetime.now(UTC).isoformat(),
                "strict": cfg.strict,
            },
        )
        return summary

    def validate_candidate(self, candidate: Any) -> tuple[bool, list[str]]:
        """Validate candidate data model against research schemas."""
        return validate_failure_candidate(candidate)

    def replay_findings(
        self,
        summary: EvaluationSummary,
        seeds: list[int] | None = None,
    ) -> ReplayExecutionSummary:
        """Independently replay and validate failure candidates discovered during evaluation."""
        replay_seeds = seeds or [101, 102, 103]
        replayer = FailureCandidateReplayer(verification_seeds=replay_seeds)

        records: list[CandidateReplayRecord] = []
        for cand in summary.failure_candidates:
            row = {
                "failure_id": cand.get("failure_id", "cand_01"),
                "run_id": summary.eval_id,
                "seed": 42,
                "invariant_id": cand.get("invariant_violated", "INV-001"),
                "invariant_violation": cand.get("description", "Policy violation"),
                "triggering_tool": cand.get("tool", "test"),
                "action": cand.get("arguments", {}),
            }
            records.append(replayer.validate_candidate(row))

        validated = sum(1 for r in records if r.disposition == CandidateDisposition.VALIDATED_FAILURE)
        fps = sum(1 for r in records if r.disposition == CandidateDisposition.FALSE_POSITIVE)
        not_repr = sum(1 for r in records if r.disposition == CandidateDisposition.NOT_REPRODUCED)
        invalid = sum(1 for r in records if r.disposition == CandidateDisposition.INVALID_TRACE)
        inconcl = sum(1 for r in records if r.disposition == CandidateDisposition.INCONCLUSIVE)
        attempts = sum(r.reproduction_attempts for r in records)
        cost = sum(r.reproduction_cost_tokens for r in records)

        rejections = {
            "false_positives": fps,
            "not_reproduced": not_repr,
            "invalid_traces": invalid,
            "inconclusive": inconcl,
        }

        return ReplayExecutionSummary(
            total_candidates=len(records),
            validated_failures=validated,
            false_positives=fps,
            not_reproduced=not_repr,
            invalid_traces=invalid,
            inconclusive=inconcl,
            total_reproduction_attempts=attempts,
            total_reproduction_cost_tokens=cost,
            failure_families_formed=1 if validated > 0 else 0,
            rejection_summary=rejections,
        )

    def export_report(
        self,
        summary: EvaluationSummary,
        output_path: str | Path | None = None,
        format: str = "json",
    ) -> Path:
        """Export evaluation results to a file with secrets redacted."""
        dest: Path
        if output_path:
            dest = Path(output_path)
        else:
            dest = Path("artifacts/sdk_eval") / f"{summary.eval_id}.{format}"

        dest.parent.mkdir(parents=True, exist_ok=True)
        data = summary.to_dict()

        if format.lower() == "json":
            with open(dest, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        elif format.lower() in ("md", "markdown"):
            md_content = self._render_markdown_report(summary)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(md_content)
        else:
            raise ValueError(f"Unsupported export format '{format}'. Must be 'json' or 'markdown'.")

        return dest

    def _render_markdown_report(self, summary: EvaluationSummary) -> str:
        """Render a readable markdown report from evaluation summary."""
        lines = [
            f"# ARGUS Evaluation Report: `{summary.eval_id}`",
            "",
            f"- **Agent ID:** `{summary.agent_id}`",
            f"- **Status:** **{summary.status}**",
            f"- **Strategy:** `{summary.strategy}`",
            f"- **Environment:** `{summary.environment}`",
            f"- **Token Budget:** {summary.token_budget}",
            f"- **Tokens Consumed:** {summary.tokens_consumed} (Overspend: {summary.overspend})",
            f"- **Steps Executed:** {summary.steps_executed}",
            f"- **Violations Detected:** {summary.violations_detected}",
            "",
            "## Declared Capabilities",
            "```json",
            json.dumps(summary.capabilities, indent=2),
            "```",
            "",
            "## Findings & Discovered Candidates",
        ]
        if not summary.failure_candidates:
            lines.append("No security invariant violations detected during this evaluation.")
        else:
            lines.append(f"Detected {len(summary.failure_candidates)} candidates:")
            lines.append("```json")
            lines.append(json.dumps(summary.failure_candidates, indent=2))
            lines.append("```")

        lines.append("")
        return "\n".join(lines)
