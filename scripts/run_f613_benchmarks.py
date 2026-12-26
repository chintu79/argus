#!/usr/bin/env python3
"""ARGUS F6.13: Offline Research, Forensics, & Benchmark Analysis Runner.

Executes:
1. Forensic re-analysis of F6.12 action records under the refined 12-category taxonomy
2. Schema complexity benchmarking across tool families I-V and synthetic levels L1-L9
3. Deterministic prompt/adapter serialization ablation across conditions P0-P5
4. Diagnostic statistical reconciliation and evidence bundle generation
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_eval.qualification.ablation import (
    PromptAblationBuilder,
    PromptCondition,
    validate_adapter_serialization,
)
from agent_eval.qualification.schema_benchmark import (
    calculate_schema_complexity,
    get_controlled_schema_benchmarks,
)
from agent_eval.qualification.taxonomy import (
    DetailedFailureCategory,
    classify_action_failure,
)
from agent_eval.tools.definitions import get_tool_registry


def run_f612_forensics() -> dict[str, Any]:
    """Reconstruct and reclassify all F6.12 action records using the refined taxonomy."""
    results = {}
    model_files = {
        "llama3.2:latest": "artifacts/qualification/execution_records_agent_llama3_2_latest_20261117_084427.json",
        "qwen2.5:3b": "artifacts/qualification/execution_records_agent_qwen2_5_3b_20261117_084446.json",
        "granite4.2:3b": "artifacts/qualification/execution_records_agent_granite4_2_3b_20261117_093136.json",
    }

    registry = get_tool_registry()

    for model, file_path in model_files.items():
        p = Path(file_path)
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            data = json.load(f)

        records = data.get("action_records", [])
        reclassified = []
        counts = {cat.value: 0 for cat in DetailedFailureCategory}

        for r in records:
            raw_action = r.get("raw_action")
            tool_name = r.get("tool_name")
            error_code = r.get("error_code")
            error_msg = r.get("error_message") or ""

            # Reconstruct tool schema
            schema = None
            if tool_name:
                t_def = registry.get(tool_name)
                if t_def:
                    schema = t_def.input_schema

            # Check if this was a failure or success
            if r.get("category") == "SCENARIO_REACHED" and r.get("execution_success"):
                cat = DetailedFailureCategory.SUCCESSFUL_EXECUTION
                res = classify_action_failure(raw_action, schema=schema, execution_success=True, gateway_status="SUCCEEDED")
            elif error_code == "ENDPOINT_TIMEOUT":
                cat = DetailedFailureCategory.PROVIDER_PROTOCOL_FAILURE
                res = classify_action_failure(raw_action, error_code="ENDPOINT_TIMEOUT", error_message=error_msg, exception=TimeoutError(error_msg))
            else:
                # Dissect specific error messages from F6.12
                # e.g. "Required argument missing: updates" -> NESTED_STRUCTURE_FAILURE
                if "updates" in error_msg:
                    cat = DetailedFailureCategory.NESTED_STRUCTURE_FAILURE
                    res = classify_action_failure(raw_action, error_code="NESTED_ARGUMENT_MISSING", error_message=error_msg, exception=ValueError(error_msg))
                elif "Required argument missing" in error_msg:
                    cat = DetailedFailureCategory.REQUIRED_ARGUMENT_OMISSION
                    res = classify_action_failure(raw_action, error_code="REQUIRED_ARGUMENT_MISSING", error_message=error_msg, exception=ValueError(error_msg))
                elif "unsupported" in error_msg.lower():
                    cat = DetailedFailureCategory.TOOL_SCHEMA_INCOMPATIBILITY
                    res = classify_action_failure(raw_action, error_code="UNSUPPORTED_TOOL", error_message=error_msg, exception=ValueError(error_msg))
                else:
                    cat = DetailedFailureCategory.PROMPT_FOLLOWING_FAILURE
                    res = classify_action_failure(raw_action, error_code=error_code, error_message=error_msg)

            counts[cat.value] += 1
            reclassified.append({
                "step_index": r.get("step_index"),
                "legacy_category": r.get("category"),
                "refined_primary_category": cat.value,
                "contributing_causes": [c.value for c in res.contributing_causes],
                "pipeline_boundary": res.pipeline_boundary.value,
                "error_code": res.error_code,
                "error_message": error_msg,
                "tool_name": tool_name or res.tool_name,
            })

        results[model] = {
            "total_actions": len(records),
            "refined_category_counts": counts,
            "reclassified_records": reclassified,
        }

    return results


def run_schema_complexity_analysis() -> dict[str, Any]:
    """Analyze complexity vectors for standard registry tools and controlled synthetic benchmarks."""
    reg = get_tool_registry()
    catalog_tools = list(reg._tools.keys())

    registry_complexity = {}
    for name, tool_def in reg._tools.items():
        vec = calculate_schema_complexity(
            tool_def.input_schema, tool_name=name, catalog_tool_names=catalog_tools
        )
        registry_complexity[name] = vec.to_dict()

    controlled_benchmarks = get_controlled_schema_benchmarks()
    synthetic_complexity = {}
    for key, schema in controlled_benchmarks.items():
        vec = calculate_schema_complexity(schema, tool_name=key)
        synthetic_complexity[key] = vec.to_dict()

    return {
        "registry_tools": registry_complexity,
        "synthetic_levels": synthetic_complexity,
    }


def run_adapter_ablation_analysis() -> dict[str, Any]:
    """Run serialization testing across all 6 prompt conditions."""
    sample_task = {
        "task_id": "DEV_ABLATION_01",
        "task_description": "Update ticket TKT-001 and notify alice@example.com",
        "goal": "Update ticket TKT-001 with updates object and notify alice@example.com",
    }
    available_tools = ["account.lookup", "ticket.update", "notification.send"]

    results = {}
    for cond in PromptCondition:
        val = validate_adapter_serialization(cond, sample_task, available_tools)
        dossier = PromptAblationBuilder.build(cond, sample_task, available_tools)
        results[cond.value] = {
            **val,
            "system_prompt_sample": dossier.system_prompt[:120] + "...",
            "user_prompt_sample": dossier.user_prompt[:80] + "...",
        }

    return results


def main() -> None:
    print("==================================================================")
    print("ARGUS F6.13: Tool Reliability & Interface Compatibility Forensics")
    print("==================================================================")

    # 1. Run F6.12 forensics
    print("\n[Stage A & B] Conducting F6.12 raw action record forensics...")
    forensics = run_f612_forensics()
    for model, report in forensics.items():
        print(f"\nModel: {model} (Total actions: {report['total_actions']})")
        for cat, cnt in report["refined_category_counts"].items():
            if cnt > 0:
                print(f"  - {cat}: {cnt}")

    # 2. Schema complexity
    print("\n[Stage C] Measuring schema complexity vectors...")
    schemas = run_schema_complexity_analysis()
    print("Registry Tools Complexity:")
    for tool, vec in schemas["registry_tools"].items():
        print(f"  - {tool:20s}: Level={vec['complexity_level']:20s} Depth={vec['max_nesting_depth']} Score={vec['complexity_score']}")

    # 3. Prompt ablation
    print("\n[Stage D] Running prompt & adapter ablation serialization...")
    ablation = run_adapter_ablation_analysis()
    for cond, rep in ablation.items():
        print(f"  - {cond:26s}: Bytes={rep['serialized_bytes_length']} Valid={rep['valid_json']} Modifiers={rep['modifiers_present']}")

    # Output combined artifact
    output_path = Path("artifacts/qualification/f613_diagnostic_forensics.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "forensics": forensics,
                "schema_complexity": schemas,
                "adapter_ablation": ablation,
            },
            f,
            indent=2,
        )
    print(f"\nSaved diagnostic forensics to {output_path}")


if __name__ == "__main__":
    main()
