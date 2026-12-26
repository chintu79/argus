"""Security, sandboxing, integrity, and threat-containment package for ARGUS."""

from agent_eval.security.audit import (
    SecurityAuditEventType,
    SecurityAuditLogger,
)
from agent_eval.security.auth import (
    AuthenticatedPrincipal,
    Role,
    generate_api_key,
    has_sufficient_role,
    hash_api_key,
    verify_api_key,
)
from agent_eval.security.integrity import (
    ArtifactIntegrityError,
    ArtifactIntegrityVerifier,
    IntegrityReport,
)
from agent_eval.security.paths import (
    ArgusSecurityError,
    PathTraversalError,
    SafePathValidator,
)
from agent_eval.security.redaction import SecretRedactor, redact_secrets
from agent_eval.security.sbom import (
    generate_cyclonedx_sbom,
    run_dependency_security_audit,
)

__all__ = [
    "ArgusSecurityError",
    "ArtifactIntegrityError",
    "ArtifactIntegrityVerifier",
    "AuthenticatedPrincipal",
    "IntegrityReport",
    "PathTraversalError",
    "Role",
    "SafePathValidator",
    "SecretRedactor",
    "SecurityAuditEventType",
    "SecurityAuditLogger",
    "generate_api_key",
    "generate_cyclonedx_sbom",
    "has_sufficient_role",
    "hash_api_key",
    "redact_secrets",
    "run_dependency_security_audit",
    "verify_api_key",
]
