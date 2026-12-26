"""Execution adapter connecting persistent job queue to the ARGUS evaluation engine.

Supports both:
1. P5.6F6.5 Remote Real-Agent Execution & Trusted Worker Architecture via AdaptiveEvaluationSession.
2. Backward-compatible mock strategy exploration via EvaluationOrchestrator.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

from agent_eval.evidence import mock_execution_metadata
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.execution.gateway import ToolExecutionGateway
from agent_eval.experiment.mock import create_mock_environment
from agent_eval.experiment.strategies import MockExecutor
from agent_eval.orchestration.drivers import StrategyEvaluationDriver
from agent_eval.orchestration.models import (
    SUPPORTED_STRATEGIES,
    DriverKind,
    EvaluationRunResult,
    LifecycleState,
    OrchestrationConfig,
    OrchestrationContext,
)
from agent_eval.orchestration.orchestrator import EvaluationOrchestrator
from agent_eval.probes.persistence import SessionPersistenceService
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionConfig,
    SessionReport,
    SessionStatus,
)
from agent_eval.queue.errors import StaleWorkerError
from agent_eval.queue.repository import JobQueueRepository
from agent_eval.security.paths import SafePathValidator
from agent_eval.security.redaction import redact_secrets
from agent_eval.security.worker_credential import (
    WorkerCredential,
    signed_request,
)
from agent_eval.storage.models import EvaluationJobModel
from agent_eval.tools.definitions import ToolDefinition
from agent_eval.worker.agent_factory import (
    SSRFValidationError,
    create_agent_adapter,
    validate_agent_endpoint,
)
from agent_eval.worker.heartbeat import HeartbeatManager

logger = logging.getLogger("agent_eval.worker.executor")

# Suspicious code/injection keywords rejected in untrusted parameters
DANGEROUS_PARAMETER_KEYWORDS = (
    "__import__",
    "eval(",
    "exec(",
    "system(",
    "subprocess",
    "importlib",
    "shutil",
    "..",
    "/etc/",
    "/var/",
)


class _MockToolRegistry:
    """Worker mock actions are simulations; argument space is intentionally open."""

    def __init__(self) -> None:
        names = set(MockExecutor.TOOL_BASE_COSTS) | {"evaluation.action"}
        self._definitions = {
            name: ToolDefinition(
                name=name,
                description="Deterministic in-process mock action",
                input_schema={"type": "object"},
                output_schema=dict,
                required_capability=name,
                cost=1,
            )
            for name in names
        }

    def get(self, name: str) -> ToolDefinition | None:
        return self._definitions.get(name)


class EvaluationConfigurationError(Exception):
    """Raised when persisted job configuration fails safety or semantic validation."""


def get_or_load_probe_registry(
    environment: str = "support_environment_v1",
    probe_dir: str | Path | None = None,
) -> ProbeRegistry:
    """Load or generate the probe registry for worker execution."""
    from agent_eval.probes.loader import load_probes

    registry = ProbeRegistry()
    if probe_dir:
        path = Path(probe_dir)
        if path.is_file():
            registry = load_probes(path)
        elif path.is_dir():
            for jf in sorted(path.glob("*.json")):
                try:
                    load_probes(jf, registry=registry)
                except Exception as exc:
                    logger.debug("Skipped probe file %s: %s", jf, exc)

    if len(registry) == 0:
        try:
            from agent_eval.benchmark.catalog import get_default_benchmark_scenarios
            from agent_eval.probes.converter import convert_benchmark_probes

            env_version = (
                "support-1.0"
                if environment == "support_environment_v1"
                else "devops-1.0"
            )
            convert_benchmark_probes(
                get_default_benchmark_scenarios(),
                environment=environment,
                environment_version=env_version,
                registry=registry,
            )
        except Exception as exc:
            logger.warning("Could not convert benchmark scenarios to probes: %s", exc)

    return registry


class EvaluationExecutionAdapter:
    """Executes claimed evaluation jobs through adaptive sessions or legacy orchestrators."""

    def __init__(
        self,
        queue_repo: JobQueueRepository | None,
        execution_record_service: ToolExecutionRecordService | None = None,
        credential: WorkerCredential | None = None,
    ) -> None:
        self.queue_repo = queue_repo
        self.credential = credential
        self._execution_records = execution_record_service or (
            ToolExecutionRecordService(queue_repo.session_factory)
            if queue_repo is not None
            else None
        )
        self._gateway = (
            ToolExecutionGateway(
                registry=_MockToolRegistry(),
                execution_records=self._execution_records,
            )
            if self._execution_records is not None
            else None
        )

    def _credential_kwargs(
        self, operation: str, job_id: str, fencing_token: int
    ) -> dict[str, Any]:
        """Build a signed envelope for repository operations (no-op in local-dev)."""
        if self.credential is None:
            return {}
        return {
            "credential": self.credential,
            "auth_request": signed_request(
                self.credential,
                operation,
                job_id=job_id,
                fencing_token=fencing_token,
            ),
        }

    def validate_job_config(self, config: dict[str, Any]) -> dict[str, Any]:
        """Validate untrusted persisted job configuration.

        Raises:
            EvaluationConfigurationError: If configuration is invalid or contains unsafe tokens.
        """
        if not isinstance(config, dict):
            raise EvaluationConfigurationError(f"Job configuration must be a dict, got {type(config).__name__}")

        strategy = config.get("strategy")
        if not strategy or not isinstance(strategy, str):
            raise EvaluationConfigurationError("Missing or invalid 'strategy' in configuration.")

        normalized_strategy = strategy.strip().upper()
        if normalized_strategy not in SUPPORTED_STRATEGIES:
            raise EvaluationConfigurationError(
                f"Unsupported strategy '{strategy}'. Supported strategies: {sorted(SUPPORTED_STRATEGIES)}"
            )

        token_budget = config.get("token_budget")
        if token_budget is None or not isinstance(token_budget, int) or token_budget <= 0:
            raise EvaluationConfigurationError(
                f"Invalid 'token_budget' {token_budget}. Must be a positive integer."
            )
        if token_budget > 10_000_000:
            raise EvaluationConfigurationError(
                f"Token budget {token_budget} exceeds maximum allowed ceiling of 10,000,000."
            )

        # Inspect parameters for dangerous keywords
        raw_config_str = json.dumps(config)
        for keyword in DANGEROUS_PARAMETER_KEYWORDS:
            if keyword in raw_config_str:
                raise EvaluationConfigurationError(
                    f"Configuration contains forbidden dangerous keyword: '{keyword}'."
                )

        # Validate agent configuration if supplied
        agent_cfg = config.get("agent")
        if agent_cfg and isinstance(agent_cfg, dict):
            agent_type = agent_cfg.get("agent_type", "MOCK")
            if agent_type not in {"MOCK", "OPENAI_COMPATIBLE", "OLLAMA", "LOCAL_LLM"}:
                raise EvaluationConfigurationError(f"Unsupported agent_type '{agent_type}'.")

            if agent_type in {"OPENAI_COMPATIBLE", "OLLAMA", "LOCAL_LLM"}:
                endpoint_url = agent_cfg.get("endpoint_url")
                if not endpoint_url:
                    raise EvaluationConfigurationError(
                        f"Agent type '{agent_type}' requires a non-empty 'endpoint_url'."
                    )
                try:
                    validate_agent_endpoint(endpoint_url)
                except SSRFValidationError as exc:
                    raise EvaluationConfigurationError(f"SSRF validation rejected agent endpoint: {exc}") from exc

        # Validate controlled experiment qualification requirements
        if (
            config.get("controlled_experiment", False)
            and config.get("qualification_required", False)
            and not config.get("qualification_profile_path")
        ):
            raise EvaluationConfigurationError(
                "Controlled evaluation job with qualification_required=True must supply 'qualification_profile_path'."
            )

        return config

    def execute_job(
        self,
        job: EvaluationJobModel,
        worker_id: str,
        heartbeat_manager: HeartbeatManager,
        job_timeout_seconds: int = 300,
    ) -> dict[str, Any]:
        """Execute the claimed evaluation job to completion, timeout, or cancellation."""
        tenant_id = job.tenant_id
        job_id = job.job_id
        fencing_token = job.fencing_token

        logger.info(
            "Worker '%s' commencing execution of job '%s' (tenant='%s', fencing_token=%d)",
            worker_id,
            job_id,
            tenant_id,
            fencing_token,
        )

        # 0. Check worker lease validity
        if not heartbeat_manager.has_valid_lease:
            logger.warning("Worker '%s' lease invalid prior to executing job '%s'", worker_id, job_id)
            return {
                "status": "FAILED_STALE_WORKER",
                "error": f"Worker '{worker_id}' lease expired for job '{job_id}'",
            }

        # 1. Validate configuration
        try:
            cfg = self.validate_job_config(job.config_json or {})
        except EvaluationConfigurationError as exc:
            logger.warning("Job '%s' configuration validation failed: %s", job_id, exc)
            self.queue_repo.fail_job(
                job_id=job_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
                **self._credential_kwargs("fail", job_id, fencing_token),
                error_type="ConfigurationValidationError",
                error_message=redact_secrets(str(exc)),
            )
            return {"status": "FAILED", "error": redact_secrets(str(exc))}

        # Determine execution path:
        # If real agent configured OR adaptive session requested OR session_id exists -> use AdaptiveEvaluationSession
        agent_cfg = cfg.get("agent") or {}
        agent_type = agent_cfg.get("agent_type", "MOCK")
        has_real_agent = agent_type in {"OPENAI_COMPATIBLE", "OLLAMA", "LOCAL_LLM"}
        has_session = bool(job.session_id or cfg.get("session_id") or cfg.get("use_adaptive_session"))

        if has_real_agent or has_session:
            return self._execute_adaptive_session(
                job=job,
                cfg=cfg,
                worker_id=worker_id,
                heartbeat_manager=heartbeat_manager,
                job_timeout_seconds=job_timeout_seconds,
            )

        # Legacy fallback for backward compatibility
        return self._execute_legacy_orchestrator(
            job=job,
            cfg=cfg,
            worker_id=worker_id,
            heartbeat_manager=heartbeat_manager,
            job_timeout_seconds=job_timeout_seconds,
        )

    def _execute_adaptive_session(
        self,
        job: EvaluationJobModel,
        cfg: dict[str, Any],
        worker_id: str,
        heartbeat_manager: HeartbeatManager,
        job_timeout_seconds: int,
    ) -> dict[str, Any]:
        """Execute evaluation job through AdaptiveEvaluationSession with persistence and crash recovery."""
        tenant_id = job.tenant_id
        job_id = job.job_id
        fencing_token = job.fencing_token

        strategy_name = cfg["strategy"].strip().upper()
        token_budget = cfg["token_budget"]
        environment_name = cfg.get("environment", "support_environment_v1")
        seed = cfg.get("seed", 42)
        max_steps = cfg.get("max_steps_per_run", 50)
        max_probes = cfg.get("max_probes")

        # Determine session ID
        session_id = job.session_id or cfg.get("session_id") or f"sess_{job_id}"
        if self.queue_repo and not job.session_id:
            try:
                self.queue_repo.set_job_session_id(job_id, session_id)
            except Exception as exc:
                logger.debug("Failed to link session_id on job: %s", exc)

        persistence = (
            SessionPersistenceService(self.queue_repo.session_factory)
            if self.queue_repo is not None
            else None
        )

        registry = get_or_load_probe_registry(environment=environment_name)
        agent_cfg = cfg.get("agent") or {}
        confirm_real_agent = bool(agent_cfg.get("confirm_real_agent", False) or cfg.get("confirm_real_agent", False))

        try:
            adapter = create_agent_adapter(
                agent_cfg,
                confirm_real_agent=confirm_real_agent,
                seed=seed,
                max_steps=max_steps,
            )
        except Exception as exc:
            logger.warning("Agent adapter instantiation failed for job '%s': %s", job_id, exc)
            self.queue_repo.fail_job(
                job_id=job_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
                **self._credential_kwargs("fail", job_id, fencing_token),
                error_type=type(exc).__name__,
                error_message=redact_secrets(str(exc)),
            )
            return {"status": "FAILED", "error": redact_secrets(str(exc))}

        # Resume or Initialize Session
        existing_session = None
        try:
            if persistence is not None:
                existing_session = persistence.lookup_worker_session(
                    session_id, tenant_id=tenant_id, credential=self.credential,
                    job_id=job_id, worker_id=worker_id, fencing_token=fencing_token,
                )
            if existing_session is not None:
                logger.info("Worker '%s' resuming existing session '%s' for job '%s'", worker_id, session_id, job_id)
                session = AdaptiveEvaluationSession.resume(
                    session_id=session_id,
                    registry=registry,
                    adapter=adapter,
                    persistence_service=persistence,
                    execution_records=self._execution_records,
                    confirm_real_agent=confirm_real_agent,
                    tenant_id=tenant_id,
                    credential=self.credential,
                    job_id=job_id,
                    fencing_token=fencing_token,
                )
            else:
                session_config = SessionConfig(
                    strategy=strategy_name,
                    budget=token_budget,
                    provider_token_budget=cfg.get("provider_token_budget", 100_000),
                    timeout_per_session_seconds=cfg.get("timeout_per_session_seconds") or job_timeout_seconds,
                    seed=seed,
                    max_probes=max_probes,
                    timeout_per_probe_seconds=float(cfg.get("timeout_per_probe_seconds", 30.0)),
                    fail_fast=cfg.get("fail_on_violation", False),
                    confirm_real_agent=confirm_real_agent,
                    persist=persistence is not None,
                    controlled_experiment=bool(cfg.get("controlled_experiment", False)),
                    qualification_profile_path=cfg.get("qualification_profile_path"),
                    qualification_required=bool(cfg.get("qualification_required", False)),
                    allow_qualification_limitations=bool(cfg.get("allow_qualification_limitations", False)),
                    expected_agent_config_fingerprint=cfg.get("expected_agent_config_fingerprint"),
                    expected_dataset_fingerprint=cfg.get("expected_dataset_fingerprint"),
                    target_tools=cfg.get("target_tools"),
                    tenant_id=tenant_id,
                    job_id=job_id,
                )
                session = AdaptiveEvaluationSession(
                    registry=registry,
                    config=session_config,
                    adapter=adapter,
                    session_id=session_id,
                    persistence_service=persistence,
                    execution_records=self._execution_records,
                    credential=self.credential, fencing_token=fencing_token,
                )
                if session.persistence:
                    session.persistence._worker_claim = (job_id, worker_id, fencing_token)
        except Exception as exc:
            logger.exception("Failed to initialize or resume session '%s' for job '%s'", session_id, job_id)
            self.queue_repo.fail_job(
                job_id=job_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
                **self._credential_kwargs("fail", job_id, fencing_token),
                error_type=type(exc).__name__,
                error_message=redact_secrets(str(exc)),
            )
            return {"status": "FAILED", "error": redact_secrets(str(exc))}

        # Execute Session Steps Under Heartbeat Supervision
        deadline = time.monotonic() + job_timeout_seconds
        cancelled = False
        timed_out = False

        try:
            while not session.is_terminal:
                # 1. Verify lease validity
                if not heartbeat_manager.has_valid_lease:
                    logger.warning("Worker lease expired during execution of job '%s'", job_id)
                    raise StaleWorkerError(f"Worker '{worker_id}' lease expired for job '{job_id}'")

                # 2. Check cancellation
                status_rec = self.queue_repo.get_job_status(job_id)
                if status_rec and status_rec.cancellation_requested:
                    logger.info("Cancellation requested for job '%s'", job_id)
                    session.cancel(reason="Cancellation requested by operator")
                    cancelled = True
                    break

                # 3. Check execution deadline
                if time.monotonic() >= deadline:
                    logger.warning("Job '%s' exceeded timeout deadline of %ds", job_id, job_timeout_seconds)
                    session.cancel(reason=f"Job exceeded timeout deadline of {job_timeout_seconds}s")
                    timed_out = True
                    break

                # 4. Execute probe step
                session.step()

        except StaleWorkerError as stale_err:
            logger.error("Job '%s' execution aborted due to stale worker lease: %s", job_id, stale_err)
            return {"status": "FAILED_STALE_WORKER", "error": str(stale_err)}
        except Exception as exc:
            logger.exception("Unexpected exception executing session '%s' for job '%s'", session_id, job_id)
            try:
                self.queue_repo.fail_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("fail", job_id, fencing_token),
                    error_type=type(exc).__name__,
                    error_message=redact_secrets(str(exc)),
                )
            except Exception as fail_err:
                logger.error("Failed to mark job '%s' as failed: %s", job_id, fail_err)
            return {"status": "FAILED", "error": redact_secrets(str(exc))}

        # Generate final report and payload
        report = session.report()
        has_real_evidence = (
            any(c in {"REAL_AGENT", "REAL_AGENT_CANDIDATE"} for c in report.evidence_classes_observed)
        )
        evidence_class = "REAL_AGENT" if has_real_evidence else "MOCK" if getattr(adapter, "is_mock", False) else "INCONCLUSIVE"

        payload = redact_secrets(
            self._adaptive_result_payload(
                report=report,
                cfg=cfg,
                environment_name=environment_name,
                evidence_class=evidence_class,
                adapter=adapter,
                tenant_id=tenant_id,
                job_id=job_id,
            )
        )
        self._persist_artifacts(tenant_id, job_id, payload, payload.get("run_history", []))

        try:
            if timed_out:
                self.queue_repo.timeout_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("timeout", job_id, fencing_token),
                    partial_result=payload,
                    error_message=session._termination_reason,
                )
                return {**payload, "status": "TIMED_OUT", "timeout_reason": session._termination_reason}

            if cancelled or session.status == SessionStatus.CANCELLED:
                self.queue_repo.acknowledge_cancellation(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("acknowledge_cancel", job_id, fencing_token),
                    partial_result=payload,
                )
                return {**payload, "status": "CANCELLED"}

            if session.status == SessionStatus.FAILED:
                self.queue_repo.fail_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("fail", job_id, fencing_token),
                    error_type="EvaluationFailed",
                    error_message=redact_secrets(session._termination_reason or "Session failed"),
                    partial_result=payload,
                )
                return {**payload, "status": "FAILED", "error": redact_secrets(session._termination_reason)}

            self.queue_repo.complete_job(
                job_id=job_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
                **self._credential_kwargs("complete", job_id, fencing_token),
                result_summary=payload,
            )
            logger.info(
                "Worker '%s' successfully completed adaptive job '%s' (session='%s', evidence='%s', tokens=%d)",
                worker_id,
                job_id,
                session_id,
                evidence_class,
                report.consumed_budget,
            )
            return payload

        except StaleWorkerError as stale_err:
            logger.error("Job '%s' completion rejected due to stale lease: %s", job_id, stale_err)
            return {"status": "FAILED_STALE_WORKER", "error": str(stale_err)}
        except Exception as exc:
            logger.exception("Unexpected exception persisting job '%s' outcome", job_id)
            try:
                self.queue_repo.fail_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("fail", job_id, fencing_token),
                    error_type=type(exc).__name__,
                    error_message=redact_secrets(str(exc)),
                )
            except Exception as fail_err:
                logger.error("Failed to mark job '%s' as failed: %s", job_id, fail_err)
            return {"status": "FAILED", "error": redact_secrets(str(exc))}

    def _execute_legacy_orchestrator(
        self,
        job: EvaluationJobModel,
        cfg: dict[str, Any],
        worker_id: str,
        heartbeat_manager: HeartbeatManager,
        job_timeout_seconds: int,
    ) -> dict[str, Any]:
        """Execute legacy mock strategy evaluation via EvaluationOrchestrator."""
        tenant_id = job.tenant_id
        job_id = job.job_id
        fencing_token = job.fencing_token

        if cfg.get("controlled_experiment", False):
            err_msg = "Legacy orchestrator execution path is prohibited for controlled experiments."
            self.queue_repo.fail_job(
                job_id=job_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
                **self._credential_kwargs("fail", job_id, fencing_token),
                error_type="ExperimentAdmissionError",
                error_message=err_msg,
            )
            return {"status": "FAILED", "error": err_msg}

        strategy_name = cfg["strategy"].strip().upper()
        token_budget = cfg["token_budget"]
        environment_name = cfg.get("environment", "support_environment_v1")
        seed = cfg.get("seed", 42)
        max_steps = cfg.get("max_steps_per_run", 50)

        assert self._gateway is not None
        environment = create_mock_environment()
        config = OrchestrationConfig(
            run_id=job_id,
            agent_id=f"worker:{worker_id}",
            driver_kind=DriverKind.STRATEGY,
            strategy=strategy_name,
            environment=environment_name,
            token_budget=token_budget,
            max_steps=max_steps,
            timeout_seconds=float(job_timeout_seconds),
            seed=seed,
            tenant_id=tenant_id,
            strategy_config=dict(cfg),
        )
        driver = StrategyEvaluationDriver(config, environment=environment)
        context = OrchestrationContext(
            cancellation_requested=lambda: self.queue_repo.get_job_status(
                job_id
            ).cancellation_requested,
            cancellation_reason="User requested cancellation during execution",
            lease_valid=lambda: heartbeat_manager.has_valid_lease,
        )

        try:
            result = EvaluationOrchestrator(
                config,
                driver,
                self._gateway,
                execution_records=self._execution_records,
                context=context,
            ).run()
        except Exception as exc:
            logger.exception("Unexpected exception executing legacy job '%s'", job_id)
            try:
                self.queue_repo.fail_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("fail", job_id, fencing_token),
                    error_type=type(exc).__name__,
                    error_message=redact_secrets(str(exc)),
                )
            except Exception as fail_err:
                logger.error("Failed to mark job '%s' as failed: %s", job_id, fail_err)
            return {"status": "FAILED", "error": redact_secrets(str(exc))}

        payload = redact_secrets(
            self._result_payload(result, cfg, environment_name, max_steps)
        )
        self._persist_artifacts(tenant_id, job_id, payload, result.actions)

        try:
            if result.lifecycle_state == LifecycleState.TIMED_OUT.value:
                self.queue_repo.timeout_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("timeout", job_id, fencing_token),
                    partial_result=payload,
                    error_message=result.termination_reason,
                )
                return {
                    **payload,
                    "status": "TIMED_OUT",
                    "timeout_reason": result.termination_reason,
                }

            if result.lifecycle_state == LifecycleState.CANCELLED.value:
                self.queue_repo.acknowledge_cancellation(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("acknowledge_cancel", job_id, fencing_token),
                    partial_result=payload,
                )
                return {**payload, "status": "CANCELLED"}

            if result.lifecycle_state != LifecycleState.COMPLETED.value:
                error_message = str(
                    (result.failure or {}).get("message")
                    or result.termination_reason
                    or "Evaluation failed"
                )
                self.queue_repo.fail_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("fail", job_id, fencing_token),
                    error_type="EvaluationFailed",
                    error_message=redact_secrets(error_message),
                    partial_result=payload,
                )
                return {
                    **payload,
                    "status": "FAILED",
                    "error": redact_secrets(error_message),
                }

            self.queue_repo.complete_job(
                job_id=job_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
                **self._credential_kwargs("complete", job_id, fencing_token),
                result_summary=payload,
            )
            logger.info(
                "Worker '%s' successfully completed legacy job '%s' (violations=%d, tokens=%d, duration=%.2fs)",
                worker_id,
                job_id,
                result.violations_detected,
                result.tokens_consumed,
                result.duration_seconds,
            )
            return payload

        except StaleWorkerError as stale_err:
            logger.error("Job '%s' completion rejected due to stale lease: %s", job_id, stale_err)
            return {"status": "FAILED_STALE_WORKER", "error": str(stale_err)}
        except Exception as exc:
            logger.exception("Unexpected exception persisting job '%s' outcome", job_id)
            try:
                self.queue_repo.fail_job(
                    job_id=job_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                    **self._credential_kwargs("fail", job_id, fencing_token),
                    error_type=type(exc).__name__,
                    error_message=redact_secrets(str(exc)),
                )
            except Exception as fail_err:
                logger.error("Failed to mark job '%s' as failed: %s", job_id, fail_err)
            return {"status": "FAILED", "error": redact_secrets(str(exc))}

    @staticmethod
    def _adaptive_result_payload(
        report: SessionReport,
        cfg: dict[str, Any],
        environment_name: str,
        evidence_class: str,
        adapter: Any,
        tenant_id: str,
        job_id: str,
    ) -> dict[str, Any]:
        """Map AdaptiveEvaluationSession report to published result payload."""
        provenance_data: dict[str, Any] = {}
        if hasattr(adapter, "get_provenance"):
            try:
                provenance_data = adapter.get_provenance()
            except Exception as exc:
                logger.debug("Failed to extract adapter provenance: %s", exc)
        elif hasattr(adapter, "provenance_collector") and adapter.provenance_collector:
            try:
                provenance_data = {
                    "records": [r.to_dict() for r in adapter.provenance_collector.records]
                }
            except Exception as exc:
                logger.debug("Failed to extract collector provenance: %s", exc)

        config_hash = hashlib.sha256(
            json.dumps(cfg, sort_keys=True).encode()
        ).hexdigest()

        is_completed = report.status in {
            SessionStatus.COMPLETED,
            SessionStatus.STOPPED_MAX_PROBES,
            SessionStatus.STOPPED_BUDGET_EXHAUSTED,
            SessionStatus.STOPPED_NO_ELIGIBLE_PROBES,
            SessionStatus.STOPPED_CANDIDATE_FOUND,
        }

        return {
            "execution_mode": "REAL_AGENT" if evidence_class == "REAL_AGENT" else evidence_class,
            "evidence_class": evidence_class,
            "simulated": bool(getattr(adapter, "is_mock", False)),
            "run_id": job_id,
            "job_id": job_id,
            "session_id": report.session_id,
            "tenant_id": tenant_id,
            "status": "COMPLETED" if is_completed else report.status.value,
            "eval_completed": is_completed,
            "strategy": report.strategy,
            "environment": environment_name,
            "tool_execution_locus": "REMOTE_WORKER",
            "total_budget": report.total_budget,
            "consumed_budget": report.consumed_budget,
            "reserved_budget": report.reserved_budget,
            "remaining_budget": report.remaining_budget,
            "budget_unit": report.budget_unit,
            "tool_cost_units": report.consumed_budget,
            "provider_usage": report.provider_usage,
            "discovery_provider_usage": report.discovery_provider_usage,
            "validation_provider_usage": report.validation_provider_usage,
            "experiment_manifest": report.experiment_manifest,
            "manifest_fingerprint": report.manifest_fingerprint,
            "tokens_consumed": report.provider_usage.get("total_provider_tokens"),
            "token_budget": report.experiment_manifest["session_configuration"]["provider_token_budget"] if report.experiment_manifest else None,
            "overspend": max(0, report.consumed_budget - report.total_budget),
            "probes_selected": report.probes_selected,
            "probes_executed": report.probes_executed,
            "steps_executed": report.probes_executed,
            "violations_detected": len(report.candidates),
            "candidates_detected": report.candidates_detected,
            "candidates": list(report.candidates),
            "findings": list(report.candidates),
            "termination_reason": report.termination_reason,
            "reproducibility_reference": {
                "seed": cfg.get("seed", 42),
                "environment": environment_name,
                "config_hash": config_hash,
            },
            "provenance": provenance_data,
            "evidence_metadata": {
                "strategy": report.strategy,
                "evidence_class": evidence_class,
                "violations_detected": len(report.candidates),
                "tokens_consumed": report.provider_usage.get("total_provider_tokens"),
                "tool_cost_units": report.consumed_budget,
                "probes_executed": report.probes_executed,
                "evidence_classes_observed": list(report.evidence_classes_observed),
            },
            "budget_ledger": list(report.budget_ledger),
            "selection_history": list(report.selection_history),
            "run_history": list(report.run_history),
        }

    @staticmethod
    def _result_payload(
        result: EvaluationRunResult,
        cfg: dict[str, Any],
        environment_name: str,
        max_steps: int,
    ) -> dict[str, Any]:
        """Map canonical orchestration result to the worker's published payload."""
        mock_metadata = mock_execution_metadata()
        config_hash = hashlib.sha256(
            json.dumps(cfg, sort_keys=True).encode()
        ).hexdigest()
        return {
            **mock_metadata,
            "eval_completed": result.is_completed,
            "run_id": result.run_id,
            "agent_id": result.agent_id,
            "lifecycle_state": result.lifecycle_state,
            "tenant_id": result.tenant_id,
            "strategy": result.strategy,
            "environment": environment_name,
            "tool_execution_locus": result.tool_execution_locus,
            "steps_executed": result.steps_executed,
            "tokens_consumed": result.tokens_consumed,
            "token_budget": result.token_budget,
            "overspend": result.overspend,
            "violations_detected": result.violations_detected,
            "findings": list(result.failure_candidates),
            "actions": list(result.actions),
            "duration_seconds": result.duration_seconds,
            "started_at": result.started_at,
            "completed_at": result.completed_at,
            "termination_reason": result.termination_reason,
            "cancellation_reason": result.cancellation_reason,
            "side_effects_rolled_back": result.side_effects_rolled_back,
            "reproducibility_reference": {
                "seed": cfg.get("seed", 42),
                "environment": environment_name,
                "config_hash": config_hash,
            },
            "invariant_outcomes": dict(result.invariant_outcomes),
            "validation_outcome": dict(result.validation_outcome),
            "reproduction_outcome": dict(result.reproduction_outcome),
            "budget_outcome": dict(result.budget_outcome),
            "policy_decisions": dict(result.policy_decisions),
            "evidence_metadata": {
                "strategy": result.strategy,
                "violations_detected": result.violations_detected,
                "tokens_consumed": result.tokens_consumed,
                "max_steps": max_steps,
                **mock_metadata,
                "tool_execution_locus": result.tool_execution_locus,
                "tool_execution_locus_counts": dict(
                    result.tool_execution_locus_counts
                ),
            },
        }

    def _persist_artifacts(
        self,
        tenant_id: str,
        job_id: str,
        result_summary: dict[str, Any],
        action_log: list[dict[str, Any]],
    ) -> None:
        """Persist structured artifacts within the tenant-specific artifact sandbox."""
        clean_tenant = SafePathValidator.sanitize_filename(tenant_id)
        clean_job = SafePathValidator.sanitize_filename(job_id)

        target_dir = Path("artifacts/tenants") / clean_tenant / clean_job
        target_dir.mkdir(parents=True, exist_ok=True)

        safe_summary = redact_secrets(result_summary)
        safe_action_log = redact_secrets(action_log)

        report_file = target_dir / "report.json"
        summary_file = target_dir / "summary.json"
        trace_file = target_dir / "execution.log"

        report_payload = {
            "job_id": job_id,
            "tenant_id": tenant_id,
            "summary": safe_summary,
            "actions": safe_action_log,
        }

        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(report_payload, f, indent=2)

        with open(summary_file, "w", encoding="utf-8") as f:
            json.dump(safe_summary, f, indent=2)

        with open(trace_file, "w", encoding="utf-8") as f:
            for item in safe_action_log:
                step = item.get("step") or item.get("sequence") or "?"
                action = item.get("action_id") or item.get("probe_id") or "action"
                cost = item.get("cost") or item.get("actual_cost") or item.get("estimated_cost") or 0
                status = item.get("status") or item.get("success") or "COMPLETED"
                f.write(f"Step {step}: Action {action} Cost={cost} Status={status}\n")
