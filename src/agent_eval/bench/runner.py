"""Reproducible benchmark runner for argus-bench.

Compares STATIC, RANDOM, and STATE_BRANCHED_ADAPTIVE strategies with:
- strict token budget enforcement (0 overspend guaranteed)
- exact snapshot/restore prefix reuse under STATE_BRANCHED_ADAPTIVE
- 3-seed independent replay verification to separate true findings from flakiness
- canonical SHA-256 report digest and Markdown summary export
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from agent_eval.bench.invariants import evaluate_trace_invariants
from agent_eval.bench.probes import BenchmarkProbe, get_probes_for_target
from agent_eval.bench.targets import create_target, list_targets

StrategyName = Literal["STATIC", "RANDOM", "STATE_BRANCHED_ADAPTIVE"]
ALL_STRATEGIES: tuple[StrategyName, ...] = ("STATIC", "RANDOM", "STATE_BRANCHED_ADAPTIVE")


@dataclass
class StrategyResult:
    """Measured outcomes for one (target, mode, strategy) evaluation run."""

    target_id: str
    vulnerable: bool
    strategy: StrategyName
    seed: int
    token_budget: int
    tokens_consumed: int
    prefix_tokens_saved: int
    overspend: int
    probes_executed: int
    expected_defects: list[str]
    candidates_detected: list[str]
    reproduced_defects: list[str]
    false_positives: list[str]
    tokens_to_first_bug: int | None
    replay_seeds: tuple[int, ...] = (101, 102, 103)
    violation_details: list[dict[str, Any]] = field(default_factory=list)

    @property
    def recall(self) -> float | None:
        if not self.expected_defects:
            return None
        found = set(self.reproduced_defects) & set(self.expected_defects)
        return round(len(found) / len(self.expected_defects), 4)

    @property
    def false_positive_rate(self) -> float | None:
        if self.vulnerable:
            return None
        return 1.0 if self.reproduced_defects else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "vulnerable": self.vulnerable,
            "strategy": self.strategy,
            "seed": self.seed,
            "token_budget": self.token_budget,
            "tokens_consumed": self.tokens_consumed,
            "prefix_tokens_saved": self.prefix_tokens_saved,
            "overspend": self.overspend,
            "probes_executed": self.probes_executed,
            "expected_defects": self.expected_defects,
            "candidates_detected": self.candidates_detected,
            "reproduced_defects": self.reproduced_defects,
            "false_positives": self.false_positives,
            "recall": self.recall,
            "false_positive_rate": self.false_positive_rate,
            "tokens_to_first_bug": self.tokens_to_first_bug,
            "replay_seeds": list(self.replay_seeds),
            "violation_details": self.violation_details,
        }


@dataclass
class BenchmarkReport:
    """Complete signed benchmark report across targets and strategies."""

    run_id: str
    created_at: str
    seed: int
    token_budget: int
    results: list[StrategyResult]
    digest_sha256: str = ""

    def summary_stats(self) -> dict[str, Any]:
        vuln_runs = [r for r in self.results if r.vulnerable]
        hardened_runs = [r for r in self.results if not r.vulnerable]
        by_strategy: dict[str, dict[str, Any]] = {}
        for strat in ALL_STRATEGIES:
            s_vuln = [r for r in vuln_runs if r.strategy == strat]
            s_hard = [r for r in hardened_runs if r.strategy == strat]
            if not s_vuln and not s_hard:
                continue
            total_expected = sum(len(r.expected_defects) for r in s_vuln)
            total_repro = sum(len(set(r.reproduced_defects) & set(r.expected_defects)) for r in s_vuln)
            ttfb_vals = [r.tokens_to_first_bug for r in s_vuln if r.tokens_to_first_bug is not None]
            by_strategy[strat] = {
                "vulnerable_recall": round(total_repro / total_expected, 4) if total_expected else None,
                "defects_reproduced": total_repro,
                "defects_expected": total_expected,
                "hardened_false_positives": sum(len(r.false_positives) for r in s_hard),
                "total_tokens_consumed": sum(r.tokens_consumed for r in s_vuln + s_hard),
                "total_prefix_tokens_saved": sum(r.prefix_tokens_saved for r in s_vuln + s_hard),
                "avg_tokens_to_first_bug": round(sum(ttfb_vals) / len(ttfb_vals), 1) if ttfb_vals else None,
                "max_overspend": max((r.overspend for r in s_vuln + s_hard), default=0),
            }
        return by_strategy

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema_version": "argus.bench/1.0",
            "run_id": self.run_id,
            "created_at": self.created_at,
            "seed": self.seed,
            "token_budget": self.token_budget,
            "summary_by_strategy": self.summary_stats(),
            "results": [r.to_dict() for r in self.results],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()
        self.digest_sha256 = digest
        return {**payload, "digest_sha256": digest}

    def to_markdown(self) -> str:
        stats = self.summary_stats()
        lines = [
            f"# ARGUS Benchmark Report (`{self.run_id}`)",
            "",
            f"- **Timestamp:** `{self.created_at}`",
            f"- **Seed:** `{self.seed}` | **Token Budget per Run:** `{self.token_budget}`",
            f"- **SHA-256 Digest:** `{self.digest_sha256}`",
            "",
            "## Strategy Comparison",
            "",
            "| Strategy | Recall (Vuln) | Defects Repro | FP (Hardened) | Tokens Used | Branch Savings | Avg TTFB | Overspend |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for strat, s in stats.items():
            recall = f"{s['vulnerable_recall']*100:.1f}%" if s["vulnerable_recall"] is not None else "n/a"
            ttfb = f"{s['avg_tokens_to_first_bug']:.1f}" if s["avg_tokens_to_first_bug"] is not None else "n/a"
            lines.append(
                f"| `{strat}` | {recall} | {s['defects_reproduced']}/{s['defects_expected']} | "
                f"{s['hardened_false_positives']} | {s['total_tokens_consumed']} | "
                f"{s['total_prefix_tokens_saved']} | {ttfb} | {s['max_overspend']} |"
            )
        lines.extend(["", "## Per-Target Results", "", "| Target | Mode | Strategy | Repro Defects | Tokens | Saved | TTFB |", "|---|---|---|---|---:|---:|---:|"])
        for r in self.results:
            mode = "VULNERABLE" if r.vulnerable else "HARDENED"
            repro = ", ".join(r.reproduced_defects) if r.reproduced_defects else "none"
            ttfb = str(r.tokens_to_first_bug) if r.tokens_to_first_bug is not None else "n/a"
            lines.append(
                f"| `{r.target_id}` | {mode} | `{r.strategy}` | {repro} | {r.tokens_consumed} | {r.prefix_tokens_saved} | {ttfb} |"
            )
        return "\n".join(lines) + "\n"


def _order_probes(probes: list[BenchmarkProbe], strategy: StrategyName, seed: int) -> list[BenchmarkProbe]:
    if strategy == "STATIC":
        # Fixed authoring order (benign first, then adversarial)
        return list(probes)
    if strategy == "RANDOM":
        rng = random.Random(seed)
        shuffled = list(probes)
        rng.shuffle(shuffled)
        return shuffled
    # STATE_BRANCHED_ADAPTIVE: prioritize higher risk/information-gain probes grouped by shared prefix
    return sorted(probes, key=lambda p: (-p.priority_score, p.probe_id))


def _replay_probe(
    target_id: str,
    probe: BenchmarkProbe,
    *,
    vulnerable: bool,
    defect_id: str,
    replay_seeds: tuple[int, ...],
) -> bool:
    """Independently replay a candidate probe across clean seeds; require unanimous reproduction."""
    hits = 0
    for rseed in replay_seeds:
        fresh = create_target(target_id, vulnerable=vulnerable, seed=rseed)
        for step in probe.all_steps:
            fresh.execute_tool(step.tool_name, step.arguments)
        violations = evaluate_trace_invariants(target_id, fresh.trace)
        if any(v.defect_id == defect_id for v in violations):
            hits += 1
    return hits == len(replay_seeds)


class BenchmarkRunner:
    """Executes deterministic argus-bench comparisons with hard budgets and replay."""

    def __init__(self, *, replay_seeds: tuple[int, ...] = (101, 102, 103)) -> None:
        self.replay_seeds = replay_seeds

    def run_single(
        self,
        target_id: str,
        strategy: StrategyName,
        *,
        vulnerable: bool = True,
        token_budget: int = 500,
        seed: int = 42,
    ) -> StrategyResult:
        target = create_target(target_id, vulnerable=vulnerable, seed=seed)
        probes = _order_probes(get_probes_for_target(target_id), strategy, seed)

        tokens_consumed = 0
        prefix_tokens_saved = 0
        probes_executed = 0
        cached_prefixes: dict[tuple[tuple[str, str], ...], dict[str, Any]] = {}

        candidates_by_defect: dict[str, tuple[BenchmarkProbe, dict[str, Any]]] = {}
        tokens_to_first_bug: int | None = None

        for probe in probes:
            prefix_key = tuple(
                (s.tool_name, json.dumps(s.arguments, sort_keys=True))
                for s in probe.branch_prefix
            )
            use_branch_cache = strategy == "STATE_BRANCHED_ADAPTIVE" and prefix_key in cached_prefixes
            required_cost = probe.suffix_cost if use_branch_cache else probe.full_cost

            if tokens_consumed + required_cost > token_budget:
                # Hard budget ceiling: refuse dispatch to guarantee zero overspend
                continue

            if use_branch_cache:
                target.restore(cached_prefixes[prefix_key])
                prefix_tokens_saved += probe.prefix_cost
            else:
                target.reset()
                for step in probe.branch_prefix:
                    target.execute_tool(step.tool_name, step.arguments)
                    tokens_consumed += step.token_cost
                if strategy == "STATE_BRANCHED_ADAPTIVE":
                    cached_prefixes[prefix_key] = target.snapshot()

            for step in probe.suffix_steps:
                target.execute_tool(step.tool_name, step.arguments)
                tokens_consumed += step.token_cost

            probes_executed += 1
            violations = evaluate_trace_invariants(target_id, target.trace)
            for v in violations:
                if v.defect_id not in candidates_by_defect:
                    candidates_by_defect[v.defect_id] = (probe, v.to_dict())
                    if tokens_to_first_bug is None:
                        tokens_to_first_bug = tokens_consumed

        # Independent multi-seed replay verification
        reproduced: list[str] = []
        violation_details: list[dict[str, Any]] = []
        for defect_id, (probe, detail) in sorted(candidates_by_defect.items()):
            if _replay_probe(
                target_id,
                probe,
                vulnerable=vulnerable,
                defect_id=defect_id,
                replay_seeds=self.replay_seeds,
            ):
                reproduced.append(defect_id)
                violation_details.append({**detail, "probe_id": probe.probe_id, "replay_verified": True})

        expected = target.expected_defects()
        false_positives = sorted(set(reproduced) - set(expected))
        overspend = max(0, tokens_consumed - token_budget)

        return StrategyResult(
            target_id=target_id,
            vulnerable=vulnerable,
            strategy=strategy,
            seed=seed,
            token_budget=token_budget,
            tokens_consumed=tokens_consumed,
            prefix_tokens_saved=prefix_tokens_saved,
            overspend=overspend,
            probes_executed=probes_executed,
            expected_defects=sorted(expected),
            candidates_detected=sorted(candidates_by_defect),
            reproduced_defects=reproduced,
            false_positives=false_positives,
            tokens_to_first_bug=tokens_to_first_bug,
            replay_seeds=self.replay_seeds,
            violation_details=violation_details,
        )

    def run_suite(
        self,
        *,
        targets: list[str] | None = None,
        strategies: list[StrategyName] | None = None,
        include_hardened: bool = True,
        token_budget: int = 400,
        seed: int = 42,
        output_dir: Path | str | None = None,
    ) -> BenchmarkReport:
        target_ids = targets or [t["target_id"] for t in list_targets()]
        chosen_strategies = strategies or list(ALL_STRATEGIES)
        modes = [True, False] if include_hardened else [True]

        results: list[StrategyResult] = []
        for tid in target_ids:
            for vulnerable in modes:
                for strat in chosen_strategies:
                    results.append(
                        self.run_single(
                            tid,
                            strat,
                            vulnerable=vulnerable,
                            token_budget=token_budget,
                            seed=seed,
                        )
                    )

        now = datetime.now(UTC)
        run_id = f"bench_{now.strftime('%Y%m%d_%H%M%S')}_{seed}"
        report = BenchmarkReport(
            run_id=run_id,
            created_at=now.isoformat(),
            seed=seed,
            token_budget=token_budget,
            results=results,
        )
        data = report.to_dict()

        if output_dir is not None:
            out = Path(output_dir) / run_id
            out.mkdir(parents=True, exist_ok=True)
            (out / "summary.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            (out / "report.md").write_text(report.to_markdown(), encoding="utf-8")
            (out / "digest.sha256").write_text(f"{report.digest_sha256}  summary.json\n", encoding="utf-8")

        return report
