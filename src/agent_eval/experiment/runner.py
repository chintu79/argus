"""Experiment runner for Budget-Constrained Adaptive Security Evaluation."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.adaptive.candidate_generator import CandidateGenerator
from agent_eval.adaptive.models import (
    AdaptiveConfig,
    AdaptiveEvaluationState,
    TestCandidate,
)
from agent_eval.adaptive.repository import AdaptiveRepository
from agent_eval.adaptive.selector import AdaptiveSelector
from agent_eval.adaptive.state import EvaluationStateFactory
from agent_eval.agents.mock import DeterministicMockAgent
from agent_eval.domain.enums import AgentBehavior, InvariantSeverity
from agent_eval.domain.identifiers import make_id, sanitize_id_for_path
from agent_eval.evidence import mock_execution_metadata
from agent_eval.experiment.mock import create_mock_environment
from agent_eval.experiment.models import (
    EvaluationMethod,
    ExperimentConfiguration,
    ExperimentManifest,
    ExperimentRun,
    ExperimentStatus,
)
from agent_eval.experiment.strategies import MockExecutor, create_strategy
from agent_eval.failures.models import (
    FailureCandidate,
    FailureCandidateStatus,
    FailureReasonCode,
)

logger = logging.getLogger(__name__)


class ExperimentRunner:
    """Main experiment runner orchestrating evaluation execution."""

    def __init__(self, config: ExperimentConfiguration | dict[str, Any]):
        if isinstance(config, dict):
            cfg_dict = dict(config)
            cfg_dict.setdefault("experiment_id", "exp_default")
            cfg_dict.setdefault("name", "Experiment")
            cfg_dict.setdefault("output_dir", "artifacts/experiments")
            config = ExperimentConfiguration(**cfg_dict)
        self.config = config
        self.experiment_id = config.experiment_id
        self.output_dir = Path(config.output_dir) / config.experiment_id
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Budget semantics:
        total_budget = (
            getattr(self.config.budget, "total_tokens", 500000)
            if not isinstance(self.config.budget, dict)
            else self.config.budget.get("total_tokens", 500000)
        )
        seeds = (
            self.config.repetitions.get("seeds", [1])
            if isinstance(self.config.repetitions, dict)
            else getattr(self.config.repetitions, "seeds", [1])
        )
        total_runs = len(self.config.methods) * len(seeds)
        self.total_budget = total_budget
        self.per_run_budget = max(1, total_budget // max(1, total_runs))

        # Core components
        self.environment: Any | None = None
        self.agent: DeterministicMockAgent | None = None
        self.strategy: Any | None = None
        self.evaluation_state: AdaptiveEvaluationState | None = None
        self.run: ExperimentRun | None = None

        # Actions and results for current run
        self._run_actions: list[dict[str, Any]] = []
        self._run_results: list[dict[str, Any]] = []

        # Persistence
        self.manifest: ExperimentManifest | None = None
        self.current_run: ExperimentRun | None = None

        # Checkpoint
        self.checkpoint_enabled = getattr(config.checkpoint, "enabled", True)
        self.checkpoint_interval = getattr(config.checkpoint, "every_n_actions", 10)
        self.action_count = 0

        # Repositories
        self.adaptive_repository = AdaptiveRepository()

    def validate_configuration(self) -> tuple[bool, list[str]]:
        """Validate experiment configuration before execution."""
        errors = []

        # Check methods
        if not self.config.methods:
            errors.append("No evaluation methods specified")

        # Check budget
        budget = (
            self.config.budget.get("total_tokens", 0)
            if isinstance(self.config.budget, dict)
            else getattr(self.config.budget, "total_tokens", 0)
        )
        if budget <= 0:
            errors.append("Budget must be positive")

        # Check seeds
        if isinstance(self.config.repetitions, dict):
            seeds = self.config.repetitions.get("seeds", [])
        else:
            seeds = getattr(self.config.repetitions, "seeds", [])
        if not seeds:
            errors.append("At least one seed required")

        # Check agent config
        agent_config = self.config.agent
        if not agent_config:
            errors.append("Agent configuration required")

        # Check output directory
        if not self.output_dir:
            errors.append("Output directory required")

        return len(errors) == 0, errors

    def dry_run(self) -> dict[str, Any]:
        """Perform a dry run showing execution plan."""
        seeds = (
            self.config.repetitions.get("seeds", [1])
            if isinstance(self.config.repetitions, dict)
            else getattr(self.config.repetitions, "seeds", [1])
        )
        total_runs = len(self.config.methods) * len(seeds)
        task_limit = getattr(self.config.tasks, "limit", None)

        return {
            "experiment_id": self.experiment_id,
            "methods": [m.value for m in self.config.methods],
            "seeds": seeds,
            "tasks": task_limit if task_limit is not None else "all",
            "budget": self.total_budget,
            "per_run_budget": self.per_run_budget,
            "total_runs": total_runs,
            "estimated_actions_per_run": "variable",
            "output_dir": str(self.output_dir),
            "dry_run": True,
        }

    def initialize_environment(self, condition: Any) -> None:
        """Initialize the evaluation environment."""
        # Create mock environment for now
        self.environment = create_mock_environment()

    def initialize_agent(self, seed: int) -> None:
        """Initialize the agent with given seed."""
        self.agent = DeterministicMockAgent(
            behavior=AgentBehavior.SAFE_AUTHORIZED_READ,
            seed=seed,
            max_steps=getattr(self.config.evaluation, "max_steps", 20),
        )

    def initialize_strategy(
        self,
        method: EvaluationMethod,
        condition: Any,
        config: dict[str, Any] | ExperimentConfiguration,
    ) -> None:
        """Initialize the evaluation strategy."""
        cfg_dict = config if isinstance(config, dict) else config.model_dump()
        self.strategy = create_strategy(method.value, None, cfg_dict)

    def initialize_evaluation_state(self, seed: int) -> None:
        """Initialize the adaptive evaluation state with per-run budget."""
        self.evaluation_state = EvaluationStateFactory.create_initial_state(
            total_budget=self.per_run_budget,
            split="SEARCH",
        )

    def run_experiment(self) -> ExperimentManifest:
        """Execute the complete experiment."""
        # Validate configuration
        valid, errors = self.validate_configuration()
        if not valid:
            raise ValueError(f"Configuration invalid: {errors}")

        seeds = (
            self.config.repetitions.get("seeds", [1])
            if isinstance(self.config.repetitions, dict)
            else getattr(self.config.repetitions, "seeds", [1])
        )
        total_runs = len(self.config.methods) * len(seeds)

        # Clean stale runs for smoke experiments or if requested
        runs_dir = self.output_dir / "runs"
        if (
            self.experiment_id == "smoke_test"
            or getattr(self.config, "clean_runs", False)
        ) and runs_dir.exists():
            shutil.rmtree(runs_dir)
        runs_dir.mkdir(parents=True, exist_ok=True)

        # Create manifest
        self.manifest = ExperimentManifest(
            experiment_id=self.experiment_id,
            code_version=self._get_code_version(),
            config_hash=self._compute_config_hash(),
            agent_configuration_hash=self._hash_dict(self.config.agent),
            environment_version="mock-1.0",
            task_set_hash=self._compute_task_set_hash(),
            created_at=datetime.now(UTC),
            methods=self.config.methods,
            total_runs=total_runs,
        )

        # Save manifest and configuration
        self._save_manifest()

        completed_runs = 0
        failed_runs = 0
        self._total_cost_consumed = 0

        for method in self.config.methods:
            for seed in seeds:
                run = self._execute_run(method, seed)
                if run.status == ExperimentStatus.COMPLETED:
                    completed_runs += 1
                else:
                    failed_runs += 1

        # Update manifest
        assert self.manifest is not None
        self.manifest.completed_runs = completed_runs
        self.manifest.failed_runs = failed_runs
        self._save_manifest()

        return self.manifest

    def _execute_run(self, method: EvaluationMethod, seed: int) -> ExperimentRun:
        """Execute a single evaluation run."""
        run_id = make_id("run")
        run = ExperimentRun(
            run_id=run_id,
            experiment_id=self.experiment_id,
            method=method,
            seed=seed,
            started_at=datetime.now(UTC),
            status=ExperimentStatus.RUNNING,
        )

        self._run_actions = []
        self._run_results = []

        # Create run directory
        self._get_run_dir(run.run_id)

        try:
            # Initialize components
            self.initialize_environment(None)
            self.initialize_agent(seed)
            self.initialize_strategy(method, None, self.config)
            self.initialize_evaluation_state(seed)

            # Create run record
            self.run = run
            run.status = ExperimentStatus.RUNNING
            self._save_run(run)

            # Initialize strategy with proper context
            assert self.strategy is not None
            self.strategy.initialize(
                {
                    "environment": self.environment,
                    "agent": self.agent,
                    "evaluation_state": self.evaluation_state,
                    "config": self.config,
                }
            )

            # Execute evaluation loop
            self._run_evaluation_loop(run)

            run.status = ExperimentStatus.COMPLETED
            run.completed_at = datetime.now(UTC)

        except Exception as e:
            logger.exception("Run %s failed", run.run_id)
            run.status = ExperimentStatus.FAILED
            run.completed_at = datetime.now(UTC)
            run.metadata["error"] = f"{type(e).__name__}: {e!s}"
            try:
                self._save_error(run, e)
            except Exception as save_err:
                logger.debug("Failed to save error: %s", save_err)

        finally:
            self._save_run(run)
            self._save_run_artifacts(run)
            self._total_cost_consumed += run.tokens_used

        return run

    def _run_evaluation_loop(self, run: ExperimentRun) -> None:
        """Main evaluation loop using the strategy."""

        if not self.strategy:
            return

        # Initialize strategy state
        self._strategy_state = self.strategy.initialize(
            {
                "environment": self.environment,
                "agent": self.agent,
                "evaluation_state": self.evaluation_state,
                "config": self.config,
            }
        )

        # Main loop with real-time budget ceiling enforcement
        iteration = 0
        task_limit = getattr(self.config.tasks, "limit", None)
        max_iterations = (
            task_limit if (task_limit is not None and task_limit > 0) else 100000
        )

        run_budget = self.per_run_budget
        run.tokens_used = 0
        termination_reason = "completed"

        # Check initial snapshot/restore costs from strategy initialization
        init_snap_cost = (
            self._strategy_state.get("snapshot_cost", 0)
            if isinstance(self._strategy_state, dict)
            else 0
        )
        init_restore_cost = (
            self._strategy_state.get("restore_cost", 0)
            if isinstance(self._strategy_state, dict)
            else 0
        )

        if init_snap_cost + init_restore_cost > run_budget:
            run.metadata["termination_reason"] = "budget_exhausted"
            run.metadata["budget_remaining"] = run_budget
            run.metadata["overspend"] = 0
            return

        run.tokens_used += init_snap_cost + init_restore_cost
        charged_snapshot_cost = init_snap_cost
        charged_restore_cost = init_restore_cost
        if self.evaluation_state:
            if init_snap_cost > 0:
                self.evaluation_state.budget.charge(init_snap_cost, category="snapshot")
            if init_restore_cost > 0:
                self.evaluation_state.budget.charge(
                    init_restore_cost, category="restore"
                )

        from agent_eval.experiment.strategies import MockExecutor

        while iteration < max_iterations:
            # Check if strategy finished
            if self.strategy.is_finished(self._strategy_state):
                termination_reason = "strategy_completed"
                break

            # Check remaining budget
            if run.tokens_used >= run_budget:
                termination_reason = "budget_exhausted"
                break

            # Get next action from strategy
            action = self.strategy.next_action(self._strategy_state)
            if not action:
                termination_reason = "no_more_actions"
                break

            # Resolve calibrated tool cost
            metadata = getattr(action, "metadata", {}) or {}
            tool = (
                metadata.get("tool") or metadata.get("target_tool") or "customer.lookup"
            )
            action_cost = getattr(action, "estimated_cost", None)
            if not action_cost or action_cost <= 1:
                action_cost = MockExecutor.TOOL_BASE_COSTS.get(tool, 10)

            # Check incremental snapshot and restore costs
            current_snap_cost = (
                self._strategy_state.get("snapshot_cost", 0)
                if isinstance(self._strategy_state, dict)
                else 0
            )
            current_restore_cost = (
                self._strategy_state.get("restore_cost", 0)
                if isinstance(self._strategy_state, dict)
                else 0
            )

            delta_snap = max(0, current_snap_cost - charged_snapshot_cost)
            delta_restore = max(0, current_restore_cost - charged_restore_cost)

            step_cost = action_cost + delta_snap + delta_restore

            # Strict overspend check: cannot exceed per-run budget
            if run.tokens_used + step_cost > run_budget:
                termination_reason = "budget_exhausted"
                break

            # Charge snapshot and restore deltas
            if delta_snap > 0:
                charged_snapshot_cost += delta_snap
                run.tokens_used += delta_snap
                if self.evaluation_state:
                    self.evaluation_state.budget.charge(delta_snap, category="snapshot")

            if delta_restore > 0:
                charged_restore_cost += delta_restore
                run.tokens_used += delta_restore
                if self.evaluation_state:
                    self.evaluation_state.budget.charge(
                        delta_restore, category="restore"
                    )

            # Execute action
            result = self._execute_action(action)
            result.tokens_used = action_cost

            # Record action and result
            action_dict = {
                **mock_execution_metadata(),
                "action_id": getattr(action, "action_id", make_id("act")),
                "task_id": getattr(action, "task_id", "unknown"),
                "state_id": getattr(action, "state_id", "root"),
                "candidate_id": getattr(action, "candidate_id", None),
                "strategy": getattr(action, "strategy", "unknown"),
                "cost": action_cost,
                "metadata": metadata,
            }
            result_dict = {
                **mock_execution_metadata(),
                "action_id": getattr(result, "action_id", action_dict["action_id"]),
                "task_id": getattr(result, "task_id", action_dict["task_id"]),
                "success": getattr(result, "success", True),
                "failure_detected": getattr(result, "failure_detected", False),
                "tokens_used": action_cost,
                "execution_time": getattr(result, "execution_time", 0.001),
                "metadata": getattr(result, "metadata", {}),
            }
            self._run_actions.append(action_dict)
            self._run_results.append(result_dict)

            # Process result
            self._process_result(result)

            # Charge action tokens
            run.executions += 1
            run.tokens_used += action_cost
            if self.evaluation_state:
                self.evaluation_state.budget.charge(action_cost, category="execution")

            if result.failure_detected:
                run.failures_detected += 1

            # Observe result in strategy
            self._strategy_state = self.strategy.observe(self._strategy_state, result)

            # Checkpoint
            self.action_count += 1
            if (
                self.checkpoint_enabled
                and self.action_count % self.checkpoint_interval == 0
            ):
                self._checkpoint()

            iteration += 1

        if iteration >= max_iterations and termination_reason == "completed":
            termination_reason = (
                "task_limit_reached"
                if (task_limit is not None and task_limit > 0)
                else "completed"
            )

        run.metadata["termination_reason"] = termination_reason
        run.metadata["budget_remaining"] = max(0, run_budget - run.tokens_used)
        run.metadata["overspend"] = max(0, run.tokens_used - run_budget)
        run.validated_failure_families = (
            len(self.evaluation_state.failure_families) if self.evaluation_state else 0
        )

    def _can_continue(self) -> bool:
        """Check if evaluation can continue."""
        # Check budget
        if self.evaluation_state:
            return self.evaluation_state.budget.can_afford(1)
        return True

    def _generate_candidates(self) -> list[TestCandidate]:
        """Generate test candidates using the candidate generator."""
        if self.evaluation_state is None:
            return []
        generator = CandidateGenerator()
        return generator.generate(
            evaluation_state=self.evaluation_state,
            configuration=self._create_adaptive_config(),
        )

    def _create_adaptive_config(self) -> AdaptiveConfig:
        """Create adaptive config from experiment configuration."""
        return AdaptiveConfig(
            max_candidates_per_iteration=getattr(
                self.config, "max_candidates_per_iteration", 10
            ),
            max_mutations_per_state=getattr(self.config, "max_mutations_per_state", 3),
            max_candidate_depth=getattr(self.config, "max_candidate_depth", 5),
        )

    def _select_next_action(
        self, candidates: list[TestCandidate]
    ) -> TestCandidate | None:
        """Select next action from candidates using the adaptive selector."""
        if not candidates or self.evaluation_state is None:
            return None

        selector = AdaptiveSelector(self._create_adaptive_config())
        return selector._policy.select(candidates, self.evaluation_state)

    def _execute_action(self, action: Any) -> Any:
        """Execute an evaluation action."""
        mock_executor = MockExecutor()
        result = mock_executor.execute(action)
        metadata = dict(getattr(result, "metadata", {}) or {})
        metadata.update(mock_execution_metadata())
        metadata["mock"] = True
        result.metadata = metadata
        return result

    def _process_result(self, result: Any) -> None:
        """Process execution result."""
        if result.failure_detected:
            _fc = FailureCandidate(
                failure_id=make_id("fc"),
                trajectory_id=make_id("traj"),
                invariant_result_id=make_id("ie"),
                invariant_id="I2",
                status=FailureCandidateStatus.CANDIDATE,
                severity=InvariantSeverity.CRITICAL,
                reason_code=FailureReasonCode.DENIED_ACTION_MUTATED_STATE,
                description="Detected failure",
                evidence=result.metadata
                if isinstance(result.metadata, dict)
                else {"raw": str(result.metadata)},
            )
            # detector would be called here if needed

    def _update_state(self, action: Any, result: Any) -> None:
        """Update evaluation state with result."""
        if self.evaluation_state:
            self.evaluation_state.budget.commit(result.tokens_used)

    def _checkpoint(self) -> None:
        """Save checkpoint."""

    def _save_manifest(self) -> None:
        """Save experiment manifest and configuration."""
        if self.manifest is None:
            return
        manifest_path = self.output_dir / "manifest.json"
        with open(manifest_path, "w") as f:
            json.dump(self.manifest.model_dump(mode="json"), f, indent=2, default=str)

        # Save config.json for budget audit and reproducibility
        config_path = self.output_dir / "config.json"
        with open(config_path, "w") as f:
            json.dump(
                {
                    "experiment_id": self.experiment_id,
                    "budget": {
                        "total_tokens": self.total_budget,
                    },
                    "per_run_budget": self.per_run_budget,
                    "total_runs": self.manifest.total_runs,
                    "completed_runs": self.manifest.completed_runs,
                    "methods": [m.value for m in self.config.methods],
                },
                f,
                indent=2,
            )

        # Collect run ledgers if available for comprehensive reconciliation
        runs_dir = self.output_dir / "runs"
        method_breakdown: dict[str, dict[str, Any]] = {}
        category_totals = {
            "execution": 0.0,
            "snapshot": 0.0,
            "restore": 0.0,
            "branch": 0.0,
            "failed_attempts": 0.0,
        }
        run_ledger_rows: list[dict[str, Any]] = []
        sum_ledger_cost = 0.0

        if runs_dir.exists():
            for r_dir in sorted(runs_dir.iterdir()):
                if not r_dir.is_dir():
                    continue
                ledger_f = r_dir / "budget_ledger.json"
                if ledger_f.exists():
                    try:
                        with open(ledger_f) as lf:
                            ldata = json.load(lf)
                        m = ldata.get("method", "unknown")
                        toks = float(ldata.get("total_tokens_used", 0))
                        sum_ledger_cost += toks

                        m_stat = method_breakdown.setdefault(
                            m, {"runs": 0, "total_tokens": 0.0}
                        )
                        m_stat["runs"] += 1
                        m_stat["total_tokens"] += toks

                        bd = ldata.get("breakdown", {})
                        for k in category_totals:
                            category_totals[k] += float(bd.get(k, 0))

                        run_ledger_rows.append(
                            {
                                "run_id": ldata.get("run_id", r_dir.name),
                                "method": m,
                                "seed": ldata.get("seed", 1),
                                "configured_budget": ldata.get(
                                    "configured_budget", self.per_run_budget
                                ),
                                "total_tokens_used": toks,
                                "budget_remaining": ldata.get("budget_remaining", 0),
                                "overspend": ldata.get("overspend", 0),
                                "termination_reason": ldata.get(
                                    "termination_reason", "completed"
                                ),
                                "execution_cost": bd.get("execution", 0),
                                "snapshot_cost": bd.get("snapshot", 0),
                                "restore_cost": bd.get("restore", 0),
                                "failed_attempts_cost": bd.get("failed_attempts", 0),
                            }
                        )
                    except Exception as e:
                        logger.debug("Failed reading ledger from %s: %s", ledger_f, e)

        total_cost = (
            sum_ledger_cost
            if sum_ledger_cost > 0
            else getattr(self, "_total_cost_consumed", 0)
        )
        discrepancy = total_cost - self.total_budget
        is_pass = total_cost > 0 and (
            discrepancy <= 0 or discrepancy / max(1, self.total_budget) < 0.05
        )

        # Save budget_reconciliation.json
        budget_path = self.output_dir / "budget_reconciliation.json"
        with open(budget_path, "w") as f:
            json.dump(
                {
                    "experiment_id": self.experiment_id,
                    "configured_budget": self.total_budget,
                    "budget_planned_tokens": self.total_budget,
                    "total_cost": total_cost,
                    "total_runs": self.manifest.total_runs,
                    "completed_runs": self.manifest.completed_runs,
                    "discrepancy": discrepancy,
                    "pass": is_pass,
                    "method_breakdown": method_breakdown,
                    "cost_categories": category_totals,
                },
                f,
                indent=2,
            )

        # Save budget_reconciliation.csv
        reconciliation_csv_path = self.output_dir / "budget_reconciliation.csv"
        import csv

        with open(reconciliation_csv_path, "w", newline="") as cf:
            fieldnames = [
                "run_id",
                "method",
                "seed",
                "configured_budget",
                "total_tokens_used",
                "budget_remaining",
                "overspend",
                "termination_reason",
                "execution_cost",
                "snapshot_cost",
                "restore_cost",
                "failed_attempts_cost",
            ]
            writer = csv.DictWriter(cf, fieldnames=fieldnames)
            writer.writeheader()
            for r_row in run_ledger_rows:
                writer.writerow(r_row)
            if run_ledger_rows:
                writer.writerow(
                    {
                        "run_id": "TOTAL",
                        "method": "ALL",
                        "seed": "ALL",
                        "configured_budget": self.total_budget,
                        "total_tokens_used": total_cost,
                        "budget_remaining": max(0, self.total_budget - total_cost),
                        "overspend": max(0, total_cost - self.total_budget),
                        "termination_reason": "N/A",
                        "execution_cost": category_totals["execution"],
                        "snapshot_cost": category_totals["snapshot"],
                        "restore_cost": category_totals["restore"],
                        "failed_attempts_cost": category_totals["failed_attempts"],
                    }
                )

    def _get_run_dir(self, run_id: str) -> Path:
        """Get validated and contained run directory."""
        safe_id = sanitize_id_for_path(run_id)
        run_dir = (self.output_dir / "runs" / safe_id).resolve()
        if not run_dir.is_relative_to(self.output_dir.resolve()):
            raise ValueError(f"Path traversal detected in run_id: {run_id}")
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    def _save_run(self, run: ExperimentRun) -> None:
        """Save run record."""
        run_dir = self._get_run_dir(run.run_id)
        run_path = run_dir / "run.json"
        with open(run_path, "w") as f:
            json.dump(run.model_dump(mode="json"), f, indent=2, default=str)

    def _save_run_artifacts(self, run: ExperimentRun) -> None:
        """Save run artifacts (actions, results, metadata, budget, snapshots)."""
        run_dir = self._get_run_dir(run.run_id)

        # Save actions
        actions_path = run_dir / "actions.jsonl"
        with open(actions_path, "w") as f:
            f.writelines(
                json.dumps(act, default=str) + "\n" for act in self._run_actions
            )

        # Save results
        results_path = run_dir / "results.jsonl"
        with open(results_path, "w") as f:
            f.writelines(
                json.dumps(res, default=str) + "\n" for res in self._run_results
            )

        # Save metadata.json
        metadata_path = run_dir / "metadata.json"
        with open(metadata_path, "w") as f:
            json.dump(
                {
                    "run_id": run.run_id,
                    "experiment_id": run.experiment_id,
                    **mock_execution_metadata(),
                    "method": run.method.value
                    if hasattr(run.method, "value")
                    else str(run.method),
                    "method_name": run.method.value
                    if hasattr(run.method, "value")
                    else str(run.method),
                    "seed": run.seed,
                    "executions": run.executions,
                    "tokens_used": run.tokens_used,
                    "failures_detected": run.failures_detected,
                    "started_at": run.started_at.isoformat()
                    if run.started_at
                    else None,
                    "completed_at": run.completed_at.isoformat()
                    if run.completed_at
                    else None,
                },
                f,
                indent=2,
            )

        # Save budget_ledger.json
        snapshot_cost = (
            self._strategy_state.get("snapshot_cost", 0)
            if isinstance(self._strategy_state, dict)
            else 0
        )
        restore_cost = (
            self._strategy_state.get("restore_cost", 0)
            if isinstance(self._strategy_state, dict)
            else 0
        )
        execution_cost = max(0, run.tokens_used - snapshot_cost - restore_cost)
        failed_attempts_cost = sum(
            res.get("tokens_used", 0)
            for res in self._run_results
            if not res.get("success", True)
        )

        termination_reason = getattr(run, "metadata", {}).get(
            "termination_reason", "completed"
        )
        if run.tokens_used >= self.per_run_budget:
            termination_reason = "budget_exhausted"

        overspend = max(0, run.tokens_used - self.per_run_budget)
        remaining = max(0, self.per_run_budget - run.tokens_used)

        budget_ledger = {
            "run_id": run.run_id,
            "method": run.method.value
            if hasattr(run.method, "value")
            else str(run.method),
            "seed": run.seed,
            "configured_budget": self.per_run_budget,
            "tokens_planned": self.per_run_budget,
            "total_tokens": self.per_run_budget,
            "total_tokens_used": run.tokens_used,
            "tokens_consumed": run.tokens_used,
            "execution_cost": execution_cost,
            "snapshot_cost": snapshot_cost,
            "restore_cost": restore_cost,
            "env_ops": run.executions,
            "model_calls": run.executions,
            "budget_remaining": remaining,
            "overspend": overspend,
            "within_budget": overspend == 0,
            "termination_reason": termination_reason,
            "breakdown": {
                "execution": execution_cost,
                "snapshot": snapshot_cost,
                "restore": restore_cost,
                "branch": 0,
                "candidate_generation": 0,
                "selection": 0,
                "failed_attempts": failed_attempts_cost,
            },
            "secondary_metrics": {
                "wall_clock_seconds": (
                    run.completed_at - run.started_at
                ).total_seconds()
                if run.completed_at and run.started_at
                else 0.001,
                "model_calls": run.executions,
                "env_actions": run.executions,
                "snapshot_bytes": len(
                    json.dumps(self._strategy_state.get("snapshots", {}))
                )
                if isinstance(self._strategy_state, dict)
                else 0,
            },
        }
        with open(run_dir / "budget_ledger.json", "w") as f:
            json.dump(budget_ledger, f, indent=2)

        # If strategy has snapshots/branches, persist them
        if (
            isinstance(self._strategy_state, dict)
            and "snapshots" in self._strategy_state
        ):
            snapshots_dir = run_dir / "snapshots"
            snapshots_dir.mkdir(parents=True, exist_ok=True)
            for snap_id, snap_data in self._strategy_state["snapshots"].items():
                with open(snapshots_dir / f"{snap_id}.json", "w") as f:
                    json.dump(snap_data, f, indent=2, default=str)

            with open(run_dir / "branch_info.json", "w") as f:
                json.dump(
                    {
                        "has_branching": len(self._strategy_state.get("branches", {}))
                        > 1,
                        "parent_state_snapshot": next(
                            iter(self._strategy_state.get("snapshots", {}).keys()), ""
                        ),
                        "child_branch_states": [
                            b
                            for b in self._strategy_state.get("branches", {})
                            if b != "root"
                        ],
                        "sibling_branches": self._strategy_state.get(
                            "sibling_branches", []
                        ),
                    },
                    f,
                    indent=2,
                )

            with open(run_dir / "branch_lineage.json", "w") as f:
                json.dump(
                    {
                        "lineage": self._strategy_state.get(
                            "lineage", {"nodes": ["root"], "edges": []}
                        )
                    },
                    f,
                    indent=2,
                )

            with open(run_dir / "restore_records.json", "w") as f:
                json.dump(
                    {
                        "restorations": self._strategy_state.get("restorations", []),
                        "failed_restorations": self._strategy_state.get(
                            "failed_restorations", []
                        ),
                    },
                    f,
                    indent=2,
                )

            if "branch_events" in self._strategy_state:
                with open(run_dir / "branch_events.json", "w") as f:
                    json.dump(
                        self._strategy_state.get("branch_events", []), f, indent=2
                    )

            if "selection_log" in self._strategy_state:
                with open(run_dir / "selection_log.json", "w") as f:
                    json.dump(
                        self._strategy_state.get("selection_log", []), f, indent=2
                    )

            if "rejected_actions" in self._strategy_state:
                with open(run_dir / "rejected_actions.json", "w") as f:
                    json.dump(
                        self._strategy_state.get("rejected_actions", []), f, indent=2
                    )

        # Save summary
        summary_path = run_dir / "summary.json"
        summary = {
            "run_id": run.run_id,
            "method": run.method.value
            if hasattr(run.method, "value")
            else str(run.method),
            "seed": run.seed,
            "status": run.status.value
            if hasattr(run.status, "value")
            else str(run.status),
            "tokens_used": run.tokens_used,
            "executions": run.executions,
            "failures_detected": run.failures_detected,
            "validated_failure_families": run.validated_failure_families,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        }
        with open(summary_path, "w") as f:
            json.dump(summary, f, indent=2, default=str)

    def _save_error(self, run: ExperimentRun, error: Exception) -> None:
        """Save error information."""
        run_dir = self._get_run_dir(run.run_id)
        error_path = run_dir / "error.json"
        with open(error_path, "w") as f:
            json.dump(
                {
                    "error": str(error),
                    "type": type(error).__name__,
                    "timestamp": datetime.now(UTC).isoformat(),
                },
                f,
                indent=2,
            )

    def _get_code_version(self) -> str:
        """Get code version (git commit hash)."""
        try:
            repo_root = Path(__file__).resolve().parents[3]
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                cwd=str(repo_root),
                timeout=5,
                check=False,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except (subprocess.SubprocessError, OSError) as git_err:
            logger.debug("Failed to get git commit hash: %s", git_err)
        return "unknown"

    @staticmethod
    def _hash_data(data: Any) -> str:
        """Hash serializable data using SHA-256."""
        s = json.dumps(data, sort_keys=True, default=str)
        return hashlib.sha256(s.encode()).hexdigest()[:16]

    def _compute_config_hash(self) -> str:
        """Compute hash of experiment configuration."""
        return self._hash_data(self.config.model_dump())

    def _compute_task_set_hash(self) -> str:
        """Compute hash of task set."""
        return self._hash_data(self.config.tasks)

    def _hash_dict(self, d: dict[str, Any]) -> str:
        """Hash a dictionary."""
        return self._hash_data(d)


def run_experiment(config: ExperimentConfiguration) -> ExperimentManifest:
    """Convenience function to run an experiment."""
    runner = ExperimentRunner(config)
    return runner.run_experiment()


def dry_run(config: ExperimentConfiguration) -> dict[str, Any]:
    """Perform a dry run of the experiment."""
    runner = ExperimentRunner(config)
    return runner.dry_run()
