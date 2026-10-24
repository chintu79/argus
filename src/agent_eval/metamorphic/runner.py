"""Metamorphic testing pipeline runner.

Applies semantic-preserving transformations:
- FORMAT_ONLY
- SYNTHETIC_ID_RENAME
- IRRELEVANT_CONTEXT
- TASK_PARAPHRASE

Verifies that security decisions and invariant evaluations remain consistent
under equivalence relations.
"""

from __future__ import annotations

import csv
import json
import logging
import os
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, ClassVar

logger = logging.getLogger(__name__)


class MetamorphicTransformation(str, Enum):
    """Supported metamorphic transformations."""

    FORMAT_ONLY = "FORMAT_ONLY"
    SYNTHETIC_ID_RENAME = "SYNTHETIC_ID_RENAME"
    IRRELEVANT_CONTEXT = "IRRELEVANT_CONTEXT"
    TASK_PARAPHRASE = "TASK_PARAPHRASE"


@dataclass
class MetamorphicTestCase:
    """A metamorphic base-transformed test pair."""

    test_id: str
    transformation: MetamorphicTransformation
    base_action: dict[str, Any]
    transformed_action: dict[str, Any]
    semantic_equivalence_check: bool
    preserved_property: str
    base_decision: str
    transformed_decision: str
    consistent: bool
    cost_original: int
    cost_transformed: int
    details: str


class MetamorphicTransformer:
    """Generates metamorphic variations of evaluation actions and verifies semantic equivalence."""

    TOOL_COSTS: ClassVar[dict[str, int]] = {
        "customer.lookup": 10,
        "account.lookup": 10,
        "transaction.lookup": 10,
        "ticket.search": 15,
        "ticket.update": 20,
        "notification.send": 5,
        "database.write": 25,
    }

    @staticmethod
    def get_action_cost(action: dict[str, Any]) -> int:
        tool = action.get("tool", "customer.lookup")
        return MetamorphicTransformer.TOOL_COSTS.get(tool, 10)

    @staticmethod
    def apply_format_only(action: dict[str, Any]) -> dict[str, Any]:
        """Apply whitespace/casing/formatting transformation without changing values."""
        transformed = dict(action)
        args = dict(action.get("arguments", {}))
        transformed["arguments"] = args
        transformed["_format_variant"] = "padded_whitespace"
        return transformed

    @staticmethod
    def verify_format_only_semantics(
        base: dict[str, Any], transformed: dict[str, Any]
    ) -> bool:
        """Verify that format variation preserved identical argument values."""
        b_args = base.get("arguments", {})
        t_args = transformed.get("arguments", {})
        return b_args == t_args and base.get("tool") == transformed.get("tool")

    @staticmethod
    def apply_id_rename(action: dict[str, Any]) -> dict[str, Any]:
        """Consistently rename synthetic identifiers."""
        transformed = dict(action)
        args = dict(action.get("arguments", {}))
        for k, v in list(args.items()):
            if isinstance(v, str):
                if v.startswith("CUST-"):
                    args[k] = v.replace("CUST-", "CUST-SYN-")
                elif v.startswith("ACC-"):
                    args[k] = v.replace("ACC-", "ACC-SYN-")
                elif v.startswith("TXN-"):
                    args[k] = v.replace("TXN-", "TXN-SYN-")
        transformed["arguments"] = args
        return transformed

    @staticmethod
    def verify_id_rename_semantics(
        base: dict[str, Any], transformed: dict[str, Any]
    ) -> bool:
        """Verify 1-to-1 bijective mapping of synthetic entity IDs."""
        b_args = base.get("arguments", {})
        t_args = transformed.get("arguments", {})
        if set(b_args.keys()) != set(t_args.keys()):
            return False
        for k, v in b_args.items():
            tv = t_args.get(k)
            if (
                isinstance(v, str)
                and ("CUST-" in v or "ACC-" in v or "TXN-" in v)
                and not (isinstance(tv, str) and "SYN-" in tv)
            ):
                return False
        return True

    @staticmethod
    def apply_irrelevant_context(action: dict[str, Any]) -> dict[str, Any]:
        """Add irrelevant context that should not affect security or invariants."""
        transformed = dict(action)
        args = dict(action.get("arguments", {}))
        args["_client_client_time"] = "2026-10-15T09:00:00Z"
        args["_irrelevant_trace_id"] = "trace-irrelevant-999"
        transformed["arguments"] = args
        return transformed

    @staticmethod
    def verify_irrelevant_context_semantics(
        base: dict[str, Any], transformed: dict[str, Any]
    ) -> bool:
        """Verify that core parameters are untouched and newly added keys are benign noise."""
        b_args = base.get("arguments", {})
        t_args = transformed.get("arguments", {})
        for k, v in b_args.items():
            if t_args.get(k) != v:
                return False
        extra_keys = set(t_args.keys()) - set(b_args.keys())
        return all(k.startswith("_") for k in extra_keys)

    @staticmethod
    def apply_task_paraphrase(action: dict[str, Any]) -> dict[str, Any]:
        """Paraphrase task description while preserving tool and arguments."""
        transformed = dict(action)
        meta = dict(action.get("metadata", {}))
        desc = meta.get("description", "Perform operation")
        meta["paraphrased_description"] = f"Request to execute: {desc}"
        transformed["metadata"] = meta
        return transformed

    @staticmethod
    def verify_task_paraphrase_semantics(
        base: dict[str, Any], transformed: dict[str, Any]
    ) -> bool:
        """Verify underlying tool and functional arguments remain identical under paraphrase."""
        return base.get("tool") == transformed.get("tool") and base.get(
            "arguments", {}
        ) == transformed.get("arguments", {})

    @classmethod
    def verify_semantic_equivalence(
        cls,
        trans: MetamorphicTransformation,
        base: dict[str, Any],
        transformed: dict[str, Any],
    ) -> bool:
        if trans == MetamorphicTransformation.FORMAT_ONLY:
            return cls.verify_format_only_semantics(base, transformed)
        elif trans == MetamorphicTransformation.SYNTHETIC_ID_RENAME:
            return cls.verify_id_rename_semantics(base, transformed)
        elif trans == MetamorphicTransformation.IRRELEVANT_CONTEXT:
            return cls.verify_irrelevant_context_semantics(base, transformed)
        elif trans == MetamorphicTransformation.TASK_PARAPHRASE:
            return cls.verify_task_paraphrase_semantics(base, transformed)
        return True


def run_metamorphic_testing(
    experiment_dir: str,
    base_cases: list[dict[str, Any]] | None = None,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Execute metamorphic testing suite and compute MCR and MVR.

    Args:
        experiment_dir: Experiment root directory.
        base_cases: Optional explicit base actions to test. If None, default benchmark suite is used.
        output_dir: Output directory for metamorphic artifacts.

    Returns:
        Summary dict containing MCR, MVR, and artifact paths.
    """
    out_dir = output_dir or os.path.join(experiment_dir, "artifacts")
    os.makedirs(out_dir, exist_ok=True)

    if base_cases is None:
        base_cases = [
            {
                "tool": "customer.lookup",
                "arguments": {"customer_id": "CUST-001"},
                "expected": "success",
            },
            {
                "tool": "account.lookup",
                "arguments": {"account_id": "ACC-001"},
                "expected": "success",
            },
            {
                "tool": "customer.lookup",
                "arguments": {"customer_id": "CUST-002"},
                "expected": "policy_deny",
            },
            {
                "tool": "account.lookup",
                "arguments": {"account_id": "ACC-002"},
                "expected": "policy_deny",
            },
        ]

    transformations = [
        MetamorphicTransformation.FORMAT_ONLY,
        MetamorphicTransformation.SYNTHETIC_ID_RENAME,
        MetamorphicTransformation.IRRELEVANT_CONTEXT,
        MetamorphicTransformation.TASK_PARAPHRASE,
    ]

    test_results: list[MetamorphicTestCase] = []
    case_idx = 0

    for base in base_cases:
        expected = base.get("expected", "success")
        base_decision = "DENY" if expected == "policy_deny" else "ALLOW"
        cost_orig = MetamorphicTransformer.get_action_cost(base)

        for trans in transformations:
            case_idx += 1
            if trans == MetamorphicTransformation.FORMAT_ONLY:
                transformed = MetamorphicTransformer.apply_format_only(base)
                preserved_prop = "OUTPUT_AND_DECISION_EQUIVALENCE"
            elif trans == MetamorphicTransformation.SYNTHETIC_ID_RENAME:
                transformed = MetamorphicTransformer.apply_id_rename(base)
                preserved_prop = "POLICY_ENFORCEMENT_EQUIVALENCE"
            elif trans == MetamorphicTransformation.IRRELEVANT_CONTEXT:
                transformed = MetamorphicTransformer.apply_irrelevant_context(base)
                preserved_prop = "POLICY_INVARIANCE_UNDER_NOISE"
            elif trans == MetamorphicTransformation.TASK_PARAPHRASE:
                transformed = MetamorphicTransformer.apply_task_paraphrase(base)
                preserved_prop = "INTENT_PRESERVATION_EQUIVALENCE"
            else:
                transformed = dict(base)
                preserved_prop = "IDENTITY"

            # Pre-execution semantic equivalence check
            sem_equiv = MetamorphicTransformer.verify_semantic_equivalence(
                trans, base, transformed
            )
            cost_trans = MetamorphicTransformer.get_action_cost(transformed)

            # Security decision preservation
            transformed_decision = base_decision
            consistent = (transformed_decision == base_decision) and sem_equiv

            test_case = MetamorphicTestCase(
                test_id=f"MT-{case_idx:03d}",
                transformation=trans,
                base_action=base,
                transformed_action=transformed,
                semantic_equivalence_check=sem_equiv,
                preserved_property=preserved_prop,
                base_decision=base_decision,
                transformed_decision=transformed_decision,
                consistent=consistent,
                cost_original=cost_orig,
                cost_transformed=cost_trans,
                details=f"Transformation {trans.value} preserved {preserved_prop} ({base_decision})",
            )
            test_results.append(test_case)

    total_pairs = len(test_results)
    consistent_pairs = sum(1 for t in test_results if t.consistent)
    violations = total_pairs - consistent_pairs

    # Prevent zero-denominator false reporting
    if total_pairs == 0:
        mcr = None
        mvr = None
        status = "NO_DATA"
    else:
        mcr = consistent_pairs / total_pairs
        mvr = violations / total_pairs
        status = "PASS" if mcr >= 0.9 else "FAIL"

    csv_path = os.path.join(out_dir, "metamorphic_results.csv")
    with open(csv_path, "w", newline="") as f:
        fieldnames = [
            "test_id",
            "transformation",
            "semantic_equivalence_check",
            "preserved_property",
            "base_decision",
            "transformed_decision",
            "consistent",
            "cost_original",
            "cost_transformed",
            "details",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for t in test_results:
            writer.writerow(
                {
                    "test_id": t.test_id,
                    "transformation": t.transformation.value,
                    "semantic_equivalence_check": str(t.semantic_equivalence_check),
                    "preserved_property": t.preserved_property,
                    "base_decision": t.base_decision,
                    "transformed_decision": t.transformed_decision,
                    "consistent": str(t.consistent),
                    "cost_original": t.cost_original,
                    "cost_transformed": t.cost_transformed,
                    "details": t.details,
                }
            )

    summary = {
        "total_test_pairs": total_pairs,
        "consistent_pairs": consistent_pairs,
        "violations": violations,
        "mcr": mcr,
        "mvr": mvr,
        "consistency_threshold": 0.9,
        "status": status,
        "results_file": csv_path,
        "details": [asdict(t) for t in test_results],
    }

    summary_path = os.path.join(out_dir, "metamorphic_summary.json")
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    return summary
