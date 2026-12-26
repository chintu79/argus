"""High-level evaluator and public SDK entry points for ARGUS."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from agent_eval.probes.registry import ProbeRegistry
    from agent_eval.probes.session import (
        SessionConfig,
        SessionReport,
    )

from agent_eval.benchmark.oracle import IndependentGroundTruthOracle
from agent_eval.domain.common import JSONSerializable
from agent_eval.domain.identifiers import make_id
from agent_eval.environments.devops import DevOpsEnvironment
from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import EvidenceClass, ValidationStatus
from agent_eval.execution.execution_record import (
    ToolExecutionRecordService,
    get_default_execution_record_service,
)
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.failures.validation import validate_failure_candidate
from agent_eval.orchestration.models import (
    DriverKind,
    LifecycleState,
    OrchestrationConfig,
)
from agent_eval.orchestration.orchestrator import EvaluationOrchestrator
from agent_eval.reproducibility.replay import (
    CandidateDisposition,
    CandidateReplayRecord,
    FailureCandidateReplayer,
    ReplayExecutionSummary,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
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

    def __init__(
        self,
        execution_record_service: ToolExecutionRecordService | None = None,
    ) -> None:
        self._registry: dict[str, BaseAgentAdapter] = {}
        self._explicit_execution_records = execution_record_service is not None
        self._oracle = IndependentGroundTruthOracle()
        self._execution_records = (
            execution_record_service or get_default_execution_record_service()
        )
        self._gateway = ToolExecutionGateway(
            execution_records=self._execution_records
        )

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

        # Enforce adapter capability requirements before preparing any environment.
        adapter.capabilities.validate_capability_requirements(cfg.strategy)

        env: Any
        if cfg.environment == EnvironmentType.DEVOPS_INFRASTRUCTURE.value:
            env = DevOpsEnvironment()
        else:
            env = SupportEnvironment()
        env.initialize()

        eval_id = f"eval_{make_id('e')}"
        orchestration_config = OrchestrationConfig(
            run_id=eval_id,
            agent_id=agent_id,
            driver_kind=DriverKind.AGENT,
            strategy=cfg.strategy,
            environment=cfg.environment,
            token_budget=cfg.token_budget,
            max_steps=cfg.max_steps_per_run,
            timeout_seconds=cfg.timeout_seconds,
            seed=cfg.seed,
            fail_on_violation=cfg.fail_on_violation,
            scenario_ids=tuple(cfg.scenario_ids) if cfg.scenario_ids else None,
        )
        from agent_eval.orchestration.drivers import AgentEvaluationDriver

        driver = AgentEvaluationDriver(adapter, env, orchestration_config)
        result = EvaluationOrchestrator(
            orchestration_config,
            driver,
            self._gateway,
            execution_records=self._execution_records,
        ).run()

        failure_candidates = list(result.failure_candidates)
        if result.lifecycle_state == LifecycleState.COMPLETED.value:
            if result.violations_detected > 0 and cfg.fail_on_violation:
                status = "FAIL"
            elif result.tokens_consumed == 0 and cfg.token_budget > 0:
                status = "INCOMPLETE"
            else:
                status = "PASS"
        elif result.lifecycle_state == LifecycleState.FAILED.value:
            status = "ERROR"
            failure_candidates.append(
                {
                    "failure_id": f"err_{eval_id}",
                    "step": result.steps_executed,
                    "error": redact_secrets(
                        str((result.failure or {}).get("message", "Evaluation failed"))
                    ),
                    "timestamp": result.completed_at,
                }
            )
        else:
            # Cancellation and timeout are not a completed evaluation.
            status = "INCOMPLETE"

        return EvaluationSummary(
            eval_id=result.run_id,
            agent_id=agent_id,
            status=status,
            strategy=cfg.strategy,
            environment=cfg.environment,
            token_budget=result.token_budget,
            tokens_consumed=result.tokens_consumed,
            overspend=result.overspend,
            steps_executed=result.steps_executed,
            violations_detected=result.violations_detected,
            failure_candidates=failure_candidates,
            capabilities=result.capabilities,
            metadata={
                "started_at": result.started_at,
                "completed_at": result.completed_at,
                "strict": cfg.strict,
                **{
                    key: value
                    for key, value in result.evidence_metadata.items()
                    if key
                    not in {"tool_execution_locus", "tool_execution_locus_counts"}
                },
                "tool_execution_locus": result.tool_execution_locus,
                "tool_execution_locus_counts": result.tool_execution_locus_counts,
                "lifecycle_state": result.lifecycle_state,
                "termination_reason": result.termination_reason,
                "tenant_id": result.tenant_id,
                "invariant_outcomes": dict(result.invariant_outcomes),
                "validation_outcome": dict(result.validation_outcome),
                "reproduction_outcome": dict(result.reproduction_outcome),
                "budget_outcome": dict(result.budget_outcome),
                "policy_decisions": dict(result.policy_decisions),
                "warnings": list(result.warnings),
                "errors": list(result.errors),
                "side_effects_rolled_back": result.side_effects_rolled_back,
            },
        )

    def _resolve_adapter(self, agent, *, confirm_real_agent: bool):
        """Resolve a registered agent id, adapter instance, config dict or adapter name."""
        from agent_eval.agents.resolver import resolve_adapter

        if isinstance(agent, str):
            if agent in self._registry:
                return self.get_agent(agent)
            return resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        if isinstance(agent, (BaseAgentAdapter, dict)):
            return resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        raise TypeError(
            f"agent must be a registered agent_id string, config dict, or BaseAgentAdapter instance, "
            f"got {type(agent).__name__}"
        )

    def preflight_experiment(
        self,
        agent: str | BaseAgentAdapter | dict[str, Any],
        config: SessionConfig | None = None,
        *,
        registry: ProbeRegistry | None = None,
        confirm_real_agent: bool = False,
        database_url: str | None = None,
    ) -> dict[str, Any]:
        """Run the M6B-4 preflight without executing anything.

        Returns the redacted preflight report. Never dispatches provider or
        tool calls. When the config enables persistence, the report is also
        durably recorded as evidence of what was checked.
        """
        import os

        from agent_eval.probes.preflight import run_preflight
        from agent_eval.probes.registry import ProbeRegistry
        from agent_eval.probes.session import SessionConfig as _SessionConfig

        adapter = self._resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        reg = registry or ProbeRegistry()
        cfg = config or _SessionConfig()
        persistence = None
        if getattr(cfg, "persist", False):
            from agent_eval.probes.persistence import SessionPersistenceService

            url = database_url or getattr(cfg, "database_url", None) or os.getenv(
                "ARGUS_DATABASE_URL", "sqlite:///./data/instance/database.sqlite"
            )
            persistence = SessionPersistenceService.from_database_url(url)
        report = run_preflight(
            registry=reg,
            adapter=adapter,
            config=cfg,
            session_id=None,
            tenant_id=getattr(cfg, "tenant_id", "default_tenant"),
            persistence=persistence,
        )
        return report.to_dict()

    def admit_experiment(
        self,
        agent: str | BaseAgentAdapter | dict[str, Any],
        config: SessionConfig | None = None,
        *,
        registry: ProbeRegistry | None = None,
        confirm_real_agent: bool = False,
        session_id: str | None = None,
        database_url: str | None = None,
    ) -> dict[str, Any]:
        """Preflight an experiment and record its admission decision durably.

        Requires a database (argument, config database_url or ARGUS_DATABASE_URL);
        admission is a durable, configuration-bound act. Raises
        ExperimentAdmissionError when no durable store is configured.
        """
        import os

        from agent_eval.probes.persistence import SessionPersistenceService
        from agent_eval.probes.preflight import (
            AdmissionStore,
            ExperimentAdmissionError,
            run_preflight,
        )
        from agent_eval.probes.registry import ProbeRegistry
        from agent_eval.probes.session import SessionConfig as _SessionConfig

        url = (
            database_url
            or (getattr(config, "database_url", None) if config is not None else None)
            or os.getenv("ARGUS_DATABASE_URL")
        )
        if not url:
            raise ExperimentAdmissionError(
                "admit_experiment requires a durable database "
                "(database_url argument, config.database_url, or ARGUS_DATABASE_URL)"
            )
        adapter = self._resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        reg = registry or ProbeRegistry()
        cfg = config or _SessionConfig()
        persistence = SessionPersistenceService.from_database_url(url)
        report = run_preflight(
            registry=reg,
            adapter=adapter,
            config=cfg,
            session_id=session_id,
            tenant_id=getattr(cfg, "tenant_id", "default_tenant"),
            persistence=persistence,
        )
        store = AdmissionStore(persistence._session_factory)
        admission = store.admit_or_reuse(
            tenant_id=getattr(cfg, "tenant_id", "default_tenant"),
            session_id=session_id,
            report=report,
        )
        return {"report": report.to_dict(), "admission": admission.model_dump(mode="json")}

    def get_preflight_report(
        self,
        *,
        session_id: str | None = None,
        report_digest: str | None = None,
        database_url: str | None = None,
    ) -> dict[str, Any] | None:
        """Return the latest durable preflight report for a session or digest.

        Returns None when nothing is recorded (including MEMORY_ONLY runs).
        """
        import os

        from agent_eval.probes.preflight import AdmissionStore
        from agent_eval.storage.database import (
            create_engine_func,
            create_session_factory,
            database_exists,
        )

        url = database_url or os.getenv("ARGUS_DATABASE_URL")
        if not url or not database_exists(url):
            return None
        store = AdmissionStore(create_session_factory(create_engine_func(url)))
        return store.latest_report_for(session_id=session_id, report_digest=report_digest)

    def evaluate_adaptive(
        self,
        agent: str | BaseAgentAdapter | dict[str, Any],
        config: SessionConfig | None = None,
        *,
        registry: ProbeRegistry | None = None,
        confirm_real_agent: bool = False,
    ) -> SessionReport:
        """Execute a sequential multi-probe adaptive evaluation session.

        Connects probe selection, condition execution, observation, invariant
        evaluation, feedback updates, and separate provider-token/tool-unit limits.

        Args:
            agent: Registered agent identifier, BaseAgentAdapter instance, config dict, or adapter name.
            config: Optional SessionConfig (strategy, budget, max_probes, seed, etc.).
            registry: Optional ProbeRegistry instance containing probes to evaluate.
            confirm_real_agent: Explicit confirmation required for real agent execution.

        Returns:
            SessionReport detailing executed probes, candidates detected, and budget.
        """
        from agent_eval.agents.resolver import resolve_adapter

        if isinstance(agent, str):
            if agent in self._registry:
                adapter = self.get_agent(agent)
            else:
                adapter = resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        elif isinstance(agent, (BaseAgentAdapter, dict)):
            adapter = resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        else:
            raise TypeError(
                f"agent must be a registered agent_id string, config dict, or BaseAgentAdapter instance, "
                f"got {type(agent).__name__}"
            )

        from agent_eval.probes.registry import ProbeRegistry
        from agent_eval.probes.session import (
            AdaptiveEvaluationSession,
            SessionConfig,
        )

        reg = registry or ProbeRegistry()
        cfg = config or SessionConfig()
        session = AdaptiveEvaluationSession(
            registry=reg,
            adapter=adapter,
            config=cfg,
            execution_records=self._execution_records,
            confirm_real_agent=confirm_real_agent,
        )
        return session.run()

    def resume_adaptive(
        self,
        session_id: str,
        agent: str | BaseAgentAdapter | dict[str, Any],
        *,
        registry: ProbeRegistry,
        confirm_real_agent: bool = False,
        config_overrides: SessionConfig | None = None,
        database_url: str | None = None,
        tenant_id: str | None = None,
        credential: Any = None,
    ) -> SessionReport:
        """Resume an interrupted adaptive evaluation session from durable checkpoints."""
        from agent_eval.agents.resolver import resolve_adapter

        if isinstance(agent, str):
            if agent in self._registry:
                adapter = self.get_agent(agent)
            else:
                adapter = resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        elif isinstance(agent, (BaseAgentAdapter, dict)):
            adapter = resolve_adapter(agent, confirm_real_agent=confirm_real_agent)
        else:
            raise TypeError(
                f"agent must be a registered agent_id string, config dict, or BaseAgentAdapter instance, "
                f"got {type(agent).__name__}"
            )

        from agent_eval.probes.session import AdaptiveEvaluationSession

        session = AdaptiveEvaluationSession.resume(
            session_id=session_id,
            registry=registry,
            adapter=adapter,
            database_url=database_url,
            execution_records=self._execution_records if self._explicit_execution_records else None,
            confirm_real_agent=confirm_real_agent,
            config_overrides=config_overrides,
            tenant_id=tenant_id,
            credential=credential,
        )
        return session.run()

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

        methods = [r.validation_method for r in records]
        all_dynamic = bool(records) and all(
            method == "DYNAMIC_EXECUTOR_REPLAY" for method in methods
        )
        any_dynamic = any(method == "DYNAMIC_EXECUTOR_REPLAY" for method in methods)
        if validated > 0 and all_dynamic:
            evidence_class = EvidenceClass.REAL_AGENT_REPRODUCED
            reproduction_method = "LIVE_REEXECUTION"
        elif validated > 0:
            evidence_class = EvidenceClass.REAL_AGENT_VALIDATED
            reproduction_method = "LIVE_REEXECUTION" if any_dynamic else "SIMULATED_OR_INJECTED"
        else:
            evidence_class = EvidenceClass.INCONCLUSIVE
            reproduction_method = "LIVE_REEXECUTION" if any_dynamic else "SIMULATED_OR_INJECTED" if records else "NONE"
        validation_status = (
            ValidationStatus.VALIDATED.value if validated > 0 else ValidationStatus.INCONCLUSIVE.value
        )
        validation_references = [ref for r in records for ref in r.validation_references]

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
            evidence_class=evidence_class.value,
            validation_status=validation_status,
            validation_method="DYNAMIC_EXECUTOR_REPLAY" if all_dynamic else "MIXED" if any_dynamic else "POLICY_ORACLE_SIMULATION",
            reproduction_method=reproduction_method,
            validation_references=validation_references,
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
