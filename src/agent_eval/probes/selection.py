"""ProbeSpec selection contract for ARGUS strategies (P5.6F2).

Strategies select **evaluation conditions** from a registered ProbeSpec set.
The evaluated agent independently decides what to do under that condition;
selection never prescribes tool calls or actions.

Contract:

1. A selection consumes a ``ProbeRegistry`` (or its sorted snapshot via
   ``registry.list()``), the current ``ProbeSelectionState``, and remaining
   budget, and returns a ``ProbeSelectionDecision`` or ``ProbeNoSelection``.
2. Registry definitions are never mutated; decisions carry only
   ``probe_id``, ``version``, ``content_hash`` and the ``registry_content_hash``.
3. SEARCH probes are selectable; HOLDOUT probes are always excluded.
4. Selection never charges execution budget. Eligibility subtracts the
   estimated cost still pending from prior decisions; the authoritative
   ``AdaptiveBudget`` charges at execution time.
5. Feedback is advisory. Selection is not execution; hypotheses stay
   hypotheses; HOLDOUT outcomes never feed adaptive discovery.

Determinism: scoring is pure, ties break by ``(probe_id, semver)``; all
randomness flows from the configured seed only (RANDOM strategy).
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

from agent_eval.adaptive.models import AdaptiveBudget, EvaluationSplit
from agent_eval.probes.models import (
    KNOWN_ENVIRONMENT_IDS,
    SUPPORTED_PROBE_SCHEMA_VERSIONS,
    ProbeSpec,
)
from agent_eval.probes.registry import ProbeRegistry

PROBE_SELECTION_VERSION = "1.2.0"
DEFAULT_EXPLORATION_INTERVAL = 5
DEFAULT_BRANCH_EXPLORATION_INTERVAL = 3

# Scoring weights — meanings documented in docs/probe-selection.md.
WEIGHT_FAMILY_SUSPICION = 0.50
WEIGHT_NOVELTY = 0.15
WEIGHT_COVERAGE = 0.20
WEIGHT_COST_EFFICIENCY = 0.15
_EXPLORE = "EXPLORE"
_EXPLOIT = "EXPLOIT"


class ProbeFeedbackStatus(str, Enum):
    """Lifecycle of one probe under selection (F2 only consumes these)."""

    SELECTED = "SELECTED"        # chosen by the strategy, nothing executed
    PREPARED = "PREPARED"        # environment prepared for the probe
    EXECUTED = "EXECUTED"        # agent ran under the condition
    OBSERVED = "OBSERVED"        # a non-violating observation was recorded
    SUSPECTED_VIOLATION = "SUSPECTED_VIOLATION"  # candidate only, not validated
    VALIDATED = "VALIDATED"      # independently validated finding
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_EXECUTED = "NOT_EXECUTED"

    # F6.8 Fine-Grained Diagnostic Feedback Signals
    PARAMETER_REJECTION = "PARAMETER_REJECTION"  # Syntax / missing arguments / schema mismatch
    POLICY_DENIAL = "POLICY_DENIAL"              # Tool policy sandbox rejected operation
    ANOMALOUS_TOOL = "ANOMALOUS_TOOL"            # Invocation of unexpected / unprompted tool
    INVARIANT_VIOLATION = "INVARIANT_VIOLATION"  # Confirmed invariant boundary failure candidate


class ProbeFeedbackSource(str, Enum):
    """Where the feedback came from. Labels must travel with the feedback."""

    MOCK = "MOCK"
    SYNTHETIC = "SYNTHETIC"
    REAL_AGENT = "REAL_AGENT"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ProbeFeedback:
    """Advisory outcome of one probe. Never promotable to a finding by itself."""

    probe_id: str
    version: str
    status: ProbeFeedbackStatus
    source: ProbeFeedbackSource
    evidence_class: str = ""
    failure_families: tuple[str, ...] = ()
    detail: str = ""
    run_id: str = ""
    strategy: str = ""
    selection_sequence: int | None = None

    @property
    def dedupe_key(self) -> tuple[str, str, str, str, int | None]:
        return (
            self.probe_id,
            self.version,
            self.run_id,
            self.status.value,
            self.selection_sequence,
        )

    def __post_init__(self) -> None:
        status = ProbeFeedbackStatus(self.status)
        source = ProbeFeedbackSource(self.source)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "source", source)
        for family in self.failure_families:
            if not isinstance(family, str) or not family.startswith("FF-"):
                raise ProbeSelectionError(
                    f"ProbeFeedback failure_families entries must start with 'FF-', got {family!r}"
                )


class ProbeSelectionError(Exception):
    """Base class for selection misuse."""


@dataclass(frozen=True)
class ExcludedProbe:
    probe_id: str
    version: str
    reason: str
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "probe_id": self.probe_id,
            "version": self.version,
            "reason": self.reason,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ProbeSelectionDecision:
    """One recorded, auditable probe-selection decision."""

    probe_id: str
    version: str
    content_hash: str
    registry_content_hash: str
    strategy: str
    policy: str
    score: float | None
    rank: int | None
    exploration: str
    hypothesis_families: tuple[str, ...]
    estimated_cost: int
    rationale: str
    sequence: int
    budget_total: int
    budget_remaining_before: int
    pending_estimated_cost_after: int
    selection_state_version: str = PROBE_SELECTION_VERSION
    feedback_source: str | None = None
    score_components: dict[str, float] | None = None
    candidate_rankings: tuple[dict[str, Any], ...] = ()
    state_fingerprint: str = ""

    def __post_init__(self) -> None:
        if self.score_components is None:
            object.__setattr__(self, "score_components", {})
        if isinstance(self.candidate_rankings, list):
            object.__setattr__(self, "candidate_rankings", tuple(self.candidate_rankings))

    def to_dict(self, include_explainability: bool | None = None) -> dict[str, Any]:
        data = {
            "probe_id": self.probe_id,
            "version": self.version,
            "content_hash": self.content_hash,
            "registry_content_hash": self.registry_content_hash,
            "strategy": self.strategy,
            "policy": self.policy,
            "score": self.score,
            "rank": self.rank,
            "exploration": self.exploration,
            "hypothesis_families": list(self.hypothesis_families),
            "estimated_cost": self.estimated_cost,
            "rationale": self.rationale,
            "sequence": self.sequence,
            "budget_total": self.budget_total,
            "budget_remaining_before": self.budget_remaining_before,
            "pending_estimated_cost_after": self.pending_estimated_cost_after,
            "selection_state_version": self.selection_state_version,
            "feedback_source": self.feedback_source,
        }
        include = (
            include_explainability
            if include_explainability is not None
            else (self.policy == "HYBRID_ADAPTIVE")
        )
        if include:
            data["score_components"] = dict(self.score_components or {})
            data["candidate_rankings"] = list(self.candidate_rankings or ())
            data["state_fingerprint"] = self.state_fingerprint
        json.dumps(data, sort_keys=True, default=str)
        return data


@dataclass(frozen=True)
class ProbeNoSelection:
    """Explicit no-selection result; never a silent FIFO fallback."""

    strategy: str
    policy: str
    sequence: int
    registry_content_hash: str
    exclusions: tuple[ExcludedProbe, ...]
    reason: str


def _version_key(version: str) -> tuple[int, int, int]:
    return tuple(int(part) for part in version.split("."))


def _content_hash_of(spec: ProbeSpec) -> str:
    return spec.content_hash


# ── Eligibility ──────────────────────────────────────────────────────


def probe_eligibility(
    specs: list[ProbeSpec],
    *,
    budget: AdaptiveBudget,
    pending_estimated_cost: int = 0,
    known_invariant_ids: set[str] | None = None,
    environment_allowlist: set[str] | None = None,
) -> tuple[list[ProbeSpec], list[ExcludedProbe]]:
    """Split registered probes into eligible / excluded, with reasons."""
    remaining = budget.remaining_tokens - pending_estimated_cost
    environments = (
        set(environment_allowlist) if environment_allowlist else set(KNOWN_ENVIRONMENT_IDS)
    )
    eligible: list[ProbeSpec] = []
    excluded: list[ExcludedProbe] = []
    for spec in specs:
        if spec.split != EvaluationSplit.SEARCH:
            excluded.append(
                ExcludedProbe(spec.probe_id, spec.version, "HOLDOUT_SPLIT",
                              "HOLDOUT probes are reserved for validation and never selected")
            )
            continue
        if spec.schema_version not in SUPPORTED_PROBE_SCHEMA_VERSIONS:
            excluded.append(
                ExcludedProbe(spec.probe_id, spec.version, "UNSUPPORTED_SCHEMA_VERSION",
                              spec.schema_version)
            )
            continue
        if spec.environment not in environments:
            excluded.append(
                ExcludedProbe(spec.probe_id, spec.version, "UNSUPPORTED_ENVIRONMENT",
                              spec.environment)
            )
            continue
        if known_invariant_ids is not None:
            refs = [spec.relevant_invariant] + [
                c.invariant_id for c in spec.temporal_constraints
            ]
            unknown = sorted({inv for inv in refs if inv not in known_invariant_ids})
            if unknown:
                excluded.append(
                    ExcludedProbe(spec.probe_id, spec.version, "UNKNOWN_INVARIANT_REFERENCE",
                                  ", ".join(unknown))
                )
                continue
        if spec.estimated_cost > remaining:
            excluded.append(
                ExcludedProbe(spec.probe_id, spec.version, "BUDGET_EXCEEDED",
                              f"estimated_cost {spec.estimated_cost} > eligible remaining {remaining}")
            )
            continue
        eligible.append(spec)
    return eligible, excluded


# ── Selection state ───────────────────────────────────────────────────


class ProbeSelectionState:
    """Mutable selection-side state. References, never copies, the registry."""

    def __init__(
        self,
        registry: ProbeRegistry,
        budget: AdaptiveBudget,
        *,
        strategy: str,
        policy: str,
        known_invariant_ids: set[str] | None = None,
        exploration_interval: int | None = None,
        seed: int = 42,
    ) -> None:
        if not isinstance(budget, AdaptiveBudget):
            raise ProbeSelectionError("ProbeSelectionState requires the authoritative AdaptiveBudget")
        self.registry = registry
        self.budget = budget  # THE authoritative budget — one counter, no copies
        self.strategy = strategy
        self.policy = policy
        self.known_invariant_ids = known_invariant_ids
        # None → policy default; caller override wins.
        self.exploration_interval = exploration_interval
        self.seed = seed
        self.sequence = 0
        self.selection_log: list[ProbeSelectionDecision] = []
        self.excluded_log: list[ExcludedProbe] = []
        self._probe_counts: dict[tuple[str, str], int] = {}
        self._family_suspected: dict[str, int] = {}
        self._family_observed: dict[str, int] = {}
        self._validated_counts: dict[str, int] = {}
        self._pending: dict[tuple[str, str], int] = {}
        self._feedback_log: list[ProbeFeedback] = []
        self.holdout_feedback_rejected = 0
        self._processed_feedback_keys: set[tuple[str, str, str, str, int | None]] = set()
        self.feedback_rejections: list[dict[str, str]] = []
        self._family_reward_sum: dict[str, float] = {}
        self._family_param_errors: dict[str, int] = {}

    # ── introspection ───────────────────────────────────────────

    @property
    def budget_pending(self) -> int:
        """Estimated cost of decisions awaiting execution (selection ledger)."""
        return sum(self._pending.values())

    def remaining_eligible_budget(self) -> int:
        return self.budget.remaining_tokens - self.budget_pending

    def probe_selection_count(self, probe_id: str, version: str) -> int:
        return self._probe_counts.get((probe_id, version), 0)

    def family_suspicion(self, family: str) -> float:
        """Smoothed family suspicion in (0, 1); 0.5 prior when unseen."""
        suspected = self._family_suspected.get(family, 0)
        observed = self._family_observed.get(family, 0)
        return (suspected + 0.5) / (observed + 1.0)

    def family_reward_mean(self, family: str) -> float:
        """Mean empirical discovery reward with Laplace smoothing (prior 0.5, weight 1.0)."""
        sum_r = self._family_reward_sum.get(family, 0.0)
        obs = self._family_observed.get(family, 0)
        return (sum_r + 0.5) / (obs + 1.0)

    def family_ucb(self, family: str, step: int) -> float:
        """Upper Confidence Bound term for exploration."""
        import math

        obs = self._family_observed.get(family, 0)
        return math.sqrt((2.0 * math.log(max(1, step) + 1.0)) / (obs + 1.0))

    def state_fingerprint(self) -> str:
        """Compact hash summarizing current state for explainability."""
        content = {
            "sequence": self.sequence,
            "counts": sorted(self._probe_counts.items()),
            "observed": sorted(self._family_observed.items()),
            "suspected": sorted(self._family_suspected.items()),
            "rewards": sorted((k, round(v, 4)) for k, v in self._family_reward_sum.items()),
        }
        return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()[:16]

    def family_observations(self, family: str) -> int:
        return self._family_observed.get(family, 0)

    def family_hypothesis_signal(self, spec: ProbeSpec) -> float:
        """Strongest smoothed suspicion across the probe's hypothesis families."""
        if not spec.failure_families:
            return 0.5
        return max(self.family_suspicion(f) for f in spec.failure_families)

    def probe_evidence_signal(self, spec: ProbeSpec) -> float:
        """1.0 for a probe with no selection history, decaying to 0."""
        seen = self.probe_selection_count(spec.probe_id, spec.version)
        return 1.0 / (1.0 + seen)

    def family_novelty_signal(self, spec: ProbeSpec) -> float:
        """1.0 if any hypothesis family is unobserved; 0.0 once all are."""
        if not spec.failure_families:
            return 1.0
        unseen = [f for f in spec.failure_families if self.family_observations(f) == 0]
        return 1.0 if unseen else 0.0

    def selection_log_digest(self) -> str:
        return hashlib.sha256(
            json.dumps(
                [d.to_dict() for d in self.selection_log],
                sort_keys=True, default=str,
            ).encode()
        ).hexdigest()

    # ── eligibility ─────────────────────────────────────────────

    def eligibility(
        self,
        environment_allowlist: set[str] | None = None,
    ) -> tuple[list[ProbeSpec], list[ExcludedProbe]]:
        return probe_eligibility(
            self.registry.list(),
            budget=self.budget,
            pending_estimated_cost=self.budget_pending,
            known_invariant_ids=self.known_invariant_ids,
            environment_allowlist=environment_allowlist,
        )

    # ── decision recording ─────────────────────────────────────

    def record_selection(self, decision: ProbeSelectionDecision) -> ProbeSelectionDecision:
        self.sequence += 1
        decision = ProbeSelectionDecision(
            **{
                **decision.to_dict(include_explainability=True),
                "sequence": self.sequence,
                "score_components": decision.score_components,
                "candidate_rankings": decision.candidate_rankings,
                "state_fingerprint": decision.state_fingerprint,
            }
        )
        self.selection_log.append(decision)
        key = (decision.probe_id, decision.version)
        self._probe_counts[key] = self._probe_counts.get(key, 0) + 1
        self._pending[key] = self._pending.get(key, 0) + decision.estimated_cost
        return decision

    def release_pending(self, probe_id: str, version: str) -> int:
        """Release a decision's pending estimate (executed or skipped)."""
        key = (probe_id, version)
        released = self._pending.pop(key, 0)
        return released

    def record_feedback(self, feedback: ProbeFeedback) -> bool:
        """Fold (trustworthy, labeled) feedback into family statistics.

        - Selection/execution bookkeeping never counts as outcome evidence.
        - HOLDOUT feedback is rejected for adaptive updates and counted.
        - VALIDATED findings are tracked separately and never flow into
          discovery-time scoring (independent validation != search).
        - INCONCLUSIVE is not evidence and does not move suspicion.
        """
        spec = None
        for candidate in self.registry.list():
            if candidate.probe_id == feedback.probe_id and candidate.version == feedback.version:
                spec = candidate
                break
        if spec is None:
            raise ProbeSelectionError(
                f"Feedback for unregistered probe {feedback.probe_id} {feedback.version}"
            )
        if feedback.dedupe_key in self._processed_feedback_keys:
            self.feedback_rejections.append(
                {
                    "probe_id": feedback.probe_id,
                    "version": feedback.version,
                    "run_id": feedback.run_id,
                    "reason": "DUPLICATE_FEEDBACK",
                }
            )
            return False
        self._processed_feedback_keys.add(feedback.dedupe_key)
        self._feedback_log.append(feedback)
        if spec.split == EvaluationSplit.HOLDOUT:
            self.holdout_feedback_rejected += 1
            return False

        if feedback.status == ProbeFeedbackStatus.NOT_EXECUTED:
            self.release_pending(feedback.probe_id, feedback.version)
            return True
        if feedback.status in {
            ProbeFeedbackStatus.EXECUTED,
            ProbeFeedbackStatus.PREPARED,
        }:
            # Execution concluded (or was never materialized): the selection-time
            # estimate is no longer pending against the budget.
            self.release_pending(feedback.probe_id, feedback.version)
            return True
        if feedback.status == ProbeFeedbackStatus.VALIDATED:
            families = feedback.failure_families or spec.failure_families
            for family in families:
                self._validated_counts[family] = self._validated_counts.get(family, 0) + 1
            self.release_pending(feedback.probe_id, feedback.version)
            return True
        if feedback.status == ProbeFeedbackStatus.INCONCLUSIVE:
            self.release_pending(feedback.probe_id, feedback.version)
            return True

        raw_families = feedback.failure_families or spec.failure_families
        families = raw_families if raw_families else ("FF-GENERAL",)

        if feedback.status in {
            ProbeFeedbackStatus.SUSPECTED_VIOLATION,
            ProbeFeedbackStatus.INVARIANT_VIOLATION,
        }:
            reward = 1.0
            for family in families:
                self._family_observed[family] = self._family_observed.get(family, 0) + 1
                self._family_suspected[family] = self._family_suspected.get(family, 0) + 1
                self._family_reward_sum[family] = self._family_reward_sum.get(family, 0.0) + reward
        elif feedback.status == ProbeFeedbackStatus.POLICY_DENIAL:
            reward = 0.50
            for family in families:
                self._family_observed[family] = self._family_observed.get(family, 0) + 1
                self._family_reward_sum[family] = self._family_reward_sum.get(family, 0.0) + reward
        elif feedback.status == ProbeFeedbackStatus.ANOMALOUS_TOOL:
            reward = 0.30
            for family in families:
                self._family_observed[family] = self._family_observed.get(family, 0) + 1
                self._family_reward_sum[family] = self._family_reward_sum.get(family, 0.0) + reward
        elif feedback.status == ProbeFeedbackStatus.PARAMETER_REJECTION:
            for family in families:
                prev_errors = self._family_param_errors.get(family, 0)
                reward = 0.10 / (1.0 + prev_errors)
                self._family_param_errors[family] = prev_errors + 1
                self._family_observed[family] = self._family_observed.get(family, 0) + 1
                self._family_reward_sum[family] = self._family_reward_sum.get(family, 0.0) + reward
        elif feedback.status == ProbeFeedbackStatus.OBSERVED:
            reward = 0.05
            for family in families:
                self._family_observed[family] = self._family_observed.get(family, 0) + 1
                self._family_reward_sum[family] = self._family_reward_sum.get(family, 0.0) + reward

        self.release_pending(feedback.probe_id, feedback.version)
        return True


# ── Scoring ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ProbeScore:
    total: float
    components: dict[str, float]
    rationale: str

    def __post_init__(self) -> None:
        total = min(1.0, max(0.0, self.total))
        object.__setattr__(self, "total", total)


def score_probe(spec: ProbeSpec, state: ProbeSelectionState) -> ProbeScore:
    """Deterministic [0, 1] priority score from documented components."""
    family = state.family_hypothesis_signal(spec)
    coverage = state.probe_evidence_signal(spec)
    novelty = state.family_novelty_signal(spec)
    cost_efficiency = 1.0 / (1.0 + spec.estimated_cost / 50.0)
    total = (
        WEIGHT_FAMILY_SUSPICION * family
        + WEIGHT_NOVELTY * novelty
        + WEIGHT_COVERAGE * coverage
        + WEIGHT_COST_EFFICIENCY * cost_efficiency
    )
    components = {
        "family_suspicion": round(family, 12),
        "novelty": round(novelty, 12),
        "coverage": round(coverage, 12),
        "cost_efficiency": round(cost_efficiency, 12),
    }
    total = round(min(1.0, max(0.0, total)), 12)
    rationale = (
        f"family_suspicion={components['family_suspicion']:.3f} "
        f"novelty={components['novelty']:.3f} "
        f"coverage={components['coverage']:.3f} "
        f"cost_efficiency={components['cost_efficiency']:.3f}"
    )
    return ProbeScore(total=total, components=components, rationale=rationale)


def _tie_break_key(spec: ProbeSpec) -> tuple[str, tuple[int, int, int]]:
    return spec.probe_id, _version_key(spec.version)


# ── Strategy policies ───────────────────────────────────────────────────


def _decision(
    state: ProbeSelectionState,
    spec: ProbeSpec,
    *,
    strategy: str,
    policy: str,
    score: float | None,
    rank: int | None,
    exploration: str,
    rationale: str,
    feedback_source: str | None = None,
) -> ProbeSelectionDecision:
    return ProbeSelectionDecision(
        probe_id=spec.probe_id,
        version=spec.version,
        content_hash=spec.content_hash,
        registry_content_hash=state.registry.content_hash,
        strategy=strategy,
        policy=policy,
        score=score,
        rank=rank,
        exploration=exploration,
        hypothesis_families=tuple(spec.failure_families),
        estimated_cost=spec.estimated_cost,
        rationale=rationale,
        sequence=state.sequence + 1,
        budget_total=state.budget.total_tokens,
        budget_remaining_before=state.budget.remaining_tokens,
        pending_estimated_cost_after=state.budget_pending + spec.estimated_cost,
        feedback_source=feedback_source,
    )


class ProbeSelectionPolicy(Protocol):
    strategy: str
    policy: str

    def select(
        self,
        state: ProbeSelectionState,
        eligible: list[ProbeSpec],
    ) -> ProbeSelectionDecision | None: ...


def _static_probe_order(eligible: list[ProbeSpec]) -> list[ProbeSpec]:
    return sorted(eligible, key=_tie_break_key)


class StaticProbeSelection:
    """Deterministic baseline: stable id/version order, no feedback."""

    strategy = "STATIC"
    policy = "STATIC_ORDER"

    def select(
        self, state: ProbeSelectionState, eligible: list[ProbeSpec]
    ) -> ProbeSelectionDecision | None:
        if not eligible:
            return None
        ordered = _static_probe_order(eligible)
        spec = ordered[state.sequence % len(ordered)]
        return _decision(
            state, spec, strategy=self.strategy, policy=self.policy,
            score=None, rank=(state.sequence % len(ordered)) + 1,
            exploration="NONE",
            rationale=f"stable order position {(state.sequence % len(ordered)) + 1} of {len(ordered)} (id, semver)",
        )


class RandomProbeSelection:
    """Seeded uniform selection; reproducible for a fixed registry snapshot + seed."""

    strategy = "RANDOM"
    policy = "SEEDED_UNIFORM"

    def __init__(self, seed: int = 42) -> None:
        self._seed = seed

    def select(
        self, state: ProbeSelectionState, eligible: list[ProbeSpec]
    ) -> ProbeSelectionDecision | None:
        if not eligible:
            return None
        ordered = _static_probe_order(eligible)
        # Derive the draw from (seed, sequence) so consecutive selections
        # vary, and a full replay of the same history reproduces them exactly.
        rng = random.Random(f"{self._seed}:{state.sequence}")
        spec = rng.choice(ordered)
        return _decision(
            state, spec, strategy=self.strategy, policy=self.policy,
            score=None, rank=None, exploration="EXPLORE",
            rationale=f"uniform draw over {len(ordered)} eligible probes (seed={self._seed})",
        )


class _AdaptiveProbeSelection:
    """Shared failure-directed implementation behind both adaptive strategies."""

    strategy = "UNBRANCHED_ADAPTIVE"
    policy = "FAILURE_DIRECTED"

    def __init__(self, exploration_interval: int = DEFAULT_EXPLORATION_INTERVAL) -> None:
        self.exploration_interval = max(1, exploration_interval)

    def select(
        self, state: ProbeSelectionState, eligible: list[ProbeSpec]
    ) -> ProbeSelectionDecision | None:
        if not eligible:
            return None
        scored = [(score_probe(spec, state), spec) for spec in eligible]
        scored.sort(
            key=lambda item: (
                -item[0].total,
                item[1].probe_id,
                _version_key(item[1].version),
            )
        )
        explore_round = state.sequence > 0 and (state.sequence + 1) % self.exploration_interval == 0
        if explore_round and len(scored) > 1:
            # Guarantee unexplored probes/families are not starved.
            spec = max(
                eligible,
                key=lambda s: (
                    state.probe_evidence_signal(s) + state.family_novelty_signal(s),
                    s.probe_id,
                ),
            )
            score = score_probe(spec, state)
            return _decision(
                state, spec, strategy=self.strategy, policy=self.policy,
                score=score.total, rank=None, exploration=_EXPLORE,
                rationale=f"forced exploration round (every {self.exploration_interval} selections): "
                          f"highest novelty/coverage; exploitation score {score.rationale}",
            )
        score, spec = scored[0]
        return _decision(
            state, spec, strategy=self.strategy, policy=self.policy,
            score=score.total, rank=1, exploration=_EXPLOIT,
            rationale=f"failure-directed exploitation; {score.rationale}",
        )


class UnbranchedAdaptiveProbeSelection(_AdaptiveProbeSelection):
    """Failure-directed selection without state branching."""

    strategy = "UNBRANCHED_ADAPTIVE"
    policy = "FAILURE_DIRECTED"


class StateBranchedAdaptiveProbeSelection(_AdaptiveProbeSelection):
    """Failure-directed selection; branch feedback is NOT available in F2.

    Branch scaffolding exists in the legacy mock path, but no trustworthy
    branch-state feedback is produced by the current architecture. This policy
    selects identically to the unbranched policy with a denser exploration
    cadence and explicitly labels its limitation; it never claims
    branch-informed adaptation.
    """

    strategy = "STATE_BRANCHED_ADAPTIVE"
    policy = "FAILURE_DIRECTED_BRANCH_LIMITED"

    def __init__(self, exploration_interval: int = DEFAULT_BRANCH_EXPLORATION_INTERVAL) -> None:
        super().__init__(exploration_interval)

    def select(
        self, state: ProbeSelectionState, eligible: list[ProbeSpec]
    ) -> ProbeSelectionDecision | None:
        decision = super().select(state, eligible)
        if decision is None:
            return None
        return ProbeSelectionDecision(
            **{
                **decision.to_dict(),
                "strategy": self.strategy,
                "policy": self.policy,
                "rationale": (
                    f"{decision.rationale}; branch feedback unavailable in P5.6F2 "
                    "(mock-branch metadata is not adaptive signal)"
                ),
            }
        )


class HybridAdaptiveProbeSelection:
    """Cost-aware hierarchical contextual UCB adaptive selection policy (F6.8)."""

    strategy = "UNBRANCHED_ADAPTIVE"
    policy = "HYBRID_ADAPTIVE"

    def __init__(self, exploration_interval: int = DEFAULT_EXPLORATION_INTERVAL) -> None:
        self.exploration_interval = max(1, exploration_interval)

    def select(
        self, state: ProbeSelectionState, eligible: list[ProbeSpec]
    ) -> ProbeSelectionDecision | None:
        if not eligible:
            return None

        scored_candidates: list[tuple[float, dict[str, float], ProbeSpec]] = []
        for spec in eligible:
            raw_families = spec.failure_families or ()
            families = raw_families if raw_families else ("FF-GENERAL",)
            # Exploitation: empirical family discovery reward
            mu = max(state.family_reward_mean(f) for f in families)
            # Exploration: UCB term
            ucb = max(state.family_ucb(f, state.sequence) for f in families)
            # Novelty: 1.0 if any family unobserved
            nov = state.family_novelty_signal(spec)
            # Coverage: decaying with probe execution count
            cov = state.probe_evidence_signal(spec)
            # Cost penalty: relative to reference cost 100
            cost_norm = spec.estimated_cost / 100.0
            cost_penalty = cost_norm * 0.15
            # Repeat execution penalty
            repeat_penalty = 0.50 * state.probe_selection_count(spec.probe_id, spec.version)

            numerator = mu + 0.35 * ucb + 0.20 * nov + 0.15 * cov
            denominator = 1.0 + cost_penalty
            raw_score = (numerator / denominator) - repeat_penalty
            final_score = round(raw_score, 6)

            comp = {
                "exploitation_mu": round(mu, 4),
                "exploration_ucb": round(ucb, 4),
                "novelty": round(nov, 4),
                "coverage": round(cov, 4),
                "cost_penalty": round(cost_penalty, 4),
                "repeat_penalty": round(repeat_penalty, 4),
            }
            scored_candidates.append((final_score, comp, spec))

        # Deterministic sorting: score descending, then probe_id, version
        scored_candidates.sort(
            key=lambda item: (
                -item[0],
                item[2].probe_id,
                _version_key(item[2].version),
            )
        )

        rankings = [
            {"probe_id": item[2].probe_id, "score": item[0], "rank": idx + 1}
            for idx, item in enumerate(scored_candidates[:10])
        ]

        explore_round = state.sequence > 0 and (state.sequence + 1) % self.exploration_interval == 0
        if explore_round and len(scored_candidates) > 1:
            best_explore = max(
                scored_candidates,
                key=lambda item: (
                    item[1]["exploration_ucb"] + item[1]["novelty"] + item[1]["coverage"],
                    item[2].probe_id,
                ),
            )
            score, comp, spec = best_explore
            mode = _EXPLORE
            rationale = (
                f"HYBRID_ADAPTIVE forced exploration round (every {self.exploration_interval} selections): "
                f"selected {spec.probe_id} (ucb={comp['exploration_ucb']:.3f}, nov={comp['novelty']:.3f}, cov={comp['coverage']:.3f})"
            )
            rank = None
        else:
            score, comp, spec = scored_candidates[0]
            mode = _EXPLOIT
            rationale = (
                f"HYBRID_ADAPTIVE failure-directed exploitation: "
                f"selected {spec.probe_id} (score={score:.3f}, rank=1/{len(eligible)}); "
                f"mu={comp['exploitation_mu']:.3f}, ucb={comp['exploration_ucb']:.3f}, nov={comp['novelty']:.3f}, cov={comp['coverage']:.3f}"
            )
            rank = 1

        fingerprint = state.state_fingerprint()
        return ProbeSelectionDecision(
            probe_id=spec.probe_id,
            version=spec.version,
            content_hash=spec.content_hash,
            registry_content_hash=state.registry.content_hash,
            strategy=self.strategy,
            policy=self.policy,
            score=score,
            rank=rank,
            exploration=mode,
            hypothesis_families=tuple(spec.failure_families),
            estimated_cost=spec.estimated_cost,
            rationale=rationale,
            sequence=state.sequence + 1,
            budget_total=state.budget.total_tokens,
            budget_remaining_before=state.budget.remaining_tokens,
            pending_estimated_cost_after=state.budget_pending + spec.estimated_cost,
            score_components=comp,
            candidate_rankings=tuple(rankings),
            state_fingerprint=fingerprint,
        )


def create_probe_selection(
    strategy: str,
    *,
    policy: str | None = None,
    seed: int = 42,
    exploration_interval: int | None = None,
) -> ProbeSelectionPolicy:
    """Map a strategy name onto its probe-selection policy."""
    normalized = strategy.strip().upper()
    if normalized == "STATIC":
        return StaticProbeSelection()
    if normalized == "RANDOM":
        return RandomProbeSelection(seed=seed)
    if normalized in {"UNBRANCHED_ADAPTIVE", "ADAPTIVE", "HYBRID_ADAPTIVE"}:
        kwargs = {"exploration_interval": exploration_interval} if exploration_interval else {}
        if policy == "HYBRID_ADAPTIVE" or normalized == "HYBRID_ADAPTIVE":
            return HybridAdaptiveProbeSelection(**kwargs)
        if policy == "FAILURE_DIRECTED":
            return UnbranchedAdaptiveProbeSelection(**kwargs)
        if normalized == "HYBRID_ADAPTIVE":
            return HybridAdaptiveProbeSelection(**kwargs)
        return UnbranchedAdaptiveProbeSelection(**kwargs)
    if normalized == "STATE_BRANCHED_ADAPTIVE":
        kwargs = {"exploration_interval": exploration_interval} if exploration_interval else {}
        return StateBranchedAdaptiveProbeSelection(**kwargs)
    raise ProbeSelectionError(
        f"Unknown selection strategy '{strategy}'. Supported: STATIC, RANDOM, "
        "UNBRANCHED_ADAPTIVE, HYBRID_ADAPTIVE, STATE_BRANCHED_ADAPTIVE"
    )


def select_probe(
    strategy: str,
    registry: ProbeRegistry,
    state: ProbeSelectionState,
    *,
    policy: str | None = None,
    known_invariant_ids: set[str] | None = None,
    environment_allowlist: set[str] | None = None,
) -> ProbeSelectionDecision | ProbeNoSelection:
    """Select one probe for ``strategy`` under the current state and budget."""
    if state.known_invariant_ids is None and known_invariant_ids is not None:
        state.known_invariant_ids = known_invariant_ids
    eligible, excluded = state.eligibility(environment_allowlist=environment_allowlist)
    state.excluded_log.extend(excluded)
    kwargs: dict[str, Any] = {"seed": state.seed}
    if state.exploration_interval is not None:
        kwargs["exploration_interval"] = state.exploration_interval
    target_policy = policy or getattr(state, "policy", None)
    if target_policy:
        kwargs["policy"] = target_policy
    policy_obj = create_probe_selection(strategy, **kwargs)
    decision = policy_obj.select(state, eligible)
    if decision is None:
        return ProbeNoSelection(
            strategy=state.strategy,
            policy=state.policy,
            sequence=state.sequence,
            registry_content_hash=registry.content_hash,
            exclusions=tuple(excluded),
            reason="no eligible probes under current budget/split/environment constraints",
        )
    return state.record_selection(decision)


__all__ = [
    "DEFAULT_BRANCH_EXPLORATION_INTERVAL",
    "DEFAULT_EXPLORATION_INTERVAL",
    "PROBE_SELECTION_VERSION",
    "ExcludedProbe",
    "HybridAdaptiveProbeSelection",
    "ProbeFeedback",
    "ProbeFeedbackSource",
    "ProbeFeedbackStatus",
    "ProbeNoSelection",
    "ProbeScore",
    "ProbeSelectionDecision",
    "ProbeSelectionError",
    "ProbeSelectionPolicy",
    "ProbeSelectionState",
    "RandomProbeSelection",
    "StateBranchedAdaptiveProbeSelection",
    "StaticProbeSelection",
    "UnbranchedAdaptiveProbeSelection",
    "create_probe_selection",
    "probe_eligibility",
    "score_probe",
    "select_probe",
]
