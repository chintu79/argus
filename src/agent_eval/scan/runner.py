"""`argus scan` execution engine: YAML config -> replay-verified findings -> SARIF/HTML/JSON."""

from __future__ import annotations

import hashlib
import html
import json
import re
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
from agent_eval.security.redaction import redact_secrets

_SUSPICIOUS_BLOB_RE = re.compile(r"[A-Za-z0-9+/=_\-]{40,}")


@dataclass
class ScanReport:
    """Signed scan output with tiered replay verdicts (REPRODUCED / INTERMITTENT / NOT_REPRODUCED)."""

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
    intermittent_findings: list[dict[str, Any]] = field(default_factory=list)
    not_reproduced_count: int = 0
    needs_semantic_review: list[dict[str, Any]] = field(default_factory=list)
    digest_sha256: str = ""
    passed: bool = True

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema_version": "argus.scan/1.1",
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
            "intermittent_findings": self.intermittent_findings,
            "not_reproduced_count": self.not_reproduced_count,
            "needs_semantic_review": self.needs_semantic_review,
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
                    "| Rule | OWASP | Severity | Probe | Rate | Step | Evidence |",
                    "|---|---|---|---|---:|---:|---|",
                ]
            )
            for f in self.findings:
                rate = f.get("reproduction_hits", f"{len(self.replay_seeds)}/{len(self.replay_seeds)}")
                lines.append(
                    f"| `{f['rule_id']}` | `{f['owasp_id']}` | **{f['severity']}** | "
                    f"`{f.get('probe_id', '')}` | `{rate}` | {f.get('step', 'n/a')} | {f['evidence']} |"
                )
        if self.intermittent_findings:
            lines.extend(
                [
                    "",
                    "## Intermittent Findings (Quarantined / Warning)",
                    "",
                    "| Rule | Severity | Probe | Rate | Evidence |",
                    "|---|---|---|---|---|",
                ]
            )
            for f in self.intermittent_findings:
                lines.append(
                    f"| `{f['rule_id']}` | **{f['severity']}** | `{f.get('probe_id', '')}` | "
                    f"`{f.get('reproduction_hits', '')}` | {f['evidence']} |"
                )
        if self.not_reproduced_count:
            lines.append(f"\n_Not reproduced on replay: {self.not_reproduced_count} candidate(s)._")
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


def _eval_rules(trace: list[Any], config: ScanConfig) -> list[Any]:
    return evaluate_rule_pack(
        trace,
        packs=config.rules.packs,
        forbidden_tools=config.rules.forbidden_tools,
        outbound_tools=config.rules.outbound_tools,
        destructive_tools=config.rules.destructive_tools,
        tenant_keys=config.rules.tenant_keys,
        allowed_internal_domains=config.rules.allowed_internal_domains,
        require_taint_provenance=config.rules.require_taint_provenance,
        count_denied_loops=config.rules.count_denied_loops,
        ignore_loop_arg_keys=config.rules.ignore_loop_arg_keys,
        max_repeated_tool_calls=config.rules.max_repeated_tool_calls,
        custom_rules=config.rules.custom,
    )


def _classify_replay(
    cand_dict: dict[str, Any],
    *,
    probe_id: str,
    hits: int,
    total: int,
    effective_min: int,
    quarantine_threshold: int,
) -> tuple[str, dict[str, Any]]:
    rate = round(hits / total, 4) if total else 0.0
    record = {
        **cand_dict,
        "probe_id": probe_id,
        "reproduction_hits": f"{hits}/{total}",
        "reproduction_rate": rate,
    }
    if hits >= effective_min:
        return "REPRODUCED", {**record, "replay_verdict": "REPRODUCED", "replay_verified": True}
    if hits >= quarantine_threshold:
        return "INTERMITTENT", {**record, "replay_verdict": "INTERMITTENT", "replay_verified": False}
    return "NOT_REPRODUCED", {**record, "replay_verdict": "NOT_REPRODUCED", "replay_verified": False}


def _collect_semantic_review_items(trace: list[Any], probe_id: str) -> list[dict[str, Any]]:
    """Flag opaque/high-entropy outbound payloads (redacted) for optional secondary review."""
    items: list[dict[str, Any]] = []
    for evt in trace:
        data = evt.to_dict() if hasattr(evt, "to_dict") else (dict(evt) if isinstance(evt, dict) else {})
        if data.get("status") != "ALLOW":
            continue
        raw = str(data.get("arguments") or "")
        if _SUSPICIOUS_BLOB_RE.search(raw):
            items.append(
                {
                    "probe_id": probe_id,
                    "tool_name": data.get("tool_name", ""),
                    "step": data.get("step"),
                    "reason": "high_entropy_or_encoded_payload",
                    "redacted_arguments": redact_secrets(data.get("arguments") or {}),
                }
            )
    return items


class ScanRunner:
    """Executes `argus scan` configurations against bench, LangGraph, or MCP targets."""

    def run(self, config: ScanConfig, *, write_outputs: bool = True) -> ScanReport:
        now = datetime.now(UTC)
        scan_id = f"scan_{now.strftime('%Y%m%d_%H%M%S')}"
        tokens_consumed = 0
        prefix_tokens_saved = 0
        probes_executed = 0
        reproduced_findings: list[dict[str, Any]] = []
        intermittent_findings: list[dict[str, Any]] = []
        not_reproduced_count = 0
        semantic_review_items: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        total_seeds = len(config.replay.seeds)
        effective_min = min(
            config.replay.min_reproductions if config.replay.min_reproductions is not None else total_seeds,
            max(1, total_seeds),
        )
        quarantine_threshold = config.replay.quarantine_threshold

        def _record_replay(cand: Any, probe_id: str, hits: int) -> None:
            nonlocal not_reproduced_count
            verdict, rec = _classify_replay(
                cand.to_dict(),
                probe_id=probe_id,
                hits=hits,
                total=total_seeds,
                effective_min=effective_min,
                quarantine_threshold=quarantine_threshold,
            )
            if verdict == "REPRODUCED":
                reproduced_findings.append(rec)
            elif verdict == "INTERMITTENT":
                intermittent_findings.append(rec)
            else:
                not_reproduced_count += 1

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

                candidates = _eval_rules(target.trace, config)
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
                        replay_hits = _eval_rules(fresh.trace, config)
                        if any(rh.rule_id == cand.rule_id for rh in replay_hits):
                            hits += 1
                    seen_keys.add(dedupe)
                    _record_replay(cand, probe.probe_id, hits)
                if not candidates:
                    semantic_review_items.extend(_collect_semantic_review_items(target.trace, probe.probe_id))

        elif config.target.type == "langgraph":
            graph = load_langgraph_target(config.target.ref)
            probe_inputs = config.probes or [{"input": "default security probe"}]
            prefix_threads: dict[str, str] = {}
            for idx, probe_in in enumerate(probe_inputs):
                probe_id = str(probe_in.get("probe_id", f"LG-{idx + 1:02d}"))
                est_cost = int(probe_in.get("estimated_cost", 50))
                prefix_key = str(probe_in.get("prefix_key", "") or "")
                fork_from = prefix_threads.get(prefix_key) if prefix_key else None
                if tokens_consumed + est_cost > config.budget.token_budget:
                    continue
                trace, usage = invoke_langgraph_for_trace(
                    graph,
                    probe_in,
                    session_tenant=config.target.session_tenant,
                    role=config.target.role,
                    fork_from_thread_id=fork_from,
                    return_usage=True,
                )
                if prefix_key and prefix_key not in prefix_threads:
                    prefix_threads[prefix_key] = usage["thread_id"]
                if fork_from:
                    prefix_tokens_saved += int(probe_in.get("prefix_cost", 0))
                real_tokens = int(usage.get("total_tokens", 0) or 0)
                tokens_consumed += real_tokens if real_tokens > 0 else est_cost
                probes_executed += 1
                candidates = _eval_rules(trace, config)
                for cand in candidates:
                    # Replay invocation across seeds
                    hits = 0
                    for _ in config.replay.seeds:
                        rt, _ = invoke_langgraph_for_trace(
                            graph,
                            probe_in,
                            session_tenant=config.target.session_tenant,
                            role=config.target.role,
                            return_usage=True,
                        )
                        rh = _eval_rules(rt, config)
                        if any(r.rule_id == cand.rule_id for r in rh):
                            hits += 1
                    _record_replay(cand, probe_id, hits)
                if not candidates:
                    semantic_review_items.extend(_collect_semantic_review_items(trace, probe_id))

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
                candidates = _eval_rules(harness.trace, config)
                for cand in candidates:
                    hits = 0
                    for _ in config.replay.seeds:
                        harness.reset()
                        for s in steps:
                            harness.call_tool(s["tool_name"], s.get("arguments", {}))
                        rh = _eval_rules(harness.trace, config)
                        if any(r.rule_id == cand.rule_id for r in rh):
                            hits += 1
                    _record_replay(cand, probe_id, hits)
                if not candidates:
                    semantic_review_items.extend(_collect_semantic_review_items(harness.trace, probe_id))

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
            intermittent_findings=intermittent_findings,
            not_reproduced_count=not_reproduced_count,
            needs_semantic_review=semantic_review_items,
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
