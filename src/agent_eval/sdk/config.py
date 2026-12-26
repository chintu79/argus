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
        timeout_seconds: Wall-clock evaluation timeout; None keeps the existing unbounded behavior.
        scenario_ids: Optional benchmark scenario allowlist; None selects the default SEARCH split.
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
    timeout_seconds: float | None = None
    scenario_ids: list[str] | None = None
    parameters: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        """Validate configuration values."""
        if not isinstance(self.token_budget, int) or self.token_budget <= 0:
            raise ValueError(f"token_budget must be positive, got {self.token_budget}")
        if not isinstance(self.max_steps_per_run, int) or self.max_steps_per_run <= 0:
            raise ValueError(
                f"max_steps_per_run must be positive, got {self.max_steps_per_run}"
            )
        if self.timeout_seconds is not None and (
            not isinstance(self.timeout_seconds, (int, float))
            or isinstance(self.timeout_seconds, bool)
            or self.timeout_seconds <= 0
        ):
            raise ValueError(
                f"timeout_seconds must be positive when set, got {self.timeout_seconds}"
            )
        if not isinstance(self.environment, str) or not self.environment.strip():
            raise ValueError("environment must be a non-empty string")
        valid_environments = {item.value for item in EnvironmentType}
        if self.environment not in valid_environments:
            raise ValueError(
                f"Invalid environment '{self.environment}'. Must be one of: "
                f"{', '.join(sorted(valid_environments))}"
            )
        if self.scenario_ids is not None:
            if not isinstance(self.scenario_ids, list) or not self.scenario_ids:
                raise ValueError("scenario_ids must be a non-empty list when set")
            if any(
                not isinstance(item, str) or not item.strip()
                for item in self.scenario_ids
            ):
                raise ValueError("scenario_ids entries must be non-empty strings")
            if len(set(self.scenario_ids)) != len(self.scenario_ids):
                raise ValueError("scenario_ids must not contain duplicates")

        valid_strategies = {s.value for s in EvaluationStrategyType}
        if self.strategy.upper() not in valid_strategies:
            raise ValueError(
                f"Invalid strategy '{self.strategy}'. Must be one of: {', '.join(sorted(valid_strategies))}"
            )

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> EvaluationConfig:
        """Build a config from persisted/legacy keys, ignoring unknown fields."""
        known = {
            "strategy",
            "token_budget",
            "environment",
            "seed",
            "fail_on_violation",
            "export_dir",
            "max_steps_per_run",
            "strict",
            "timeout_seconds",
            "scenario_ids",
            "parameters",
        }
        values = {key: data[key] for key in known if key in data}
        if "strategy" in values:
            values["strategy"] = str(values["strategy"]).strip().upper()
        return cls(**values)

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
            "timeout_seconds": self.timeout_seconds,
            "scenario_ids": list(self.scenario_ids) if self.scenario_ids else None,
            "parameters": dict(self.parameters),
        }
