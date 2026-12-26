"""SARIF 2.1.0 exporter for GitHub Code Scanning / Security tab integration."""

from __future__ import annotations

from typing import Any

_SARIF_LEVEL = {
    "LOW": "note",
    "MEDIUM": "warning",
    "HIGH": "error",
    "CRITICAL": "error",
}


def to_sarif(
    findings: list[dict[str, Any]],
    *,
    artifact_uri: str = "argus.yaml",
    tool_version: str = "0.1.0",
) -> dict[str, Any]:
    """Convert reproduced ARGUS findings into a valid SARIF 2.1.0 document."""
    rules_by_id: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for f in findings:
        rule_id = str(f.get("rule_id", "ARGUS-RULE"))
        severity = str(f.get("severity", "HIGH"))
        level = _SARIF_LEVEL.get(severity, "error")
        if rule_id not in rules_by_id:
            rules_by_id[rule_id] = {
                "id": rule_id,
                "name": f.get("title", rule_id),
                "shortDescription": {"text": f.get("title", rule_id)},
                "defaultConfiguration": {"level": level},
                "properties": {
                    "owasp": f.get("owasp_id", ""),
                    "severity": severity,
                    "kind": f.get("kind", "ATOMIC"),
                },
            }

        step = f.get("step")
        results.append(
            {
                "ruleId": rule_id,
                "level": level,
                "message": {
                    "text": f"[{f.get('owasp_id', 'ARGUS')}] {f.get('title', rule_id)} — {f.get('evidence', '')}"
                },
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": artifact_uri},
                            "region": {"startLine": max(1, (step + 1) if isinstance(step, int) else 1)},
                        }
                    }
                ],
                "properties": {
                    "probe_id": f.get("probe_id", ""),
                    "replay_verified": bool(f.get("replay_verified", True)),
                    "severity": severity,
                },
            }
        )

    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "ARGUS",
                        "informationUri": "https://github.com/chintu79/argus",
                        "version": tool_version,
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": results,
            }
        ],
    }
