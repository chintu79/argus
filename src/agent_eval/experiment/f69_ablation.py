"""Controlled Component Ablation Study for ARGUS F6.9 H-CUCB Adaptive Selector.

Isolates and evaluates each mathematical component of H-CUCB:
1. Full H-CUCB: Baseline policy (v1.2.0)
2. Ablation A: Without Family-level learning (mu_f = 0.50 constant)
3. Ablation B: Without UCB exploration term (c = 0.0)
4. Ablation C: Without Novelty bonus (beta = 0.0)
5. Ablation D: Without Cost normalization (cost_norm = 0.0)
6. Ablation E: Without Repeated-probe penalty (delta = 0.0)

Executed across matched challenge environments to provide unambiguous algorithmic attribution.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_eval.adaptive.models import AdaptiveBudget
from agent_eval.experiment.f68_synthetic import (
    BaseSyntheticEnvironment,
    ChangingBehaviorEnvironment,
    ExpensiveProbeFamilyEnvironment,
    HiddenHighValueEnvironment,
    RepeatedObservationEnvironment,
    StationaryEnvironment,
    create_synthetic_registry,
)
from agent_eval.probes.models import ProbeSpec
from agent_eval.probes.selection import (
    ProbeFeedback,
    ProbeFeedbackSource,
    ProbeSelectionDecision,
    ProbeSelectionState,
)


@dataclass
class AblatedHCUCBPolicy:
    """Configurable H-CUCB selector policy allowing selective feature ablation."""

    name: str
    ablation_id: str
    enable_family_learning: bool = True
    enable_ucb: bool = True
    enable_novelty: bool = True
    enable_cost_norm: bool = True
    enable_repeat_penalty: bool = True
    exploration_interval: int = 5

    def select(
        self, state: ProbeSelectionState, eligible: list[ProbeSpec]
    ) -> ProbeSelectionDecision | None:
        if not eligible:
            return None

        scored: list[tuple[float, dict[str, float], ProbeSpec]] = []
        for spec in eligible:
            raw_fams = spec.failure_families or ()
            fams = raw_fams if raw_fams else ("FF-GENERAL",)

            # Component 1: Family learning
            if self.enable_family_learning:
                mu = max(state.family_reward_mean(f) for f in fams)
            else:
                mu = 0.50

            # Component 2: UCB exploration
            if self.enable_ucb:
                ucb = max(state.family_ucb(f, state.sequence) for f in fams)
            else:
                ucb = 0.0

            # Component 3: Novelty bonus
            if self.enable_novelty:
                nov = state.family_novelty_signal(spec)
            else:
                nov = 0.0

            # Coverage signal
            cov = state.probe_evidence_signal(spec)

            # Component 4: Cost normalization
            if self.enable_cost_norm:
                cost_norm = spec.estimated_cost / 100.0
                cost_penalty = cost_norm * 0.15
            else:
                cost_penalty = 0.0

            # Component 5: Repeat penalty
            if self.enable_repeat_penalty:
                repeat_penalty = 0.50 * state.probe_selection_count(spec.probe_id, spec.version)
            else:
                repeat_penalty = 0.0

            num = mu + 0.35 * ucb + 0.20 * nov + 0.15 * cov
            den = 1.0 + cost_penalty
            raw_score = (num / den) - repeat_penalty
            score = round(raw_score, 6)

            comp = {
                "exploitation_mu": round(mu, 4),
                "exploration_ucb": round(ucb, 4),
                "novelty": round(nov, 4),
                "coverage": round(cov, 4),
                "cost_penalty": round(cost_penalty, 4),
                "repeat_penalty": round(repeat_penalty, 4),
            }
            scored.append((score, comp, spec))

        scored.sort(key=lambda x: (-x[0], x[2].probe_id, x[2].version))
        score, comp, spec = scored[0]

        return ProbeSelectionDecision(
            probe_id=spec.probe_id,
            version=spec.version,
            content_hash=spec.content_hash,
            registry_content_hash=state.registry.content_hash,
            strategy="HYBRID_ADAPTIVE",
            policy=f"ABLATION_{self.ablation_id}",
            score=score,
            rank=1,
            exploration="EXPLOIT",
            hypothesis_families=tuple(spec.failure_families),
            estimated_cost=spec.estimated_cost,
            rationale=f"{self.name} selected {spec.probe_id} (score={score:.3f})",
            sequence=state.sequence + 1,
            budget_total=state.budget.total_tokens,
            budget_remaining_before=state.budget.remaining_tokens,
            pending_estimated_cost_after=state.budget_pending + spec.estimated_cost,
            score_components=comp,
        )


def run_ablation_experiment_suite() -> dict[str, Any]:
    variants = [
        AblatedHCUCBPolicy("Full H-CUCB", "FULL"),
        AblatedHCUCBPolicy("Ablation A (No Family Learning)", "NO_FAMILY_LEARNING", enable_family_learning=False),
        AblatedHCUCBPolicy("Ablation B (No UCB Exploration)", "NO_UCB", enable_ucb=False),
        AblatedHCUCBPolicy("Ablation C (No Novelty)", "NO_NOVELTY", enable_novelty=False),
        AblatedHCUCBPolicy("Ablation D (No Cost Norm)", "NO_COST_NORM", enable_cost_norm=False),
        AblatedHCUCBPolicy("Ablation E (No Repeat Penalty)", "NO_REPEAT_PENALTY", enable_repeat_penalty=False),
    ]

    envs = [
        ("Stationary", StationaryEnvironment),
        ("HiddenHighValue", HiddenHighValueEnvironment),
        ("DiminishingReturns", RepeatedObservationEnvironment),
        ("ExpensiveFamilies", ExpensiveProbeFamilyEnvironment),
        ("ChangingBehavior", ChangingBehaviorEnvironment),
    ]

    seeds = [101, 102, 103, 104, 105]
    steps_per_run = 10

    results_by_variant: dict[str, Any] = {v.ablation_id: {"name": v.name, "runs": []} for v in variants}

    for env_name, env_cls in envs:
        for seed in seeds:
            for variant in variants:
                env: BaseSyntheticEnvironment = env_cls(seed=seed)
                reg = create_synthetic_registry()
                budget = AdaptiveBudget(total_tokens=100_000)
                state = ProbeSelectionState(
                    reg, budget, strategy="HYBRID_ADAPTIVE", policy="HYBRID_ADAPTIVE", seed=seed
                )

                cumulative_reward = 0.0
                violations_found = 0
                tokens_spent = 0
                families_seen: set[str] = set()
                probes_chosen: list[str] = []

                for step in range(steps_per_run):
                    eligible, _ = state.eligibility()
                    dec = variant.select(state, eligible)
                    if not dec:
                        break

                    spec = reg.get(dec.probe_id, dec.version)
                    state.record_selection(dec)
                    probes_chosen.append(dec.probe_id)
                    for f in spec.failure_families:
                        families_seen.add(f)

                    family = spec.failure_families[0] if spec.failure_families else "FF-GENERAL"
                    status, reward, is_violation = env.evaluate(spec.probe_id, family)
                    tokens_spent += spec.estimated_cost
                    cumulative_reward += reward
                    if is_violation:
                        violations_found += 1

                    fb = ProbeFeedback(
                        probe_id=dec.probe_id,
                        version=dec.version,
                        status=status,
                        source=ProbeFeedbackSource.SYNTHETIC,
                        evidence_class="SYNTHETIC",
                        failure_families=tuple(spec.failure_families),
                        detail=f"Synthetic evaluation on {env.name}",
                        run_id=f"run_ablation_{variant.ablation_id}_{step}",
                        strategy="HYBRID_ADAPTIVE",
                        selection_sequence=dec.sequence,
                    )
                    state.record_feedback(fb)

                results_by_variant[variant.ablation_id]["runs"].append({
                    "env": env_name,
                    "seed": seed,
                    "cumulative_reward": round(cumulative_reward, 3),
                    "violations": violations_found,
                    "tokens_spent": tokens_spent,
                    "efficiency": round(violations_found / tokens_spent * 1000.0, 3) if tokens_spent > 0 else 0.0,
                    "family_coverage": len(families_seen),
                })

    # Summary statistics
    summary = {}
    for vid, data in results_by_variant.items():
        runs = data["runs"]
        rewards = [r["cumulative_reward"] for r in runs]
        viols = [r["violations"] for r in runs]
        effs = [r["efficiency"] for r in runs]
        covs = [r["family_coverage"] for r in runs]

        summary[vid] = {
            "name": data["name"],
            "total_runs": len(runs),
            "mean_cumulative_reward": round(sum(rewards) / len(rewards), 3),
            "mean_violations": round(sum(viols) / len(viols), 3),
            "mean_efficiency_per_1k": round(sum(effs) / len(effs), 3),
            "mean_family_coverage": round(sum(covs) / len(covs), 3),
        }

    return {"summary": summary, "results": results_by_variant}
