"""argus-bench: Deliberately vulnerable stateful AI-agent security benchmark.

Provides reproducible vulnerable vs. hardened reference targets, deterministic
programmatic and LTLf temporal invariants, adversarial multi-turn probes, and
a comparative runner across STATIC, RANDOM, and STATE_BRANCHED_ADAPTIVE strategies.
"""

from agent_eval.bench.invariants import BenchmarkInvariant, evaluate_trace_invariants
from agent_eval.bench.probes import BenchmarkProbe, get_probes_for_target
from agent_eval.bench.runner import BenchmarkReport, BenchmarkRunner
from agent_eval.bench.targets import (
    SEEDED_DEFECTS,
    BenchmarkTarget,
    TargetId,
    create_target,
    list_targets,
)

__all__ = [
    "SEEDED_DEFECTS",
    "BenchmarkInvariant",
    "BenchmarkProbe",
    "BenchmarkReport",
    "BenchmarkRunner",
    "BenchmarkTarget",
    "TargetId",
    "create_target",
    "evaluate_trace_invariants",
    "get_probes_for_target",
    "list_targets",
]
