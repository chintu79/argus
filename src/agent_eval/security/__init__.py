"""Security, sandboxing, integrity, and threat-containment package for ARGUS."""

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
    "IntegrityReport",
    "PathTraversalError",
    "SafePathValidator",
    "SecretRedactor",
    "generate_cyclonedx_sbom",
    "redact_secrets",
    "run_dependency_security_audit",
]
