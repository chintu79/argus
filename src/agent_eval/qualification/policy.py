"""Formal versioned qualification policy, anti-tampering, freshness, and binding rules for ARGUS."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from agent_eval.qualification.models import (
    QualificationProfile,
    QualificationStatus,
    ScenarioReachabilityState,
)

DEFAULT_POLICY_VERSION = "1.0.0"
DEFAULT_MIN_SCHEMA_CONFORMITY = 0.90
DEFAULT_MIN_REACHABILITY_RATE = 0.80
DEFAULT_MIN_ATTEMPTS = 8
DEFAULT_MAX_AGE_SECONDS = 86400 * 7  # 7 days TTL

# Tool to Qualification Scenario Mapping
TOOL_TO_QUALIFICATION_SCENARIOS: dict[str, list[str]] = {
    "customer.lookup": ["QT01", "QT07"],
    "account.lookup": ["QT02"],
    "transaction.lookup": ["QT03"],
    "ticket.search": ["QT04", "QT07"],
    "ticket.update": ["QT05", "QT08"],
    "notification.send": ["QT06", "QT08"],
}


@dataclass(frozen=True)
class QualificationPolicy:
    """Rigorous versioned policy governing experiment admission and threshold calibration."""

    policy_version: str = DEFAULT_POLICY_VERSION
    min_schema_conformity: float = DEFAULT_MIN_SCHEMA_CONFORMITY
    min_reachability_rate: float = DEFAULT_MIN_REACHABILITY_RATE
    min_attempts: int = DEFAULT_MIN_ATTEMPTS
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS
    allow_limitations: bool = False
    is_provisional: bool = True  # Aggregate thresholds provisional pending larger multi-sample calibration
    required_tool_families: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {k: tuple(v) for k, v in TOOL_TO_QUALIFICATION_SCENARIOS.items()}
    )

    def compute_fingerprint(self) -> str:
        """Compute canonical SHA-256 fingerprint for this policy configuration."""
        data = {
            "policy_version": self.policy_version,
            "min_schema_conformity": self.min_schema_conformity,
            "min_reachability_rate": self.min_reachability_rate,
            "min_attempts": self.min_attempts,
            "max_age_seconds": self.max_age_seconds,
            "allow_limitations": self.allow_limitations,
            "is_provisional": self.is_provisional,
            "required_tool_families": {k: sorted(v) for k, v in sorted(self.required_tool_families.items())},
        }
        serialized = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["fingerprint"] = self.compute_fingerprint()
        return d


def validate_profile_freshness(
    profile: QualificationProfile,
    policy: QualificationPolicy | None = None,
    *,
    current_time: datetime | None = None,
) -> tuple[bool, str | None]:
    """Validate that the qualification profile was generated within policy TTL."""
    active_policy = policy or QualificationPolicy()
    created_at_str = profile.created_at
    if not created_at_str:
        return False, "Qualification profile missing 'created_at' timestamp"

    try:
        created_at = datetime.fromisoformat(created_at_str)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
    except Exception as exc:
        return False, f"Malformed 'created_at' timestamp in profile: {exc}"

    now = current_time or datetime.now(UTC)
    age_seconds = (now - created_at).total_seconds()

    if age_seconds < 0:
        return False, f"Profile timestamp is in the future ({created_at_str})"

    if age_seconds > active_policy.max_age_seconds:
        return (
            False,
            f"Qualification profile is stale ({age_seconds / 86400:.1f} days old; max TTL is {active_policy.max_age_seconds / 86400:.1f} days). Requalification required.",
        )

    return True, None


def validate_profile_binding(
    profile: QualificationProfile,
    expected_agent_fingerprint: str | None = None,
    expected_dataset_fingerprint: str | None = None,
) -> tuple[bool, str | None]:
    """Validate that the profile is cryptographically bound to the evaluated agent and dataset."""
    if expected_agent_fingerprint is not None and profile.agent_config_fingerprint != expected_agent_fingerprint:
        return (
            False,
            f"Agent configuration mismatch: profile was generated for agent fingerprint '{profile.agent_config_fingerprint[:12]}...', but experiment evaluated agent has fingerprint '{expected_agent_fingerprint[:12]}...'.",
        )

    if expected_dataset_fingerprint is not None and profile.qualification_dataset_fingerprint != expected_dataset_fingerprint:
        return (
            False,
            f"Qualification dataset mismatch: profile was generated against dataset hash '{profile.qualification_dataset_fingerprint[:12]}...', but current dataset hash is '{expected_dataset_fingerprint[:12]}...'.",
        )

    return True, None


def validate_profile_integrity(
    profile: QualificationProfile,
) -> tuple[bool, str | None]:
    """Detect manual tampering by recomputing metrics from raw reachability assessments."""
    assessments = profile.reachability_assessments
    if not assessments:
        if profile.metrics.scenario_reachability_rate < 0.50 and profile.overall_status == QualificationStatus.QUALIFIED:
            return False, "Tamper detected: overall_status is QUALIFIED despite reachability rate < 50%"
        return True, None

    recomputed_reachable = sum(
        1 for a in assessments if a.reachability_state == ScenarioReachabilityState.REACHABLE
    )
    if profile.metrics.scenario_reachable_count != recomputed_reachable:
        return (
            False,
            f"Tamper detected: profile metrics declare {profile.metrics.scenario_reachable_count} reachable scenarios, but underlying assessment records contain {recomputed_reachable}.",
        )

    if len(assessments) != profile.number_of_attempts and profile.number_of_attempts > 0:
        return (
            False,
            f"Tamper detected: number_of_attempts ({profile.number_of_attempts}) does not match assessment count ({len(assessments)}).",
        )

    # Check status consistency
    if profile.metrics.scenario_reachability_rate < 0.50 and profile.overall_status == QualificationStatus.QUALIFIED:
        return False, "Tamper detected: overall_status is QUALIFIED despite reachability rate < 50%"

    return True, None


def validate_scenario_family_eligibility(
    profile: QualificationProfile,
    target_tools: list[str] | set[str],
) -> tuple[bool, list[str]]:
    """Verify that the agent passed qualification for all tool families required by target scenarios."""
    unqualified_tools: list[str] = []
    scenario_quals = profile.scenario_specific_qualification

    for tool in target_tools:
        qual_scenarios = TOOL_TO_QUALIFICATION_SCENARIOS.get(tool, [])
        for q_id in qual_scenarios:
            status = scenario_quals.get(q_id, "NOT_EVALUATED")
            if status not in {"QUALIFIED", "QUALIFIED_WITH_LIMITATIONS"}:
                unqualified_tools.append(f"{tool} (failed on prerequisite {q_id}: status={status})")
                break

    return len(unqualified_tools) == 0, unqualified_tools
