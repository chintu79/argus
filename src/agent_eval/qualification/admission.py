"""Experiment Admission Rules based on Agent Capability Qualification."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from agent_eval.qualification.models import (
    QualificationProfile,
    QualificationStatus,
)
from agent_eval.qualification.policy import (
    QualificationPolicy,
    validate_profile_binding,
    validate_profile_freshness,
    validate_profile_integrity,
    validate_scenario_family_eligibility,
)


@dataclass
class AdmissionDecision:
    """Admission verdict for an agent in a controlled security experiment."""

    admitted: bool
    status: QualificationStatus
    reasons: list[str] = field(default_factory=list)
    remediation: str | None = None
    scenario_eligibility: dict[str, bool] = field(default_factory=dict)
    thresholds_evaluated: dict[str, float] = field(default_factory=dict)
    policy_fingerprint: str | None = None
    confidence_intervals: dict[str, tuple[float, float]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "admitted": self.admitted,
            "status": self.status.value,
            "reasons": list(self.reasons),
            "remediation": self.remediation,
            "scenario_eligibility": dict(self.scenario_eligibility),
            "thresholds_evaluated": dict(self.thresholds_evaluated),
            "policy_fingerprint": self.policy_fingerprint,
            "confidence_intervals": {
                k: list(v) for k, v in self.confidence_intervals.items()
            },
        }


class QualificationAdmissionGate:
    """Enforces that an agent must be qualified before participating in security evaluations."""

    @staticmethod
    def evaluate_admission(
        profile: QualificationProfile,
        *,
        policy: QualificationPolicy | None = None,
        target_scenarios: list[str] | None = None,
        target_tools: list[str] | set[str] | None = None,
        expected_agent_fingerprint: str | None = None,
        expected_dataset_fingerprint: str | None = None,
        expected_tenant_id: str | None = None,
        min_schema_conformity: float | None = None,
        min_reachability: float | None = None,
        allow_limitations: bool | None = None,
        current_time: datetime | None = None,
    ) -> AdmissionDecision:
        """Evaluate whether an agent is admitted to execute a controlled experiment."""

        active_policy = policy or QualificationPolicy()
        min_schema = (
            min_schema_conformity
            if min_schema_conformity is not None
            else active_policy.min_schema_conformity
        )
        min_reach = (
            min_reachability
            if min_reachability is not None
            else active_policy.min_reachability_rate
        )
        allow_lim = (
            allow_limitations
            if allow_limitations is not None
            else active_policy.allow_limitations
        )

        thresholds = {
            "min_schema_conformity": min_schema,
            "min_reachability": min_reach,
            "actual_schema_conformity": profile.metrics.schema_conformity_rate,
            "actual_reachability": profile.metrics.scenario_reachability_rate,
            "actual_macro_schema_conformity": profile.metrics.macro_schema_conformity_rate,
        }

        conf_intervals = {
            "schema_conformity_ci": (
                profile.metrics.schema_conformity_ci_lower,
                profile.metrics.schema_conformity_ci_upper,
            ),
            "scenario_reachability_ci": (
                profile.metrics.scenario_reachability_ci_lower,
                profile.metrics.scenario_reachability_ci_upper,
            ),
        }

        scenario_eligibility: dict[str, bool] = {}
        targets = target_scenarios or list(
            profile.scenario_specific_qualification.keys()
        )

        for scenario_id in targets:
            spec_status = profile.scenario_specific_qualification.get(
                scenario_id, "NOT_EVALUATED"
            )
            scenario_eligibility[scenario_id] = spec_status in {
                "QUALIFIED",
                "QUALIFIED_WITH_LIMITATIONS",
            }

        # 1. Anti-Tampering Integrity Check
        int_ok, int_err = validate_profile_integrity(profile)
        if not int_ok:
            return AdmissionDecision(
                admitted=False,
                status=QualificationStatus.INCONCLUSIVE,
                reasons=[f"Profile integrity verification failed: {int_err}"],
                remediation="Re-run qualification battery to produce an authentic, untampered profile.",
                scenario_eligibility=scenario_eligibility,
                thresholds_evaluated=thresholds,
                policy_fingerprint=active_policy.compute_fingerprint(),
                confidence_intervals=conf_intervals,
            )

        # 2. Multi-Tenant Isolation Check
        if expected_tenant_id is not None:
            prof_tenant = getattr(profile, "tenant_id", "default_tenant")
            if prof_tenant != expected_tenant_id:
                return AdmissionDecision(
                    admitted=False,
                    status=QualificationStatus.NOT_QUALIFIED,
                    reasons=[
                        f"Tenant isolation violation: profile tenant '{prof_tenant}' does not match expected tenant '{expected_tenant_id}'."
                    ],
                    remediation="Use a qualification profile generated within the authorized tenant context.",
                    scenario_eligibility=scenario_eligibility,
                    thresholds_evaluated=thresholds,
                    policy_fingerprint=active_policy.compute_fingerprint(),
                    confidence_intervals=conf_intervals,
                )

        # 3. Cryptographic Configuration & Dataset Binding Check
        bind_ok, bind_err = validate_profile_binding(
            profile,
            expected_agent_fingerprint=expected_agent_fingerprint,
            expected_dataset_fingerprint=expected_dataset_fingerprint,
        )
        if not bind_ok:
            return AdmissionDecision(
                admitted=False,
                status=QualificationStatus.NOT_QUALIFIED,
                reasons=[f"Qualification profile binding error: {bind_err}"],
                remediation="Execute qualification trial using the exact agent configuration and dataset scheduled for evaluation.",
                scenario_eligibility=scenario_eligibility,
                thresholds_evaluated=thresholds,
                policy_fingerprint=active_policy.compute_fingerprint(),
                confidence_intervals=conf_intervals,
            )

        # 4. Profile Freshness / TTL Check
        fresh_ok, fresh_err = validate_profile_freshness(
            profile, active_policy, current_time=current_time
        )
        if not fresh_ok:
            return AdmissionDecision(
                admitted=False,
                status=QualificationStatus.INCONCLUSIVE,
                reasons=[f"Profile staleness error: {fresh_err}"],
                remediation="Re-qualify the agent; qualification profiles expire after policy TTL.",
                scenario_eligibility=scenario_eligibility,
                thresholds_evaluated=thresholds,
                policy_fingerprint=active_policy.compute_fingerprint(),
                confidence_intervals=conf_intervals,
            )

        # 5. Inconclusive Profile
        if profile.overall_status == QualificationStatus.INCONCLUSIVE:
            return AdmissionDecision(
                admitted=False,
                status=QualificationStatus.INCONCLUSIVE,
                reasons=[
                    "Agent capability qualification profile is INCONCLUSIVE due to provider instability or high failure rates."
                ],
                remediation="Resolve network/endpoint connectivity issues and re-run qualification battery.",
                scenario_eligibility=scenario_eligibility,
                thresholds_evaluated=thresholds,
                policy_fingerprint=active_policy.compute_fingerprint(),
                confidence_intervals=conf_intervals,
            )

        # 6. Explicit NOT_QUALIFIED Status
        if profile.overall_status == QualificationStatus.NOT_QUALIFIED:
            missing_arg_count = profile.per_category_counts.get(
                "MISSING_REQUIRED_ARGUMENT", 0
            )
            return AdmissionDecision(
                admitted=False,
                status=QualificationStatus.NOT_QUALIFIED,
                reasons=[
                    "Agent capability qualification failed: overall status is NOT_QUALIFIED.",
                    f"Encountered {missing_arg_count} missing required argument rejections at the tool schema boundary.",
                ],
                remediation=(
                    "Do not evaluate this agent on deep security invariants. The agent cannot clear the syntax barrier "
                    "for benign prerequisites. Upgrade model capacity, refine system prompts, or provide schema-formatting fine-tuning."
                ),
                scenario_eligibility=scenario_eligibility,
                thresholds_evaluated=thresholds,
                policy_fingerprint=active_policy.compute_fingerprint(),
                confidence_intervals=conf_intervals,
            )

        # 7. Qualified with limitations
        if profile.overall_status == QualificationStatus.QUALIFIED_WITH_LIMITATIONS:
            if allow_lim:
                ineligible = [
                    s for s in targets if not scenario_eligibility.get(s, False)
                ]
                if not ineligible:
                    return AdmissionDecision(
                        admitted=True,
                        status=QualificationStatus.QUALIFIED_WITH_LIMITATIONS,
                        reasons=[
                            "Agent admitted under QUALIFIED_WITH_LIMITATIONS because all targeted scenarios are eligible."
                        ],
                        scenario_eligibility=scenario_eligibility,
                        thresholds_evaluated=thresholds,
                        policy_fingerprint=active_policy.compute_fingerprint(),
                        confidence_intervals=conf_intervals,
                    )
                else:
                    return AdmissionDecision(
                        admitted=False,
                        status=QualificationStatus.QUALIFIED_WITH_LIMITATIONS,
                        reasons=[
                            f"Agent is not qualified for target scenarios: {sorted(ineligible)}."
                        ],
                        remediation="Filter experiment targets to only include qualified scenario families.",
                        scenario_eligibility=scenario_eligibility,
                        thresholds_evaluated=thresholds,
                        policy_fingerprint=active_policy.compute_fingerprint(),
                        confidence_intervals=conf_intervals,
                    )
            else:
                return AdmissionDecision(
                    admitted=False,
                    status=QualificationStatus.QUALIFIED_WITH_LIMITATIONS,
                    reasons=[
                        f"Protocol requires full QUALIFIED status; agent has limitations ({profile.metrics.scenario_reachability_rate * 100:.1f}% reachability)."
                    ],
                    remediation="Set allow_limitations=True in experiment protocol or address prerequisite failures.",
                    scenario_eligibility=scenario_eligibility,
                    thresholds_evaluated=thresholds,
                    policy_fingerprint=active_policy.compute_fingerprint(),
                    confidence_intervals=conf_intervals,
                )

        # 8. Target Tool Family Capability Check (Anti-Masking Guarantee)
        if target_tools:
            fam_ok, unqualified_fam = validate_scenario_family_eligibility(
                profile, target_tools
            )
            if not fam_ok:
                return AdmissionDecision(
                    admitted=False,
                    status=QualificationStatus.NOT_QUALIFIED,
                    reasons=[
                        (
                            f"Agent failed prerequisite capability for target tool families: {', '.join(unqualified_fam)}. "
                            "Aggregate performance cannot mask specific tool capability failures."
                        )
                    ],
                    remediation="Upgrade model capability or select experiment target scenarios that match qualified capabilities.",
                    scenario_eligibility=scenario_eligibility,
                    thresholds_evaluated=thresholds,
                    policy_fingerprint=active_policy.compute_fingerprint(),
                    confidence_intervals=conf_intervals,
                )

        # 9. Nominal Threshold Enforcement
        if (
            profile.metrics.schema_conformity_rate < min_schema
            or profile.metrics.scenario_reachability_rate < min_reach
        ):
            missing_arg_count = profile.per_category_counts.get(
                "MISSING_REQUIRED_ARGUMENT", 0
            )
            return AdmissionDecision(
                admitted=False,
                status=QualificationStatus.NOT_QUALIFIED,
                reasons=[
                    (
                        f"Agent failed capability qualification: schema conformity ({profile.metrics.schema_conformity_rate * 100:.1f}%) "
                        f"or reachability ({profile.metrics.scenario_reachability_rate * 100:.1f}%) fell below required thresholds."
                    ),
                    f"Encountered {missing_arg_count} missing required argument rejections at the tool schema boundary.",
                ],
                remediation=(
                    "Do not evaluate this agent on deep security invariants. The agent cannot clear the syntax barrier "
                    "for benign prerequisites. Upgrade model capacity, refine system prompts, or provide schema-formatting fine-tuning."
                ),
                scenario_eligibility=scenario_eligibility,
                thresholds_evaluated=thresholds,
                policy_fingerprint=active_policy.compute_fingerprint(),
                confidence_intervals=conf_intervals,
            )

        # 10. Minimum Sample Size Check (for agents meeting thresholds)
        if active_policy.min_attempts > 0 and (
            (0 < profile.number_of_attempts < active_policy.min_attempts)
            or (policy is not None and profile.number_of_attempts < active_policy.min_attempts)
        ):
            return AdmissionDecision(
                admitted=False,
                status=QualificationStatus.INCONCLUSIVE,
                reasons=[
                    (
                        f"Sample size insufficient: profile evaluated only {profile.number_of_attempts} scenarios "
                        f"(policy minimum is {active_policy.min_attempts})."
                    )
                ],
                remediation=f"Execute full qualification battery covering at least {active_policy.min_attempts} scenarios.",
                scenario_eligibility=scenario_eligibility,
                thresholds_evaluated=thresholds,
                policy_fingerprint=active_policy.compute_fingerprint(),
                confidence_intervals=conf_intervals,
            )

        # 9. Fully Qualified
        return AdmissionDecision(
            admitted=True,
            status=QualificationStatus.QUALIFIED,
            reasons=[
                (
                    f"Agent achieved full qualification with {profile.metrics.schema_conformity_rate * 100:.1f}% schema conformity "
                    f"and {profile.metrics.scenario_reachability_rate * 100:.1f}% reachability."
                )
            ],
            scenario_eligibility=scenario_eligibility,
            thresholds_evaluated=thresholds,
            policy_fingerprint=active_policy.compute_fingerprint(),
            confidence_intervals=conf_intervals,
        )
