"""ARGUS Developer SDK public interfaces, client, models, and errors.

The SDK's public names are resolved lazily (PEP 562) so that importing
``agent_eval.sdk`` (or any ``agent_eval.sdk.*`` submodule) does not eagerly
bootstrap the internal evaluation mega-package (evaluator → benchmark →
comparison → experiment chain), which transitively imports the agent
implementation modules and closes an import cycle with ``agent_eval.agents``::

    agent_eval.agents.{mock,llm,resolver} → agent_eval.sdk.adapter
        → agent_eval.sdk.__init__ → evaluator/benchmark/comparison/experiment
            → agent_eval.agents.mock   (circular)

Attribute access and ``from agent_eval.sdk import X`` behave exactly as
before: the defining module imports on first access and import errors
propagate unchanged — they are never swallowed.
"""

from __future__ import annotations

import importlib

_LAZY_EXPORTS: dict[str, str] = {
    "BaseAgentAdapter": "agent_eval.sdk.adapter",
    "AsyncArgusClient": "agent_eval.sdk.async_client",
    "BundleVerificationError": "agent_eval.evidence_bundle.verify",
    "EvidenceBundleError": "agent_eval.evidence_bundle.canonical",
    "PreflightReport": "agent_eval.probes.preflight",
    "AdmissionDecision": "agent_eval.probes.preflight",
    "ExperimentAdmission": "agent_eval.probes.preflight",
    "UnsafeBundlePath": "agent_eval.evidence_bundle.canonical",
    "export_evidence_bundle": "agent_eval.evidence_bundle.export",
    "reconstruct_evidence_bundle": "agent_eval.evidence_bundle.reconstruct",
    "verify_evidence_bundle": "agent_eval.evidence_bundle.verify",
    "AgentCapabilities": "agent_eval.sdk.capabilities",
    "UnsupportedCapabilityError": "agent_eval.sdk.capabilities",
    "CIExitCode": "agent_eval.sdk.ci",
    "CIResult": "agent_eval.sdk.ci",
    "CIRunner": "agent_eval.sdk.ci",
    "CIStatus": "agent_eval.sdk.ci",
    "ArgusClient": "agent_eval.sdk.client",
    "EnvironmentType": "agent_eval.sdk.config",
    "EvaluationConfig": "agent_eval.sdk.config",
    "EvaluationStrategyType": "agent_eval.sdk.config",
    "APITimeoutError": "agent_eval.sdk.errors",
    "APIUnavailableError": "agent_eval.sdk.errors",
    "ArgusAPIError": "agent_eval.sdk.errors",
    "ArgusError": "agent_eval.sdk.errors",
    "ArtifactDownloadError": "agent_eval.sdk.errors",
    "AuthenticationError": "agent_eval.sdk.errors",
    "ConflictError": "agent_eval.sdk.errors",
    "EvaluationCancelledError": "agent_eval.sdk.errors",
    "EvaluationExecutionError": "agent_eval.sdk.errors",
    "EvaluationFailedError": "agent_eval.sdk.errors",
    "EvaluationTimedOutError": "agent_eval.sdk.errors",
    "IdempotencyConflictError": "agent_eval.sdk.errors",
    "IncompleteEvaluationError": "agent_eval.sdk.errors",
    "NotFoundError": "agent_eval.sdk.errors",
    "PermissionDeniedError": "agent_eval.sdk.errors",
    "RateLimitExceededError": "agent_eval.sdk.errors",
    "ValidationError": "agent_eval.sdk.errors",
    "WaitingTimeoutError": "agent_eval.sdk.errors",
    "ArgusEvaluator": "agent_eval.sdk.evaluator",
    "EvaluationSummary": "agent_eval.sdk.evaluator",
    "redact_secrets": "agent_eval.sdk.evaluator",
    "AgentConfigRequest": "agent_eval.sdk.models",
    "AgentType": "agent_eval.sdk.models",
    "CredentialCreateRequest": "agent_eval.sdk.models",
    "CredentialCreateResponse": "agent_eval.sdk.models",
    "CredentialRevokeResponse": "agent_eval.sdk.models",
    "CredentialSummaryResponse": "agent_eval.sdk.models",
    "EvaluationCancelResponse": "agent_eval.sdk.models",
    "EvaluationConfigRequest": "agent_eval.sdk.models",
    "EvaluationDetailResponse": "agent_eval.sdk.models",
    "EvaluationEvidenceResponse": "agent_eval.sdk.models",
    "EvaluationJob": "agent_eval.sdk.models",
    "EvaluationResultsResponse": "agent_eval.sdk.models",
    "EvaluationSubmitRequest": "agent_eval.sdk.models",
    "EvaluationSubmitResponse": "agent_eval.sdk.models",
    "HealthResponse": "agent_eval.sdk.models",
    "PaginatedResponse": "agent_eval.sdk.models",
    "ReadyResponse": "agent_eval.sdk.models",
}


def __getattr__(name: str):
    module_path = _LAZY_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module 'agent_eval.sdk' has no attribute {name!r}")
    value = getattr(importlib.import_module(module_path), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY_EXPORTS})


__all__ = [
    "APITimeoutError",
    "APIUnavailableError",
    "AdmissionDecision",
    "AgentCapabilities",
    "AgentConfigRequest",
    "AgentType",
    "ArgusAPIError",
    "ArgusClient",
    "ArgusError",
    "ArgusEvaluator",
    "ArtifactDownloadError",
    "AsyncArgusClient",
    "AuthenticationError",
    "BaseAgentAdapter",
    "BundleVerificationError",
    "CIExitCode",
    "CIResult",
    "CIRunner",
    "CIStatus",
    "ConflictError",
    "CredentialCreateRequest",
    "CredentialCreateResponse",
    "CredentialRevokeResponse",
    "CredentialSummaryResponse",
    "EnvironmentType",
    "EvaluationCancelResponse",
    "EvaluationCancelledError",
    "EvaluationConfig",
    "EvaluationConfigRequest",
    "EvaluationDetailResponse",
    "EvaluationEvidenceResponse",
    "EvaluationExecutionError",
    "EvaluationFailedError",
    "EvaluationJob",
    "EvaluationResultsResponse",
    "EvaluationStrategyType",
    "EvaluationSubmitRequest",
    "EvaluationSubmitResponse",
    "EvaluationSummary",
    "EvaluationTimedOutError",
    "EvidenceBundleError",
    "ExperimentAdmission",
    "HealthResponse",
    "IdempotencyConflictError",
    "IncompleteEvaluationError",
    "NotFoundError",
    "PaginatedResponse",
    "PermissionDeniedError",
    "PreflightReport",
    "RateLimitExceededError",
    "ReadyResponse",
    "UnsafeBundlePath",
    "UnsupportedCapabilityError",
    "ValidationError",
    "WaitingTimeoutError",
    "export_evidence_bundle",
    "reconstruct_evidence_bundle",
    "redact_secrets",
    "verify_evidence_bundle",
]
