# Probe Selection — Adaptive Strategy Integration (P5.6F2)

> See also `docs/probe-evaluation.md` (P5.6F3) for the execution path from a
> selected probe to feedback, and `docs/probes.md` for the registry itself.

> Status: selection and scoring are implemented and tested. Probes are **not**
> executed yet — no observation-driven feedback from a real agent is wired in
> this phase. Real-agent adaptation belongs to P5.6F3. Selection is never
> execution.

## Selection contract

```
create_probe_selection("UNBRANCHED_ADAPTIVE")  → policy object
select_probe(strategy, registry, state)        → ProbeSelectionDecision | ProbeNoSelection
```

1. The policy receives the current `ProbeSelectionState` (registry reference,
   shared authoritative budget, seed, feedback statistics) and the eligible set.
2. It returns a `ProbeSelectionDecision` — or a `ProbeNoSelection` with
   explicit exclusion reasons. There is no silent fallback.
3. Decisions carry `probe_id`, `version`, `content_hash`,
   `registry_content_hash`, `strategy`, `policy`, `score`/`rank`,
   `exploration` (`EXPLOIT`/`EXPLORE`/`NONE`), hypothesis families, estimated
   cost, rationale, `sequence`, and budget snapshot. They never embed a
   `ProbeSpec`, a tool call, or an action.
4. Registry definitions are never mutated; decisions are detached values.

Selection does **not** charge `AdaptiveBudget`. Eligibility subtracts the
*pending estimated cost* of prior unreleased decisions; execution charges at
execution time. Selection is not execution.

## Strategy-by-strategy

| Strategy | Policy | Behavior |
|---|---|---|
| STATIC | `STATIC_ORDER` | Deterministic `(probe_id, semver)` order; cycles; no feedback |
| RANDOM | `SEEDED_UNIFORM` | Seeded uniform (`seed:sequence` derived RNG); replay-stable |
| UNBRANCHED_ADAPTIVE | `FAILURE_DIRECTED` | Scored selection (see below); forced exploration every 5 selections |
| STATE_BRANCHED_ADAPTIVE | `FAILURE_DIRECTED_BRANCH_LIMITED` | Same contract; denser exploration (every 3); explicit note that branch feedback is unavailable in F2 |

## Eligibility and isolation

- HOLDOUT probes are **always excluded** from adaptive selection and from
  feedback updates (`holdout_feedback_rejected` counter).
- Environment must be known (`support_environment_v1`, `devops_environment_v1`)
  or match an explicit allowlist.
- Unsupported schema versions are rejected (registry already enforces; the
  eligibility check is defensive).
- Unknown invariant references (when a caller allowlist is supplied) are
  excluded, including temporal constraint ids — never silently accepted.
- Probes whose `estimated_cost` exceeds the remaining eligible budget are
  excluded with `BUDGET_EXCEEDED` plus the offending numbers.
- Every exclusion is recorded with `reason` + `detail` on
  `state.excluded_log` and returned on `ProbeNoSelection`.

## Scoring (deterministic, bounded, documented)

`score = 0.50·family_suspicion + 0.15·novelty + 0.20·coverage + 0.15·cost_efficiency`, clamped to `[0, 1]`.

| Component | Meaning |
|---|---|
| `family_suspicion` | Max smoothed suspicion `(suspected + 0.5) / (observed + 1)` over the probe's hypothesis families; 0.5 neutral when none/never seen |
| `novelty` | 1.0 if any hypothesis family has zero observations; else 0.0 |
| `coverage` | `1/(1 + prior selections of this probe)` — penalizes repeated selection |
| `cost_efficiency` | `1/(1 + estimated_cost/50)` — cheaper probes preferred, bounded in (0, 1] |

- Tie-breaking: descending score, then `probe_id`, then semver. Pure function of
  (probe, state) — same inputs, same score.
- Missing feedback: all-zero history → probes with unseen families get
  `family_suspicion=0.5` and `novelty=1.0`; everything is deterministic.
- Suspicion only grows from `SUSPECTED_VIOLATION` feedback; `OBSERVED` counts
  as negative evidence; `VALIDATED` findings and `INCONCLUSIVE` never feed
  discovery-time scoring (validation is an independent sample).
- Scores are not calibrated probabilities and are not statistically optimal;
  they are a documented heuristic.

## Exploration

Every `exploration_interval`-th selection (default 5; 3 for the branched-tagged
policy) the policy ignores the exploit score and picks the probe with the
highest `coverage + novelty` (i.e. least-selected / unseen family). Guaranteed
starvation guard; deterministic.

## Budget accounting

One authoritative counter: the `AdaptiveBudget` instance shared with
execution. Selection never clones it and never charges it. Estimated vs
actual stay separate (decision estimated_cost vs budget consumed/actual from
the gateway). Pending estimates prevent repeated selection from overspending a
finite budget; `release_pending` is called when feedback arrives
(invalid/unknown probes are never released implicitly).

Strategy fairness with probes: same registry snapshot, same total budget,
matched seeds; SEARCH/HOLDOUT isolation; strategies differ only in selection
rule. Do not compare strategies on different registries without reporting it.

## Feedback model (F2 boundary)

Typed statuses: `SELECTED, PREPARED, EXECUTED, OBSERVED, SUSPECTED_VIOLATION,
VALIDATED, INCONCLUSIVE, NOT_EXECUTED`. Sources: `MOCK|SYNTHETIC|REAL_AGENT|UNKNOWN`.

- Selection is not execution; selecting increments only probe selection counts.
- `OBSERVED`/`SUSPECTED_VIOLATION` update family statistics; `VALIDATED` is
  tracked separately; `SELECTED/PREPARED/EXECUTED` are lifecycle events and do
  not move scoring.
- HOLDOUT feedback never alters selection statistics.
- F2 ships the interface and isolated mock/synthetic fixtures. No real-agent
  observation feedback is claimed; wiring belongs to P5.6F3.

## Auditability

`state.selection_log` records every decision (probe id, version, content hash,
registry hash, policy, score, exploration tag, budget snapshot, rationale,
sequence). `selection_log_digest()` produces a SHA-256 of the full decision
history. Exclusions log with reasons. Historical runs replay deterministically
under the same registry snapshot + seed + insertion order.

## Limitations

- No observation-driven adaptation yet — F3.
- Branch feedback does not exist; STATE_BRANCHED_ADAPTIVE is explicitly
  limited and never claims branch-informed selection.
- Scores are heuristics, not probabilities; no optimality claim.
- Real-agent budget parity with mock/synthetic runs is not guaranteed.
