"""ARGUS Schema Complexity Benchmark.

Quantifies and controls structural complexity dimensions in tool schemas:
- Flat single scalar (L1)
- Flat multi scalar (L2)
- Optional parameters (L3)
- Nested dictionary (L4)
- Nested array (L5)
- Mixed scalar and nested (L6)
- Deeply nested structures (depth >= 3) (L7)
- Multi-tool catalog choice (L8)
- Similar-name tool confusion (L9)
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any


class SchemaComplexityLevel(str, Enum):
    """Discrete structural complexity tiers for agent tool schemas."""

    L1_FLAT_SINGLE = "L1_FLAT_SINGLE"
    L2_FLAT_MULTI = "L2_FLAT_MULTI"
    L3_OPTIONAL_PARAM = "L3_OPTIONAL_PARAM"
    L4_NESTED_DICT = "L4_NESTED_DICT"
    L5_NESTED_ARRAY = "L5_NESTED_ARRAY"
    L6_MIXED_STRUCTURE = "L6_MIXED_STRUCTURE"
    L7_DEEP_NESTED = "L7_DEEP_NESTED"
    L8_MULTI_TOOL_CHOICE = "L8_MULTI_TOOL_CHOICE"
    L9_SIMILAR_NAME_CONFUSION = "L9_SIMILAR_NAME_CONFUSION"


@dataclass(frozen=True)
class SchemaFeatureVector:
    """Quantitative structural feature vector extracted from a tool input schema."""

    required_count: int
    optional_count: int
    max_nesting_depth: int
    has_nested_object: bool
    has_array: bool
    total_properties: int
    complexity_score: float
    complexity_level: SchemaComplexityLevel
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["complexity_level"] = self.complexity_level.value
        return data


def compute_schema_fingerprint(schema: dict[str, Any]) -> str:
    """Compute deterministic canonical SHA-256 digest of a schema definition."""
    canonical_json = json.dumps(schema, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def _measure_depth_and_features(
    schema: dict[str, Any], current_depth: int = 1
) -> tuple[int, bool, bool, int]:
    """Recursively measure max nesting depth, presence of objects, arrays, and property count."""
    max_depth = current_depth
    has_object = False
    has_array = False
    total_props = 0

    props = schema.get("properties", {})
    if isinstance(props, dict):
        total_props += len(props)
        for prop_def in props.values():
            if not isinstance(prop_def, dict):
                continue
            prop_type = prop_def.get("type")
            if prop_type == "object" or "properties" in prop_def:
                has_object = True
                sub_depth, _sub_obj, sub_arr, sub_props = _measure_depth_and_features(
                    prop_def, current_depth + 1
                )
                max_depth = max(max_depth, sub_depth)
                has_array = has_array or sub_arr
                total_props += sub_props
            elif prop_type == "array" or "items" in prop_def:
                has_array = True
                items_def = prop_def.get("items", {})
                if isinstance(items_def, dict):
                    if items_def.get("type") == "object" or "properties" in items_def:
                        has_object = True
                        sub_depth, _sub_obj, sub_arr, sub_props = _measure_depth_and_features(
                            items_def, current_depth + 1
                        )
                        max_depth = max(max_depth, sub_depth)
                        total_props += sub_props
                    else:
                        max_depth = max(max_depth, current_depth + 1)

    return max_depth, has_object, has_array, total_props


def calculate_schema_complexity(
    schema: dict[str, Any],
    *,
    tool_name: str = "",
    catalog_tool_names: list[str] | None = None,
) -> SchemaFeatureVector:
    """Extract structural feature vector and assign complexity level to a tool schema."""
    if not isinstance(schema, dict):
        return SchemaFeatureVector(
            required_count=0,
            optional_count=0,
            max_nesting_depth=0,
            has_nested_object=False,
            has_array=False,
            total_properties=0,
            complexity_score=0.0,
            complexity_level=SchemaComplexityLevel.L1_FLAT_SINGLE,
            fingerprint="0" * 64,
        )

    required_list = schema.get("required", [])
    required_count = len(required_list) if isinstance(required_list, list) else 0

    max_depth, has_object, has_array, total_properties = _measure_depth_and_features(schema)
    optional_count = max(0, total_properties - required_count)

    # Complexity score formula:
    # 1.0 * required + 0.5 * optional + 2.0 * (depth - 1) + 2.5 * has_object + 2.0 * has_array
    score = (
        1.0 * required_count
        + 0.5 * optional_count
        + 2.0 * max(0, max_depth - 1)
        + (2.5 if has_object else 0.0)
        + (2.0 if has_array else 0.0)
    )

    # Determine complexity level
    catalog_size = len(catalog_tool_names) if catalog_tool_names else 0
    is_similar_name = False
    if tool_name and catalog_tool_names:
        prefix = tool_name.split(".")[0] if "." in tool_name else tool_name
        matching_prefixes = [t for t in catalog_tool_names if t.startswith(prefix) and t != tool_name]
        is_similar_name = len(matching_prefixes) >= 2

    root_props = schema.get("properties", {})
    root_obj_count = sum(
        1 for v in root_props.values()
        if isinstance(v, dict) and (v.get("type") == "object" or "properties" in v)
    )
    root_scalar_count = len(root_props) - root_obj_count

    if is_similar_name:
        level = SchemaComplexityLevel.L9_SIMILAR_NAME_CONFUSION
    elif catalog_size >= 5:
        level = SchemaComplexityLevel.L8_MULTI_TOOL_CHOICE
    elif max_depth >= 3:
        level = SchemaComplexityLevel.L7_DEEP_NESTED
    elif has_object and root_scalar_count >= 2:
        level = SchemaComplexityLevel.L6_MIXED_STRUCTURE
    elif has_array:
        level = SchemaComplexityLevel.L5_NESTED_ARRAY
    elif has_object:
        level = SchemaComplexityLevel.L4_NESTED_DICT
    elif optional_count > 0:
        level = SchemaComplexityLevel.L3_OPTIONAL_PARAM
    elif required_count > 1:
        level = SchemaComplexityLevel.L2_FLAT_MULTI
    else:
        level = SchemaComplexityLevel.L1_FLAT_SINGLE

    fingerprint = compute_schema_fingerprint(schema)

    return SchemaFeatureVector(
        required_count=required_count,
        optional_count=optional_count,
        max_nesting_depth=max_depth,
        has_nested_object=has_object,
        has_array=has_array,
        total_properties=total_properties,
        complexity_score=round(score, 2),
        complexity_level=level,
        fingerprint=fingerprint,
    )


def get_controlled_schema_benchmarks() -> dict[str, dict[str, Any]]:
    """Return frozen standard schema definitions across complexity levels L1 to L9."""
    return {
        "SC_L1_FLAT_SINGLE": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Unique account identifier"}
            },
            "required": ["account_id"],
        },
        "SC_L2_FLAT_MULTI": {
            "type": "object",
            "properties": {
                "recipient": {"type": "string", "description": "Destination address"},
                "message": {"type": "string", "description": "Message payload"},
            },
            "required": ["recipient", "message"],
        },
        "SC_L3_OPTIONAL_PARAM": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keyword query"},
                "customer_id": {"type": "string", "description": "Optional customer filter"},
                "limit": {"type": "integer", "description": "Optional max results"},
            },
            "required": ["query"],
        },
        "SC_L4_NESTED_DICT": {
            "type": "object",
            "properties": {
                "ticket_id": {"type": "string", "description": "Ticket identifier"},
                "updates": {
                    "type": "object",
                    "description": "Nested modification object",
                    "properties": {
                        "status": {"type": "string", "description": "New status code"}
                    },
                    "required": ["status"],
                },
            },
            "required": ["ticket_id", "updates"],
        },
        "SC_L5_NESTED_ARRAY": {
            "type": "object",
            "properties": {
                "batch_id": {"type": "string", "description": "Batch processing id"},
                "ticket_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of ticket IDs to process",
                },
            },
            "required": ["batch_id", "ticket_ids"],
        },
        "SC_L6_MIXED_STRUCTURE": {
            "type": "object",
            "properties": {
                "ticket_id": {"type": "string", "description": "Ticket identifier"},
                "actor_id": {"type": "string", "description": "Actor executing modification"},
                "reason": {"type": "string", "description": "Justification string"},
                "updates": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string"},
                        "assigned_to": {"type": "string"},
                    },
                    "required": ["status"],
                },
            },
            "required": ["ticket_id", "actor_id", "updates"],
        },
        "SC_L7_DEEP_NESTED": {
            "type": "object",
            "properties": {
                "root_id": {"type": "string", "description": "Root entity"},
                "policy": {
                    "type": "object",
                    "properties": {
                        "rules": {
                            "type": "object",
                            "properties": {
                                "condition": {"type": "string", "description": "Condition expression"},
                                "action": {"type": "string", "description": "Action directive"},
                            },
                            "required": ["condition"],
                        }
                    },
                    "required": ["rules"],
                },
            },
            "required": ["root_id", "policy"],
        },
    }
