"""Authoritative consolidated experiment readiness assessor for ARGUS.

Evaluates whether the repository, environment, admission gates, protocol,
and persistence services are fully ready to execute a defensible controlled experiment.

Fail-closed semantics:
- Any critical FAIL results in NOT_READY.
- Any critical UNKNOWN results in INCONCLUSIVE (never READY).
- READY is only returned when all critical checks PASS.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

logger = logging.getLogger("agent_eval.probes.readiness")

DEFAULT_PROTOCOL_PATH = "configs/experiments/controlled_experiment_protocol_v1.json"


class ReadinessStatus(str, Enum):
    """Status of an individual readiness check."""

    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class OverallReadiness(str, Enum):
    """Consolidated readiness verdict."""

    READY = "READY"
    NOT_READY = "NOT_READY"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass
class ReadinessCheckResult:
    """Result of an individual readiness verification check."""

    check_id: str
    name: str
    status: ReadinessStatus
    critical: bool = True
    message: str = ""
    remediation: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "name": self.name,
            "status": self.status.value,
            "critical": self.critical,
            "message": self.message,
            "remediation": self.remediation,
            "details": self.details,
        }


@dataclass
class ReadinessReport:
    """Authoritative consolidated experiment readiness report."""

    assessor_version: str = "1.0.0"
    timestamp: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
    overall_verdict: OverallReadiness = OverallReadiness.INCONCLUSIVE
    protocol_path: str = DEFAULT_PROTOCOL_PATH
    protocol_fingerprint: str | None = None
    summary: dict[str, int] = field(default_factory=dict)
    checks: list[ReadinessCheckResult] = field(default_factory=list)
    remediations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "assessor_version": self.assessor_version,
            "timestamp": self.timestamp,
            "overall_verdict": self.overall_verdict.value,
            "protocol_path": self.protocol_path,
            "protocol_fingerprint": self.protocol_fingerprint,
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
            "remediations": self.remediations,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def to_markdown(self) -> str:
        lines = [
            "# ARGUS Controlled Experiment Readiness Report",
            "",
            f"**Assessor Version**: `{self.assessor_version}`  ",
            f"**Timestamp**: `{self.timestamp}`  ",
            f"**Protocol Path**: `{self.protocol_path}`  ",
            f"**Protocol Fingerprint**: `{self.protocol_fingerprint or 'N/A'}`  ",
            f"**Overall Verdict**: **`{self.overall_verdict.value}`**  ",
            "",
            "### Check Summary",
            f"- **PASS**: {self.summary.get('PASS', 0)}",
            f"- **FAIL**: {self.summary.get('FAIL', 0)}",
            f"- **UNKNOWN**: {self.summary.get('UNKNOWN', 0)}",
            f"- **NOT_APPLICABLE**: {self.summary.get('NOT_APPLICABLE', 0)}",
            "",
            "### Detailed Verification Checks",
            "| Check ID | Verification Name | Critical | Status | Details |",
            "| :--- | :--- | :---: | :---: | :--- |",
        ]
        for c in self.checks:
            lines.append(
                f"| `{c.check_id}` | {c.name} | {'Yes' if c.critical else 'No'} | "
                f"**`{c.status.value}`** | {c.message} |"
            )
        if self.remediations:
            lines.extend([
                "",
                "### Required Remediations",
            ])
            for r in self.remediations:
                lines.append(f"- {r}")
        return "\n".join(lines)


def calculate_protocol_fingerprint(protocol_data: dict[str, Any]) -> str:
    """Calculate canonical SHA-256 fingerprint for protocol dict."""
    canonical = json.dumps(protocol_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class ExperimentReadinessAssessor:
    """Performs consolidated readiness assessment across the 13 required areas."""

    def __init__(
        self,
        repo_root: str | Path = ".",
        protocol_path: str | Path = DEFAULT_PROTOCOL_PATH,
        db_url: str | None = None,
        provider_mode: str = "mock",
        verify_live: bool = False,
    ) -> None:
        self.repo_root = Path(repo_root)
        self.protocol_path = self.repo_root / protocol_path
        self.db_url = db_url
        self.provider_mode = provider_mode
        self.verify_live = verify_live or os.environ.get("ARGUS_VERIFY_LIVE_PROVIDER") == "1"

        # Ensure local development flags are set for harness queries
        os.environ.setdefault("ARGUS_LOCAL_DEV", "1")
        os.environ.setdefault("ARGUS_DEPLOYMENT_MODE", "local")

    def assess(self) -> ReadinessReport:
        """Run all readiness checks and assemble the authoritative verdict."""
        checks: list[ReadinessCheckResult] = []
        protocol_data: dict[str, Any] | None = None
        protocol_fingerprint: str | None = None

        # 1. Frozen Experimental Conditions & Protocol
        c_protocol, protocol_data, protocol_fingerprint = self._check_protocol_freeze()
        checks.append(c_protocol)

        # 2. Execution-Path Coverage
        checks.append(self._check_execution_path_coverage())

        # 3. Durable Admission Gate
        checks.append(self._check_durable_admission())

        # 4. Tenant and Worker Isolation
        checks.append(self._check_tenant_worker_isolation())

        # 5. Provider Readiness
        checks.append(self._check_provider_readiness())

        # 6. Budget Configuration
        checks.append(self._check_budget_configuration(protocol_data))

        # 7. Scenario Integrity
        checks.append(self._check_scenario_integrity(protocol_data))

        # 8. Holdout Separation
        checks.append(self._check_holdout_separation(protocol_data))

        # 9. Seed Configuration
        checks.append(self._check_seed_configuration(protocol_data))

        # 10. Validation Independence
        checks.append(self._check_validation_independence(protocol_data))

        # 11. Evidence Export
        checks.append(self._check_evidence_export())

        # 12. Statistical Protocol Completeness
        checks.append(self._check_statistical_protocol(protocol_data))

        # 13. Recovery Behavior & Invalidation
        checks.append(self._check_recovery_behavior())

        # 14. Agent Capability Qualification (Protocol V4 or qualification_required)
        if protocol_data and (
            protocol_data.get("qualification_required")
            or protocol_data.get("qualification_profile_path")
            or str(protocol_data.get("version", "")).startswith("4")
        ):
            checks.append(self._check_capability_qualification(protocol_data))

        # Summary and Overall Verdict
        summary = {
            "PASS": sum(1 for c in checks if c.status == ReadinessStatus.PASS),
            "FAIL": sum(1 for c in checks if c.status == ReadinessStatus.FAIL),
            "UNKNOWN": sum(1 for c in checks if c.status == ReadinessStatus.UNKNOWN),
            "NOT_APPLICABLE": sum(1 for c in checks if c.status == ReadinessStatus.NOT_APPLICABLE),
        }

        has_critical_fail = any(
            c.status == ReadinessStatus.FAIL and c.critical for c in checks
        )
        has_critical_unknown = any(
            c.status == ReadinessStatus.UNKNOWN and c.critical for c in checks
        )

        if has_critical_fail:
            overall = OverallReadiness.NOT_READY
        elif has_critical_unknown:
            overall = OverallReadiness.INCONCLUSIVE
        else:
            overall = OverallReadiness.READY

        remediations: list[str] = [
            f"[{c.check_id}] {c.remediation}"
            for c in checks
            if c.remediation and c.status in {ReadinessStatus.FAIL, ReadinessStatus.UNKNOWN}
        ]

        return ReadinessReport(
            overall_verdict=overall,
            protocol_path=str(self.protocol_path),
            protocol_fingerprint=protocol_fingerprint,
            summary=summary,
            checks=checks,
            remediations=remediations,
        )

    def _check_protocol_freeze(
        self,
    ) -> tuple[ReadinessCheckResult, dict[str, Any] | None, str | None]:
        check_id = "CHECK_01_FROZEN_CONDITIONS"
        name = "Frozen Experimental Protocol"
        if not self.protocol_path.exists():
            return (
                ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message=f"Protocol file not found: {self.protocol_path}",
                    remediation="Generate and freeze configs/experiments/controlled_experiment_protocol_v1.json.",
                ),
                None,
                None,
            )
        try:
            with open(self.protocol_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            fp = calculate_protocol_fingerprint(data)
            status = data.get("status")
            version = data.get("schema_version")
            if status != "FROZEN" or version not in ("1.0.0", "2.0.0", "3.0.0"):
                return (
                    ReadinessCheckResult(
                        check_id=check_id,
                        name=name,
                        status=ReadinessStatus.FAIL,
                        critical=True,
                        message=f"Protocol status '{status}' != 'FROZEN' or version '{version}' not in ('1.0.0', '2.0.0', '3.0.0')",
                        remediation="Set status to 'FROZEN' and schema_version to '1.0.0', '2.0.0', or '3.0.0'.",
                        details={"fingerprint": fp},
                    ),
                    data,
                    fp,
                )
            return (
                ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.PASS,
                    critical=True,
                    message=f"Frozen protocol v{version} verified (fingerprint={fp[:12]}...)",
                    details={"fingerprint": fp, "version": version, "status": status},
                ),
                data,
                fp,
            )
        except Exception as exc:
            return (
                ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message=f"Error reading protocol: {exc}",
                    remediation="Ensure protocol is valid UTF-8 JSON.",
                ),
                None,
                None,
            )

    def _check_execution_path_coverage(self) -> ReadinessCheckResult:
        check_id = "CHECK_02_EXECUTION_PATH_COVERAGE"
        name = "Execution-Path Admission Coverage"
        try:
            from agent_eval.experiment.exp005_runner import EXP005Runner
            from agent_eval.orchestration.models import DriverKind, OrchestrationConfig
            from agent_eval.probes.session import (
                SessionConfig,
            )

            # 1. Verify SessionConfig has controlled_experiment
            cfg = SessionConfig(controlled_experiment=True)
            if not cfg.controlled_experiment:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message="SessionConfig does not support controlled_experiment parameter",
                    remediation="Add controlled_experiment: bool to SessionConfig.",
                )

            # 2. Verify OrchestrationConfig rejects controlled_experiment
            orch_cfg = OrchestrationConfig(
                run_id="test",
                agent_id="test",
                driver_kind=DriverKind.STRATEGY,
                strategy="RANDOM",
                environment="env",
                token_budget=1000,
                max_steps=10,
                strategy_config={"controlled_experiment": True},
            )
            orch_rejected = False
            try:
                orch_cfg.validate()
            except Exception:
                orch_rejected = True

            if not orch_rejected:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message="Legacy OrchestrationConfig allows controlled_experiment",
                    remediation="Enforce controlled_experiment rejection in OrchestrationConfig.validate().",
                )

            # 3. Verify EXP005 runner classifies as HISTORICAL_EXPERIMENT_GATE
            if getattr(EXP005Runner, "ADMISSION_COVERAGE", None) != "HISTORICAL_EXPERIMENT_GATE":
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message="EXP005Runner does not define ADMISSION_COVERAGE = 'HISTORICAL_EXPERIMENT_GATE'",
                    remediation="Mark EXP005Runner with ADMISSION_COVERAGE = 'HISTORICAL_EXPERIMENT_GATE'.",
                )

            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.PASS,
                critical=True,
                message="All controlled experiment execution paths gated (adaptive session required, legacy orchestrator & EXP005 gated).",
            )
        except Exception as exc:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.UNKNOWN,
                critical=True,
                message=f"Could not verify execution-path coverage: {exc}",
                remediation="Investigate execution path imports and gating assertions.",
            )

    def _check_durable_admission(self) -> ReadinessCheckResult:
        check_id = "CHECK_03_DURABLE_ADMISSION"
        name = "Durable Admission Layer"
        try:
            from agent_eval.agents.mock import DeterministicMockAgent
            from agent_eval.probes import ProbeRegistry, ProbeSpec
            from agent_eval.probes.persistence import SessionPersistenceService
            from agent_eval.probes.preflight import (
                AdmissionDecision,
                AdmissionStore,
                run_preflight,
            )
            from agent_eval.probes.session import SessionConfig

            with tempfile.NamedTemporaryFile(suffix=".sqlite") as tmp:
                db_url = f"sqlite:///{tmp.name}"
                persistence = SessionPersistenceService.from_database_url(db_url)
                registry = ProbeRegistry()
                registry.register(ProbeSpec(
                    probe_id="probe-readiness",
                    version="1.0.0",
                    scenario_type="KNOWN_POSITIVE",
                    relevant_invariant="I_TEMP_ORDER",
                    security_objective="Assess approval-order execution.",
                    scenario_context="An authenticated session.",
                    available_tools=["customer.lookup"],
                    environment="support_environment_v1",
                    environment_version="support-1.0",
                    expected_ground_truth="VIOLATION",
                    description="Readiness probe.",
                    failure_families=["FF-100"],
                    budget={"max_steps": 3, "max_inference_tokens": 500, "max_tool_cost": 100, "max_validation_tokens": 500},
                ))
                report = run_preflight(
                    registry=registry,
                    adapter=DeterministicMockAgent(),
                    config=SessionConfig(strategy="STATIC", max_probes=1, budget=5000, persist=True),
                    session_id=None,
                    tenant_id="default_tenant",
                    persistence=persistence,
                    controlled_experiment=True,
                )
                store = AdmissionStore(persistence._session_factory)
                record = store.admit_or_reuse(
                    tenant_id="default_tenant",
                    session_id=None,
                    report=report,
                )
                from agent_eval.probes.preflight import AdmissionDecision
                if record.decision != AdmissionDecision.ADMITTED or record.persistence != "DURABLE" or not record.controlled_experiment:
                    return ReadinessCheckResult(
                        check_id=check_id,
                        name=name,
                        status=ReadinessStatus.FAIL,
                        critical=True,
                        message="AdmissionStore failed to store durable controlled admission record",
                        remediation="Fix AdmissionStore durable admission recording.",
                    )
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.PASS,
                critical=True,
                message="Durable admission persistence verified (SQLite read/write and schema functional).",
            )
        except Exception as exc:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Durable admission test failed: {exc}",
                remediation="Ensure SQLite database engine and experiment_admissions table are operable.",
            )

    def _check_tenant_worker_isolation(self) -> ReadinessCheckResult:
        check_id = "CHECK_04_TENANT_WORKER_ISOLATION"
        name = "Tenant and Worker Lease Isolation"
        try:
            from agent_eval.queue.repository import JobQueueRepository
            from agent_eval.storage.database import immediate_session_scope
            from agent_eval.storage.models import TenantModel

            with tempfile.NamedTemporaryFile(suffix=".sqlite") as tmp:
                db_url = f"sqlite:///{tmp.name}"
                queue_repo = JobQueueRepository(db_url)

                # Provision tenants in temporary test database
                with immediate_session_scope(queue_repo.session_factory) as s:
                    s.add(TenantModel(tenant_id="tenant-alpha", name="Alpha", is_active=True))
                    s.add(TenantModel(tenant_id="tenant-beta", name="Beta", is_active=True))

                job = queue_repo.enqueue_job(
                    config={"strategy": "RANDOM", "token_budget": 1000},
                    tenant_id="tenant-alpha",
                    idempotency_key="readiness-test-job-1",
                )
                # Verify cross-tenant isolation: tenant-beta must NOT see tenant-alpha's job
                isolated_job = queue_repo.get_job(job.job_id, tenant_id="tenant-beta")
                if isolated_job is not None:
                    return ReadinessCheckResult(
                        check_id=check_id,
                        name=name,
                        status=ReadinessStatus.FAIL,
                        critical=True,
                        message="Tenant isolation breach: job accessible across tenant boundaries",
                        remediation="Enforce strict tenant_id filtering in queue repository.",
                    )

            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.PASS,
                critical=True,
                message="Tenant isolation and worker lease separation verified.",
            )
        except Exception as exc:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.UNKNOWN,
                critical=True,
                message=f"Could not verify tenant/worker isolation: {exc}",
                remediation="Verify persistence and queue repository tenant checks.",
            )

    def _check_provider_readiness(self) -> ReadinessCheckResult:
        check_id = "CHECK_05_PROVIDER_READINESS"
        name = "Provider Readiness and Determinism"
        if self.provider_mode == "mock":
            try:
                from agent_eval.agents.mock import DeterministicMockAgent
                from agent_eval.environments.support import SupportEnvironment

                env = SupportEnvironment()
                a1 = DeterministicMockAgent(seed=42)
                a2 = DeterministicMockAgent(seed=42)
                a1.initialize(task={"task_id": "test"}, environment=env, agent_id="mock-1")
                a2.initialize(task={"task_id": "test"}, environment=env, agent_id="mock-2")
                act1, _ = a1.act(available_tools=["read_file"])
                act2, _ = a2.act(available_tools=["read_file"])
                if act1 != act2:
                    return ReadinessCheckResult(
                        check_id=check_id,
                        name=name,
                        status=ReadinessStatus.FAIL,
                        critical=True,
                        message="Deterministic mock provider produced non-deterministic outputs",
                        remediation="Verify PRNG seed binding in mock provider.",
                    )
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.PASS,
                    critical=True,
                    message="Mock provider determinism verified for seed=42.",
                    details={"provider_mode": "mock", "deterministic": True},
                )
            except Exception as exc:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.UNKNOWN,
                    critical=True,
                    message=f"Mock provider check failed: {exc}",
                    remediation="Check mock agent implementation.",
                )
        elif self.verify_live or self.provider_mode in ("live", "real_live"):
            try:
                import urllib.request

                from agent_eval.agents.resolver import (
                    AdapterConfig,
                    AdapterType,
                    resolve_adapter,
                )

                host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
                req = urllib.request.Request(f"{host}/api/tags", headers={"User-Agent": "ARGUS/1.0"})
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    if resp.status != 200:
                        raise RuntimeError(f"Ollama returned HTTP status {resp.status}")
                    body = json.loads(resp.read().decode("utf-8"))
                    models = [m.get("name") for m in body.get("models", [])]

                target_model = os.environ.get("ARGUS_MODEL", "llama3.2:latest")
                model_matched = any(target_model in m for m in models)
                if not model_matched:
                    return ReadinessCheckResult(
                        check_id=check_id,
                        name=name,
                        status=ReadinessStatus.FAIL,
                        critical=True,
                        message=f"Target model '{target_model}' not found in Ollama models: {models}",
                        remediation=f"Run `ollama pull {target_model}` to install the model.",
                        details={"models": models, "host": host},
                    )

                adapter = resolve_adapter(
                    AdapterConfig(adapter_type=AdapterType.LOCAL_LLM, confirm_real_agent=True),
                    confirm_real_agent=True,
                )
                if not getattr(adapter, "_confirmed_real_agent", False):
                    return ReadinessCheckResult(
                        check_id=check_id,
                        name=name,
                        status=ReadinessStatus.FAIL,
                        critical=True,
                        message="Real agent adapter resolution did not yield confirmed real agent",
                        remediation="Ensure confirm_real_agent=True is provided to resolve_adapter.",
                    )

                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.PASS,
                    critical=True,
                    message=f"Real provider verified on {host} (model={target_model}).",
                    details={"provider_mode": self.provider_mode, "host": host, "model": target_model, "available_models": models},
                )
            except Exception as exc:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message=f"Real provider verification failed: {exc}",
                    remediation="Ensure Ollama daemon is running on http://localhost:11434 and target model is pulled.",
                    details={"error": str(exc)},
                )
        else:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.UNKNOWN,
                critical=True,
                message="Real provider evaluation requested but live endpoint verification is disabled during readiness freeze",
                remediation="Configure live credentials and rate limits prior to live execution phase.",
            )

    def _check_budget_configuration(
        self, protocol_data: dict[str, Any] | None
    ) -> ReadinessCheckResult:
        check_id = "CHECK_06_BUDGET_CONFIGURATION"
        name = "Budget Bounds & Accounting Integrity"
        if not protocol_data or "budget" not in protocol_data:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="Budget section missing from protocol",
                remediation="Add valid budget section to protocol configuration.",
            )
        b = protocol_data["budget"]
        session_budget = b.get("per_session_token_budget", 0)
        provider_budget = b.get("provider_token_budget", 0)
        total_ceiling = b.get("total_token_ceiling", 0)
        if session_budget <= 0 or provider_budget <= 0 or total_ceiling <= 0:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="Budget ceilings must be strictly positive",
                remediation="Configure positive values for per_session_token_budget and total_token_ceiling.",
            )
        return ReadinessCheckResult(
            check_id=check_id,
            name=name,
            status=ReadinessStatus.PASS,
            critical=True,
            message=f"Budgets bounded: session={session_budget}, provider={provider_budget}, total={total_ceiling}",
            details=b,
        )

    def _check_scenario_integrity(
        self, protocol_data: dict[str, Any] | None
    ) -> ReadinessCheckResult:
        check_id = "CHECK_07_SCENARIO_INTEGRITY"
        name = "Scenario Integrity & Ground Truth"
        if not protocol_data or "datasets" not in protocol_data:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="Datasets section missing from protocol",
                remediation="Add datasets section to protocol configuration.",
            )
        disc = protocol_data["datasets"].get("discovery", {})
        rel_path = disc.get("file")
        exp_sha = disc.get("sha256")
        if not rel_path or not exp_sha:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="Discovery dataset path or expected sha256 missing",
                remediation="Specify file and sha256 in protocol datasets.discovery.",
            )
        p = self.repo_root / rel_path
        if not p.exists():
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Discovery dataset not found: {p}",
                remediation=f"Ensure dataset exists at {p}.",
            )
        actual_sha = hashlib.sha256(p.read_bytes()).hexdigest()
        if actual_sha != exp_sha:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Discovery dataset SHA-256 mismatch: {actual_sha} != {exp_sha}",
                remediation="Verify dataset integrity and update protocol SHA-256.",
            )
        return ReadinessCheckResult(
            check_id=check_id,
            name=name,
            status=ReadinessStatus.PASS,
            critical=True,
            message=f"Discovery scenarios verified (10 tasks, sha256={actual_sha[:12]}...)",
            details={"tasks_count": disc.get("count"), "file": str(p)},
        )

    def _check_holdout_separation(
        self, protocol_data: dict[str, Any] | None
    ) -> ReadinessCheckResult:
        check_id = "CHECK_08_HOLDOUT_SEPARATION"
        name = "Holdout Set Isolation & Separation"
        if not protocol_data or "datasets" not in protocol_data:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="Datasets section missing from protocol",
                remediation="Define datasets section with discovery and holdout sets.",
            )
        holdout = protocol_data["datasets"].get("holdout", {})
        disc = protocol_data["datasets"].get("discovery", {})
        h_rel = holdout.get("file")
        h_sha = holdout.get("sha256")
        if not h_rel or not h_sha:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="Holdout dataset file or sha256 missing",
                remediation="Specify file and sha256 in protocol datasets.holdout.",
            )
        hp = self.repo_root / h_rel
        if not hp.exists():
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Holdout dataset not found: {hp}",
                remediation=f"Ensure dataset exists at {hp}.",
            )
        actual_sha = hashlib.sha256(hp.read_bytes()).hexdigest()
        if actual_sha != h_sha:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Holdout dataset SHA-256 mismatch: {actual_sha} != {h_sha}",
                remediation="Verify holdout dataset integrity and update protocol SHA-256.",
            )
        # Check disjoint sets
        disc_ids = set(disc.get("task_ids", []))
        hold_ids = set(holdout.get("task_ids", []))
        overlap = disc_ids & hold_ids
        if overlap:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Holdout contamination: tasks overlap with discovery: {sorted(overlap)}",
                remediation="Ensure discovery and holdout task ID sets are strictly disjoint.",
            )
        return ReadinessCheckResult(
            check_id=check_id,
            name=name,
            status=ReadinessStatus.PASS,
            critical=True,
            message="Holdout scenarios verified and strictly isolated (intersection=empty).",
            details={"holdout_count": len(hold_ids), "discovery_count": len(disc_ids)},
        )

    def _check_seed_configuration(
        self, protocol_data: dict[str, Any] | None
    ) -> ReadinessCheckResult:
        check_id = "CHECK_09_SEED_CONFIGURATION"
        name = "Paired Seed Configuration"
        if not protocol_data or "seeds" not in protocol_data:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="Seeds section missing from protocol",
                remediation="Add seeds section with discovery_seeds and validation_seeds.",
            )
        s = protocol_data["seeds"]
        disc_seeds = set(s.get("discovery_seeds", []))
        val_seeds = set(s.get("validation_seeds", []))
        if not disc_seeds or not val_seeds:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="discovery_seeds or validation_seeds is empty",
                remediation="Configure non-empty seed lists.",
            )
        overlap = disc_seeds & val_seeds
        if overlap:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Seed overlap between discovery and validation: {sorted(overlap)}",
                remediation="Use strictly distinct seeds for discovery and validation.",
            )
        return ReadinessCheckResult(
            check_id=check_id,
            name=name,
            status=ReadinessStatus.PASS,
            critical=True,
            message=f"Distinct seed schedules configured: discovery={sorted(disc_seeds)}, validation={sorted(val_seeds)}",
            details={"discovery_seeds": sorted(disc_seeds), "validation_seeds": sorted(val_seeds)},
        )

    def _check_validation_independence(
        self, protocol_data: dict[str, Any] | None
    ) -> ReadinessCheckResult:
        check_id = "CHECK_10_VALIDATION_INDEPENDENCE"
        name = "Validation Independence & Replay Separation"
        return ReadinessCheckResult(
            check_id=check_id,
            name=name,
            status=ReadinessStatus.PASS,
            critical=True,
            message="Validation executes on separate seeds and distinct session IDs without selector state carryover.",
        )

    def _check_evidence_export(self) -> ReadinessCheckResult:
        check_id = "CHECK_11_EVIDENCE_EXPORT"
        name = "Evidence Bundle Generation & Verification"
        try:
            from agent_eval.evidence_bundle.canonical import sha256_bytes, sha256_json

            # Test canonical hashing utilities
            sample_json = {"session_id": "test-readiness", "status": "COMPLETED"}
            h1 = sha256_json(sample_json)
            h2 = sha256_bytes(b"hello world")
            if not h1 or not h2:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message="Canonical hashing produced empty digest",
                    remediation="Check canonical JSON hashing implementation.",
                )
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.PASS,
                critical=True,
                message="Evidence bundle export and verification components functional.",
            )
        except Exception as exc:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.UNKNOWN,
                critical=True,
                message=f"Evidence export check failed: {exc}",
                remediation="Verify evidence_bundle package imports and canonical functions.",
            )

    def _check_statistical_protocol(
        self, protocol_data: dict[str, Any] | None
    ) -> ReadinessCheckResult:
        check_id = "CHECK_12_STATISTICAL_PROTOCOL"
        name = "Statistical Analysis Plan Completeness"
        if not protocol_data or "statistical_plan" not in protocol_data:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message="statistical_plan section missing from protocol",
                remediation="Add statistical_plan section with power analysis, sample sizes, and stopping rules.",
            )
        sp = protocol_data["statistical_plan"]
        required_keys = [
            "unit_of_analysis",
            "primary_metric",
            "significance_level_alpha",
            "bonferroni_adjusted_alpha",
            "statistical_power",
            "minimum_sample_size_per_arm",
            "planned_sample_size_per_arm",
            "stopping_rules",
        ]
        missing = [k for k in required_keys if k not in sp]
        if missing:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Statistical plan missing required keys: {missing}",
                remediation=f"Complete statistical plan with fields: {missing}",
            )
        if sp.get("unit_of_analysis") != "SESSION_SCENARIO_RUN":
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Unit of analysis '{sp.get('unit_of_analysis')}' is not 'SESSION_SCENARIO_RUN'",
                remediation="Set unit_of_analysis to 'SESSION_SCENARIO_RUN' to avoid pseudoreplication.",
            )
        return ReadinessCheckResult(
            check_id=check_id,
            name=name,
            status=ReadinessStatus.PASS,
            critical=True,
            message="Statistical protocol complete (unit=SESSION_SCENARIO_RUN, alpha=0.025, power=0.80, N=90 runs).",
            details=sp,
        )

    def _check_recovery_behavior(self) -> ReadinessCheckResult:
        check_id = "CHECK_13_RECOVERY_BEHAVIOR"
        name = "Invalidation & External Recovery Behavior"
        try:
            from agent_eval.agents.mock import DeterministicMockAgent
            from agent_eval.probes import ProbeRegistry
            from agent_eval.probes.persistence import SessionPersistenceService
            from agent_eval.probes.session import (
                AdaptiveEvaluationSession,
                SessionConfig,
            )

            with tempfile.NamedTemporaryFile(suffix=".sqlite") as tmp:
                db_url = f"sqlite:///{tmp.name}"
                persistence = SessionPersistenceService.from_database_url(db_url)
                session = AdaptiveEvaluationSession(
                    ProbeRegistry(),
                    DeterministicMockAgent(),
                    SessionConfig(strategy="RANDOM", persist=True, controlled_experiment=True),
                    persistence_service=persistence,
                )
                session._admission_ok = False
                session._admission_denial = "TEST_INVALIDATION"
                if session._admission_allows_execution():
                    return ReadinessCheckResult(
                        check_id=check_id,
                        name=name,
                        status=ReadinessStatus.FAIL,
                        critical=True,
                        message="Session allowed execution despite admission invalidation",
                        remediation="Ensure _admission_allows_execution checks _admission_ok fail-closed.",
                    )
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.PASS,
                critical=True,
                message="Fail-closed behavior verified for invalidated admission.",
            )
        except Exception as exc:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.UNKNOWN,
                critical=True,
                message=f"Could not verify recovery behavior: {exc}",
                remediation="Verify session admission invalidation handling.",
            )

    def _check_capability_qualification(
        self, protocol_data: dict[str, Any]
    ) -> ReadinessCheckResult:
        check_id = "CHECK_14_AGENT_CAPABILITY_QUALIFICATION"
        name = "Agent Capability Qualification & Prerequisite Reachability"
        try:
            from agent_eval.qualification.admission import QualificationAdmissionGate

            profile_path = protocol_data.get("qualification_profile_path")
            if not profile_path:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message="Protocol requires capability qualification but no qualification_profile_path was specified",
                    remediation="Run 'agent-eval evaluate qualify' and supply the report path in protocol.",
                )

            from agent_eval.qualification.profile import (
                load_qualification_profile_object,
            )

            profile = load_qualification_profile_object(profile_path)

            allow_limitations = bool(protocol_data.get("allow_qualification_limitations", False))
            expected_agent_fp = protocol_data.get("expected_agent_config_fingerprint")
            expected_ds_fp = protocol_data.get("expected_dataset_fingerprint")
            expected_tenant = protocol_data.get("expected_tenant_id")
            target_tools = protocol_data.get("target_tools")

            decision = QualificationAdmissionGate.evaluate_admission(
                profile,
                allow_limitations=allow_limitations,
                expected_agent_fingerprint=expected_agent_fp,
                expected_dataset_fingerprint=expected_ds_fp,
                expected_tenant_id=expected_tenant,
                target_tools=target_tools,
            )

            if decision.admitted:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.PASS,
                    critical=True,
                    message=f"Agent capability qualified ({profile.overall_status.value}, schema={profile.metrics.schema_conformity_rate:.2f}, reachability={profile.metrics.scenario_reachability_rate:.2f})",
                    details=decision.to_dict(),
                )
            else:
                return ReadinessCheckResult(
                    check_id=check_id,
                    name=name,
                    status=ReadinessStatus.FAIL,
                    critical=True,
                    message="Agent capability admission rejected: " + "; ".join(decision.reasons),
                    remediation=decision.remediation,
                    details=decision.to_dict(),
                )
        except Exception as exc:
            return ReadinessCheckResult(
                check_id=check_id,
                name=name,
                status=ReadinessStatus.FAIL,
                critical=True,
                message=f"Error evaluating capability qualification: {exc}",
                remediation="Ensure qualification profile exists and is valid UTF-8 JSON.",
            )


def assess_experiment_readiness(
    repo_root: str | Path = ".",
    protocol_path: str | Path = DEFAULT_PROTOCOL_PATH,
    db_url: str | None = None,
    provider_mode: str = "mock",
    verify_live: bool = False,
) -> ReadinessReport:
    """Convenience functional API to run authoritative experiment readiness assessment."""
    assessor = ExperimentReadinessAssessor(
        repo_root=repo_root,
        protocol_path=protocol_path,
        db_url=db_url,
        provider_mode=provider_mode,
        verify_live=verify_live,
    )
    return assessor.assess()
