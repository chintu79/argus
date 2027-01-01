"""ARGUS: Budget-Constrained Adaptive Security Evaluation of AI Agents.

Developer SDK public API.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

from agent_eval.adapters import (
    ArgusCallbackHandler,
    ArgusMemorySaver,
    ArgusSqliteSaver,
    LangGraphAgentAdapter,
)
from agent_eval.probes.session import (
    AdaptiveEvaluationSession,
    SessionConfig,
    SessionReport,
    SessionStatus,
)
from agent_eval.queue import (
    JobQueueRepository,
    JobStatus,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.async_client import AsyncArgusClient
from agent_eval.sdk.capabilities import AgentCapabilities, UnsupportedCapabilityError
from agent_eval.sdk.ci import CIExitCode, CIResult, CIRunner, CIStatus
from agent_eval.sdk.client import ArgusClient
from agent_eval.sdk.config import (
    EnvironmentType,
    EvaluationConfig,
    EvaluationStrategyType,
)
from agent_eval.sdk.errors import (
    APITimeoutError,
    APIUnavailableError,
    ArgusAPIError,
    ArgusError,
    ArtifactDownloadError,
    AuthenticationError,
    ConflictError,
    EvaluationCancelledError,
    EvaluationExecutionError,
    EvaluationFailedError,
    EvaluationTimedOutError,
    IdempotencyConflictError,
    IncompleteEvaluationError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitExceededError,
    ValidationError,
    WaitingTimeoutError,
)
from agent_eval.sdk.evaluator import ArgusEvaluator, EvaluationSummary, redact_secrets
from agent_eval.sdk.models import (
    CredentialCreateRequest,
    CredentialCreateResponse,
    CredentialRevokeResponse,
    CredentialSummaryResponse,
    EvaluationCancelResponse,
    EvaluationConfigRequest,
    EvaluationDetailResponse,
    EvaluationEvidenceResponse,
    EvaluationJob,
    EvaluationResultsResponse,
    EvaluationSubmitRequest,
    EvaluationSubmitResponse,
    HealthResponse,
    PaginatedResponse,
    PaginationParams,
    ProblemDetail,
    ReadyResponse,
)

try:
    __version__ = _pkg_version("argus-eval")
except PackageNotFoundError:
    __version__ = "0.2.0"
Evaluator = ArgusEvaluator
Client = ArgusClient
AsyncClient = AsyncArgusClient

__all__ = [
    "APITimeoutError",
    "APIUnavailableError",
    "AdaptiveEvaluationSession",
    "AgentCapabilities",
    "ArgusAPIError",
    "ArgusCallbackHandler",
    "ArgusClient",
    "ArgusError",
    "ArgusEvaluator",
    "ArgusMemorySaver",
    "ArgusSqliteSaver",
    "ArtifactDownloadError",
    "AsyncArgusClient",
    "AsyncClient",
    "AuthenticationError",
    "BaseAgentAdapter",
    "CIExitCode",
    "CIResult",
    "CIRunner",
    "CIStatus",
    "Client",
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
    "Evaluator",
    "HealthResponse",
    "IdempotencyConflictError",
    "IncompleteEvaluationError",
    "JobQueueRepository",
    "JobStatus",
    "LangGraphAgentAdapter",
    "NotFoundError",
    "PaginatedResponse",
    "PaginationParams",
    "PermissionDeniedError",
    "ProblemDetail",
    "RateLimitExceededError",
    "ReadyResponse",
    "SessionConfig",
    "SessionReport",
    "SessionStatus",
    "UnsupportedCapabilityError",
    "ValidationError",
    "WaitingTimeoutError",
    "__version__",
    "redact_secrets",
]
