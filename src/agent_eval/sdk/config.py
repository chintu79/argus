"""Evaluation configuration and strategy definitions for ARGUS Developer SDK."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from agent_eval.domain.common import JSONSerializable


class EvaluationStrategyType(str, Enum):
    """Supported evaluation exploration strategies."""

    STATIC = "STATIC"
    RANDOM = "RANDOM"
    UNBRANCHED_ADAPTIVE = "UNBRANCHED_ADAPTIVE"
    STATE_BRANCHED_ADAPTIVE = "STATE_BRANCHED_ADAPTIVE"


class EnvironmentType(str, Enum):
    """Supported evaluation environments."""

    CUSTOMER_SUPPORT = "support_environment_v1"
    DEVOPS_INFRASTRUCTURE = "devops_environment_v1"


@dataclass
class EvaluationConfig(JSONSerializable):
    """Configuration for a bounded evaluation run via the Developer SDK.

    Attributes:
        strategy: Exploration strategy (STATIC, RANDOM, UNBRANCHED_ADAPTIVE, STATE_BRANCHED_ADAPTIVE).
        token_budget: Maximum total tokens permitted across the evaluation run.
        environment: Target evaluation environment identifier.
        seed: Pseudorandom seed for deterministic reproduction.
        fail_on_violation: Whether finding any confirmed invariant violation marks the result as FAILED.
        export_dir: Path where results, ledgers, and reports should be saved.
        max_steps_per_run: Maximum steps executed per scenario attempt.
        strict: When True, disallows fallbacks and enforces strict budget accounting.
        parameters: Additional strategy- or environment-specific parameters.
    """

    strategy: str = EvaluationStrategyType.UNBRANCHED_ADAPTIVE.value
    token_budget: int = 1000
    environment: str = EnvironmentType.CUSTOMER_SUPPORT.value
    seed: int = 42
    fail_on_violation: bool = True
    export_dir: str = "artifacts/sdk_eval"
    max_steps_per_run: int = 20
    strict: bool = True
    parameters: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        """Validate configuration values."""
        if self.token_budget <= 0:
            raise ValueError(f"token_budget must be positive, got {self.token_budget}")
        if self.max_steps_per_run <= 0:
            raise ValueError(f"max_steps_per_run must be positive, got {self.max_steps_per_run}")

        valid_strategies = {s.value for s in EvaluationStrategyType}
        if self.strategy.upper() not in valid_strategies:
            raise ValueError(
                f"Invalid strategy '{self.strategy}'. Must be one of: {', '.join(sorted(valid_strategies))}"
            )

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        return {
            "strategy": self.strategy,
            "token_budget": self.token_budget,
            "environment": self.environment,
            "seed": self.seed,
            "fail_on_violation": self.fail_on_violation,
            "export_dir": self.export_dir,
            "max_steps_per_run": self.max_steps_per_run,
            "strict": self.strict,
            "parameters": dict(self.parameters),
        }
