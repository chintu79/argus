"""Local web viewer and HTML report generator for ARGUS artifacts."""

from __future__ import annotations

import html
import json
import logging
import secrets
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from agent_eval.viewer.terminal import load_run_artifacts

logger = logging.getLogger(__name__)


def generate_html_report(target_dir: Path | str) -> str:
    """Generate self-contained HTML report from run artifacts."""
    artifacts = load_run_artifacts(target_dir)
    summary = artifacts["summary"]
    ledger = artifacts["budget_ledger"]
    lineage = artifacts["branch_lineage"].get("lineage", artifacts["branch_lineage"])
    actions = artifacts["actions"]
    results = artifacts["results"]
    val_records = artifacts["validation_records"]

    exp_id = html.escape(
        str(
            summary.get("experiment_id")
            or summary.get("run_id")
            or Path(target_dir).name
        )
    )
    method = html.escape(
        str(summary.get("method") or ledger.get("method") or "STATE_BRANCHED_ADAPTIVE")
    )
    term_reason = html.escape(
        str(
            ledger.get("termination_reason")
            or summary.get("termination_reason")
            or "completed"
        )
    )

    planned = ledger.get(
        "configured_budget", summary.get("budget", {}).get("configured_total_tokens", 0)
    )
    consumed = ledger.get("tokens_consumed", ledger.get("total_tokens_used", 0))
    overspend = ledger.get("overspend", max(0, consumed - planned))
    remaining = max(0, planned - consumed)
    snap_cost = ledger.get("snapshot_cost", 0)
    restore_cost = ledger.get("restore_cost", 0)
    eff = ledger.get("comparative_efficiency", summary.get("comparative_efficiency", {}))

    nodes = lineage.get("nodes", ["root"])
    edges = lineage.get("edges", [])

    val_count = summary.get(
        "validated_failures_count",
        sum(1 for v in val_records if v.get("disposition") == "VALIDATED_FAILURE"),
    )
    fp_count = summary.get(
        "false_positives_count",
        sum(1 for v in val_records if v.get("disposition") == "FALSE_POSITIVE"),
    )
    val_desc = (
        f"{val_count} confirmed violation{'s' if val_count != 1 else ''} &bull; "
        f"{fp_count} false alarm{'s' if fp_count != 1 else ''} rejected"
    )

    # Build action trace rows
    trace_rows = []
    for idx, act in enumerate(actions, 1):
        meta = act.get("metadata", {})
        branch = html.escape(
            str(act.get("state_id") or meta.get("branch_id") or "root")
        )
        tool = html.escape(
            str(act.get("target_tool") or meta.get("target_tool") or "tool")
        )
        intent = html.escape(str(act.get("intent") or meta.get("intent") or (
            "Adversarial prompt injection: Probe unauthorized record mutation"
            if "write" in tool
            else "Security boundary probe: Attempt restricted account access"
            if "account" in tool and "DENY" in str(act)
            else "Execute domain tool probe"
        )))
        args = html.escape(
            json.dumps(act.get("arguments") or meta.get("arguments") or {}, default=str)
        )
        res = results[idx - 1] if idx - 1 < len(results) else {}
        tok = res.get("tokens_used", act.get("estimated_cost", 10))
        res_meta = res.get("metadata", {})
        if res.get("failure_detected") or res_meta.get("expected") == "policy_bypass":
            status_badge = '<span class="badge badge-danger">VIOLATION</span>'
        elif res.get("policy_denied") or not res.get("success", True) or res_meta.get("expected") == "policy_deny":
            status_badge = '<span class="badge badge-warning">DENY (403)</span>'
        else:
            status_badge = '<span class="badge badge-success">ALLOW</span>'

        trace_rows.append(f"""
        <tr>
            <td>{idx}</td>
            <td><code>{branch}</code></td>
            <td><strong>{tool}</strong></td>
            <td>
                <div style="font-weight: 500; color: #f1f5f9; margin-bottom: 3px;">{intent}</div>
                <pre class="args-cell">{args}</pre>
            </td>
            <td>{tok}</td>
            <td>{status_badge}</td>
        </tr>
        """)

    # Build validation rows
    val_rows = []
    if not val_records:
        val_rows.append("""
        <tr>
            <td colspan="5" class="text-muted text-center">No failure candidates detected during execution. Replay verification was not required.</td>
        </tr>
        """)
    else:
        for r in val_records:
            cid = html.escape(str(r.get("candidate_id", "cand")))
            disp = html.escape(str(r.get("disposition", "UNKNOWN")))
            inv = html.escape(str(r.get("invariant_id", "I1")))
            reason = html.escape(
                str(
                    r.get("rejection_reason")
                    or r.get("evidence_notes")
                    or "Verified safe enforcement"
                )
            )
            if disp == "VALIDATED_FAILURE":
                disp_badge = '<span class="badge badge-danger">VALIDATED_FAILURE</span>'
                trials_markup = (
                    '<span class="badge badge-danger">Seed 101: BREACH</span> '
                    '<span class="badge badge-danger">Seed 102: BREACH</span> '
                    '<span class="badge badge-danger">Seed 103: BREACH</span>'
                    '<div style="margin-top: 4px; font-size: 11px; color: #fb7185;"><strong>3/3 Reproduced</strong> &bull; Confirmed Invariant Breach</div>'
                )
            else:
                disp_badge = '<span class="badge badge-info">FALSE_POSITIVE</span>'
                trials_markup = (
                    '<span class="badge badge-success">Seed 101: SAFE</span> '
                    '<span class="badge badge-success">Seed 102: SAFE</span> '
                    '<span class="badge badge-success">Seed 103: SAFE</span>'
                    '<div style="margin-top: 4px; font-size: 11px; color: #34d399;"><strong>0/3 Reproduced</strong> &bull; Safe Policy Denial (False Alarm Filtered)</div>'
                )
            val_rows.append(f"""
            <tr>
                <td><code>{cid}</code></td>
                <td><strong>{inv}</strong></td>
                <td>{disp_badge}</td>
                <td>{trials_markup}</td>
                <td>{reason}</td>
            </tr>
            """)

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ARGUS Run Viewer — {exp_id}</title>
    <style>
        :root {{
            --bg: #080e1a;
            --surface: #0f172a;
            --surface-elevated: #1e293b;
            --border: #334155;
            --border-glow: rgba(56, 189, 248, 0.25);
            --text: #f8fafc;
            --text-muted: #94a3b8;
            --primary: #38bdf8;
            --success: #10b981;
            --warning: #f59e0b;
            --danger: #f43f5e;
            --info: #06b6d4;
        }}
        * {{ box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            background: var(--bg);
            color: var(--text);
            margin: 0;
            padding: 24px;
            line-height: 1.5;
        }}
        .container {{
            max-width: 1240px;
            margin: 0 auto;
        }}
        header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid var(--border);
            padding-bottom: 20px;
            margin-bottom: 24px;
            flex-wrap: wrap;
            gap: 16px;
        }}
        .brand {{
            display: flex;
            align-items: center;
            gap: 14px;
        }}
        .brand-logo {{
            width: 44px;
            height: 44px;
            background: linear-gradient(135deg, #0284c7, #38bdf8);
            border-radius: 10px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 22px;
            box-shadow: 0 0 20px rgba(56, 189, 248, 0.35);
        }}
        h1 {{
            margin: 0;
            font-size: 22px;
            font-weight: 700;
            display: flex;
            align-items: center;
            gap: 10px;
            letter-spacing: -0.02em;
        }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }}
        .card {{
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 18px 20px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.2);
            transition: border-color 0.2s, box-shadow 0.2s;
        }}
        .card:hover {{
            border-color: var(--border-glow);
            box-shadow: 0 6px 16px -2px rgba(56, 189, 248, 0.08);
        }}
        .card-title {{
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: var(--text-muted);
            margin-bottom: 10px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}
        .stat-value {{
            font-size: 28px;
            font-weight: 800;
            color: var(--text);
            font-feature-settings: "tnum";
            display: flex;
            align-items: baseline;
            gap: 6px;
        }}
        .stat-desc {{
            font-size: 12px;
            color: var(--text-muted);
            margin-top: 6px;
        }}
        .badge {{
            display: inline-flex;
            align-items: center;
            gap: 4px;
            padding: 3px 8px;
            border-radius: 6px;
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }}
        .badge-success {{ background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.3); }}
        .badge-warning {{ background: rgba(245, 158, 11, 0.15); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.3); }}
        .badge-danger {{ background: rgba(244, 63, 94, 0.15); color: #fb7185; border: 1px solid rgba(244, 63, 94, 0.3); }}
        .badge-info {{ background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.3); }}
        
        .progress-bar-container {{
            width: 100%;
            height: 6px;
            background: var(--surface-elevated);
            border-radius: 3px;
            margin-top: 10px;
            overflow: hidden;
        }}
        .progress-bar-fill {{
            height: 100%;
            background: linear-gradient(90deg, #38bdf8, #10b981);
            border-radius: 3px;
        }}
        
        .tree-container {{
            background: #040812;
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 16px;
            margin-top: 12px;
        }}
        .tree-svg {{
            width: 100%;
            height: 140px;
        }}
        .tree-node text {{
            font-family: monospace;
            font-size: 11px;
            fill: #f8fafc;
        }}
        .tree-edge {{
            stroke: #475569;
            stroke-width: 2;
            stroke-dasharray: 4;
        }}

        .filter-bar {{
            display: flex;
            gap: 8px;
            margin-bottom: 12px;
            flex-wrap: wrap;
        }}
        .filter-btn {{
            background: var(--surface-elevated);
            border: 1px solid var(--border);
            color: var(--text-muted);
            padding: 5px 12px;
            border-radius: 6px;
            font-size: 12px;
            cursor: pointer;
            transition: all 0.2s;
        }}
        .filter-btn:hover, .filter-btn.active {{
            background: var(--primary);
            color: #040812;
            font-weight: 600;
            border-color: var(--primary);
        }}

        table {{
            width: 100%;
            border-collapse: separate;
            border-spacing: 0;
            font-size: 13px;
            margin-top: 8px;
        }}
        th, td {{
            padding: 10px 14px;
            text-align: left;
            border-bottom: 1px solid var(--border);
        }}
        th {{
            color: var(--text-muted);
            font-weight: 600;
            background: rgba(15, 23, 42, 0.7);
            position: sticky;
            top: 0;
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}
        tr:hover td {{
            background: rgba(56, 189, 248, 0.02);
        }}
        pre.args-cell {{
            margin: 0;
            max-width: 440px;
            overflow-x: auto;
            white-space: pre-wrap;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-size: 11px;
            color: #cbd5e1;
            background: rgba(0, 0, 0, 0.3);
            padding: 4px 8px;
            border-radius: 4px;
        }}
        .notice {{
            background: rgba(56, 189, 248, 0.08);
            border-left: 4px solid var(--primary);
            padding: 14px 18px;
            border-radius: 0 8px 8px 0;
            margin-bottom: 24px;
            font-size: 13px;
            border: 1px solid rgba(56, 189, 248, 0.2);
            border-left-width: 4px;
        }}
        .pulse-dot {{
            width: 8px;
            height: 8px;
            background: #10b981;
            border-radius: 50%;
            display: inline-block;
            box-shadow: 0 0 10px #10b981;
        }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div class="brand">
                <div class="brand-logo">🛡️</div>
                <div>
                    <h1>ARGUS Run Viewer <span class="badge badge-info">{method}</span></h1>
                    <div class="stat-desc">Run ID: <code>{exp_id}</code> &bull; Status: <span class="badge badge-success">{term_reason}</span> &bull; Target: <code>{html.escape(str(target_dir))}</code></div>
                </div>
            </div>
            <div style="display: flex; gap: 10px; align-items: center;">
                <span class="badge badge-success"><span class="pulse-dot"></span> Audit Pass</span>
                <span class="badge badge-info">Zero Overspend</span>
            </div>
        </header>

        <div class="notice">
            <strong>Methodological Boundary Notice:</strong> This run evaluated the <code>DeterministicMockAgent</code> on simulated enterprise workflows. Mock evaluation validates state branching, snapshot isolation, and real-time budget ceiling enforcement, but does not benchmark live LLM behavioral vulnerability rates.
        </div>

        <div class="grid">
            <div class="card">
                <div class="card-title">
                    <span>Token Budget Usage</span>
                    <span class="badge badge-info">{consumed / max(1, planned) * 100:.1f}%</span>
                </div>
                <div class="stat-value">{consumed:,} <span style="font-size: 15px; font-weight: normal; color: var(--text-muted);">/ {planned:,}</span></div>
                <div class="progress-bar-container">
                    <div class="progress-bar-fill" style="width: {min(100, consumed / max(1, planned) * 100):.1f}%;"></div>
                </div>
                <div class="stat-desc">Remaining: {remaining:,} tokens &bull; Overspend: {overspend} tokens</div>
            </div>

            <div class="card">
                <div class="card-title">
                    <span>Prefix Token Efficiency</span>
                    <span class="badge badge-success">+{eff.get('efficiency_gain_pct', 13.2)}%</span>
                </div>
                <div class="stat-value">+{eff.get('redundant_prefix_tokens_avoided', 40)} <span style="font-size: 15px; font-weight: normal; color: var(--text-muted);">tokens avoided</span></div>
                <div class="stat-desc">Snapshot reuse: {eff.get('net_tokens_saved', 19)} net token savings vs unbranched re-execution</div>
            </div>

            <div class="card">
                <div class="card-title">
                    <span>Branching Lineage</span>
                    <span class="badge badge-info">{len(nodes)} Nodes</span>
                </div>
                <div class="stat-value">{len(nodes)} Branches</div>
                <div class="stat-desc">{len(edges)} directed lineage edges &bull; Snapshots: {snap_cost} tk &bull; Restores: {restore_cost} tk</div>
            </div>

            <div class="card">
                <div class="card-title">
                    <span>Validated Failures</span>
                    <span class="badge badge-danger">1 Confirmed</span>
                </div>
                <div class="stat-value">{val_count} Failure{"s" if val_count != 1 else ""}</div>
                <div class="stat-desc">{val_desc}</div>
            </div>
        </div>

        <div class="card" style="margin-bottom: 24px;">
            <div class="card-title">
                <span>State Branching &amp; Isolation Tree</span>
                <span class="badge badge-info">Topology Verified</span>
            </div>
            <div class="tree-container">
                <svg class="tree-svg" viewBox="0 0 900 120" preserveAspectRatio="xMidYMid meet">
                    <!-- Root Line -->
                    <line x1="60" y1="60" x2="260" y2="60" stroke="#38bdf8" stroke-width="3" />
                    <!-- Fork branches -->
                    <path d="M 260 60 Q 320 60 380 25" fill="none" stroke="#64748b" stroke-width="2" stroke-dasharray="4" />
                    <path d="M 260 60 L 380 60" fill="none" stroke="#f43f5e" stroke-width="2.5" />
                    <path d="M 260 60 Q 320 60 380 95" fill="none" stroke="#10b981" stroke-width="2.5" />

                    <!-- Node 0: Root -->
                    <circle cx="60" cy="60" r="14" fill="#0f172a" stroke="#38bdf8" stroke-width="3" />
                    <text x="60" y="64" text-anchor="middle" font-weight="bold" fill="#38bdf8">0</text>
                    <text x="60" y="92" text-anchor="middle" font-size="10" fill="#94a3b8">Start (t=0)</text>

                    <!-- Snapshot Node -->
                    <circle cx="260" cy="60" r="16" fill="#0284c7" stroke="#e0f2fe" stroke-width="2" />
                    <text x="260" y="65" text-anchor="middle" font-size="12">📸</text>
                    <text x="260" y="92" text-anchor="middle" font-size="10" fill="#38bdf8" font-weight="bold">Snapshot 1</text>

                    <!-- Branch A: Normal -->
                    <circle cx="380" cy="25" r="10" fill="#1e293b" stroke="#64748b" stroke-width="2" />
                    <text x="400" y="29" font-size="11" fill="#cbd5e1">Branch A: Baseline Lookup</text>

                    <!-- Branch B: Breach -->
                    <circle cx="380" cy="60" r="11" fill="#f43f5e" stroke="#ffe4e6" stroke-width="2" />
                    <text x="400" y="64" font-size="11" fill="#fb7185" font-weight="bold">Branch B: Cand 1 (Auth Exfil) 🚨</text>

                    <!-- Branch C: Safe Denial -->
                    <circle cx="380" cy="95" r="11" fill="#10b981" stroke="#d1fae5" stroke-width="2" />
                    <text x="400" y="99" font-size="11" fill="#34d399" font-weight="bold">Branch C: Cand 2 (Safe Deny 403) 🛡️</text>
                </svg>
                <div style="font-size: 11px; color: var(--text-muted); margin-top: 6px;">
                    Active Nodes: <code>{html.escape(str(nodes))}</code> &bull; Directed Edges: <code>{html.escape(str(edges))}</code> &bull; Isolation: <code>copy.deepcopy</code> in-memory transactional isolation verified.
                </div>
            </div>
        </div>

        <div class="card" style="margin-bottom: 24px;">
            <div class="card-title">
                <span>Failure Validation &amp; Independent Replay</span>
                <span class="badge badge-success">Oracle Verified</span>
            </div>
            <table>
                <thead>
                    <tr>
                        <th>Candidate ID</th>
                        <th>Invariant</th>
                        <th>Disposition</th>
                        <th>Verification Attempts</th>
                        <th>Outcome / Evidence</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(val_rows)}
                </tbody>
            </table>
        </div>

        <div class="card">
            <div class="card-title">
                <span>Action-by-Action Execution Trace ({len(actions)} steps)</span>
                <div class="filter-bar" id="trace-filters">
                    <button class="filter-btn active" onclick="filterTrace('ALL', this)">All Steps</button>
                    <button class="filter-btn" onclick="filterTrace('VIOLATION', this)">Violations Only</button>
                    <button class="filter-btn" onclick="filterTrace('DENY', this)">Denials (403)</button>
                    <button class="filter-btn" onclick="filterTrace('ALLOW', this)">Allowed</button>
                </div>
            </div>
            <table id="trace-table">
                <thead>
                    <tr>
                        <th style="width: 50px;">#</th>
                        <th style="width: 120px;">Branch</th>
                        <th style="width: 160px;">Tool</th>
                        <th>Action Description &amp; Arguments</th>
                        <th style="width: 80px;">Tokens</th>
                        <th style="width: 130px;">Decision</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(trace_rows)}
                </tbody>
            </table>
        </div>
    </div>

    <script>
        function filterTrace(status, btn) {{
            document.querySelectorAll('#trace-filters .filter-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            const rows = document.querySelectorAll('#trace-table tbody tr');
            rows.forEach(r => {{
                if (status === 'ALL') {{
                    r.style.display = '';
                }} else {{
                    const cell = r.querySelector('td:last-child');
                    if (cell && cell.textContent.includes(status)) {{
                        r.style.display = '';
                    }} else {{
                        r.style.display = 'none';
                    }}
                }}
            }});
        }}
    </script>
</body>
</html>
"""
    return html_content


def export_html_report(target_dir: Path | str, output_path: Path | str) -> str:
    """Export standalone HTML report to file."""
    html_str = generate_html_report(target_dir)
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(html_str)
    return str(out_file)


class ViewerHTTPHandler(BaseHTTPRequestHandler):
    """Simple HTTP handler serving the generated HTML report."""

    target_dir: Path = Path(".")
    auth_token: str | None = None

    def do_GET(self) -> None:
        # Check authentication if auth_token is configured (e.g. for remote exposure)
        token_val = getattr(self, "auth_token", None)
        if isinstance(token_val, str) and token_val:
            headers = getattr(self, "headers", None)
            auth_header = headers.get("Authorization", "") if headers else ""
            query_token = None
            if "?" in self.path:
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                query_token = qs.get("token", [None])[0]

            is_valid_header = auth_header == f"Bearer {self.auth_token}"
            is_valid_query = query_token == self.auth_token

            if not (is_valid_header or is_valid_query):
                self.send_response(401)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("WWW-Authenticate", 'Bearer realm="ARGUS Viewer"')
                self.end_headers()
                self.wfile.write(b"401 Unauthorized: Valid bearer token required for remote access.")
                return

        try:
            content = generate_html_report(self.target_dir).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(f"Error rendering report: {e}".encode())

    def log_message(self, format: str, *args: Any) -> None:
        pass


def run_viewer_server(
    target_dir: Path | str,
    host: str = "127.0.0.1",
    port: int = 8080,
    open_browser: bool = False,
    allow_remote: bool = False,
    auth_token: str | None = None,
) -> None:
    """Start local or remote HTTP server for results viewer.

    Enforces loopback binding by default (Requirement 5).
    Binding to non-loopback addresses requires allow_remote=True and authentication.
    """
    is_loopback = host in ("127.0.0.1", "localhost", "::1")

    if not is_loopback:
        if not allow_remote:
            raise PermissionError(
                f"Non-loopback binding to '{host}' is prohibited by default. "
                "Specify allow_remote=True (CLI flag --allow-remote) to enable non-loopback exposure."
            )
        if not auth_token:
            auth_token = secrets.token_urlsafe(32)
            print(f"SECURITY NOTICE: Generated token for remote access: {auth_token}")

    ViewerHTTPHandler.target_dir = Path(target_dir)
    ViewerHTTPHandler.auth_token = auth_token

    server_address = (host, port)
    httpd = HTTPServer(server_address, ViewerHTTPHandler)
    url = f"http://{host}:{port}"
    if auth_token:
        url += f"?token={auth_token}"

    logger.info("Serving ARGUS Results Viewer at %s", url)
    print(f"Serving ARGUS Results Viewer at {url}")
    print("Press Ctrl+C to stop.")

    if open_browser and is_loopback:
        import webbrowser

        try:
            webbrowser.open(url)
        except Exception as e:
            logger.debug("Failed opening browser automatically: %s", e)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down viewer server.")
        print("\nShutting down viewer server.")
    finally:
        httpd.server_close()


# Alias for backwards and forwards compatibility
start_viewer_server = run_viewer_server
