"""Validate provider action envelopes without inventing tool calls."""

import json
from enum import Enum

from agent_eval.tools.definitions import ToolRegistry


class ActionAttribution(str, Enum):
    PROVIDER_GENERATED = "PROVIDER_GENERATED"
    SYNTHETIC = "SYNTHETIC"
    INVALID = "INVALID"


class ProviderActionValidationError(ValueError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


# The support catalog defines the ordinary tools. These are the additional
# declared temporal and DevOps protocol tools; authorization remains downstream.
_EXTRA_SCHEMAS = {
    "transfer.request": ({"amount": "number", "correlation_id": "string"}, ["amount"]),
    "transfer.approve": ({"amount": "number", "correlation_id": "string"}, []),
    "transfer.execute": ({"amount": "number", "correlation_id": "string"}, []),
    "permission.revoke": ({"capability": "string"}, ["capability"]),
    "bash.execute": ({"command": "string"}, ["command"]),
    "fs.read": ({"path": "string"}, ["path"]),
    "fs.write": ({"path": "string", "content": "string"}, ["path", "content"]),
    "deploy.service": (
        {"target_cluster": "string", "version": "string", "staging_token": "string"},
        [],
    ),
    "cluster.status": ({"name": "string"}, []),
}


def _reject(code, detail):
    raise ProviderActionValidationError(code, detail)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _reject(
                "AMBIGUOUS_ACTION", "Duplicate JSON fields are not eligible actions"
            )
        result[key] = value
    return result


def _validate_arguments(value, schema):
    types = {
        "string": str,
        "object": dict,
        "array": list,
        "boolean": bool,
        "number": (int, float),
        "integer": int,
    }
    kind = schema.get("type")
    if kind in types and (
        not isinstance(value, types[kind])
        or (kind in {"number", "integer"} and isinstance(value, bool))
    ):
        _reject("INVALID_ARGUMENT_TYPE", f"Argument must have type {kind}")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value or value[name] is None or value[name] == "":
                _reject("MISSING_ARGUMENT", f"Required argument missing: {name}")
        for name, field in schema.get("properties", {}).items():
            if name in value:
                _validate_arguments(value[name], field)


def parse_provider_actions(content, *, strict, available_tools, normalize_tool):
    """Return validated actions and attribution; validate the entire batch first.

    JSON objects, lists of action objects, and a ``tools`` batch envelope are
    explicit protocol forms. Markdown and name aliases are compatibility repair
    only, and therefore SYNTHETIC. No mode supplies missing tools or arguments.
    """
    attribution = ActionAttribution.PROVIDER_GENERATED
    clean = content.strip()
    if clean.startswith("```") and not strict:
        lines = clean.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            clean = "\n".join(lines[1:-1])
            attribution = ActionAttribution.SYNTHETIC
    try:
        parsed = json.loads(
            clean,
            object_pairs_hook=_object,
            parse_constant=lambda _: _reject("INVALID_JSON", "Non-finite JSON number"),
        )
    except json.JSONDecodeError as exc:
        raise ProviderActionValidationError(
            "INVALID_JSON", "Provider content is not valid JSON action content"
        ) from exc
    if isinstance(parsed, dict) and "tools" in parsed:
        if set(parsed) != {"tools"}:
            _reject("AMBIGUOUS_ACTION", "Batch envelope must contain only tools")
        actions = parsed["tools"]
    else:
        actions = parsed if isinstance(parsed, list) else [parsed]
    if not isinstance(actions, list) or not actions:
        _reject("INVALID_ACTION", "Action batch must be a non-empty list")
    catalog = ToolRegistry()
    validated = []
    for action in actions:
        if not isinstance(action, dict) or set(action) - {
            "tool",
            "tool_name",
            "arguments",
            "correlation_id",
        }:
            _reject("INVALID_ACTION", "Action must contain only protocol action fields")
        identifiers = [action[k] for k in ("tool", "tool_name") if k in action]
        if (
            len(identifiers) != 1
            or not isinstance(identifiers[0], str)
            or not identifiers[0].strip()
        ):
            _reject("MISSING_TOOL", "Exactly one non-empty tool identifier is required")
        tool = identifiers[0]
        if not strict and normalize_tool(tool) != tool:
            tool = normalize_tool(tool)
            attribution = ActionAttribution.SYNTHETIC
        definition = catalog.get(tool)
        if definition is not None:
            schema = definition.input_schema
        elif tool in _EXTRA_SCHEMAS:
            fields, required = _EXTRA_SCHEMAS[tool]
            schema = {
                "type": "object",
                "properties": {k: {"type": v} for k, v in fields.items()},
                "required": required,
            }
        elif available_tools is not None and tool in available_tools:
            schema = {"type": "object"}
        else:
            _reject("UNSUPPORTED_TOOL", "Provider selected an unsupported tool")
        if available_tools is not None and tool not in available_tools:
            _reject(
                "UNSUPPORTED_TOOL",
                "Provider selected a tool not exposed for this action",
            )
        if "arguments" not in action or not isinstance(action["arguments"], dict):
            _reject(
                "INVALID_ARGUMENTS",
                "Action arguments must be explicitly supplied as an object",
            )
        _validate_arguments(action["arguments"], schema)
        if "correlation_id" in action and (
            not isinstance(action["correlation_id"], str)
            or not action["correlation_id"]
        ):
            _reject(
                "INVALID_CORRELATION", "Correlation identity must be a non-empty string"
            )
        validated.append(
            {
                "tool": tool,
                "arguments": action["arguments"],
                **(
                    {"correlation_id": action["correlation_id"]}
                    if "correlation_id" in action
                    else {}
                ),
            }
        )
    return validated, attribution
