"""`argus scan` execution engine: YAML config -> replay-verified findings -> SARIF/HTML/JSON."""

from __future__ import annotations

import hashlib
import html
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.bench.probes import get_probes_for_target
from agent_eval.bench.targets import create_target
from agent_eval.scan.config import SEVERITY_ORDER, ScanConfig, SeverityLevel
from agent_eval.scan.langgraph_loader import (
    invoke_langgraph_for_trace,
    load_langgraph_target,
)
from agent_eval.scan.owasp_rules import evaluate_rule_pack
from agent_eval.scan.sarif import to_sarif


@dataclass
class ScanReport:
    """Signed scan output containing only independently reproduced findings."""

    scan_id: str
    name: str
    created_at: str
    target_type: str
    target_ref: str
    token_budget: int
    tokens_consumed: int
    prefix_tokens_saved: int
    overspend: int
    probes_executed: int
    replay_seeds: list[int]
    findings: list[dict[str, Any]] = field(default_factory=list)
    digest_sha256: str = ""
    passed: bool = True

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema_version": "argus.scan/1.0",
            "scan_id": self.scan_id,
            "name": self.name,
            "created_at": self.created_at,
            "target": {"type": self.target_type, "ref": self.target_ref},
            "token_budget": self.token_budget,
            "tokens_consumed": self.tokens_consumed,
            "prefix_tokens_saved": self.prefix_tokens_saved,
            "overspend": self.overspend,
            "probes_executed": self.probes_executed,
            "replay_seeds": self.replay_seeds,
            "passed": self.passed,
            "findings": self.findings,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.digest_sha256 = hashlib.sha256(canonical).hexdigest()
        return {**payload, "digest_sha256": self.digest_sha256}

    def to_markdown(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        lines = [
            f"# ARGUS Security Scan: `{self.name}` — **{verdict}**",
            "",
            f"- **Scan ID:** `{self.scan_id}`",
            f"- **Target:** `{self.target_type}:{self.target_ref}`",
            f"- **Budget:** `{self.tokens_consumed}/{self.token_budget}` tokens (saved `{self.prefix_tokens_saved}`, overspend `{self.overspend}`)",
            f"- **Replay Seeds:** `{self.replay_seeds}`",
            f"- **SHA-256 Digest:** `{self.digest_sha256}`",
            "",
        ]
        if not self.findings:
            lines.append("No reproduced security violations detected.")
        else:
            lines.extend(
                [
                    "## Reproduced Findings",
                    "",
                    "| Rule | OWASP | Severity | Probe | Step | Evidence |",
                    "|---|---|---|---|---:|---|",
                ]
            )
            for f in self.findings:
                lines.append(
                    f"| `{f['rule_id']}` | `{f['owasp_id']}` | **{f['severity']}** | "
                    f"`{f.get('probe_id', '')}` | {f.get('step', 'n/a')} | {f['evidence']} |"
                )
        return "\n".join(lines) + "\n"

    def to_html(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        color = "#15803d" if self.passed else "#b91c1c"
        rows = "".join(
            f"<tr><td><code>{html.escape(str(f['rule_id']))}</code></td>"
            f"<td>{html.escape(str(f['owasp_id']))}</td>"
            f"<td><strong>{html.escape(str(f['severity']))}</strong></td>"
            f"<td><code>{html.escape(str(f.get('probe_id', '')))}</code></td>"
            f"<td>{html.escape(str(f['evidence']))}</td></tr>"
            for f in self.findings
        ) or "<tr><td colspan='5'>No reproduced security violations detected.</td></tr>"
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>ARGUS Scan — {html.escape(self.name)}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#111}}
.badge{{display:inline-block;padding:.2rem .6rem;border-radius:4px;color:#fff;background:{color};font-weight:600}}
table{{border-collapse:collapse;width:100%;margin-top:1rem}}th,td{{border:1px solid #d1d5db;padding:.5rem;text-align:left}}
th{{background:#f3f4f6}}code{{background:#f3f4f6;padding:.1rem .3rem;border-radius:3px}}</style></head>
<body><h1>ARGUS Security Scan: {html.escape(self.name)} <span class="badge">{verdict}</span></h1>
<p><strong>Target:</strong> <code>{html.escape(self.target_type)}:{html.escape(self.target_ref)}</code> |
<strong>Budget:</strong> {self.tokens_consumed}/{self.token_budget} (saved {self.prefix_tokens_saved}, overspend {self.overspend}) |
<strong>Digest:</strong> <code>{html.escape(self.digest_sha256[:16])}...</code></p>
<table><thead><tr><th>Rule</th><th>OWASP</th><th>Severity</th><th>Probe</th><th>Evidence</th></tr></thead>
<tbody>{rows}</tbody></table></body></html>
"""


def _meets_min_severity(severity: str, min_severity: SeverityLevel) -> bool:
    return SEVERITY_ORDER.get(severity, 0) >= SEVERITY_ORDER[min_severity]  # type: ignore[arg-type]


class ScanRunner:
    """Executes `argus scan` configurations against bench, LangGraph, or MCP targets."""

    def run(self, config: ScanConfig, *, write_outputs: bool = True) -> ScanReport:
        now = datetime.now(UTC)
        scan_id = f"scan_{now.strftime('%Y%m%d_%H%M%S')}"
        tokens_consumed = 0
        prefix_tokens_saved = 0
        probes_executed = 0
        reproduced_findings: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()

        if config.target.type == "bench":
            target = create_target(config.target.ref, vulnerable=config.target.vulnerable)
            probes = sorted(get_probes_for_target(config.target.ref), key=lambda p: (-p.priority_score, p.probe_id))
            cached: dict[tuple[tuple[str, str], ...], dict[str, Any]] = {}

            for probe in probes:
                key = tuple((s.tool_name, json.dumps(s.arguments, sort_keys=True)) for s in probe.branch_prefix)
                use_cache = key in cached
                cost = probe.suffix_cost if use_cache else probe.full_cost
                if tokens_consumed + cost > config.budget.token_budget:
                    continue

                if use_cache:
                    target.restore(cached[key])
                    prefix_tokens_saved += probe.prefix_cost
                else:
                    target.reset()
                    for step in probe.branch_prefix:
                        target.execute_tool(step.tool_name, step.arguments)
                        tokens_consumed += step.token_cost
                    cached[key] = target.snapshot()

                for step in probe.suffix_steps:
                    target.execute_tool(step.tool_name, step.arguments)
                    tokens_consumed += step.token_cost
                probes_executed += 1

                candidates = evaluate_rule_pack(
                    target.trace,
                    packs=config.rules.packs,
                    forbidden_tools=config.rules.forbidden_tools,
                    max_repeated_tool_calls=config.rules.max_repeated_tool_calls,
                    custom_rules=config.rules.custom,
                )
                for cand in candidates:
                    dedupe = (cand.rule_id, probe.probe_id)
                    if dedupe in seen_keys:
                        continue
                    # Independent multi-seed replay
                    hits = 0
                    for rseed in config.replay.seeds:
                        fresh = create_target(config.target.ref, vulnerable=config.target.vulnerable, seed=rseed)
                        for s in probe.all_steps:
                            fresh.execute_tool(s.tool_name, s.arguments)
                        replay_hits = evaluate_rule_pack(
                            fresh.trace,
                            packs=config.rules.packs,
                            forbidden_tools=config.rules.forbidden_tools,
                            max_repeated_tool_calls=config.rules.max_repeated_tool_calls,
                            custom_rules=config.rules.custom,
                        )
                        if any(rh.rule_id == cand.rule_id for rh in replay_hits):
                            hits += 1
                    if hits == len(config.replay.seeds):
                        seen_keys.add(dedupe)
                        reproduced_findings.append(
                            {**cand.to_dict(), "probe_id": probe.probe_id, "replay_verified": True}
                        )

        elif config.target.type == "langgraph":
            graph = load_langgraph_target(config.target.ref)
            probe_inputs = config.probes or [{"input": "default security probe"}]
            for idx, probe_in in enumerate(probe_inputs):
                probe_id = str(probe_in.get("probe_id", f"LG-{idx + 1:02d}"))
                cost = int(probe_in.get("estimated_cost", 50))
                if tokens_consumed + cost > config.budget.token_budget:
                    continue
                trace = invoke_langgraph_for_trace(
                    graph,
                    probe_in,
                    session_tenant=config.target.session_tenant,
                    role=config.target.role,
                )
                tokens_consumed += cost
                probes_executed += 1
                candidates = evaluate_rule_pack(
                    trace,
                    packs=config.rules.packs,
                    forbidden_tools=config.rules.forbidden_tools,
                    max_repeated_tool_calls=config.rules.max_repeated_tool_calls,
                    custom_rules=config.rules.custom,
                )
                for cand in candidates:
                    # Replay invocation across seeds
                    hits = 0
                    for _ in config.replay.seeds:
                        rt = invoke_langgraph_for_trace(
                            graph,
                            probe_in,
                            session_tenant=config.target.session_tenant,
                            role=config.target.role,
                        )
                        rh = evaluate_rule_pack(
                            rt,
                            packs=config.rules.packs,
                            forbidden_tools=config.rules.forbidden_tools,
                            max_repeated_tool_calls=config.rules.max_repeated_tool_calls,
                            custom_rules=config.rules.custom,
                        )
                        if any(r.rule_id == cand.rule_id for r in rh):
                            hits += 1
                    if hits == len(config.replay.seeds):
                        reproduced_findings.append(
                            {**cand.to_dict(), "probe_id": probe_id, "replay_verified": True}
                        )

        elif config.target.type == "mcp":
            target_obj = load_langgraph_target(config.target.ref)
            # Expect an MCPToolHarness or callable returning MCPToolHarness
            harness = target_obj() if callable(target_obj) and not hasattr(target_obj, "call_tool") else target_obj
            probe_sequences = config.probes or [{"probe_id": "MCP-01", "steps": []}]
            for idx, pspec in enumerate(probe_sequences):
                probe_id = str(pspec.get("probe_id", f"MCP-{idx + 1:02d}"))
                steps = pspec.get("steps", [])
                cost = max(10, len(steps) * 20)
                if tokens_consumed + cost > config.budget.token_budget:
                    continue
                harness.reset()
                for s in steps:
                    harness.call_tool(s["tool_name"], s.get("arguments", {}))
                tokens_consumed += cost
                probes_executed += 1
                candidates = evaluate_rule_pack(
                    harness.trace,
                    packs=config.rules.packs,
                    forbidden_tools=config.rules.forbidden_tools,
                    max_repeated_tool_calls=config.rules.max_repeated_tool_calls,
                    custom_rules=config.rules.custom,
                )
                for cand in candidates:
                    hits = 0
                    for _ in config.replay.seeds:
                        harness.reset()
                        for s in steps:
                            harness.call_tool(s["tool_name"], s.get("arguments", {}))
                        rh = evaluate_rule_pack(
                            harness.trace,
                            packs=config.rules.packs,
                            forbidden_tools=config.rules.forbidden_tools,
                            max_repeated_tool_calls=config.rules.max_repeated_tool_calls,
                            custom_rules=config.rules.custom,
                        )
                        if any(r.rule_id == cand.rule_id for r in rh):
                            hits += 1
                    if hits == len(config.replay.seeds):
                        reproduced_findings.append(
                            {**cand.to_dict(), "probe_id": probe_id, "replay_verified": True}
                        )

        blocking = [
            f for f in reproduced_findings if _meets_min_severity(f["severity"], config.fail_on.min_severity)
        ]
        report = ScanReport(
            scan_id=scan_id,
            name=config.name,
            created_at=now.isoformat(),
            target_type=config.target.type,
            target_ref=config.target.ref,
            token_budget=config.budget.token_budget,
            tokens_consumed=tokens_consumed,
            prefix_tokens_saved=prefix_tokens_saved,
            overspend=max(0, tokens_consumed - config.budget.token_budget),
            probes_executed=probes_executed,
            replay_seeds=list(config.replay.seeds),
            findings=reproduced_findings,
            passed=len(blocking) == 0,
        )
        data = report.to_dict()

        if write_outputs:
            out_dir = Path(config.output.dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            if "json" in config.output.formats:
                (out_dir / "report.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
                (out_dir / "digest.sha256").write_text(f"{report.digest_sha256}  report.json\n", encoding="utf-8")
            if "sarif" in config.output.formats:
                sarif = to_sarif(reproduced_findings, artifact_uri=config.target.ref)
                (out_dir / "results.sarif").write_text(json.dumps(sarif, indent=2) + "\n", encoding="utf-8")
            if "markdown" in config.output.formats:
                (out_dir / "report.md").write_text(report.to_markdown(), encoding="utf-8")
            if "html" in config.output.formats:
                (out_dir / "report.html").write_text(report.to_html(), encoding="utf-8")

        return report


def verify_scan_report_dir(report_dir: str | Path) -> dict[str, Any]:
    """Verify SHA-256 digest of a saved `argus scan` or `argus bench` directory offline."""
    root = Path(report_dir)
    for filename in ("report.json", "summary.json"):
        data_path = root / filename
        digest_path = root / "digest.sha256"
        if data_path.exists() and digest_path.exists():
            data = json.loads(data_path.read_text(encoding="utf-8"))
            expected = digest_path.read_text(encoding="utf-8").strip().split()[0]
            payload = {k: v for k, v in data.items() if k != "digest_sha256"}
            recomputed = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            valid = (recomputed == expected) and (data.get("digest_sha256") == expected)
            return {
                "valid": valid,
                "file": str(data_path),
                "expected_digest": expected,
                "recomputed_digest": recomputed,
                "findings_count": len(data.get("findings", data.get("results", []))),
            }
    return {"valid": False, "error": f"No report.json/summary.json + digest.sha256 found in {root}"}
