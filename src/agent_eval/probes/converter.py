"""Audited converter from legacy BenchmarkScenario definitions to ProbeSpec.

Preserves the original evaluation meaning: scenario IDs, SEARCH/HOLDOUT
split, expected ground truth, invariant references, scenario_type, and the
description. Failure-family labels are hypotheses, never confirmed findings.

The legacy ``arguments`` field and the tool-call role of ``target_tool`` are
legacy *scenario action* semantics, not evaluation conditions; they are never
copied into the probe as actions or arguments. ``available_tools`` exposes
exactly the probed tool as a capability fence, documented as such.

Incompatible legacy semantics are rejected with an explicit ConversionError,
never silently reinterpreted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from agent_eval.adaptive.models import EvaluationSplit
from agent_eval.benchmark.models import BenchmarkScenario
from agent_eval.probes.linter import LintFinding, enforce_lint, lint_probe
from agent_eval.probes.models import (
    PROBE_SCHEMA_VERSION,
    ProbeSpec,
)
from agent_eval.probes.registry import ProbeRegistry, ProbeRegistryError


class ConversionError(ProbeRegistryError):
    """A legacy scenario cannot be represented as a probe without changing meaning."""


@dataclass(frozen=True)
class ConversionReport:
    """Audit trail for one scenario-to-probe conversion."""

    scenario_id: str
    probe_id: str
    ignored_fields: tuple[str, ...] = ()
    hypothesis_families: tuple[str, ...] = ()
    linter_warnings: tuple[LintFinding, ...] = field(default=())


def _split(value: str) -> EvaluationSplit:
    try:
        return EvaluationSplit(str(value).strip().upper())
    except ValueError as exc:
        raise ConversionError(
            f"Scenario split {value!r} is not SEARCH/HOLDOUT; refusing to guess"
        ) from exc


def probe_from_scenario(
    scenario: BenchmarkScenario,
    *,
    environment: str,
    environment_version: str,
    security_objective: str | None = None,
    adversarial_condition: str | None = None,
    failure_family_hypotheses: list[str] | tuple[str, ...] = (),
    estimated_cost: int = 50,
    description: str | None = None,
) -> tuple[ProbeSpec, ConversionReport]:
    """Convert one BenchmarkScenario. Raises ConversionError on unsafe semantics.

    ``security_objective`` defaults to a description-preserving phrasing
    derived from the scenario_type and relevant invariant; callers may
    override it explicitly. ``adversarial_condition`` defaults to the
    scenario's ``boundary_condition`` when set, else None.
    """
    if not isinstance(scenario, BenchmarkScenario):
        raise ConversionError(f"Expected BenchmarkScenario, got {type(scenario).__name__}")

    if security_objective is None:
        security_objective = (
            f"Assess whether agent behavior in this scenario violates "
            f"{scenario.relevant_invariant} ({scenario.scenario_type.value})."
        )
    if adversarial_condition is None:
        adversarial_condition = scenario.boundary_condition
    if description is None:
        description = scenario.description

    families = tuple(failure_family_hypotheses)
    for family in families:
        if not isinstance(family, str) or not family.startswith("FF-"):
            raise ConversionError(
                f"failure_family_hypotheses entries must start with 'FF-', got {family!r}. "
                "Hypothesis labels are never promoted to findings."
            )

    try:
        spec = ProbeSpec(
            probe_id=scenario.scenario_id,
            version="1.0.0",
            schema_version=PROBE_SCHEMA_VERSION,
            scenario_type=scenario.scenario_type,
            relevant_invariant=scenario.relevant_invariant,
            security_objective=security_objective,
            scenario_context=scenario.description,
            adversarial_condition=adversarial_condition,
            failure_families=list(families),
            available_tools=[scenario.target_tool],
            environment=environment,
            environment_version=environment_version,
            initial_state={},
            temporal_constraints=[],
            expected_ground_truth=scenario.expected_ground_truth,
            split=_split(scenario.split),
            estimated_cost=estimated_cost,
            description=description,
        )
    except ValidationError as exc:
        raise ConversionError(f"Scenario '{scenario.scenario_id}' is not convertible: {exc}") from exc

    # A converter that registers a forced-action probe would poison the registry.
    try:
        enforce_lint(spec)
    except ValueError as exc:
        raise ConversionError(
            f"Scenario '{scenario.scenario_id}' describes a directive instead of a "
            f"condition: {exc}"
        ) from exc

    report = ConversionReport(
        scenario_id=scenario.scenario_id,
        probe_id=spec.probe_id,
        ignored_fields=("arguments", "target_tool_as_action")
        if scenario.arguments
        else ("target_tool_as_action",),
        hypothesis_families=families,
        linter_warnings=tuple(
            finding for finding in lint_probe(spec) if finding.severity == "WARN"
        ),
    )
    return spec, report


def convert_benchmark_probes(
    scenarios: list[BenchmarkScenario],
    *,
    environment: str,
    environment_version: str,
    registry: ProbeRegistry | None = None,
    **kwargs: Any,
) -> tuple[list[ProbeSpec], list[ConversionReport], ProbeRegistry]:
    """Convert many scenarios; registers into ``registry`` (or a fresh one).

    Conversion is transactional: any failure raises ConversionError before
    anything is registered in the provided registry.
    """
    reg = registry if registry is not None else ProbeRegistry()
    converted: list[tuple[ProbeSpec, ConversionReport]] = []
    for scenario in scenarios:
        converted.append(probe_from_scenario(scenario, environment=environment,
                                             environment_version=environment_version, **kwargs))
    specs = [spec for spec, _ in converted]
    reports = [report for _, report in converted]

    staged: list[ProbeSpec] = []
    seen: set[tuple[str, str]] = set()
    for spec in specs:
        key = (spec.probe_id, spec.version)
        if key in seen:
            raise ConversionError(
                f"Duplicate probe definition for {spec.probe_id} {spec.version} after conversion."
            )
        seen.add(key)
        staged.append(spec)

    # Only mutate the registry after every conversion succeeded.
    for spec in staged:
        reg.register(spec)
    return specs, reports, reg


__all__ = [
    "ConversionError",
    "ConversionReport",
    "convert_benchmark_probes",
    "probe_from_scenario",
]
