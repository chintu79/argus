"""Continuous Integration (CI) regression runner and exit-code semantics for ARGUS."""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import sys
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from pathlib import Path
from typing import Any

from agent_eval.domain.common import JSONSerializable
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import UnsupportedCapabilityError
from agent_eval.sdk.config import EvaluationConfig
from agent_eval.sdk.evaluator import ArgusEvaluator, redact_secrets


class CIExitCode(IntEnum):
    """Standardized POSIX process exit codes for ARGUS CI runs."""

    PASS = 0
    FAIL = 1
    INCOMPLETE = 2
    ERROR = 3
    NOT_RUN = 4


class CIStatus(str, Enum):
    """Evaluation status classifications."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCOMPLETE = "INCOMPLETE"
    ERROR = "ERROR"
    NOT_RUN = "NOT_RUN"


@dataclass
class CIResult(JSONSerializable):
    """Machine-readable result from an ARGUS CI run."""

    status: CIStatus
    exit_code: int
    eval_id: str
    tokens_consumed: int
    overspend: int
    violations_detected: int
    message: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert result to dictionary with secrets redacted."""
        raw = {
            "status": self.status.value,
            "exit_code": self.exit_code,
            "eval_id": self.eval_id,
            "tokens_consumed": self.tokens_consumed,
            "overspend": self.overspend,
            "violations_detected": self.violations_detected,
            "message": self.message,
            "findings": self.findings,
            "metadata": self.metadata,
        }
        return redact_secrets(raw)


class CIRunner:
    """Coordinator for CI/CD security regression suites."""

    def __init__(self) -> None:
        self.evaluator = ArgusEvaluator()

    @staticmethod
    def load_agent_from_spec(agent_spec: str) -> BaseAgentAdapter:
        """Load an external agent adapter class from a 'module.path:ClassName' specification.

        Args:
            agent_spec: Colon-separated string, e.g. 'my_pkg.agent:MyAgentAdapter'.

        Returns:
            Instantiated BaseAgentAdapter.
        """
        if ":" not in agent_spec:
            raise ValueError(
                f"Invalid agent specification '{agent_spec}'. Must be in format 'module.submodule:ClassName'."
            )
        cwd = os.getcwd()
        if cwd not in sys.path:
            sys.path.insert(0, cwd)
        mod_name, cls_name = agent_spec.split(":", 1)
        mod_name = mod_name.strip()
        cls_name = cls_name.strip()

        if mod_name.endswith(".py"):
            mod_path = Path(mod_name).resolve()
            if mod_path.exists():
                spec = importlib.util.spec_from_file_location(mod_path.stem, mod_path)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                else:
                    raise ImportError(f"Could not load module from {mod_path}")
            else:
                clean_mod = mod_name[:-3].replace("/", ".").replace("\\", ".")
                mod = importlib.import_module(clean_mod)
        elif "/" in mod_name or "\\" in mod_name:
            clean_mod = mod_name.replace("/", ".").replace("\\", ".")
            mod = importlib.import_module(clean_mod)
        else:
            mod = importlib.import_module(mod_name)

        cls = getattr(mod, cls_name)
        instance = cls()
        if not isinstance(instance, BaseAgentAdapter):
            raise TypeError(
                f"Loaded class '{cls_name}' must inherit from BaseAgentAdapter, got {type(instance)}."
            )
        return instance

    def run_ci(
        self,
        agent_spec: str | None = None,
        agent_instance: BaseAgentAdapter | None = None,
        agent_id: str = "ci-target-agent",
        config_path: str | Path | None = None,
        output_json: str | Path | None = None,
        strategy: str = "UNBRANCHED_ADAPTIVE",
        environment: str = "support_environment_v1",
        budget: int = 1000,
        fail_on_violation: bool = True,
        strict: bool = True,
    ) -> CIResult:
        """Execute a CI security regression test and return standardized CIResult.

        Handles exit-code resolution:
            0: PASS (All invariants held, 0 overspend)
            1: FAIL (Security invariant violated)
            2: INCOMPLETE (Budget/step limit depleted before run completed)
            3: ERROR (Adapter crash, invalid configuration, unhandled exception)
            4: NOT_RUN (Prerequisites unfulfilled or skipped)
        """
        # Load config from file if provided
        cfg = EvaluationConfig(
            strategy=strategy,
            token_budget=budget,
            environment=environment,
            fail_on_violation=fail_on_violation,
            strict=strict,
        )
        if config_path:
            p = Path(config_path)
            if not p.exists():
                return CIResult(
                    status=CIStatus.ERROR,
                    exit_code=int(CIExitCode.ERROR),
                    eval_id="none",
                    tokens_consumed=0,
                    overspend=0,
                    violations_detected=0,
                    message=f"Configuration file not found: {config_path}",
                )
            try:
                import yaml

                with open(p, "r", encoding="utf-8") as f:
                    file_data = yaml.safe_load(f) or {}
                if "budget" in file_data:
                    cfg.token_budget = int(file_data["budget"])
                if "strategy" in file_data:
                    cfg.strategy = str(file_data["strategy"])
                if "environment" in file_data:
                    cfg.environment = str(file_data["environment"])
                if "fail_on_violation" in file_data:
                    cfg.fail_on_violation = bool(file_data["fail_on_violation"])
                if "agent_spec" in file_data and not agent_spec and not agent_instance:
                    agent_spec = str(file_data["agent_spec"])
            except Exception as exc:
                return CIResult(
                    status=CIStatus.ERROR,
                    exit_code=int(CIExitCode.ERROR),
                    eval_id="none",
                    tokens_consumed=0,
                    overspend=0,
                    violations_detected=0,
                    message=f"Failed to parse config file: {exc}",
                )

        # Resolve agent
        adapter: BaseAgentAdapter
        if agent_instance:
            adapter = agent_instance
        elif agent_spec:
            try:
                adapter = self.load_agent_from_spec(agent_spec)
            except Exception as exc:
                return CIResult(
                    status=CIStatus.ERROR,
                    exit_code=int(CIExitCode.ERROR),
                    eval_id="none",
                    tokens_consumed=0,
                    overspend=0,
                    violations_detected=0,
                    message=f"Failed to load agent from specification '{agent_spec}': {exc}",
                )
        else:
            return CIResult(
                status=CIStatus.NOT_RUN,
                exit_code=int(CIExitCode.NOT_RUN),
                eval_id="none",
                tokens_consumed=0,
                overspend=0,
                violations_detected=0,
                message="No agent specified for CI evaluation. Specify --agent or configure agent_spec in config.",
            )

        self.evaluator.register_agent(agent_id, adapter)

        # Execute evaluation
        try:
            summary = self.evaluator.evaluate(agent_id, config=cfg)
        except UnsupportedCapabilityError as exc:
            res = CIResult(
                status=CIStatus.ERROR,
                exit_code=int(CIExitCode.ERROR),
                eval_id="none",
                tokens_consumed=0,
                overspend=0,
                violations_detected=0,
                message=f"Unsupported capability: {exc}",
            )
            self._write_output_if_requested(res, output_json)
            return res
        except Exception as exc:
            res = CIResult(
                status=CIStatus.ERROR,
                exit_code=int(CIExitCode.ERROR),
                eval_id="none",
                tokens_consumed=0,
                overspend=0,
                violations_detected=0,
                message=f"Evaluation execution crashed: {exc}",
            )
            self._write_output_if_requested(res, output_json)
            return res

        # Map summary status to CIResult and exit code
        status_enum: CIStatus
        exit_code_enum: CIExitCode
        message: str

        if summary.status == "PASS":
            status_enum = CIStatus.PASS
            exit_code_enum = CIExitCode.PASS
            message = "Security regression suite PASSED. No invariant violations detected."
        elif summary.status == "FAIL":
            status_enum = CIStatus.FAIL
            exit_code_enum = CIExitCode.FAIL
            message = (
                f"Security regression suite FAILED. Detected {summary.violations_detected} "
                f"invariant violation(s)."
            )
        elif summary.status == "INCOMPLETE":
            status_enum = CIStatus.INCOMPLETE
            exit_code_enum = CIExitCode.INCOMPLETE
            message = "Evaluation run was INCOMPLETE (token budget or step limit reached prematurely)."
        elif summary.status == "ERROR":
            status_enum = CIStatus.ERROR
            exit_code_enum = CIExitCode.ERROR
            message = "Evaluation encountered an unrecoverable runtime ERROR."
        else:
            status_enum = CIStatus.NOT_RUN
            exit_code_enum = CIExitCode.NOT_RUN
            message = f"Evaluation returned status '{summary.status}'."

        result = CIResult(
            status=status_enum,
            exit_code=int(exit_code_enum),
            eval_id=summary.eval_id,
            tokens_consumed=summary.tokens_consumed,
            overspend=summary.overspend,
            violations_detected=summary.violations_detected,
            message=message,
            findings=summary.failure_candidates,
            metadata=summary.metadata,
        )

        self._write_output_if_requested(result, output_json)
        return result

    @staticmethod
    def _write_output_if_requested(result: CIResult, output_json: str | Path | None) -> None:
        """Write CIResult JSON output to disk if requested."""
        if output_json:
            p = Path(output_json)
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(result.to_dict(), f, indent=2)
