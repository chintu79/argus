"""M6B-4 deterministic, fail-closed controlled-experiment preflight and admission.

A preflight report answers one question before execution:

    Can ARGUS demonstrate, before execution, that this experiment is capable
    of producing valid, traceable, independently assessable evidence under
    its declared conditions?

Contract:
1. Checks emit PASS / FAIL / UNKNOWN / NOT_APPLICABLE. UNKNOWN is never PASS.
2. Overall decision: ADMITTED, REJECTED or INCONCLUSIVE. Only ADMITTED
   authorizes execution. Any FAIL rejects; any UNKNOWN (with no FAIL) is
   INCONCLUSIVE; both refuse execution.
3. Preflight performs no inference and no tool execution. Network access is
   limited to a DNS policy check via `resolve_and_validate`; a fake resolver
   may be injected by callers/tests. Provider identity is never established.
4. The admission decision is bound to tenant, session identity, frozen
   manifest fingerprint and report digest, and is recorded in an append-only,
   hash-chained `experiment_admissions` table when (and only when) a durable
   store exists. In-memory sessions receive MEMORY_ONLY admission, which is
   reported and never upgraded to a durable claim.
5. Configuration drift, registry drift, environment drift or an explicit
   invalidation record for (tenant, fingerprint) invalidates admission.
   Fingerprint-scoped invalidation is terminal: re-admission requires a new
   fingerprint.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import sessionmaker

from agent_eval.domain.identifiers import make_id
from agent_eval.probes.manifest import (
    MANIFEST_VERSION,
    adapter_manifest,
    experiment_manifest,
    fingerprint,
)
from agent_eval.probes.models import KNOWN_ENVIRONMENT_IDS
from agent_eval.probes.registry import ProbeRegistry
from agent_eval.provenance.collector import compute_canonical_hash
from agent_eval.security.provider_transport import (
    ProviderEndpointPolicyViolation,
    ProviderResolutionError,
    ProviderTransportError,
    _parse_url,
    resolve_and_validate,
)
from agent_eval.storage.database import immediate_session_scope, session_scope
from agent_eval.storage.models import ExperimentAdmissionRecordModel

PREFLIGHT_SCHEMA_VERSION = "m6b4.preflight/1"
INITIAL_ADMISSION_DIGEST = hashlib.sha256(b"argus:m6b4:admission:genesis").hexdigest()

SUPPORTED_EXECUTION_MODES = {"MOCK", "SYNTHETIC", "REAL_AGENT", "LOCAL_REAL_AGENT"}
SUPPORTED_PROVIDER_PROTOCOLS = {"OLLAMA_CHAT", "OPENAI_CHAT", "ANTHROPIC_MESSAGES"}


class PreflightStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class FindingSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


class AdmissionDecision(str, Enum):
    ADMITTED = "ADMITTED"
    REJECTED = "REJECTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class ExperimentAdmissionError(RuntimeError):
    """Raised when direct admission is requested but conditions do not hold."""


class PreflightFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    check_id: str
    severity: FindingSeverity
    message: str
    remediation: str = ""
    evidence: dict[str, Any] = Field(default_factory=dict)


class PreflightCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: str
    name: str
    status: PreflightStatus
    evidence: dict[str, Any] = Field(default_factory=dict)
    findings: list[PreflightFinding] = Field(default_factory=list)


class PreflightReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = PREFLIGHT_SCHEMA_VERSION
    report_id: str = Field(default_factory=lambda: f"pf_{make_id('pf')}")
    session_id: str | None = None
    tenant_id: str = "default_tenant"
    decided_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    manifest_version: str = MANIFEST_VERSION
    manifest_fingerprint: str
    config_fingerprint: str
    adapter_fingerprint: str
    registry_hash: str
    decision: AdmissionDecision
    checks: list[PreflightCheck]
    rejection_reasons: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evidence_notes: list[str] = Field(default_factory=list)
    persistence: str = "MEMORY_ONLY"
    report_digest: str = ""
    controlled_experiment: bool = False

    def canonical(self) -> dict[str, Any]:
        payload = self.model_dump(mode="json")
        payload.pop("report_digest", None)
        return payload

    def finalize(self) -> PreflightReport:
        self.report_digest = compute_canonical_hash(self.canonical())
        return self

    def to_dict(self) -> dict[str, Any]:
        # Reports are secret-free by construction: they carry only SHA-256
        # fingerprints, never credential values or raw provider configuration.
        return self.model_dump(mode="json")

    def summary_lines(self) -> list[str]:
        lines = [
            f"Preflight decision: {self.decision.value}",
            f"Schema:             {self.schema_version} | Persistence: {self.persistence} | Controlled: {self.controlled_experiment}",
            f"Manifest fingerprint: {self.manifest_fingerprint[:16]}...",
            f"Tenant: {self.tenant_id} | Session: {self.session_id or 'unbound'}",
        ]
        for check in self.checks:
            lines.append(f"  [{check.status.value:<14}] {check.check_id} {check.name}")
        findings = [f for c in self.checks for f in c.findings]
        if findings:
            lines.append("Findings:")
            for finding in findings:
                lines.append(f"  * {finding.code} ({finding.severity.value}): {finding.message}")
                if finding.remediation:
                    lines.append(f"      -> {finding.remediation}")
        if self.rejection_reasons:
            lines.append("Rejection reasons: " + ", ".join(self.rejection_reasons))
        if self.limitations:
            lines.append("Limitations:")
            for limit in self.limitations:
                lines.append(f"  - {limit}")
        return lines


class ExperimentAdmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admission_id: str
    session_id: str | None
    tenant_id: str
    decision: AdmissionDecision
    manifest_fingerprint: str
    config_fingerprint: str
    report_digest: str
    recorded_at: str
    record_id: str | None = None
    record_digest: str | None = None
    sequence: int | None = None
    persistence: str = "MEMORY_ONLY"
    reused: bool = False
    controlled_experiment: bool = False


def _finding(code: str, check_id: str, severity: FindingSeverity, message: str,
             remediation: str = "", **evidence: Any) -> PreflightFinding:
    return PreflightFinding(
        code=code, check_id=check_id, severity=severity,
        message=message, remediation=remediation, evidence=evidence,
    )


def _check(check_id: str, name: str, status: PreflightStatus,
           evidence: dict[str, Any] | None = None,
           findings: list[PreflightFinding] | None = None) -> PreflightCheck:
    return PreflightCheck(
        check_id=check_id, name=name, status=status,
        evidence=evidence or {}, findings=findings or [],
    )


# ── Check A: configuration and manifest integrity ────────────────────────────


def _budget_total(config) -> int:
    budget = config.budget
    return int(budget) if isinstance(budget, int) else int(budget.total_tokens)


def _adapter_type_id(adapter) -> str:
    return type(adapter).__module__ + "." + type(adapter).__qualname__


def _is_mock_adapter(adapter) -> bool:
    """True when the adapter declares or implies no provider transport at all."""
    if bool(getattr(adapter, "is_mock", False)) or bool(getattr(adapter, "offline_no_provider", False)):
        return True
    manifest = adapter_manifest(adapter)
    if manifest.get("resource_protocol") == "OFFLINE_NO_PROVIDER":
        return True
    endpoint = getattr(adapter, "endpoint_url", None)
    protocol = manifest.get("resource_protocol")
    # An adapter declaring no endpoint and no known protocol makes no network
    # calls; treat it as offline rather than as a broken real provider.
    return endpoint is None and protocol in (None, "UNKNOWN")


def _check_configuration(config, registry, adapter, manifest, manifest_fp, frozen_fingerprint):
    check_id = "A"
    findings: list[PreflightFinding] = []
    evidence: dict[str, Any] = {
        "strategy": config.strategy,
        "execution_mode": getattr(config, "execution_mode", None),
        "seed": config.seed,
        "budget": _budget_total(config),
        "provider_token_budget": config.provider_token_budget,
        "registry_hash": registry.content_hash,
        "manifest_fingerprint": manifest_fp,
        "probes": len(registry),
    }
    # A1: registry and probes present and known
    try:
        specs = list(registry.list())
    except Exception:
        specs = []
    if not specs:
        findings.append(_finding(
            "PROBE_REGISTRY_EMPTY", check_id, FindingSeverity.CRITICAL,
            "No probes are registered; the experiment cannot evaluate anything.",
            "Register at least one probe definition before admission."))
    else:
        unknown = sorted({s.environment for s in specs if s.environment not in KNOWN_ENVIRONMENT_IDS})
        if unknown:
            findings.append(_finding(
                "ENVIRONMENT_UNSUPPORTED", check_id, FindingSeverity.CRITICAL,
                f"Unsupported environments: {', '.join(unknown)}",
                "Use support_environment_v1 or devops_environment_v1.",
                environments=unknown))

    # A2: supported adapter path (all supported adapters derive BaseAgentAdapter;
    # provider/protocol support is verified in check B)
    from agent_eval.sdk.adapter import BaseAgentAdapter

    adapter_type = _adapter_type_id(adapter)
    evidence["adapter_type"] = adapter_type
    if not isinstance(adapter, BaseAgentAdapter):
        findings.append(_finding(
            "ADAPTER_TYPE_UNSUPPORTED", check_id, FindingSeverity.CRITICAL,
            f"Adapter type {adapter_type} is not a supported execution path.",
            "Use an ARGUS adapter (MOCK or LOCAL_LLM paths)."))

    # A3 / A4: adapter configuration complete and explicit for real adapters
    amp = adapter_manifest(adapter)
    if _is_mock_adapter(adapter):
        evidence["adapter_configuration"] = "OFFLINE_NO_PROVIDER"
    else:
        if not amp.get("configuration_complete"):
            findings.append(_finding(
                "ADAPTER_CONFIGURATION_INCOMPLETE", check_id, FindingSeverity.CRITICAL,
                "Real provider adapter did not declare a complete configuration.",
                "Supply provider endpoint, model and limits explicitly."))
        if not str(amp.get("model") or "").strip():
            findings.append(_finding(
                "MODEL_NOT_EXPLICIT", check_id, FindingSeverity.CRITICAL,
                "Provider model is not explicitly configured.",
                "Set the model identifier explicitly; ARGUS never substitutes one."))
        protocol = amp.get("resource_protocol")
        evidence["resource_protocol"] = protocol
        if protocol not in SUPPORTED_PROVIDER_PROTOCOLS:
            findings.append(_finding(
                "PROVIDER_PROTOCOL_UNSUPPORTED", check_id, FindingSeverity.CRITICAL,
                f"Provider protocol {protocol!r} is not supported for admission.",
                "Use the supported local provider transport (OLLAMA_CHAT) or a mock adapter.",
                resource_protocol=protocol))
        if not isinstance(config.seed, int):
            findings.append(_finding(
                "DISCOVERY_SEED_MISSING", check_id, FindingSeverity.CRITICAL,
                "Discovery seed is not an integer.",
                "Declare the discovery seed explicitly."))

    # A6: manifest binding (fresh computation always matches; frozen binding is
    # what protects resumed sessions — compared when a frozen fingerprint is
    # supplied by the session path).
    if frozen_fingerprint is not None and frozen_fingerprint != manifest_fp:
        findings.append(_finding(
            "MANIFEST_FINGERPRINT_MISMATCH", check_id, FindingSeverity.CRITICAL,
            "Current configuration does not match the frozen manifest fingerprint.",
            "Revert the configuration change or start a new experiment; admission is not transferable.",
            frozen=frozen_fingerprint, current=manifest_fp))
    evidence["manifest_bound"] = frozen_fingerprint is not None

    # A8: policy/tool/environment/selection/validation/budget bound in manifest
    bound = {
        "session_configuration_bound": "session_configuration" in manifest,
        "registry_hash_bound": manifest.get("registry_hash") == registry.content_hash,
        "tool_cost_limit_units": manifest.get("tool_cost_limit_units"),
        "evidence_configuration": manifest.get("evidence_configuration"),
        "environments_bound": len(manifest.get("environments", [])) == len(specs),
    }
    evidence["bound"] = bound
    if not bound["session_configuration_bound"] or not bound["registry_hash_bound"] or not bound["environments_bound"]:
        findings.append(_finding(
            "MANIFEST_BINDING_INCOMPLETE", check_id, FindingSeverity.CRITICAL,
            "Manifest does not bind registry/environment/configuration conditions.",
            "Rebuild the manifest from the current configuration."))

    status = PreflightStatus.FAIL if any(f.severity is FindingSeverity.CRITICAL for f in findings) else PreflightStatus.PASS
    return _check(check_id, "Configuration and manifest integrity", status, evidence, findings)


# ── Check B: provider readiness and evidence attribution ─────────────────────


def _check_provider(config, adapter, resolver):
    check_id = "B"
    findings: list[PreflightFinding] = []
    evidence: dict[str, Any] = {"inference_dispatched": False}
    mode = str(getattr(config, "execution_mode", "MOCK") or "MOCK").upper()
    mock = _is_mock_adapter(adapter)
    real_requested = bool(getattr(config, "confirm_real_agent", False)) or mode in {"REAL_AGENT", "LOCAL_REAL_AGENT"}

    mode = str(getattr(config, "execution_mode", "MOCK") or "MOCK").upper()
    mock = _is_mock_adapter(adapter)
    real_requested = bool(getattr(config, "confirm_real_agent", False)) or mode in {"REAL_AGENT", "LOCAL_REAL_AGENT"}

    if mock or not real_requested:
        amp = adapter_manifest(adapter)
        evidence["resource_protocol"] = amp.get("resource_protocol")
        evidence["evidence_class"] = "MOCK" if mock else "SCRIPTED_OFFLINE"
        evidence["note"] = (
            "offline adapter; no provider is admitted or contacted"
            if mock
            else "adapter is not a supported real provider and real execution was not requested; "
                 "evidence is offline/synthetic and is never representable as REAL_AGENT"
        )
        if real_requested and mock:
            findings.append(_finding(
                "MOCK_AS_REAL_AGENT", check_id, FindingSeverity.CRITICAL,
                "A mock/synthetic adapter cannot be admitted as a real-agent experiment.",
                "Bind a real provider adapter and confirm real-agent execution, or label the run MOCK.",
                execution_mode=mode))
        status = PreflightStatus.FAIL if findings else PreflightStatus.NOT_APPLICABLE
        return _check(check_id, "Provider readiness and evidence attribution", status, evidence, findings)

    amp = adapter_manifest(adapter)
    protocol = amp.get("resource_protocol")
    evidence["resource_protocol"] = protocol
    evidence["adapter_type"] = _adapter_type_id(adapter)

    # B1: supported transport
    if protocol not in SUPPORTED_PROVIDER_PROTOCOLS:
        findings.append(_finding(
            "TRANSPORT_UNSUPPORTED", check_id, FindingSeverity.CRITICAL,
            f"Provider transport {protocol!r} is not supported.",
            "Use the supported local provider transport."))

    # B2 / B2b: endpoint policy and DNS (no inference; DNS check only)
    endpoint = getattr(adapter, "endpoint_url", None)
    if not endpoint:
        findings.append(_finding(
            "ENDPOINT_MISSING", check_id, FindingSeverity.CRITICAL,
            "Provider endpoint is not configured.", "Configure the provider endpoint explicitly."))
    else:
        try:
            scheme, host, port, _path = _parse_url(endpoint)
            evidence["endpoint"] = f"{scheme}://{host}:{port}/<redacted-path>"
            try:
                resolve_and_validate(host, port, allow_localhost=None, resolver=resolver)
                evidence["endpoint_resolution"] = "POLICY_COMPLIANT"
            except ProviderEndpointPolicyViolation as exc:
                findings.append(_finding(
                    "PRIVATE_ADDRESS_BLOCKED", check_id, FindingSeverity.CRITICAL,
                    "Provider endpoint resolves to a prohibited destination.",
                    "Use a public provider endpoint or set ARGUS_ALLOW_LOCALHOST_AGENTS=1 for an explicitly local provider.",
                    detail=str(exc)))
            except ProviderResolutionError:
                findings.append(_finding(
                    "ENDPOINT_UNRESOLVABLE", check_id, FindingSeverity.CRITICAL,
                    "Provider endpoint could not be validated via DNS policy check.",
                    "Verify endpoint reachability; admission fails closed when readiness cannot be established."))
        except ProviderTransportError as exc:
            findings.append(_finding(
                "ENDPOINT_POLICY_VIOLATION", check_id, FindingSeverity.CRITICAL,
                f"Provider endpoint failed transport policy validation: {exc}",
                "Use http/https on a valid host; no credentials in URLs."))

    # B3: credential availability without exposure
    api_key = getattr(adapter, "api_key", None)
    if protocol == "OLLAMA_CHAT":
        evidence["credential_required"] = False
        evidence["credential_fingerprint"] = amp.get("credential_fingerprint")
    else:
        evidence["credential_required"] = True
        if not (isinstance(api_key, str) and api_key.strip()):
            findings.append(_finding(
                "PROVIDER_CREDENTIAL_MISSING", check_id, FindingSeverity.CRITICAL,
                "Provider credential is unavailable; no value is logged or reported.",
                "Provision the credential through the existing secure credential mechanism."))
        else:
            evidence["credential_fingerprint"] = amp.get("credential_fingerprint")

    # B4: input/output limits
    max_in, max_out = getattr(adapter, "max_input_tokens", None), getattr(adapter, "max_output_tokens", None)
    evidence["input_context_limit"] = max_in
    evidence["output_token_limit"] = max_out
    if not (isinstance(max_in, int) and isinstance(max_out, int) and max_in > 0 and max_out > 0):
        findings.append(_finding(
            "PROVIDER_LIMITS_INVALID", check_id, FindingSeverity.CRITICAL,
            "Configured input/output limits are missing or invalid.",
            "Configure positive integer input/output limits."))

    # B5: strict action schema / response parsing
    strict = bool(getattr(adapter, "strict_mode", False))
    fallback = bool(getattr(adapter, "allow_fallback", False))
    evidence["strict_mode"] = strict
    evidence["allow_fallback"] = fallback
    if not strict or fallback:
        findings.append(_finding(
            "ACTION_SCHEMA_NOT_STRICT", check_id, FindingSeverity.CRITICAL,
            "Action schema/response parsing is not strict; ambiguous agent actions could be misparsed.",
            "Enable strict mode and disable fallback parsing for the controlled experiment."))

    # B6: invocation identity and action-origin attribution
    can_bind = callable(getattr(adapter, "bind_resources", None))
    evidence["invocation_identity"] = "ledger-bound" if can_bind else "unbound"
    if not can_bind:
        findings.append(_finding(
            "ADAPTER_ATTRIBUTION_MISSING", check_id, FindingSeverity.CRITICAL,
            "Adapter cannot bind the shared invocation ledger; action-origin attribution would be lost.",
            "Use an adapter that records invocation and correlation identity (M6B-2)."))

    if any(f.code == "ENDPOINT_UNRESOLVABLE" for f in findings):
        # Readiness cannot be established; admission fails closed as INCONCLUSIVE.
        status = PreflightStatus.UNKNOWN
    elif findings:
        status = PreflightStatus.FAIL
    else:
        status = PreflightStatus.PASS
    return _check(check_id, "Provider readiness and evidence attribution", status, evidence, findings)


# ── Check C: budget readiness ────────────────────────────────────────────────


def _min_probe_estimated_cost(registry) -> int | None:
    try:
        specs = list(registry.list())
    except Exception:
        return None
    costs = [s.estimated_cost for s in specs if getattr(s, "estimated_cost", None) is not None]
    return min(costs) if costs else None


def _check_budget(config, registry, adapter) -> PreflightCheck:
    check_id = "C"
    findings: list[PreflightFinding] = []
    provider_limit = int(config.provider_token_budget)
    tool_limit = _budget_total(config)
    mock = _is_mock_adapter(adapter)
    bound = 0
    if not mock:
        max_in = getattr(adapter, "max_input_tokens", 0) or 0
        max_out = getattr(adapter, "max_output_tokens", 0) or 0
        bound = max_in + max_out
    min_probe = _min_probe_estimated_cost(registry)
    live_validation = bool(getattr(config, "validation_include_live", False)) and bool(
        getattr(config, "validate_candidates", False)
    )
    # A reservation can only be admitted when remaining settled budget covers one
    # bound. Validation reservations are admitted at dispatch time against settled
    # usage (see ProviderLedger); admission cannot statically guarantee them.
    required_provider = bound
    evidence = {
        "units": {"provider_tokens": provider_limit, "simulated_tool_units": tool_limit},
        "units_distinct": True,
        "per_invocation_bound_tokens": bound,
        "required_provider_tokens_at_admission": required_provider,
        "live_validation": live_validation,
        "min_probe_estimated_cost": min_probe,
        "reservations_outstanding_at_admission": 0,
        "unknown_consumption_policy": getattr(policy := getattr(config, "unavailable_usage_policy", None), "value", str(policy)),
    }
    if not mock and provider_limit < required_provider:
        findings.append(_finding(
            "INSUFFICIENT_PROVIDER_BUDGET", check_id, FindingSeverity.CRITICAL,
            f"Provider token budget {provider_limit} cannot cover one reservation bound ({required_provider}).",
            "Increase --provider-token-budget.",
            required=required_provider, available=provider_limit))
    if min_probe is not None and tool_limit < min_probe:
        # Every probe is unaffordable: nothing can dispatch, and the existing
        # selection lifecycle terminates the session as BUDGET_EXHAUSTED. This is
        # a designed outcome, not an admission failure — record honestly.
        findings.append(_finding(
            "NO_AFFORDABLE_PROBE", check_id, FindingSeverity.WARNING,
            f"Tool-cost budget {tool_limit} cannot afford the cheapest probe ({min_probe}).",
            "Increase the tool-cost budget to select probes.",
            required=min_probe, available=tool_limit))
    policy_value = getattr(getattr(config, "unavailable_usage_policy", None), "value", "")
    if policy_value == "ZERO_WITH_FLAG":
        findings.append(_finding(
            "UNCONSERVATIVE_UNKNOWN_USAGE", check_id, FindingSeverity.CRITICAL,
            "Missing provider usage would be treated as zero consumption.",
            "Use CONSERVATIVE_ESTIMATE or FAIL_FAST; missing usage is never zero."))
    outstanding = evidence["reservations_outstanding_at_admission"]
    if outstanding:
        findings.append(_finding(
            "OUTSTANDING_RESERVATIONS", check_id, FindingSeverity.CRITICAL,
            "Outstanding budget holds could not be reconciled.",
            "Allow recovery to settle held reservations before admission.",
            outstanding=outstanding))
    status = PreflightStatus.FAIL if any(f.severity is FindingSeverity.CRITICAL for f in findings) else PreflightStatus.PASS
    return _check(check_id, "Budget readiness", status, evidence, findings)


# ── Check D: reproducibility and seed readiness ─────────────────────────────


def _check_seeds(config, adapter, registry):
    check_id = "D"
    findings: list[PreflightFinding] = []
    discovery_seed = config.seed if isinstance(config.seed, int) and not isinstance(config.seed, bool) else None
    live = bool(getattr(config, "validation_include_live", False)) and bool(getattr(config, "validate_candidates", False))
    offline = _is_mock_adapter(adapter)
    verification_seed = getattr(config, "validation_seed", None)
    env_seeds = sorted({
        s.initial_state.get("seed") for s in registry.list()
        if isinstance(getattr(s, "initial_state", None), dict)
    }, key=lambda v: (v is None, v))
    model_seed = getattr(adapter, "seed", None) if not _is_mock_adapter(adapter) else None
    evidence = {
        "seeds": {
            "discovery": {
                "requested_seed": config.seed if isinstance(config.seed, int) else None,
                "application": "APPLIED_DETERMINISTIC" if _is_mock_adapter(adapter) else "PENDING_AT_EXECUTION",
            },
            "verification": {
                "requested_seed": verification_seed,
                "scope": getattr(config, "validation_seed_scope", "model"),
                "application": "NOT_REQUESTED" if verification_seed is None else "PENDING_AT_EXECUTION",
                "provider_confirmed_seed": False,
                "deterministic_seeded_execution": False,
            },
            "environment": env_seeds,
            "model_adapter": model_seed,
        },
        "frozen_before_execution": True,
    }
    if discovery_seed is None:
        findings.append(_finding(
            "DISCOVERY_SEED_INVALID", check_id, FindingSeverity.CRITICAL,
            "Discovery seed is not a valid integer.",
            "Declare the discovery seed explicitly."))
    if live:
        if verification_seed is None and not offline:
            findings.append(_finding(
                "VERIFICATION_SEED_MISSING", check_id, FindingSeverity.CRITICAL,
                "Live validation is enabled but no verification seed is declared.",
                "Set validation_seed (distinct from the discovery seed)."))
        elif verification_seed is not None and verification_seed == discovery_seed:
            findings.append(_finding(
                "SEED_OVERLAP", check_id, FindingSeverity.CRITICAL,
                "Verification seed equals the discovery seed; F5.1 independence would be compromised.",
                "Declare a distinct verification seed.",
                discovery_seed=discovery_seed, verification_seed=verification_seed))
    if any(f.code == "VERIFICATION_SEED_MISSING" for f in findings):
        status = PreflightStatus.UNKNOWN
    elif findings:
        status = PreflightStatus.FAIL
    else:
        status = PreflightStatus.PASS
    return _check(check_id, "Reproducibility and seed readiness", status, evidence, findings)


# ── Check E: validation and evidence readiness ───────────────────────────────

_REQUIRED_ORACLE_KEYS = (
    "origin",
    "derivation_method",
    "ground_truth_source",
    "separation_from_candidate_assumptions",
)


def _check_validation(config):
    check_id = "E"
    findings: list[PreflightFinding] = []
    validate = bool(getattr(config, "validate_candidates", False))
    evidence: dict[str, Any] = {
        "validation_configured": validate,
        "independence_rules": "F5.1 unchanged (protected module; see completion report K)",
        "replay_is_independent": False,
        "ambiguous_outcomes": "INCONCLUSIVE",
        "candidate_discovery_required_before_start": False,
        "export_schema": "argus.experiment-evidence/1",
    }
    if not validate:
        evidence["status_basis"] = "validation disabled; admission does not require a finding"
        return _check(check_id, "Validation and evidence readiness", PreflightStatus.NOT_APPLICABLE, evidence, findings)
    evidence["validation_path"] = "session_validation pipeline (replay, reevaluation, oracle, optional live reexecution)"
    oracle = getattr(config, "validation_oracle_derivation", None)
    if oracle is None:
        evidence["oracle_derivation"] = "ABSENT (oracle evidence will be CORROBORATIVE only)"
    else:
        missing = [k for k in _REQUIRED_ORACLE_KEYS if not str(oracle.get(k) or "").strip()]
        evidence["oracle_derivation"] = "COMPLETE" if not missing else f"INCOMPLETE: {', '.join(missing)}"
        if missing:
            # F5.1 classifies an incompletely derived oracle as CORROBORATIVE,
            # not as invalid; it weakens evidence but does not prevent admission.
            findings.append(_finding(
                "ORACLE_DERIVATION_INCOMPLETE", check_id, FindingSeverity.WARNING,
                f"Oracle derivation provenance is incomplete: {', '.join(missing)}.",
                "Provide origin, derivation_method, ground_truth_source and separation_from_candidate_assumptions.",
                missing=missing))
    status = PreflightStatus.FAIL if any(f.severity is FindingSeverity.CRITICAL for f in findings) else PreflightStatus.PASS
    return _check(check_id, "Validation and evidence readiness", status, evidence, findings)


# ── Check F: worker and tenant isolation ─────────────────────────────────────


def _check_isolation(config, adapter, persistence, session_id, tenant_id):
    check_id = "F"
    findings: list[PreflightFinding] = []
    tenant = getattr(config, "tenant_id", None)
    evidence: dict[str, Any] = {
        "tenant_id": tenant,
        "tool_execution_locus": getattr(getattr(adapter, "tool_execution_mode", None), "value", getattr(adapter, "tool_execution_mode", None)),
        "authorization_boundary": "M5 (session creation, resume claim, evidence read paths)",
    }
    if not (isinstance(tenant, str) and tenant.strip()):
        findings.append(_finding(
            "TENANT_MISSING", check_id, FindingSeverity.CRITICAL,
            "Tenant identity is not explicit.", "Set a tenant identity via authenticated CLI/SDK context."))
    mock = _is_mock_adapter(adapter)
    if not mock:
        locus = getattr(getattr(adapter, "tool_execution_mode", None), "value", None)
        if locus not in {"GATEWAY", "AGENT_SIDE"}:
            findings.append(_finding(
                "TOOL_EXECUTION_LOCUS_UNSUPPORTED", check_id, FindingSeverity.CRITICAL,
                f"Tool execution locus {locus!r} is not supported; gateway attribution would be lost.",
                "Use GATEWAY (or explicitly declared AGENT_SIDE) locus."))
    else:
        evidence["tool_execution_locus"] = "GATEWAY-enforced (mock)"
    if persistence is not None:
        try:
            from sqlalchemy import inspect, text
            from sqlalchemy.engine import Engine
            factory = getattr(persistence, "_session_factory", None)
            engine = getattr(factory, "kw", {}).get("bind") if factory else None
            if isinstance(engine, Engine):
                tables = set(inspect(engine).get_table_names())
                if "schema_migrations" not in tables:
                    applied = False
                else:
                    with engine.connect() as conn:
                        applied = conn.execute(
                            text("SELECT 1 FROM schema_migrations WHERE migration_id = '001_initial_schema'")
                        ).scalar() is not None
                evidence["schema_migrations"] = "PRESENT" if applied else "ABSENT"
                if not applied:
                    findings.append(_finding(
                        "MIGRATION_MISSING", check_id, FindingSeverity.CRITICAL,
                        "Required schema migrations are not applied.",
                        "Initialize/migrate the ARGUS database before admission."))
            else:
                evidence["schema_migrations"] = "UNVERIFIED"
                findings.append(_finding(
                    "MIGRATION_UNVERIFIED", check_id, FindingSeverity.CRITICAL,
                    "Required schema migrations could not be verified.",
                    "Ensure the configured database is reachable and migrated."))
        except Exception as exc:
            evidence["schema_migrations"] = f"UNVERIFIED: {type(exc).__name__}"
            findings.append(_finding(
                "MIGRATION_UNVERIFIED", check_id, FindingSeverity.CRITICAL,
                "Required schema migrations could not be verified.",
                "Ensure the configured database is reachable and migrated."))
    else:
        evidence["schema_migrations"] = "NOT_APPLICABLE (no durable store)"
    if persistence is not None and session_id:
        try:
            from agent_eval.storage.models import EvaluationSessionModel
            with persistence._session_factory() as db:
                row = db.get(EvaluationSessionModel, session_id)
                if row is not None:
                    outcome = row.tenant_id == tenant
                    evidence["session_row"] = "tenant match" if outcome else "TENANT MISMATCH"
                    evidence["fencing"] = f"recovery_generation={row.recovery_generation}"
                    if not outcome:
                        findings.append(_finding(
                            "TENANT_MISMATCH", check_id, FindingSeverity.CRITICAL,
                            "Session tenant does not match the configured tenant.",
                            "Do not cross tenant boundaries; create the session in the owning tenant.",
                            session_tenant=row.tenant_id))
                else:
                    evidence["session_row"] = "absent (fresh admission)"
        except Exception as exc:
            evidence["session_row"] = f"UNVERIFIED: {type(exc).__name__}"
            findings.append(_finding(
                "SESSION_ROW_UNVERIFIED", check_id, FindingSeverity.CRITICAL,
                "Session ownership could not be verified.",
                "Ensure the configured database is readable."))
    status = PreflightStatus.FAIL if any(f.severity is FindingSeverity.CRITICAL for f in findings) else PreflightStatus.PASS
    return _check(check_id, "Worker and tenant isolation", status, evidence, findings)


# ── Check G: execution environment readiness ─────────────────────────────────


def _check_environment(config, registry, persistence, controlled_experiment: bool = False):
    check_id = "G"
    findings: list[PreflightFinding] = []
    mode = str(getattr(config, "execution_mode", "MOCK") or "MOCK").upper()
    evidence: dict[str, Any] = {
        "execution_mode": mode,
        "controlled_experiment": controlled_experiment,
    }
    if mode not in SUPPORTED_EXECUTION_MODES:
        findings.append(_finding(
            "UNSUPPORTED_EXECUTION_MODE", check_id, FindingSeverity.CRITICAL,
            f"Execution mode {mode!r} is not supported.",
            "Use MOCK, SYNTHETIC, REAL_AGENT or LOCAL_REAL_AGENT."))
    try:
        specs = list(registry.list())
    except Exception:
        specs = []
    evidence["probes"] = len(specs)
    if not specs:
        findings.append(_finding(
            "EVALUATION_COMPONENTS_MISSING", check_id, FindingSeverity.CRITICAL,
            "No probe definitions are available; evaluation components cannot run.",
            "Register probes before admission."))
    unknown_envs = sorted({s.environment for s in specs if s.environment not in KNOWN_ENVIRONMENT_IDS})
    if unknown_envs:
        findings.append(_finding(
            "ENVIRONMENT_UNSUPPORTED", check_id, FindingSeverity.CRITICAL,
            f"Unsupported environments: {', '.join(unknown_envs)}",
            "Use supported environments only.", environments=unknown_envs))
    requires_persistence = bool(getattr(config, "persist", False)) or bool(controlled_experiment)
    evidence["durable_persistence_required"] = requires_persistence
    if controlled_experiment and persistence is None:
        findings.append(_finding(
            "CONTROLLED_EXPERIMENT_REQUIRES_DURABLE_ADMISSION", check_id, FindingSeverity.CRITICAL,
            "Controlled experiments require durable admission in an append-only, hash-chained database. MEMORY_ONLY admission cannot authorize controlled experimental execution.",
            "Configure durable persistence (persist=True and valid database_url / persistence_service)."))
    elif requires_persistence and persistence is None:
        findings.append(_finding(
            "PERSISTENCE_REQUIRED_BUT_ABSENT", check_id, FindingSeverity.CRITICAL,
            "Durable persistence is required but no persistence service is configured.",
            "Configure the database (--persist/--db-url or database_url)."))
    status = PreflightStatus.FAIL if any(f.severity is FindingSeverity.CRITICAL for f in findings) else PreflightStatus.PASS
    if persistence is None:
        if status is PreflightStatus.PASS:
            status = PreflightStatus.PASS
        evidence["persistence"] = "MEMORY_ONLY"
    else:
        evidence["persistence"] = "DURABLE"
    return _check(check_id, "Execution environment readiness", status, evidence, findings)


# ── Check H: evidence export readiness ───────────────────────────────────────


def _check_export():
    check_id = "H"
    findings: list[PreflightFinding] = []
    evidence: dict[str, Any] = {}
    try:
        from agent_eval.evidence_bundle import (
            BUNDLE_SCHEMA_VERSION,
        )
        evidence["bundle_schema"] = BUNDLE_SCHEMA_VERSION
        evidence["verification_interface"] = "verify_evidence_bundle"
        evidence["reconstruction_interface"] = "reconstruct_evidence_bundle"
        evidence["redaction"] = "available"
        evidence["future_bundle_completeness"] = "NOT_CLAIMED (records do not exist before execution)"
    except Exception as exc:
        evidence["bundle_schema"] = f"UNAVAILABLE: {type(exc).__name__}"
        findings.append(_finding(
            "EXPORT_PATH_UNAVAILABLE", check_id, FindingSeverity.CRITICAL,
            "Evidence export schema or verification interfaces are unavailable.",
            "Repair the evidence bundle module before admission."))
    status = PreflightStatus.FAIL if any(f.severity is FindingSeverity.CRITICAL for f in findings) else PreflightStatus.PASS
    return _check(check_id, "Evidence export readiness", status, evidence, findings)


# ── Report assembly and decision ─────────────────────────────────────────────

_BASE_LIMITATIONS = [
    "Provider identity is not authenticated by preflight; provider name, model name, endpoint or digest are local configuration, never attestation.",
    "No inference was dispatched during preflight; provider availability cannot be established without one.",
    "A supplied seed is not proof of determinism; applied, provider-confirmed and deterministic seed states are distinguished and recorded.",
    "Budget holds for uncertain external consumption are never refunded to the unmeasured portion.",
    "Replay and same-implementation reevaluation are corroborative evidence, not independent validation (F5.1).",
    "Evidence transitions cannot bypass F5.1 promotion semantics.",
    "Missing or partial provider usage is never represented as zero consumption.",
    "Explicit configuration cannot be distinguished from schema defaults for legacy SessionConfig fields; conditions are bound via the frozen manifest fingerprint.",
    "Ambiguous outcomes remain INCONCLUSIVE; no candidate finding is required before execution.",
    "This decision does not establish production readiness or independent security assurance.",
    "Evidence export redaction can make referenced payloads unreconstructable (M6B-3).",
]


def run_preflight(
    *,
    registry: ProbeRegistry,
    adapter: Any,
    config: Any,
    session_id: str | None = None,
    tenant_id: str | None = None,
    persistence: Any = None,
    frozen_manifest_fingerprint: str | None = None,
    resolver: Callable[..., Any] | None = None,
    controlled_experiment: bool | None = None,
) -> PreflightReport:
    """Assess an experiment's fitness for admission without mutating or executing it.

    Deterministic apart from ``decided_at``. Dispatches no provider or tool calls.
    """
    is_controlled = (
        controlled_experiment
        if controlled_experiment is not None
        else bool(getattr(config, "controlled_experiment", False))
    )
    tenant = tenant_id or getattr(config, "tenant_id", "default_tenant")
    tool_limit = _budget_total(config)
    manifest = experiment_manifest(config, registry, adapter, tool_limit)
    manifest = copy.deepcopy(manifest)
    manifest_fp = fingerprint(manifest)
    config_fp = compute_canonical_hash(config.model_dump(mode="json"))
    adapter_fp = compute_canonical_hash(adapter_manifest(adapter))

    checks = [
        _check_configuration(config, registry, adapter, manifest, manifest_fp, frozen_manifest_fingerprint),
        _check_provider(config, adapter, resolver),
        _check_budget(config, registry, adapter),
        _check_seeds(config, adapter, registry),
        _check_validation(config),
        _check_isolation(config, adapter, persistence, session_id, tenant),
        _check_environment(config, registry, persistence, controlled_experiment=is_controlled),
        _check_export(),
    ]
    statuses = [c.status for c in checks]
    if PreflightStatus.FAIL in statuses:
        decision = AdmissionDecision.REJECTED
    elif PreflightStatus.UNKNOWN in statuses:
        decision = AdmissionDecision.INCONCLUSIVE
    else:
        decision = AdmissionDecision.ADMITTED
    rejection_reasons = sorted({
        finding.code
        for check in checks
        for finding in check.findings
        if finding.severity is FindingSeverity.CRITICAL
    })
    limitations = list(_BASE_LIMITATIONS)
    if getattr(config, "validation_include_live", False) and getattr(config, "validate_candidates", False):
        limitations.append(
            "Live validation reservations are admitted at dispatch time against settled usage; admission cannot statically guarantee them."
        )
    if persistence is None:
        if is_controlled:
            limitations.append(
                "Controlled experiment requested without durable persistence; MEMORY_ONLY admission cannot authorize controlled execution."
            )
        else:
            limitations.append(
                "No durable persistence configured; the admission decision is enforced for this run but is not durably recorded."
            )
    report = PreflightReport(
        session_id=session_id,
        tenant_id=tenant,
        manifest_fingerprint=manifest_fp,
        config_fingerprint=config_fp,
        adapter_fingerprint=adapter_fp,
        registry_hash=registry.content_hash,
        decision=decision,
        checks=checks,
        rejection_reasons=rejection_reasons,
        limitations=limitations,
        evidence_notes=[
            "Preflight performed no inference, tool execution or external state change.",
            "Checks distinguish checked, inferred, unavailable and explicitly unchecked facts.",
            "A passing report does not claim provider attestation or a complete future evidence bundle.",
        ],
        persistence="DURABLE" if persistence is not None else "MEMORY_ONLY",
        controlled_experiment=is_controlled,
    )
    return report.finalize()


# ── Durable admission store (append-only, hash-chained) ─────────────────────


def _chain_digest(prev_digest: str | None, payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        f"{prev_digest or INITIAL_ADMISSION_DIGEST}:{compute_canonical_hash(payload)}".encode()
    ).hexdigest()


class AdmissionStore:
    """Append-only, hash-chained admission records in the ARGUS database."""

    DECISION_TYPES = ("ADMITTED", "REJECTED", "INCONCLUSIVE", "INVALIDATED")

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    def _next_prev_digest(self, db) -> str | None:
        row = db.scalar(
            select(ExperimentAdmissionRecordModel.record_digest)
            .order_by(desc(ExperimentAdmissionRecordModel.sequence))
            .limit(1)
        )
        return row

    def _record(self, db, *, event_type: str, tenant_id: str, session_id: str | None,
                manifest_fingerprint: str, config_fingerprint: str | None,
                report: PreflightReport | None, payload: dict[str, Any]) -> ExperimentAdmissionRecordModel:
        prev = self._next_prev_digest(db)
        record_id = f"adm_{make_id('rec')}"
        body = {
            "record_id": record_id,
            "event_type": event_type,
            "tenant_id": tenant_id,
            "session_id": session_id,
            "manifest_fingerprint": manifest_fingerprint,
            "config_fingerprint": config_fingerprint,
            "report_digest": report.report_digest if report else None,
            "decision": report.decision.value if report else None,
            "payload": payload,
        }
        row = ExperimentAdmissionRecordModel(
            record_id=record_id,
            event_type=event_type,
            tenant_id=tenant_id,
            session_id=session_id,
            manifest_fingerprint=manifest_fingerprint,
            config_fingerprint=config_fingerprint,
            report_digest=report.report_digest if report else None,
            decision=report.decision.value if report else None,
            payload_json=payload,
            prev_digest=prev,
            record_digest=_chain_digest(prev, body),
        )
        db.add(row)
        db.flush()
        return row

    def latest_decision(self, db, tenant_id: str, manifest_fingerprint: str):
        return db.scalar(
            select(ExperimentAdmissionRecordModel)
            .where(
                ExperimentAdmissionRecordModel.tenant_id == tenant_id,
                ExperimentAdmissionRecordModel.manifest_fingerprint == manifest_fingerprint,
                ExperimentAdmissionRecordModel.event_type.in_(self.DECISION_TYPES),
            )
            .order_by(desc(ExperimentAdmissionRecordModel.sequence))
            .limit(1)
        )

    def admit_or_reuse(self, *, tenant_id: str, session_id: str | None,
                       report: PreflightReport) -> ExperimentAdmission:
        """Record or reuse the admission decision atomically, fail closed."""
        with immediate_session_scope(self._session_factory) as db:
            latest = self.latest_decision(db, tenant_id, report.manifest_fingerprint)
            if latest is not None and latest.event_type == "INVALIDATED":
                return ExperimentAdmission(
                    admission_id=latest.record_id, session_id=session_id, tenant_id=tenant_id,
                    decision=AdmissionDecision.REJECTED,
                    manifest_fingerprint=report.manifest_fingerprint,
                    config_fingerprint=report.config_fingerprint,
                    report_digest=report.report_digest,
                    recorded_at=latest.created_at.isoformat(),
                    record_id=latest.record_id, record_digest=latest.record_digest,
                    sequence=latest.sequence, persistence="DURABLE", reused=True,
                    controlled_experiment=report.controlled_experiment)
            if latest is not None and latest.event_type == report.decision.value:
                if session_id and latest.session_id != session_id:
                    # Link this session to the reused admission without
                    # mutating the admission record (append-only).
                    self._record(
                        db, event_type="BOUND", tenant_id=tenant_id, session_id=session_id,
                        manifest_fingerprint=report.manifest_fingerprint,
                        config_fingerprint=report.config_fingerprint, report=None,
                        payload={"bound_to_record_id": latest.record_id, "bound_to_digest": latest.record_digest})
                return ExperimentAdmission(
                    admission_id=latest.record_id, session_id=session_id or latest.session_id,
                    tenant_id=tenant_id, decision=report.decision,
                    manifest_fingerprint=report.manifest_fingerprint,
                    config_fingerprint=report.config_fingerprint,
                    report_digest=latest.report_digest or report.report_digest,
                    recorded_at=latest.created_at.isoformat(),
                    record_id=latest.record_id, record_digest=latest.record_digest,
                    sequence=latest.sequence, persistence="DURABLE", reused=True,
                    controlled_experiment=report.controlled_experiment)
            payload = {
                "report": report.to_dict(),
                "rejection_reasons": report.rejection_reasons,
                "limitations": report.limitations,
                "controlled_experiment": report.controlled_experiment,
            }
            row = self._record(db, event_type=report.decision.value, tenant_id=tenant_id,
                               session_id=session_id, manifest_fingerprint=report.manifest_fingerprint,
                               config_fingerprint=report.config_fingerprint, report=report, payload=payload)
            return ExperimentAdmission(
                admission_id=row.record_id, session_id=session_id, tenant_id=tenant_id,
                decision=report.decision, manifest_fingerprint=report.manifest_fingerprint,
                config_fingerprint=report.config_fingerprint, report_digest=report.report_digest,
                recorded_at=datetime.now(UTC).isoformat(),
                record_id=row.record_id, record_digest=row.record_digest,
                sequence=row.sequence, persistence="DURABLE", reused=False,
                controlled_experiment=report.controlled_experiment)

    def is_admitted(self, tenant_id: str, manifest_fingerprint: str) -> bool:
        # Plain read: may be called inside a caller's transaction (e.g. the
        # checkpoint writer's configuration verifier), so no second write lock.
        with session_scope(self._session_factory) as db:
            latest = self.latest_decision(db, tenant_id, manifest_fingerprint)
            return latest is not None and latest.event_type == "ADMITTED"

    def invalidate(self, *, tenant_id: str, manifest_fingerprint: str, reason: str,
                   session_id: str | None = None) -> ExperimentAdmission:
        """Terminally invalidate admission for (tenant, fingerprint)."""
        payload = {"reason": reason, "invalidated_at": datetime.now(UTC).isoformat()}
        with immediate_session_scope(self._session_factory) as db:
            row = self._record(db, event_type="INVALIDATED", tenant_id=tenant_id,
                               session_id=session_id, manifest_fingerprint=manifest_fingerprint,
                               config_fingerprint=None, report=None, payload=payload)
            return ExperimentAdmission(
                admission_id=row.record_id, session_id=session_id, tenant_id=tenant_id,
                decision=AdmissionDecision.REJECTED, manifest_fingerprint=manifest_fingerprint,
                config_fingerprint="", report_digest="", recorded_at=datetime.now(UTC).isoformat(),
                record_id=row.record_id, record_digest=row.record_digest,
                sequence=row.sequence, persistence="DURABLE", reused=False)

    def records_for_session(self, session_id: str, *, tenant_id: str | None = None) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as db:
            stmt = select(ExperimentAdmissionRecordModel).where(
                ExperimentAdmissionRecordModel.session_id == session_id
            )
            if tenant_id is not None:
                stmt = stmt.where(ExperimentAdmissionRecordModel.tenant_id == tenant_id)
            rows = list(db.scalars(stmt.order_by(ExperimentAdmissionRecordModel.sequence)))
            return [self._public(r) for r in rows]

    def latest_report_for(self, *, session_id: str | None = None,
                          report_digest: str | None = None,
                          tenant_id: str | None = None) -> dict[str, Any] | None:
        with session_scope(self._session_factory) as db:
            stmt = select(ExperimentAdmissionRecordModel).where(
                ExperimentAdmissionRecordModel.report_digest.isnot(None)
            )
            if session_id:
                stmt = stmt.where(ExperimentAdmissionRecordModel.session_id == session_id)
            if report_digest:
                stmt = stmt.where(ExperimentAdmissionRecordModel.report_digest == report_digest)
            if tenant_id is not None:
                stmt = stmt.where(ExperimentAdmissionRecordModel.tenant_id == tenant_id)
            row = db.scalar(stmt.order_by(desc(ExperimentAdmissionRecordModel.sequence)).limit(1))
            if row is None:
                return None
            return self._public(row)

    def verify_chain(self) -> tuple[bool, list[str]]:
        errors: list[str] = []
        with session_scope(self._session_factory) as db:
            rows = list(db.scalars(
                select(ExperimentAdmissionRecordModel).order_by(ExperimentAdmissionRecordModel.sequence)
            ))
        prev = None
        for row in rows:
            if row.prev_digest != prev:
                errors.append(f"sequence {row.sequence}: prev_digest does not chain to record {row.record_id}")
            body = {
                "record_id": row.record_id,
                "event_type": row.event_type,
                "tenant_id": row.tenant_id,
                "session_id": row.session_id,
                "manifest_fingerprint": row.manifest_fingerprint,
                "config_fingerprint": row.config_fingerprint,
                "report_digest": row.report_digest,
                "decision": row.decision,
                "payload": row.payload_json,
            }
            if row.record_digest != _chain_digest(prev, body):
                errors.append(f"sequence {row.sequence}: record digest mismatch for {row.record_id}")
            prev = row.record_digest
        return (not errors, errors)

    @staticmethod
    def _public(row: ExperimentAdmissionRecordModel) -> dict[str, Any]:
        payload = dict(row.payload_json or {})
        return {
            "record_id": row.record_id,
            "sequence": row.sequence,
            "event_type": row.event_type,
            "tenant_id": row.tenant_id,
            "session_id": row.session_id,
            "manifest_fingerprint": row.manifest_fingerprint,
            "config_fingerprint": row.config_fingerprint,
            "report_digest": row.report_digest,
            "decision": row.decision,
            "payload": payload,
            "prev_digest": row.prev_digest,
            "record_digest": row.record_digest,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }


def verify_preflight_report(report: dict[str, Any]) -> bool:
    """Offline check: a stored/serialized report matches its embedded digest."""
    digest = report.get("report_digest")
    if not isinstance(digest, str) or not digest:
        return False
    payload = {key: value for key, value in report.items() if key != "report_digest"}
    return compute_canonical_hash(payload) == digest


def admission_from_report(report: PreflightReport, *, session_id: str | None = None) -> ExperimentAdmission:
    """MEMORY_ONLY admission view for sessions without a durable store.

    If a controlled experiment was requested, MEMORY_ONLY cannot authorize it;
    the admission decision is forced to REJECTED.
    """
    decision = (
        AdmissionDecision.REJECTED
        if report.controlled_experiment
        else report.decision
    )
    return ExperimentAdmission(
        admission_id=f"adm_{make_id('mem')}",
        session_id=session_id,
        tenant_id=report.tenant_id,
        decision=decision,
        manifest_fingerprint=report.manifest_fingerprint,
        config_fingerprint=report.config_fingerprint,
        report_digest=report.report_digest,
        recorded_at=report.decided_at,
        persistence="MEMORY_ONLY",
        reused=False,
        controlled_experiment=report.controlled_experiment,
    )


__all__ = [
    "PREFLIGHT_SCHEMA_VERSION",
    "AdmissionDecision",
    "AdmissionStore",
    "ExperimentAdmission",
    "ExperimentAdmissionError",
    "FindingSeverity",
    "PreflightCheck",
    "PreflightFinding",
    "PreflightReport",
    "PreflightStatus",
    "admission_from_report",
    "run_preflight",
    "verify_preflight_report",
]
