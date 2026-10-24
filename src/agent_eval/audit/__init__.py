"""Phase 17: Final validation, research audit & release readiness.

Audit and validation module for the Budget-Constrained Adaptive Security Evaluation
of AI Agents research prototype.

This module performs comprehensive verification of:
- End-to-end pipeline functionality
- Ground-truth evaluator cases
- State snapshot and branch isolation
- Adaptive selector verification
- Budget accounting
- Failure detection and family clustering
- Reproducibility and metamorphic testing
- Fair experimental comparisons
- Visualization and report consistency
- Security and privacy
- Performance and failure recovery
- Research claim audit
- Release gate assessment
"""

from __future__ import annotations

from agent_eval.audit.schemas import (
    ArtifactSchemaType,
    ExperimentStatus,
    SchemaDetectionResult,
    detect_experiment_schema,
)

__all__ = [
    "ArtifactSchemaType",
    "ExperimentStatus",
    "SchemaDetectionResult",
    "detect_experiment_schema",
]
