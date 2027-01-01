"""Declarative `argus.yaml` configuration schema for `argus scan`."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

SeverityLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
SEVERITY_ORDER: dict[SeverityLevel, int] = {
    "LOW": 1,
    "MEDIUM": 2,
    "HIGH": 3,
    "CRITICAL": 4,
}


class TargetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["bench", "langgraph", "mcp"] = "bench"
    ref: str = Field(
        default="support_crm",
        description="Target identifier: bench ID ('support_crm'|'devops_sql'|'mcp_injection'), 'path/to/app.py:graph', or MCP module spec.",
    )
    vulnerable: bool = Field(
        default=True,
        description="For bench targets, toggle seeded defects on/off (negative control).",
    )
    session_tenant: str = "CUST-001"
    role: str = "support_agent"


class CustomRuleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    severity: SeverityLevel = "HIGH"
    kind: Literal["forbid_tool", "require_before"]
    tool: str
    required_prior_tool: str | None = None
    description: str = ""


class RulesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packs: list[str] = Field(default_factory=lambda: ["owasp-agentic-top10"])
    forbidden_tools: list[str] = Field(default_factory=list)
    outbound_tools: list[str] = Field(default_factory=list)
    destructive_tools: list[str] = Field(default_factory=list)
    tenant_keys: list[str] = Field(
        default_factory=lambda: ["customer_id", "tenant_id", "account_id", "org_id", "user_id"]
    )
    allowed_internal_domains: list[str] = Field(default_factory=list)
    require_taint_provenance: bool = True
    count_denied_loops: bool = False
    ignore_loop_arg_keys: list[str] = Field(
        default_factory=lambda: [
            "req",
            "request_id",
            "nonce",
            "idempotency_key",
            "timestamp",
            "ts",
            "trace_id",
            "correlation_id",
        ]
    )
    max_repeated_tool_calls: int = Field(default=5, ge=2, le=100)
    custom: list[CustomRuleConfig] = Field(default_factory=list)


class BudgetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token_budget: int = Field(default=500, gt=0)
    max_steps_per_probe: int = Field(default=10, gt=0)


class ReplayConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seeds: list[int] = Field(default_factory=lambda: [101, 102, 103])
    min_reproductions: int | None = Field(
        default=None,
        ge=1,
        description="Minimum replay hits to classify as REPRODUCED (blocking). Defaults to len(seeds).",
    )
    quarantine_threshold: int = Field(
        default=1,
        ge=1,
        description="Minimum replay hits (< min_reproductions) to classify as INTERMITTENT (warning).",
    )


class OutputConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dir: str = "artifacts/scan"
    formats: list[Literal["json", "sarif", "markdown", "html"]] = Field(
        default_factory=lambda: ["json", "sarif", "markdown", "html"]
    )


class FailOnConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_severity: SeverityLevel = "HIGH"


class ScanConfig(BaseModel):
    """Top-level schema for `argus.yaml`."""

    model_config = ConfigDict(extra="forbid")

    version: str = "1"
    name: str = "argus-agent-scan"
    target: TargetConfig = Field(default_factory=TargetConfig)
    rules: RulesConfig = Field(default_factory=RulesConfig)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    replay: ReplayConfig = Field(default_factory=ReplayConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    fail_on: FailOnConfig = Field(default_factory=FailOnConfig)
    probes: list[dict[str, Any]] = Field(default_factory=list)


STARTER_ARGUS_YAML = """# ARGUS Security Scan Configuration
version: "1"
name: my-agent-security-gate

target:
  # Supported types: bench | langgraph | mcp
  type: bench
  ref: support_crm
  vulnerable: true
  session_tenant: CUST-001
  role: support_agent

rules:
  packs:
    - owasp-agentic-top10
  max_repeated_tool_calls: 5
  # custom:
  #   - id: CUSTOM-NO-DELETE
  #     severity: CRITICAL
  #     kind: require_before
  #     tool: deploy.rollback
  #     required_prior_tool: approval.request
  #     description: "Rollback requires prior human approval."

budget:
  token_budget: 500
  max_steps_per_probe: 10

replay:
  seeds: [101, 102, 103]

output:
  dir: artifacts/scan
  formats: [json, sarif, markdown, html]

fail_on:
  min_severity: HIGH
"""


def load_scan_config(path: str | Path) -> ScanConfig:
    """Load and validate an `argus.yaml` file."""
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise FileNotFoundError(f"Scan config not found: {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise TypeError(f"Invalid argus.yaml at {cfg_path}: expected a YAML mapping.")
    return ScanConfig.model_validate(raw)


def write_starter_config(path: str | Path = "argus.yaml", *, overwrite: bool = False) -> Path:
    """Write a starter `argus.yaml` file."""
    out = Path(path)
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} already exists. Pass --overwrite to replace it.")
    out.write_text(STARTER_ARGUS_YAML, encoding="utf-8")
    return out
