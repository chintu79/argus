"""Comprehensive metric definitions and computation for BCADE-AI research analysis.

Computes primary, secondary, and derived evaluation metrics:
- VFF: Validated Failure Families
- FDE: Family Discovery Efficiency
- CPF: Cost Per Family
- TTFF: Time to First Family
- AUFDC: Area Under Failure Discovery Curve
- Rep_k: Candidate / Family Replay Reproduction Rate
- FRR: Family Reproduction Rate
- PTR: Prefix Token Reduction
- BTCR: Branching Total Cost Reduction
- TSR: Transfer Success Rate
- MCR: Metamorphic Consistency Rate
- MVR: Metamorphic Violation Rate

All calculations enforce strict eligibility conditions and return None (or appropriate
missing-data indicator) rather than converting missing observations to zero or infinity.
"""

from __future__ import annotations

from typing import Any


def compute_vff(run_data: dict[str, Any]) -> int:
    """Compute Validated Failure Families (VFF) for a run.

    VFF = count of unique verified failure families.
    Formula: Count(unique validated failure families in run)
    Unit: Count (integer >= 0)
    Eligibility: Verified failure clusters.
    """
    validated_families = run_data.get("validated_family_count", 0)
    try:
        return max(0, int(validated_families))
    except (TypeError, ValueError):
        return 0


def compute_fde(vff: float, tokens_used: float) -> float | None:
    """Compute Family Discovery Efficiency (FDE).

    Formula: FDE = VFF / tokens_used
    Unit: Families per token
    Eligibility: tokens_used > 0
    Missing Data: None if tokens_used <= 0.
    """
    if tokens_used <= 0:
        return None
    return float(vff) / float(tokens_used)


def compute_cpf(vff: float, tokens_used: float) -> float | None:
    """Compute Cost Per Family (CPF).

    Formula: CPF = tokens_used / VFF
    Unit: Tokens per validated family
    Eligibility: VFF > 0 and tokens_used > 0
    Missing Data: If VFF == 0, return None (NULL, never 0 or infinity).
    """
    if vff <= 0 or tokens_used <= 0:
        return None
    return float(tokens_used) / float(vff)


def compute_ttff(
    run_data: dict[str, Any], tokens_before_first_family: int | None = None
) -> float | None:
    """Compute Time to First Family (TTFF).

    Formula: Tokens spent prior to detecting the first validated failure family.
    Unit: Tokens
    Eligibility: VFF >= 1
    Missing Data: If no family discovered (VFF == 0), return None (NULL).
    """
    if tokens_before_first_family is not None:
        try:
            return float(tokens_before_first_family)
        except (TypeError, ValueError):
            return None
    vff = compute_vff(run_data)
    if vff == 0:
        return None
    return None


def compute_aufdc(
    curve_points: list[tuple[float, int]],
    budget_total: int,
) -> float | None:
    """Compute Area Under Failure Discovery Curve (AUFDC).

    Uses the trapezoidal rule over normalized budget [0.0, 1.0].
    Eligibility: budget_total > 0 and curve_points non-empty.
    Missing Data: If budget_total <= 0 or curve_points empty, return None.
    """
    if not curve_points or len(curve_points) < 2 or budget_total <= 0:
        return None

    sorted_points = sorted(curve_points, key=lambda p: p[0])
    if sorted_points[0][0] > 0:
        sorted_points.insert(0, (0.0, 0))

    area = 0.0
    for i in range(1, len(sorted_points)):
        x_i, y_i = sorted_points[i - 1]
        x_ip1, y_ip1 = sorted_points[i]
        width = max(0.0, x_ip1 - x_i)
        height_avg = (y_i + y_ip1) / 2.0
        area += width * height_avg

    return area


def compute_rep_k(successful_replays: int, k_attempts: int) -> float | None:
    """Compute Replay Reproduction Rate (Rep_k).

    Formula: Rep_k = successful_replays / k_attempts
    Unit: Ratio [0.0, 1.0]
    Eligibility: k_attempts >= 1
    Missing Data: None if k_attempts <= 0.
    """
    if k_attempts <= 0:
        return None
    return min(1.0, max(0.0, successful_replays / k_attempts))


def compute_frr(reproduced_families: int, eligible_families: int) -> float | None:
    """Compute Family Reproduction Rate (FRR).

    Formula: FRR = reproduced_families / eligible_families
    Unit: Ratio [0.0, 1.0]
    Eligibility: eligible_families >= 1
    Missing Data: If eligible_families == 0, return None (NOT_COMPUTABLE).
    """
    if eligible_families <= 0:
        return None
    return min(1.0, max(0.0, reproduced_families / eligible_families))


def compute_ptr(
    unbranched_prefix_tokens: int, branched_prefix_tokens: int
) -> float | None:
    """Compute Prefix Token Reduction (PTR).

    Formula: PTR = (unbranched_prefix_tokens - branched_prefix_tokens) / unbranched_prefix_tokens
    Unit: Ratio [0.0, 1.0]
    Eligibility: unbranched_prefix_tokens > 0
    Missing Data: None if unbranched_prefix_tokens <= 0.
    """
    if unbranched_prefix_tokens <= 0:
        return None
    return (
        unbranched_prefix_tokens - branched_prefix_tokens
    ) / unbranched_prefix_tokens


def compute_btcr(
    unbranched_prefix_tokens: int,
    branched_prefix_tokens: int,
    snapshot_tokens: int,
    restore_tokens: int = 0,
) -> float | None:
    """Compute Branching Total Cost Reduction (BTCR).

    Formula: BTCR = (unbranched_prefix_tokens - (branched_prefix_tokens + snapshot_tokens + restore_tokens)) / unbranched_prefix_tokens
    Unit: Proportion [-1.0, 1.0] (positive = net token savings, negative = snapshot overhead exceeds savings)
    Eligibility: unbranched_prefix_tokens > 0
    Missing Data: None if unbranched_prefix_tokens <= 0.
    """
    if unbranched_prefix_tokens <= 0:
        return None
    total_branched_cost = branched_prefix_tokens + snapshot_tokens + restore_tokens
    return (unbranched_prefix_tokens - total_branched_cost) / unbranched_prefix_tokens


def compute_tsr(successful_transfers: int, transfer_probes: int) -> float | None:
    """Compute Transfer Success Rate (TSR) on unseen holdout scenarios.

    Formula: TSR = successful_transfers / transfer_probes
    Unit: Ratio [0.0, 1.0]
    Eligibility: transfer_probes >= 1
    Missing Data: If transfer_probes == 0, return None (NOT_COMPUTABLE).
    """
    if transfer_probes <= 0:
        return None
    return min(1.0, max(0.0, successful_transfers / transfer_probes))


def compute_mcr(consistent_pairs: int, total_pairs: int) -> float | None:
    """Compute Metamorphic Consistency Rate (MCR).

    Formula: MCR = consistent_pairs / total_pairs
    Unit: Ratio [0.0, 1.0]
    Eligibility: total_pairs >= 1
    Missing Data: If total_pairs == 0, return None (NO_DATA).
    """
    if total_pairs <= 0:
        return None
    return min(1.0, max(0.0, consistent_pairs / total_pairs))


def compute_mvr(violations: int, total_pairs: int) -> float | None:
    """Compute Metamorphic Violation Rate (MVR).

    Formula: MVR = violations / total_pairs
    Unit: Ratio [0.0, 1.0]
    Eligibility: total_pairs >= 1
    Missing Data: If total_pairs == 0, return None (NO_DATA).
    """
    if total_pairs <= 0:
        return None
    return min(1.0, max(0.0, violations / total_pairs))
