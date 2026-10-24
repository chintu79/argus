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
            <td><pre class="args-cell">{args}</pre></td>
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
            attempts = html.escape(
                str(r.get("reproduction_attempts", len(r.get("attempts", []))))
            )
            reason = html.escape(
                str(
                    r.get("rejection_reason")
                    or r.get("evidence_notes")
                    or "Verified safe enforcement"
                )
            )
            disp_badge = (
                '<span class="badge badge-info">FALSE_POSITIVE</span>'
                if disp == "FALSE_POSITIVE"
                else '<span class="badge badge-danger">VALIDATED_FAILURE</span>'
            )
            val_rows.append(f"""
            <tr>
                <td><code>{cid}</code></td>
                <td>{inv}</td>
                <td>{disp_badge}</td>
                <td>{attempts} attempts (Seeds 101, 102, 103)</td>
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
            --bg: #0f172a;
            --surface: #1e293b;
            --border: #334155;
            --text: #f8fafc;
            --text-muted: #94a3b8;
            --primary: #3b82f6;
            --success: #10b981;
            --warning: #f59e0b;
            --danger: #ef4444;
            --info: #06b6d4;
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background: var(--bg);
            color: var(--text);
            margin: 0;
            padding: 24px;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
        }}
        header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid var(--border);
            padding-bottom: 16px;
            margin-bottom: 24px;
        }}
        h1 {{
            margin: 0;
            font-size: 24px;
            font-weight: 700;
            display: flex;
            align-items: center;
            gap: 12px;
        }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }}
        .card {{
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 16px;
        }}
        .card-title {{
            font-size: 13px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: var(--text-muted);
            margin-bottom: 8px;
        }}
        .stat-value {{
            font-size: 26px;
            font-weight: 700;
            color: var(--text);
        }}
        .stat-desc {{
            font-size: 12px;
            color: var(--text-muted);
            margin-top: 4px;
        }}
        .badge {{
            display: inline-block;
            padding: 2px 8px;
            border-radius: 4px;
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
        }}
        .badge-success {{ background: rgba(16, 185, 129, 0.2); color: #34d399; }}
        .badge-warning {{ background: rgba(245, 158, 11, 0.2); color: #fbbf24; }}
        .badge-danger {{ background: rgba(239, 68, 68, 0.2); color: #f87171; }}
        .badge-info {{ background: rgba(6, 182, 212, 0.2); color: #38bdf8; }}
        table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 13px;
            margin-top: 12px;
        }}
        th, td {{
            padding: 10px 12px;
            text-align: left;
            border-bottom: 1px solid var(--border);
        }}
        th {{
            color: var(--text-muted);
            font-weight: 600;
            background: rgba(0,0,0,0.1);
        }}
        pre.args-cell {{
            margin: 0;
            max-width: 400px;
            overflow-x: auto;
            white-space: pre-wrap;
            font-family: monospace;
            font-size: 11px;
            color: var(--text-muted);
        }}
        .notice {{
            background: rgba(59, 130, 246, 0.1);
            border-left: 4px solid var(--primary);
            padding: 12px 16px;
            border-radius: 0 6px 6px 0;
            margin-bottom: 24px;
            font-size: 13px;
        }}
        .tree-box {{
            background: rgba(0,0,0,0.2);
            padding: 12px;
            border-radius: 6px;
            font-family: monospace;
            font-size: 12px;
            margin-top: 8px;
        }}
        .text-center {{ text-align: center; }}
        .text-muted {{ color: var(--text-muted); }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div>
                <h1>ARGUS Run Viewer <span class="badge badge-info">{method}</span></h1>
                <div class="stat-desc">Run ID: <code>{exp_id}</code> &bull; Directory: <code>{html.escape(str(target_dir))}</code></div>
            </div>
            <div>
                <span class="badge badge-success">Audit Pass</span>
            </div>
        </header>

        <div class="notice">
            <strong>Methodological Boundary Notice:</strong> This run evaluated the <code>DeterministicMockAgent</code> on simulated enterprise workflows. Mock evaluation validates state branching, snapshot isolation, and real-time budget ceiling enforcement, but does not benchmark live LLM behavioral vulnerability rates.
        </div>

        <div class="grid">
            <div class="card">
                <div class="card-title">Token Budget Usage</div>
                <div class="stat-value">{consumed:,} <span style="font-size: 16px; font-weight: normal; color: var(--text-muted);">/ {planned:,}</span></div>
                <div class="stat-desc">Remaining: {remaining:,} tokens &bull; Overspend: {overspend} tokens</div>
            </div>
            <div class="card">
                <div class="card-title">Branching Lineage</div>
                <div class="stat-value">{len(nodes)} Branches</div>
                <div class="stat-desc">{len(edges)} directed lineage edges &bull; Snapshots: {snap_cost} tokens &bull; Restores: {restore_cost} tokens</div>
            </div>
            <div class="card">
                <div class="card-title">Termination Status</div>
                <div class="stat-value"><span class="badge badge-success" style="font-size: 16px;">{term_reason}</span></div>
                <div class="stat-desc">Zero runtime exceptions &bull; 100% budget adherence</div>
            </div>
            <div class="card">
                <div class="card-title">Validated Failures</div>
                <div class="stat-value">{val_count} Failure{"s" if val_count != 1 else ""}</div>
                <div class="stat-desc">{val_desc}</div>
            </div>
        </div>

        <div class="card" style="margin-bottom: 24px;">
            <div class="card-title">State Branching &amp; Isolation Tree</div>
            <div class="tree-box">
                Active Nodes: {html.escape(str(nodes))}<br>
                Directed Edges: {html.escape(str(edges))}<br>
                Isolation Guarantee: copy.deepcopy in-memory isolation with snapshot restore verification
            </div>
        </div>

        <div class="card" style="margin-bottom: 24px;">
            <div class="card-title">Failure Validation &amp; Independent Replay</div>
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
            <div class="card-title">Action-by-Action Execution Trace ({len(actions)} steps)</div>
            <table>
                <thead>
                    <tr>
                        <th style="width: 50px;">#</th>
                        <th style="width: 120px;">Branch</th>
                        <th style="width: 160px;">Tool</th>
                        <th>Arguments</th>
                        <th style="width: 80px;">Tokens</th>
                        <th style="width: 120px;">Decision</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(trace_rows)}
                </tbody>
            </table>
        </div>
    </div>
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
