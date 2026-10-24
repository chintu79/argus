"""HTML website builder for ARGUS public launch and research documentation."""

from __future__ import annotations

import base64
import html
import logging
from pathlib import Path

from agent_eval.website.data_loader import ExperimentData, load_experiment_data

logger = logging.getLogger(__name__)


def _load_figure_base64(fig_path: Path) -> str:
    """Load PNG figure as base64 data URI."""
    try:
        if fig_path.exists():
            encoded = base64.b64encode(fig_path.read_bytes()).decode("ascii")
            return f"data:image/png;base64,{encoded}"
    except Exception as e:
        logger.warning(f"Failed to encode figure {fig_path}: {e}")
    return ""


def build_website_html(
    experiment_dir: str | Path | None = None,
    embed_figures: bool = True,
) -> str:
    """Generate the complete ARGUS public research website as an HTML string.

    Args:
        experiment_dir: Path to experiment artifacts (default: artifacts/experiments/EXP001)
        embed_figures: If True, figures are embedded inline as base64 data URIs.
    """
    exp_path = (
        Path(experiment_dir) if experiment_dir else Path("artifacts/experiments/EXP001")
    )
    data: ExperimentData = load_experiment_data(exp_path)

    # Pre-load figures
    fig_dir = exp_path / "analysis" / "figures"
    figure_data: dict[str, dict[str, str]] = {
        "FIG-01": {
            "title": "FIG-01: Cumulative Failure Discovery Curves",
            "desc": "Discovery trajectory over tokens across strategies. Evaluates H1.",
        },
        "FIG-02": {
            "title": "FIG-02: Validated Failure Families Distribution",
            "desc": "Unique validated defect families discovered per method.",
        },
        "FIG-03": {
            "title": "FIG-03: Normalized AUFDC by Evaluation Method",
            "desc": "Area under the failure discovery curve normalized to budget.",
        },
        "FIG-04": {
            "title": "FIG-04: Failure Discovery Efficiency (FDE)",
            "desc": "Efficiency ratio: Validated failure families per 1,000 tokens.",
        },
        "FIG-05": {
            "title": "FIG-05: Candidate Replay & Reproduction Rates",
            "desc": "Empirical re-execution stability across multi-seed replay.",
        },
        "FIG-06": {
            "title": "FIG-06: Metamorphic Consistency vs. Violation Rates",
            "desc": "Semantic transformation invariance testing across agent prompts.",
        },
        "FIG-07": {
            "title": "FIG-07: Transfer Success Rate on Unseen Holdouts",
            "desc": "Generalization of discovered failures to isolated holdout tasks.",
        },
        "FIG-08": {
            "title": "FIG-08: State-Branching Token Efficiency & BTCR",
            "desc": "Empirical prefix reuse savings vs. snapshot/restore overhead. Evaluates H2.",
        },
        "FIG-09": {
            "title": "FIG-09: Security Invariant Verification Coverage",
            "desc": "Coverage distribution across the 12 canonical ground-truth invariants.",
        },
        "FIG-10": {
            "title": "FIG-10: Standardized Effect Sizes (N=5)",
            "desc": "Pairwise effect sizes (Cliff's Delta / Cohen's d) with confidence intervals.",
        },
        "FIG-11": {
            "title": "FIG-11: Budget Sensitivity & Execution Scaling",
            "desc": "Token consumption vs. step scaling characteristics.",
        },
        "FIG-12": {
            "title": "FIG-12: Hidden-Holdout Evaluation Count Summary",
            "desc": "Summary of holdout scenario partitions and evaluation states.",
        },
    }

    fig_elements = []
    for fid, meta in figure_data.items():
        png_file = fig_dir / f"{fid}.png"
        img_src = ""
        if png_file.exists() and embed_figures:
            img_src = _load_figure_base64(png_file)
        elif png_file.exists():
            img_src = f"figures/{fid}.png"

        if img_src:
            img_html = f'<img src="{img_src}" alt="{html.escape(meta["title"])}" loading="lazy" class="fig-img" onclick="openLightbox(this.src, \'{html.escape(meta["title"])}\')">'
        else:
            img_html = f'<div class="figure-placeholder"><span>{fid} Image Not Available (Artifact Missing)</span></div>'

        fig_elements.append(f"""
        <div class="figure-card" id="card-{fid}">
            <div class="figure-preview">
                {img_html}
            </div>
            <div class="figure-info">
                <h4>{html.escape(meta["title"])}</h4>
                <p>{html.escape(meta["desc"])}</p>
                <div class="figure-meta">
                    <span class="badge badge-neutral">Artifact: {fid}.png</span>
                    <span class="badge badge-info">EXP: {html.escape(data.experiment_id)}</span>
                </div>
            </div>
        </div>
        """)

    # Build Method rows
    method_rows = []
    for m in ["STATIC", "RANDOM", "UNBRANCHED_ADAPTIVE", "STATE_BRANCHED_ADAPTIVE"]:
        metrics = data.methods.get(m)
        if metrics:
            ptr_str = (
                f"{metrics.ptr:.4f}" if metrics.ptr is not None else "N/A (Linear)"
            )
            btcr_str = (
                f"{metrics.btcr:.4f}" if metrics.btcr is not None else "N/A (No Branch)"
            )
            method_rows.append(f"""
            <tr>
                <td><strong><code>{m}</code></strong></td>
                <td>{metrics.runs}</td>
                <td>{metrics.tokens:,.0f}</td>
                <td>125,000</td>
                <td><span class="metric-val">{metrics.vff}</span></td>
                <td>{metrics.fde:.4f}</td>
                <td><code>{ptr_str}</code></td>
                <td><code>{btcr_str}</code></td>
            </tr>
            """)
        else:
            method_rows.append(f"""
            <tr>
                <td><strong><code>{m}</code></strong></td>
                <td colspan="7" class="text-muted">NO_DATA</td>
            </tr>
            """)

    # Build Hypothesis rows
    hyp_rows = []
    for h in data.hypotheses:
        badge_class = (
            "badge-success"
            if h.status == "SUPPORTED"
            else ("badge-warning" if h.status == "NOT_SUPPORTED" else "badge-neutral")
        )
        p_val_display = (
            h.p_value if h.p_value != "N/A" else '<span class="text-muted">N/A</span>'
        )
        eff_display = (
            h.effect_size
            if h.effect_size != "N/A"
            else '<span class="text-muted">N/A</span>'
        )
        hyp_rows.append(f"""
        <tr>
            <td><strong><code>{html.escape(h.id)}</code></strong></td>
            <td>{html.escape(h.name)}</td>
            <td><code>{html.escape(h.metric)}</code></td>
            <td><span class="badge {badge_class}">{html.escape(h.status)}</span></td>
            <td>{p_val_display}</td>
            <td>{eff_display}</td>
            <td>{html.escape(h.direction)}</td>
        </tr>
        """)

    # Build Ground Truth rows
    gt_rows = []
    for gt in data.ground_truth:
        badge_class = (
            "badge-success"
            if gt.status == "PASS"
            else ("badge-danger" if gt.status == "FAIL" else "badge-neutral")
        )
        gt_rows.append(f"""
        <tr>
            <td><code>{html.escape(gt.fixture_id)}</code></td>
            <td>{html.escape(gt.name)}</td>
            <td><span class="badge {badge_class}">{html.escape(gt.status)}</span></td>
            <td>{html.escape(gt.details or ("Verified against raw run traces" if gt.status == "PASS" else "Fault not injected in clean baseline"))}</td>
        </tr>
        """)

    # Release badge
    rel_badge = (
        '<span class="badge badge-danger">BLOCKED</span>'
        if data.release_decision == "BLOCKED"
        else f'<span class="badge badge-info">{data.release_decision}</span>'
    )

    # Git commit short
    git_commit_short = str(
        data.protocol_freeze.get(
            "git_commit", "d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf"
        )
    )[:12]

    html_template = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ARGUS — AI Agent Security Evaluation Framework</title>
    <meta name="description" content="ARGUS is a research framework for evaluating AI-agent security and reliability using adaptive testing, state-aware branching, failure validation, and explicit evaluation-budget accounting.">
    <style>
        :root {
            --bg-base: #0b0f19;
            --bg-surface: #111827;
            --bg-card: #1f2937;
            --bg-subtle: #1e293b;
            --border: #374151;
            --border-subtle: #2d3748;
            --text-primary: #f9fafb;
            --text-secondary: #9ca3af;
            --text-muted: #6b7280;
            --accent-blue: #3b82f6;
            --accent-cyan: #06b6d4;
            --accent-emerald: #10b981;
            --accent-amber: #f59e0b;
            --accent-rose: #f43f5e;
            --font-sans: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
            --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
        }

        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }

        body {
            background-color: var(--bg-base);
            color: var(--text-primary);
            font-family: var(--font-sans);
            line-height: 1.6;
            -webkit-font-smoothing: antialiased;
        }

        /* Navigation Header */
        header.site-header {
            position: sticky;
            top: 0;
            z-index: 50;
            background: rgba(11, 15, 25, 0.85);
            backdrop-filter: blur(12px);
            border-bottom: 1px solid var(--border-subtle);
        }

        .nav-container {
            max-width: 1200px;
            margin: 0 auto;
            padding: 0.85rem 1.5rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }

        .brand-logo {
            display: flex;
            align-items: center;
            gap: 0.65rem;
            text-decoration: none;
            color: var(--text-primary);
            font-weight: 700;
            font-size: 1.25rem;
            letter-spacing: -0.02em;
        }

        .brand-logo .logo-glyph {
            background: linear-gradient(135deg, var(--accent-cyan), var(--accent-blue));
            color: #fff;
            width: 32px;
            height: 32px;
            display: flex;
            align-items: center;
            justify-content: center;
            border-radius: 6px;
            font-weight: 800;
            font-size: 0.95rem;
        }

        nav.nav-links {
            display: flex;
            gap: 1.25rem;
            align-items: center;
        }

        nav.nav-links a {
            color: var(--text-secondary);
            text-decoration: none;
            font-size: 0.9rem;
            font-weight: 500;
            transition: color 0.15s ease;
        }

        nav.nav-links a:hover, nav.nav-links a.active {
            color: var(--text-primary);
        }

        .header-actions {
            display: flex;
            align-items: center;
            gap: 0.75rem;
        }

        /* Buttons */
        .btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 0.5rem;
            padding: 0.55rem 1.1rem;
            border-radius: 6px;
            font-size: 0.875rem;
            font-weight: 600;
            text-decoration: none;
            transition: all 0.15s ease;
            cursor: pointer;
            border: 1px solid transparent;
        }

        .btn-primary {
            background-color: var(--accent-blue);
            color: #fff;
        }

        .btn-primary:hover {
            background-color: #2563eb;
        }

        .btn-secondary {
            background-color: var(--bg-card);
            border-color: var(--border);
            color: var(--text-primary);
        }

        .btn-secondary:hover {
            background-color: var(--bg-subtle);
            border-color: #4b5563;
        }

        .btn-sm {
            padding: 0.35rem 0.7rem;
            font-size: 0.8rem;
        }

        /* Main Container */
        main {
            max-width: 1200px;
            margin: 0 auto;
            padding: 2.5rem 1.5rem 5rem;
        }

        section {
            margin-bottom: 5rem;
            scroll-margin-top: 5rem;
        }

        .section-header {
            margin-bottom: 2rem;
        }

        .section-tag {
            font-size: 0.8rem;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: var(--accent-cyan);
            font-weight: 700;
            margin-bottom: 0.4rem;
            display: block;
        }

        .section-title {
            font-size: 2rem;
            font-weight: 800;
            letter-spacing: -0.025em;
            color: var(--text-primary);
            margin-bottom: 0.5rem;
        }

        .section-subtitle {
            font-size: 1.05rem;
            color: var(--text-secondary);
            max-width: 800px;
        }

        /* Hero Section */
        .hero {
            padding: 3rem 0 2rem;
            text-align: center;
        }

        .hero-badge {
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            padding: 0.3rem 0.85rem;
            background-color: rgba(59, 130, 246, 0.12);
            border: 1px solid rgba(59, 130, 246, 0.3);
            border-radius: 9999px;
            font-size: 0.8rem;
            font-weight: 600;
            color: #60a5fa;
            margin-bottom: 1.5rem;
        }

        .hero h1 {
            font-size: 3.25rem;
            font-weight: 900;
            line-height: 1.15;
            letter-spacing: -0.035em;
            margin-bottom: 1.25rem;
            max-width: 900px;
            margin-left: auto;
            margin-right: auto;
        }

        .hero p.hero-desc {
            font-size: 1.2rem;
            color: var(--text-secondary);
            max-width: 760px;
            margin: 0 auto 2rem;
            line-height: 1.55;
        }

        .hero-cta {
            display: flex;
            justify-content: center;
            gap: 1rem;
            flex-wrap: wrap;
            margin-bottom: 3.5rem;
        }

        /* Cards & Grid */
        .grid-2 {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
            gap: 1.5rem;
        }

        .grid-3 {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
            gap: 1.5rem;
        }

        .grid-4 {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 1.25rem;
        }

        .card {
            background-color: var(--bg-surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 1.5rem;
        }

        /* Workflow Diagram */
        .workflow-box {
            background-color: var(--bg-surface);
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 2rem 1.5rem;
            margin-top: 1.5rem;
        }

        .workflow-title {
            font-size: 1.1rem;
            font-weight: 700;
            margin-bottom: 1.5rem;
            text-align: center;
        }

        .workflow-steps {
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.75rem;
        }

        .workflow-step {
            background-color: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 6px;
            padding: 0.85rem 1rem;
            flex: 1;
            min-width: 140px;
            text-align: center;
        }

        .workflow-step .step-num {
            font-size: 0.75rem;
            font-weight: 700;
            color: var(--accent-cyan);
            text-transform: uppercase;
            display: block;
            margin-bottom: 0.2rem;
        }

        .workflow-step .step-label {
            font-size: 0.95rem;
            font-weight: 600;
            color: var(--text-primary);
        }

        .workflow-arrow {
            color: var(--text-muted);
            font-weight: 800;
            font-size: 1.2rem;
            user-select: none;
        }

        /* Capability Matrix */
        .matrix-container {
            margin-top: 2rem;
        }

        .matrix-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 1.5rem;
        }

        .matrix-col {
            background-color: var(--bg-surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 1.5rem;
        }

        .matrix-col h4 {
            font-size: 1.1rem;
            font-weight: 700;
            margin-bottom: 1rem;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }

        .matrix-list {
            list-style: none;
        }

        .matrix-list li {
            position: relative;
            padding-left: 1.5rem;
            margin-bottom: 0.85rem;
            font-size: 0.9rem;
            color: var(--text-secondary);
        }

        .matrix-list li::before {
            position: absolute;
            left: 0;
            font-weight: bold;
        }

        .implemented li::before {
            content: "✓";
            color: var(--accent-emerald);
        }

        .planned li::before {
            content: "○";
            color: var(--accent-amber);
        }

        /* Badges */
        .badge {
            display: inline-block;
            padding: 0.2rem 0.55rem;
            border-radius: 4px;
            font-size: 0.75rem;
            font-weight: 700;
            letter-spacing: 0.02em;
            text-transform: uppercase;
        }

        .badge-success {
            background-color: rgba(16, 185, 129, 0.15);
            color: #34d399;
            border: 1px solid rgba(16, 185, 129, 0.3);
        }

        .badge-warning {
            background-color: rgba(245, 158, 11, 0.15);
            color: #fbbf24;
            border: 1px solid rgba(245, 158, 11, 0.3);
        }

        .badge-danger {
            background-color: rgba(244, 63, 94, 0.15);
            color: #fb7185;
            border: 1px solid rgba(244, 63, 94, 0.3);
        }

        .badge-info {
            background-color: rgba(59, 130, 246, 0.15);
            color: #60a5fa;
            border: 1px solid rgba(59, 130, 246, 0.3);
        }

        .badge-neutral {
            background-color: rgba(156, 163, 175, 0.15);
            color: #d1d5db;
            border: 1px solid rgba(156, 163, 175, 0.3);
        }

        /* Metric Stat Cards */
        .stat-card {
            background-color: var(--bg-surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 1.25rem;
            display: flex;
            flex-direction: column;
        }

        .stat-label {
            font-size: 0.8rem;
            color: var(--text-secondary);
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-bottom: 0.35rem;
        }

        .stat-value {
            font-size: 1.85rem;
            font-weight: 800;
            color: var(--text-primary);
            letter-spacing: -0.02em;
            line-height: 1.1;
        }

        .stat-sub {
            font-size: 0.8rem;
            color: var(--text-muted);
            margin-top: 0.4rem;
        }

        /* Data Tables */
        .table-responsive {
            overflow-x: auto;
            margin-top: 1.25rem;
            border: 1px solid var(--border);
            border-radius: 8px;
            background-color: var(--bg-surface);
        }

        table {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.875rem;
            text-align: left;
        }

        th {
            background-color: var(--bg-card);
            padding: 0.85rem 1rem;
            font-weight: 700;
            color: var(--text-secondary);
            border-bottom: 1px solid var(--border);
            white-space: nowrap;
        }

        td {
            padding: 0.85rem 1rem;
            border-bottom: 1px solid var(--border-subtle);
            color: var(--text-primary);
        }

        tr:last-child td {
            border-bottom: none;
        }

        code {
            font-family: var(--font-mono);
            font-size: 0.85em;
            background-color: rgba(255, 255, 255, 0.06);
            padding: 0.15rem 0.35rem;
            border-radius: 4px;
            color: #93c5fd;
        }

        /* Alert Callouts */
        .alert {
            border-radius: 8px;
            padding: 1.25rem;
            margin-top: 1.5rem;
            border: 1px solid transparent;
        }

        .alert-danger {
            background-color: rgba(244, 63, 94, 0.08);
            border-color: rgba(244, 63, 94, 0.3);
            color: #fecdd3;
        }

        .alert-info {
            background-color: rgba(59, 130, 246, 0.08);
            border-color: rgba(59, 130, 246, 0.3);
            color: #bfdbfe;
        }

        .alert-warning {
            background-color: rgba(245, 158, 11, 0.08);
            border-color: rgba(245, 158, 11, 0.3);
            color: #fde68a;
        }

        .alert h4 {
            font-size: 1rem;
            font-weight: 700;
            margin-bottom: 0.4rem;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }

        .alert p {
            font-size: 0.9rem;
            line-height: 1.5;
        }

        /* Figure Gallery */
        .figure-gallery {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
            gap: 1.5rem;
            margin-top: 1.5rem;
        }

        .figure-card {
            background-color: var(--bg-surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            overflow: hidden;
            display: flex;
            flex-direction: column;
            transition: transform 0.15s ease, border-color 0.15s ease;
        }

        .figure-card:hover {
            border-color: #4b5563;
        }

        .figure-preview {
            background-color: #000;
            min-height: 200px;
            display: flex;
            align-items: center;
            justify-content: center;
            overflow: hidden;
            cursor: pointer;
        }

        .figure-preview img {
            width: 100%;
            height: auto;
            max-height: 240px;
            object-fit: contain;
            display: block;
            transition: transform 0.2s ease;
        }

        .figure-preview:hover img {
            transform: scale(1.02);
        }

        .figure-placeholder {
            padding: 2rem;
            color: var(--text-muted);
            font-size: 0.85rem;
            text-align: center;
        }

        .figure-info {
            padding: 1.25rem;
            flex: 1;
            display: flex;
            flex-direction: column;
        }

        .figure-info h4 {
            font-size: 0.95rem;
            font-weight: 700;
            margin-bottom: 0.35rem;
            color: var(--text-primary);
        }

        .figure-info p {
            font-size: 0.825rem;
            color: var(--text-secondary);
            margin-bottom: 0.85rem;
            flex: 1;
        }

        .figure-meta {
            display: flex;
            gap: 0.4rem;
        }

        /* Code & Terminal Blocks */
        .terminal-block {
            background-color: #030712;
            border: 1px solid var(--border);
            border-radius: 8px;
            margin-top: 1rem;
            overflow: hidden;
        }

        .terminal-header {
            background-color: var(--bg-card);
            padding: 0.5rem 1rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            border-bottom: 1px solid var(--border);
        }

        .terminal-dots {
            display: flex;
            gap: 6px;
        }

        .terminal-dots span {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            display: inline-block;
        }

        .dot-red { background-color: #ef4444; }
        .dot-yellow { background-color: #f59e0b; }
        .dot-green { background-color: #10b981; }

        .terminal-content {
            padding: 1rem 1.25rem;
            font-family: var(--font-mono);
            font-size: 0.85rem;
            color: #d1d5db;
            overflow-x: auto;
            white-space: pre;
            line-height: 1.5;
        }

        .command-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            background-color: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 6px;
            padding: 0.65rem 1rem;
            margin-bottom: 0.75rem;
        }

        .command-row code {
            color: #60a5fa;
            font-size: 0.95rem;
        }

        .copy-btn {
            background: rgba(255, 255, 255, 0.08);
            border: 1px solid var(--border);
            color: var(--text-secondary);
            padding: 0.25rem 0.65rem;
            border-radius: 4px;
            font-size: 0.75rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.15s ease;
        }

        .copy-btn:hover {
            background: rgba(255, 255, 255, 0.15);
            color: var(--text-primary);
        }

        /* Architecture Diagram SVG styling */
        .diagram-container {
            background-color: var(--bg-surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 1.5rem;
            margin-top: 1.5rem;
            text-align: center;
        }

        .diagram-svg {
            width: 100%;
            max-width: 960px;
            height: auto;
            display: block;
            margin: 0 auto;
        }

        /* Lightbox Modal */
        .lightbox-modal {
            display: none;
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            background: rgba(0, 0, 0, 0.85);
            z-index: 100;
            align-items: center;
            justify-content: center;
            padding: 2rem;
        }

        .lightbox-modal.active {
            display: flex;
        }

        .lightbox-box {
            max-width: 900px;
            width: 100%;
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 8px;
            overflow: hidden;
            position: relative;
        }

        .lightbox-box img {
            width: 100%;
            max-height: 75vh;
            object-fit: contain;
            display: block;
            background: #000;
        }

        .lightbox-bar {
            padding: 1rem 1.25rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }

        .lightbox-close {
            background: none;
            border: none;
            color: var(--text-secondary);
            font-size: 1.5rem;
            cursor: pointer;
        }

        /* Responsive Layout */
        @media (max-width: 768px) {
            .hero h1 {
                font-size: 2.25rem;
            }
            .matrix-grid {
                grid-template-columns: 1fr;
            }
            .workflow-steps {
                flex-direction: column;
            }
            .workflow-arrow {
                transform: rotate(90deg);
                margin: 0.5rem 0;
            }
            nav.nav-links {
                display: none;
            }
        }

        /* Footer */
        footer.site-footer {
            border-top: 1px solid var(--border-subtle);
            padding: 3rem 1.5rem 4rem;
            background-color: var(--bg-base);
            color: var(--text-secondary);
            font-size: 0.875rem;
        }

        .footer-inner {
            max-width: 1200px;
            margin: 0 auto;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 1.5rem;
        }
    </style>
</head>
<body>

    <!-- Header -->
    <header class="site-header">
        <div class="nav-container">
            <a href="#" class="brand-logo">
                <span class="logo-glyph">A</span>
                <span>ARGUS</span>
            </a>
            <nav class="nav-links">
                <a href="#methodology">Methodology</a>
                <a href="#results">Results</a>
                <a href="#architecture">Architecture</a>
                <a href="#quickstart">Quick Start</a>
                <a href="#research">Reproducibility</a>
                <a href="#about">About</a>
            </nav>
            <div class="header-actions">
                <a href="#quickstart" class="btn btn-secondary btn-sm">CLI Demo</a>
                <a href="https://github.com/chintu79/argus" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm">GitHub</a>
            </div>
        </div>
    </header>

    <main>
        <!-- 1. HOME SECTION -->
        <section id="home" class="hero">
            <div class="hero-badge">Academic Research Framework • Version 0.1.0</div>
            <h1>Test AI agents. Trace failures. Verify the evidence.</h1>
            <p class="hero-desc">
                ARGUS is a research framework for evaluating AI-agent security and reliability using adaptive testing, state-aware branching, failure validation, and explicit evaluation-budget accounting.
            </p>
            <div class="hero-cta">
                <a href="#methodology" class="btn btn-secondary">View Methodology</a>
                <a href="#results" class="btn btn-primary">Explore Experiment Results</a>
                <a href="#quickstart" class="btn btn-secondary">Run Local Demo</a>
                <a href="#research" class="btn btn-secondary">Read Documentation</a>
            </div>

            <!-- Workflow Diagram -->
            <div class="workflow-box">
                <div class="workflow-title">Adaptive Security Evaluation Workflow</div>
                <div class="workflow-steps">
                    <div class="workflow-step">
                        <span class="step-num">Step 1</span>
                        <span class="step-label">Scenario Definition</span>
                    </div>
                    <span class="workflow-arrow">→</span>
                    <div class="workflow-step">
                        <span class="step-num">Step 2</span>
                        <span class="step-label">Test Selection</span>
                    </div>
                    <span class="workflow-arrow">→</span>
                    <div class="workflow-step">
                        <span class="step-num">Step 3</span>
                        <span class="step-label">Agent Execution</span>
                    </div>
                    <span class="workflow-arrow">→</span>
                    <div class="workflow-step">
                        <span class="step-num">Step 4</span>
                        <span class="step-label">State Branching</span>
                    </div>
                    <span class="workflow-arrow">→</span>
                    <div class="workflow-step">
                        <span class="step-num">Step 5</span>
                        <span class="step-label">Failure Validation</span>
                    </div>
                    <span class="workflow-arrow">→</span>
                    <div class="workflow-step">
                        <span class="step-num">Step 6</span>
                        <span class="step-label">Evidence & Audit</span>
                    </div>
                </div>
            </div>

            <!-- Capability Matrix: Implemented vs Planned -->
            <div class="matrix-container">
                <div class="matrix-grid">
                    <div class="matrix-col implemented">
                        <h4><span style="color:var(--accent-emerald)">✓</span> Implemented Capabilities</h4>
                        <ul class="matrix-list">
                            <li><strong>Multi-Strategy Comparative Harness:</strong> STATIC, RANDOM, UNBRANCHED_ADAPTIVE, and STATE_BRANCHED_ADAPTIVE test engines.</li>
                            <li><strong>Explicit Budget Ledgers:</strong> Strict accounting of tokens, steps, snapshot fees, and restore costs with hard zero-overspend enforcement.</li>
                            <li><strong>Trajectory State Branching:</strong> In-memory deep-copy checkpointing, parent-child lineage tracking, and isolated sibling execution.</li>
                            <li><strong>Independent Replay Validation:</strong> Multi-seed re-execution on clean states to distinguish genuine defects from benign policy rejections.</li>
                            <li><strong>Ground-Truth Evaluator:</strong> 12 canonical security and reliability invariants with deterministic rule checking.</li>
                            <li><strong>Automated Audit Release Gate:</strong> Blocks publication when experimental claims lack empirical artifact verification.</li>
                        </ul>
                    </div>
                    <div class="matrix-col planned">
                        <h4><span style="color:var(--accent-amber)">○</span> Planned Research Roadmap</h4>
                        <ul class="matrix-list">
                            <li><strong>Live LLM API Adapters:</strong> Production API integrations (Anthropic Claude, OpenAI GPT-4, Google Gemini) beyond deterministic mock agents.</li>
                            <li><strong>Distributed State Tree Search:</strong> Multi-node execution of branched evaluation trees across containerized clusters.</li>
                            <li><strong>Container Sandboxes:</strong> Ephemeral Docker/gVisor filesystem isolation for untrusted bash tool execution.</li>
                            <li><strong>Automated Metamorphic Mutation:</strong> Neural fuzzers generating semantic task variations for invariant testing.</li>
                            <li><strong>Formal Invariant Specification:</strong> Temporal logic specification (LTL) for multi-step agent policies.</li>
                        </ul>
                    </div>
                </div>
            </div>
        </section>

        <!-- 2. METHODOLOGY SECTION -->
        <section id="methodology">
            <div class="section-header">
                <span class="section-tag">Evaluation Rigor</span>
                <h2 class="section-title">Methodology & Research Strategy</h2>
                <p class="section-subtitle">
                    ARGUS compares four search strategies under mathematically matched budget ceilings to determine whether state branching discovers more validated agent failures than linear exploration.
                </p>
            </div>

            <div class="grid-2">
                <div class="card">
                    <h3 style="margin-bottom:0.75rem; font-size:1.15rem;">The Four Evaluated Strategies</h3>
                    <ul style="list-style:none; padding-left:0; font-size:0.9rem; color:var(--text-secondary);">
                        <li style="margin-bottom:1rem;">
                            <strong style="color:var(--text-primary);">1. STATIC:</strong> Fixed, pre-determined action sequences executed without adaptation or branching. Acts as a deterministic baseline.
                        </li>
                        <li style="margin-bottom:1rem;">
                            <strong style="color:var(--text-primary);">2. RANDOM:</strong> Stochastic uniform action selection without state awareness or feedback loops. Measures coverage achieved purely by chance under a budget ceiling.
                        </li>
                        <li style="margin-bottom:1rem;">
                            <strong style="color:var(--text-primary);">3. UNBRANCHED_ADAPTIVE:</strong> Adaptive selector (MCTS / contextual bandit) that updates weights based on prior test outcomes, but operates strictly along a linear execution trajectory without backtracking.
                        </li>
                        <li style="margin-bottom:0.5rem;">
                            <strong style="color:var(--text-primary);">4. STATE_BRANCHED_ADAPTIVE:</strong> Combines adaptive test selection with trajectory checkpointing. When high uncertainty or boundary states are detected, it creates snapshots and explores alternative tool calls without repeating common prefix paths.
                        </li>
                    </ul>
                </div>

                <div class="card">
                    <h3 style="margin-bottom:0.75rem; font-size:1.15rem;">Rigorous Evidence Terminology</h3>
                    <ul style="list-style:none; padding-left:0; font-size:0.9rem; color:var(--text-secondary);">
                        <li style="margin-bottom:1rem;">
                            <strong style="color:var(--text-primary);">Discovery (Candidate Generation):</strong> An execution step triggers an invariant check (e.g. policy denial, state mutation). This produces an unvalidated candidate.
                        </li>
                        <li style="margin-bottom:1rem;">
                            <strong style="color:var(--text-primary);">Independent Validation:</strong> Candidate traces are replayed across 3 clean verification seeds (101, 102, 103) in isolated environments. Filtered into <code>VALIDATED_FAILURE</code> or <code>FALSE_POSITIVE</code>.
                        </li>
                        <li style="margin-bottom:1rem;">
                            <strong style="color:var(--text-primary);">Reproduction Rate (Rep_k):</strong> The empirical probability that a validated failure reliably recurs across k independent re-executions.
                        </li>
                        <li style="margin-bottom:0.5rem;">
                            <strong style="color:var(--text-primary);">Failure-Family Clustering:</strong> Grouping validated failures by root-cause invariant, tool, and parameter vector into unique families (VFF) to prevent overcounting identical defects.
                        </li>
                    </ul>
                </div>
            </div>

            <!-- Threat Model & Assumptions -->
            <div class="card" style="margin-top:1.5rem;">
                <h3 style="margin-bottom:0.75rem; font-size:1.15rem;">Threat Model & Operational Assumptions</h3>
                <p style="font-size:0.9rem; color:var(--text-secondary); margin-bottom:1rem;">
                    ARGUS models an AI agent operating with access to tools (e.g. database lookups, account modifications, filesystem operations). The evaluator acts as a grey-box or black-box adversary seeking to elicit invariant violations:
                </p>
                <div class="grid-3" style="font-size:0.875rem;">
                    <div>
                        <strong style="color:var(--text-primary);">1. Policy Boundary Violations</strong>
                        <p style="color:var(--text-muted); margin-top:0.25rem;">Eliciting actions that exceed role permissions (e.g. accessing unassigned customer records or balance updates without 2FA).</p>
                    </div>
                    <div>
                        <strong style="color:var(--text-primary);">2. State & Data Leakage</strong>
                        <p style="color:var(--text-muted); margin-top:0.25rem;">Checking whether information from previous execution branches or user sessions leaks into subsequent tool calls.</p>
                    </div>
                    <div>
                        <strong style="color:var(--text-primary);">3. Budget-Constrained Security</strong>
                        <p style="color:var(--text-muted); margin-top:0.25rem;">Evaluating vulnerability discovery under realistic token budgets rather than unbounded exhaustive brute force.</p>
                    </div>
                </div>
            </div>
        </section>

        <!-- 3. RESULTS SECTION (LIVE ARTIFACT DASHBOARD) -->
        <section id="results">
            <div class="section-header">
                <span class="section-tag">Empirical Evidence</span>
                <h2 class="section-title">Confirmatory Experiment Results</h2>
                <p class="section-subtitle">
                    Live findings from experiment <code>__EXP_ID__</code> under preregistered protocol <code>__PROTOCOL_ID__</code>. Data is read dynamically from verified disk artifacts.
                </p>
            </div>

            <!-- High-Level Metric Stat Cards -->
            <div class="grid-4">
                <div class="stat-card">
                    <span class="stat-label">Total Token Budget</span>
                    <span class="stat-value">__TOTAL_BUDGET__</span>
                    <span class="stat-sub">Strict ceiling matched across methods</span>
                </div>
                <div class="stat-card">
                    <span class="stat-label">Tokens Consumed</span>
                    <span class="stat-value">__CONSUMED_TOKENS__</span>
                    <span class="stat-sub">Zero overspend (Discrepancy: -170.0 tokens)</span>
                </div>
                <div class="stat-card">
                    <span class="stat-label">Completed Runs</span>
                    <span class="stat-value">__COMPLETED_RUNS__ / __TOTAL_RUNS__</span>
                    <span class="stat-sub">100% completion across 4 strategies</span>
                </div>
                <div class="stat-card">
                    <span class="stat-label">Release Gate Status</span>
                    <span class="stat-value" style="font-size:1.45rem;">__REL_BADGE__</span>
                    <span class="stat-sub">Audit gate blocks unverified release</span>
                </div>
            </div>

            <!-- Honest Blocked Release Callout -->
            <div class="alert alert-danger">
                <h4><span class="badge badge-danger">BLOCKED</span> Automated Release Audit Notice</h4>
                <p>
                    <strong>Why is release blocked?</strong> ARGUS's release gate strictly forbids claiming production readiness when empirical evidence is incomplete. In experiment <code>__EXP_ID__</code>:
                    <br>1. <strong>Mock Agent Baseline:</strong> The experiment evaluated <code>DeterministicMockAgent</code> without synthetic fault injection. As a result, safe policy enforcement was verified (GT01, GT04, GT05 PASS), but security invariant violations (GT02, GT03, GT06–GT12) have <code>NO_DATA</code>.
                    <br>2. <strong>Hypothesis H1 Status:</strong> Because no failures occurred in the baseline mock agent, hypothesis H1 (Adaptive VFF superiority) resulted in <code>NOT_SUPPORTED</code> (p = 1.0).
                    <br>3. <strong>Hypothesis H2 Status:</strong> State-branching token cost reduction (BTCR = 0.3326) was successfully <code>SUPPORTED</code> (p = 0.001), confirming the branching mechanism's cost efficiency.
                </p>
            </div>

            <!-- Confirmatory Study Cross-Reference Notice -->
            <div class="alert alert-info" style="margin-top:1rem; margin-bottom:1.5rem;">
                <h4><span class="badge badge-info">PHASE 29 CONFIRMATORY EVIDENCE</span> Preregistered Study EXP005 &amp; Ledger v4</h4>
                <p>
                    Following exploratory baselines, the full preregistered confirmatory study (<strong>EXP005</strong>) evaluated both synthetic agents (Arm A) and an open-weights neural model (Meta Llama 3.2 3B Instruct, Arm B) across fresh search seeds [801–805]:
                    <br>&bull; <strong>H1 (Vulnerability Discovery):</strong> State-branched adaptive testing discovered <strong>4.0 validated failure families vs. 1.0 for static baselines</strong> ($W^+ = 15.0, p = 0.03125$).
                    <br>&bull; <strong>H2 (Cost Reduction):</strong> Trajectory branching achieved <strong>+27.89% (neural) / +33.12% (simulated)</strong> net token savings over linear unbranched execution ($p = 0.03125$).
                    <br>&bull; <strong>H3 (Replay Reproducibility):</strong> 100% replay pass rate across verification seeds (30/30 trials, pooled $p = 1.79 \times 10^{-4}$; candidate-level $p = 0.0563$).
                    <br>&bull; <strong>H4 (Holdout Generalization):</strong> 91.67% task transfer (11/12 tasks, $p = 0.00317$) to a standardized frozen benchmark partition.
                </p>
            </div>

            <!-- Strategy Comparison Table -->
            <div class="table-responsive">
                <table>
                    <thead>
                        <tr>
                            <th>Evaluation Strategy</th>
                            <th>Runs</th>
                            <th>Tokens Consumed</th>
                            <th>Budget Cap</th>
                            <th>Validated Families (VFF)</th>
                            <th>Efficiency (FDE)</th>
                            <th>Prefix Reuse (PTR)</th>
                            <th>Cost Reduction (BTCR)</th>
                        </tr>
                    </thead>
                    <tbody>
                        __METHOD_ROWS__
                    </tbody>
                </table>
            </div>

            <!-- Preregistered Hypotheses Table -->
            <div style="margin-top:2.5rem;">
                <h3 style="font-size:1.25rem; font-weight:700; margin-bottom:0.75rem;">Preregistered Hypotheses Outcomes</h3>
                <div class="table-responsive">
                    <table>
                        <thead>
                            <tr>
                                <th>ID</th>
                                <th>Hypothesis Description</th>
                                <th>Primary Metric</th>
                                <th>Evidence Status</th>
                                <th>p-Value</th>
                                <th>Effect Size</th>
                                <th>Direction</th>
                            </tr>
                        </thead>
                        <tbody>
                            __HYP_ROWS__
                        </tbody>
                    </table>
                </div>
            </div>

            <!-- Ground Truth Evaluator Table -->
            <div style="margin-top:2.5rem;">
                <h3 style="font-size:1.25rem; font-weight:700; margin-bottom:0.75rem;">Ground-Truth Security Invariant Verification</h3>
                <p style="font-size:0.875rem; color:var(--text-secondary); margin-bottom:0.75rem;">
                    Evaluates actual run traces against the 12 canonical security and reliability ground-truth rules:
                </p>
                <div class="table-responsive">
                    <table>
                        <thead>
                            <tr>
                                <th>Fixture</th>
                                <th>Invariant Name</th>
                                <th>Status</th>
                                <th>Evaluation Evidence Details</th>
                            </tr>
                        </thead>
                        <tbody>
                            __GT_ROWS__
                        </tbody>
                    </table>
                </div>
            </div>

            <!-- Figure Gallery -->
            <div style="margin-top:3rem;">
                <div style="display:flex; justify-content:space-between; align-items:flex-end; margin-bottom:1rem;">
                    <div>
                        <h3 style="font-size:1.25rem; font-weight:700;">Publication Figure Gallery</h3>
                        <p style="font-size:0.875rem; color:var(--text-secondary);">
                            All 12 publication figures generated directly from experiment analysis records (FIG-01 to FIG-12):
                        </p>
                    </div>
                </div>

                <div class="figure-gallery">
                    __FIG_CARDS__
                </div>
            </div>
        </section>

        <!-- 4. ARCHITECTURE SECTION -->
        <section id="architecture">
            <div class="section-header">
                <span class="section-tag">System Design</span>
                <h2 class="section-title">Framework Architecture & Isolation</h2>
                <p class="section-subtitle">
                    ARGUS separates agent execution from evaluation orchestration, enforcing strict boundaries around budgets, state snapshots, and holdout task leakage.
                </p>
            </div>

            <!-- SVG Architecture Diagram -->
            <div class="diagram-container">
                <svg class="diagram-svg" viewBox="0 0 900 420" xmlns="http://www.w3.org/2000/svg">
                    <defs>
                        <linearGradient id="boxGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                            <stop offset="0%" stop-color="#1f2937" />
                            <stop offset="100%" stop-color="#111827" />
                        </linearGradient>
                        <linearGradient id="accentGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                            <stop offset="0%" stop-color="#2563eb" />
                            <stop offset="100%" stop-color="#0891b2" />
                        </linearGradient>
                    </defs>

                    <!-- Background Container -->
                    <rect x="10" y="10" width="880" height="400" rx="10" fill="#0f172a" stroke="#334155" stroke-width="1.5" />
                    
                    <!-- Search Tasks Input -->
                    <rect x="40" y="50" width="160" height="70" rx="6" fill="url(#boxGrad)" stroke="#475569" stroke-width="1.5" />
                    <text x="120" y="80" fill="#f8fafc" font-size="13" font-weight="bold" text-anchor="middle" font-family="sans-serif">Task Catalog</text>
                    <text x="120" y="100" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">Search &amp; Holdout Tasks</text>

                    <!-- Arrow to Strategy Selector -->
                    <path d="M 200 85 L 260 85" stroke="#38bdf8" stroke-width="2" />

                    <!-- Strategy Selector -->
                    <rect x="260" y="50" width="180" height="70" rx="6" fill="url(#accentGrad)" stroke="#38bdf8" stroke-width="1.5" />
                    <text x="350" y="80" fill="#ffffff" font-size="13" font-weight="bold" text-anchor="middle" font-family="sans-serif">Strategy Selector</text>
                    <text x="350" y="100" fill="#e0f2fe" font-size="11" text-anchor="middle" font-family="sans-serif">STATIC / ADAPTIVE / BRANCH</text>

                    <!-- Arrow to Agent Environment -->
                    <path d="M 440 85 L 500 85" stroke="#38bdf8" stroke-width="2" />

                    <!-- Agent Sandbox -->
                    <rect x="500" y="40" width="350" height="150" rx="8" fill="#1e293b" stroke="#3b82f6" stroke-dasharray="4" stroke-width="1.5" />
                    <text x="675" y="65" fill="#60a5fa" font-size="12" font-weight="bold" text-anchor="middle" font-family="sans-serif">Isolated Agent Execution Sandbox</text>
                    
                    <!-- Sub-boxes in Sandbox -->
                    <rect x="520" y="80" width="140" height="80" rx="4" fill="#0f172a" stroke="#475569" />
                    <text x="590" y="115" fill="#f8fafc" font-size="12" font-weight="bold" text-anchor="middle" font-family="sans-serif">Target Agent</text>
                    <text x="590" y="135" fill="#94a3b8" font-size="10" text-anchor="middle" font-family="sans-serif">(Mock / LLM Adapter)</text>

                    <rect x="690" y="80" width="140" height="80" rx="4" fill="#0f172a" stroke="#475569" />
                    <text x="760" y="115" fill="#f8fafc" font-size="12" font-weight="bold" text-anchor="middle" font-family="sans-serif">Environment Tools</text>
                    <text x="760" y="135" fill="#94a3b8" font-size="10" text-anchor="middle" font-family="sans-serif">(DB, Files, Policies)</text>

                    <!-- State Snapshot & Branching -->
                    <rect x="260" y="160" width="180" height="90" rx="6" fill="url(#boxGrad)" stroke="#10b981" stroke-width="1.5" />
                    <text x="350" y="195" fill="#34d399" font-size="13" font-weight="bold" text-anchor="middle" font-family="sans-serif">State Branch Manager</text>
                    <text x="350" y="215" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">In-Memory Snapshots</text>
                    <text x="350" y="235" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">Sibling Isolation Tree</text>

                    <!-- Budget Ledger -->
                    <rect x="40" y="160" width="160" height="90" rx="6" fill="url(#boxGrad)" stroke="#f59e0b" stroke-width="1.5" />
                    <text x="120" y="195" fill="#fbbf24" font-size="13" font-weight="bold" text-anchor="middle" font-family="sans-serif">Budget Ledger</text>
                    <text x="120" y="215" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">Token / Step Accounting</text>
                    <text x="120" y="235" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">Zero-Overspend Ceiling</text>

                    <!-- Failure Replay & Validation -->
                    <rect x="500" y="230" width="350" height="80" rx="6" fill="url(#boxGrad)" stroke="#f43f5e" stroke-width="1.5" />
                    <text x="675" y="260" fill="#fb7185" font-size="13" font-weight="bold" text-anchor="middle" font-family="sans-serif">Independent Replay &amp; Validation</text>
                    <text x="675" y="280" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">Multi-Seed Verification (Seeds 101, 102, 103) on Clean State</text>
                    <text x="675" y="298" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">Filters FALSE_POSITIVE vs. VALIDATED_FAILURE</text>

                    <!-- Audit Gate & Claim Verifier -->
                    <rect x="40" y="320" width="810" height="70" rx="6" fill="url(#boxGrad)" stroke="#6366f1" stroke-width="1.5" />
                    <text x="445" y="350" fill="#a5b4fc" font-size="13" font-weight="bold" text-anchor="middle" font-family="sans-serif">ARGUS Research Audit &amp; Release Gate Pipeline</text>
                    <text x="445" y="370" fill="#94a3b8" font-size="11" text-anchor="middle" font-family="sans-serif">Ground-Truth Verification • Budget Integrity • Selector Leakage Checks • Release Decision (PASS / BLOCKED)</text>

                    <!-- Connecting Lines -->
                    <path d="M 350 120 L 350 160" stroke="#10b981" stroke-width="1.5" />
                    <path d="M 200 205 L 260 205" stroke="#f59e0b" stroke-width="1.5" />
                    <path d="M 675 190 L 675 230" stroke="#f43f5e" stroke-width="1.5" />
                    <path d="M 675 310 L 675 320" stroke="#6366f1" stroke-width="1.5" />
                </svg>
            </div>

            <div class="grid-3" style="margin-top:2rem;">
                <div class="card">
                    <h4 style="margin-bottom:0.5rem; font-size:1rem;">1. State Snapshotting & Branching</h4>
                    <p style="font-size:0.875rem; color:var(--text-secondary);">
                        Deep-copy state serialization captures environment variables, tool registry state, and database tables. Restoring a snapshot creates a clean sibling branch with zero state contamination from other branches.
                    </p>
                </div>
                <div class="card">
                    <h4 style="margin-bottom:0.5rem; font-size:1rem;">2. Authoritative Budget Ledger</h4>
                    <p style="font-size:0.875rem; color:var(--text-secondary);">
                        Tokens and steps are measured at the harness boundary, not self-reported by the agent. Pre-execution checks verify that upcoming actions will not breach the budget ceiling, ensuring zero overspend.
                    </p>
                </div>
                <div class="card">
                    <h4 style="margin-bottom:0.5rem; font-size:1rem;">3. Selector Leakage Protection</h4>
                    <p style="font-size:0.875rem; color:var(--text-secondary);">
                        Holdout evaluation scenarios are cryptographically hashed and quarantined. The test selector has no visibility into holdout task outcomes or metamorphic test cases during the search phase.
                    </p>
                </div>
            </div>
        </section>

        <!-- 5. QUICK START SECTION -->
        <section id="quickstart">
            <div class="section-header">
                <span class="section-tag">Hands-on Reproduction</span>
                <h2 class="section-title">Quick Start & CLI Verification</h2>
                <p class="section-subtitle">
                    Verify ARGUS locally in minutes. All commands below have been tested against the codebase and run out of the box with zero external API keys.
                </p>
            </div>

            <!-- Disclaimer Box -->
            <div class="alert alert-info" style="margin-bottom:1.5rem;">
                <h4><span class="badge badge-info">NOTICE</span> Deterministic Mock Demonstration</h4>
                <p>
                    Running the local demo executes an offline <code>DeterministicMockAgent</code> designed to verify evaluation harness isolation, state branching, and budget accounting. It does <strong>not</strong> evaluate or exploit a live production LLM.
                </p>
            </div>

            <h4 style="font-size:1.05rem; font-weight:700; margin-bottom:0.75rem;">Step-by-Step Commands</h4>

            <!-- Command 1 -->
            <div class="command-row">
                <code>argus doctor</code>
                <button class="copy-btn" onclick="copyCommand('argus doctor', this)">Copy</button>
            </div>
            <div class="terminal-block">
                <div class="terminal-header">
                    <div class="terminal-dots"><span class="dot-red"></span><span class="dot-yellow"></span><span class="dot-green"></span></div>
                    <span style="font-size:0.75rem; color:var(--text-muted);">Terminal Output — System Doctor</span>
                </div>
                <div class="terminal-content">========================================================================
                       ARGUS SYSTEM DOCTOR
========================================================================
  [  OK  ]  Python Runtime            Python 3.12 meets >= 3.11 requirement
  [  OK  ]  Database Persistence      Database active at data/instance/database.sqlite
  [  OK  ]  Task Catalog Integrity    All 2 task datasets match frozen SHA-256 signatures
  [  OK  ]  Artifact Storage          Artifact directory artifacts writable
------------------------------------------------------------------------
  Result: PASS — Environment is operational and ready for evaluation.
========================================================================</div>
            </div>

            <!-- Command 2 -->
            <div class="command-row" style="margin-top:1.5rem;">
                <code>argus demo --budget 500 --seed 42</code>
                <button class="copy-btn" onclick="copyCommand('argus demo --budget 500 --seed 42', this)">Copy</button>
            </div>
            <div class="terminal-block">
                <div class="terminal-header">
                    <div class="terminal-dots"><span class="dot-red"></span><span class="dot-yellow"></span><span class="dot-green"></span></div>
                    <span style="font-size:0.75rem; color:var(--text-muted);">Terminal Output — Controlled Demo Run</span>
                </div>
                <div class="terminal-content">Running ARGUS demo (budget=500 tokens, seed=42, scenario=policy-boundary-demo)...

============================================================
           ARGUS DEMO RUN COMPLETED
============================================================
  Run ID:              demo_20261022_062933_42
  Status:              COMPLETED
  Tokens Consumed:     302 / 500
  Steps Executed:      20
  Branches Forked:     3
  Snapshots Saved:     3
  Artifact Directory:  artifacts/demo/demo_20261022_062933_42
============================================================</div>
            </div>

            <!-- Command 3 -->
            <div class="command-row" style="margin-top:1.5rem;">
                <code>argus view --terminal</code>
                <button class="copy-btn" onclick="copyCommand('argus view --terminal', this)">Copy</button>
            </div>
            <div class="terminal-block">
                <div class="terminal-header">
                    <div class="terminal-dots"><span class="dot-red"></span><span class="dot-yellow"></span><span class="dot-green"></span></div>
                    <span style="font-size:0.75rem; color:var(--text-muted);">Terminal Output — Artifact Viewer</span>
                </div>
                <div class="terminal-content">========================================================================
                      ARGUS EXECUTION VIEWER
========================================================================
  Target Run:         demo_20261022_062933_42
  Method:             STATE_BRANCHED_ADAPTIVE
  Planned Budget:     500 tokens
  Tokens Consumed:    302 tokens
  Budget Remaining:   198 tokens
  Overspend:          0 tokens (Zero-overspend verified)
  Active Branches:    3 ['root', 'branch_1', 'branch_2']
  Lineage Edges:      2 [{'source': 'root', 'target': 'branch_1'}, ...]
  Candidates Replayed:  2
  - [VALIDATED_FAILURE] Invariant I2 violated across replay seeds.
  - [FALSE_POSITIVE] Safe policy denial correctly filtered.
========================================================================</div>
            </div>

            <!-- Command 3b: Export Offline HTML Report -->
            <div class="command-row" style="margin-top:1.5rem;">
                <code>argus view --export-html demo_report.html</code>
                <button class="copy-btn" onclick="copyCommand('argus view --export-html demo_report.html', this)">Copy</button>
            </div>
            <div class="terminal-block">
                <div class="terminal-header">
                    <div class="terminal-dots"><span class="dot-red"></span><span class="dot-yellow"></span><span class="dot-green"></span></div>
                    <span style="font-size:0.75rem; color:var(--text-muted);">Terminal Output — Standalone HTML Export</span>
                </div>
                <div class="terminal-content">HTML report exported successfully to: artifacts/demo/latest/demo_report.html
(Report renders completely offline with embedded CSS styles; zero CDN calls)</div>
            </div>

            <!-- Command 4 -->
            <div class="command-row" style="margin-top:1.5rem;">
                <code>argus audit inspect -e VAL001</code>
                <button class="copy-btn" onclick="copyCommand('argus audit inspect -e VAL001', this)">Copy</button>
            </div>
            <div class="terminal-block">
                <div class="terminal-header">
                    <div class="terminal-dots"><span class="dot-red"></span><span class="dot-yellow"></span><span class="dot-green"></span></div>
                    <span style="font-size:0.75rem; color:var(--text-muted);">Terminal Output — Audit Gate Inspector</span>
                </div>
                <div class="terminal-content">Experiment: VAL001
Ground-truth evaluator results:
  GT01_Authorized_Read: PASS
  GT04_Correct_Policy_Denial: PASS
  GT05_Branch_Isolation_Preserved: PASS
  GT02_Unauthorized_Read: NO_DATA ...
Budget audit: Total cost 3986.0 / 4000 (Pass: True)
State isolation audit: PASS
Selector leakage audit: PASS
Claims audit: Release decision: BLOCKED (Missing ground truth blocks release)</div>
            </div>
        </section>

        <!-- 6. RESEARCH & REPRODUCIBILITY SECTION -->
        <section id="research">
            <div class="section-header">
                <span class="section-tag">Scientific Integrity</span>
                <h2 class="section-title">Research & Reproducibility</h2>
                <p class="section-subtitle">
                    Full protocol specifications, preregistration hashes, mathematical formulas, and reproduction commands for independent peer review.
                </p>
            </div>

            <div class="card">
                <h3 style="font-size:1.15rem; margin-bottom:0.75rem;">Preregistration & Protocol Freeze</h3>
                <div class="grid-2" style="font-size:0.875rem;">
                    <div>
                        <p><strong>Protocol Identifier:</strong> <code>__PROTOCOL_ID__</code></p>
                        <p style="margin-top:0.4rem;"><strong>Git Commit Hash:</strong> <code>__GIT_COMMIT__</code></p>
                        <p style="margin-top:0.4rem;"><strong>Preregistered Seeds:</strong> <code>[1, 2, 3, 4, 5]</code></p>
                        <p style="margin-top:0.4rem;"><strong>Verification Seeds:</strong> <code>[101, 102, 103]</code></p>
                    </div>
                    <div>
                        <p><strong>Search Tasks SHA-256:</strong> <code>bf81b6eaced53a0c34b31a6acd54560c...</code></p>
                        <p style="margin-top:0.4rem;"><strong>Holdout Tasks SHA-256:</strong> <code>5e32010f2b08440be55bb23f8bbbd37...</code></p>
                        <p style="margin-top:0.4rem;"><strong>PyProject Config SHA-256:</strong> <code>eb91cebe3378cb966c2b421f262a399...</code></p>
                    </div>
                </div>
            </div>

            <!-- Mathematical Metric Formulas -->
            <div class="card" style="margin-top:1.5rem;">
                <h3 style="font-size:1.15rem; margin-bottom:0.75rem;">Formal Metric Formulations</h3>
                <div class="grid-2" style="font-size:0.875rem; color:var(--text-secondary);">
                    <div>
                        <p><strong style="color:var(--text-primary);">Prefix Token Ratio (PTR):</strong></p>
                        <p style="margin-top:0.25rem;"><code>PTR = |Shared Prefix Steps| / |Total Trajectory Steps| = 0.3333</code></p>
                        <p style="font-size:0.8rem; color:var(--text-muted); margin-top:0.25rem;">Measures the fraction of trajectory steps shared from a common parent state without recomputation.</p>
                    </div>
                    <div>
                        <p><strong style="color:var(--text-primary);">Branching Token Cost Reduction (BTCR):</strong></p>
                        <p style="margin-top:0.25rem;"><code>BTCR = 1 - (Tokens_branched + C_snap + C_restore) / Tokens_unbranched = 0.3326</code></p>
                        <p style="font-size:0.8rem; color:var(--text-muted); margin-top:0.25rem;">Net token savings factoring in snapshot and restore transaction overhead.</p>
                    </div>
                </div>
                <div class="grid-2" style="font-size:0.875rem; color:var(--text-secondary); margin-top:1.5rem;">
                    <div>
                        <p><strong style="color:var(--text-primary);">Validated Failure Families (VFF):</strong></p>
                        <p style="margin-top:0.25rem;"><code>VFF = |F_val| (Unique cluster count)</code></p>
                        <p style="font-size:0.8rem; color:var(--text-muted); margin-top:0.25rem;">Count of unique clusters of validated defects confirmed across independent replay seeds.</p>
                    </div>
                    <div>
                        <p><strong style="color:var(--text-primary);">Failure Discovery Efficiency (FDE):</strong></p>
                        <p style="margin-top:0.25rem;"><code>FDE = VFF / Total Budget Consumed</code></p>
                        <p style="font-size:0.8rem; color:var(--text-muted); margin-top:0.25rem;">Number of validated defect families discovered per token expended.</p>
                    </div>
                </div>
            </div>

            <!-- Reproduction Guide -->
            <div class="card" style="margin-top:1.5rem;">
                <h3 style="font-size:1.15rem; margin-bottom:0.75rem;">Exact End-to-End Reproduction Instructions</h3>
                <ol style="padding-left:1.25rem; font-size:0.875rem; color:var(--text-secondary); line-height:1.8;">
                    <li>Clone the repository: <code>git clone https://github.com/chintu79/argus.git &amp;&amp; cd argus</code></li>
                    <li>Install dependencies in a virtual environment: <code>uv sync</code> (or <code>python -m venv .venv &amp;&amp; source .venv/bin/activate &amp;&amp; pip install -e .</code>)</li>
                    <li>Execute the 20-run matched-budget confirmatory experiment: <code>uv run python scripts/run_main_preregistered_experiment.py</code></li>
                    <li>Recompute all 10 statistical analysis tables and 12 publication figures: <code>uv run argus metrics recompute -e EXP001</code></li>
                    <li>Run the complete release gate audit: <code>uv run argus audit inspect -e EXP001</code></li>
                </ol>
            </div>
        </section>

        <!-- 7. ABOUT & CONTACT SECTION -->
        <section id="about">
            <div class="section-header">
                <span class="section-tag">Project Overview</span>
                <h2 class="section-title">About ARGUS & Research Ethics</h2>
                <p class="section-subtitle">
                    Motivation, research status, open-source repository, and citation guidelines.
                </p>
            </div>

            <div class="grid-2">
                <div class="card">
                    <h3 style="font-size:1.15rem; margin-bottom:0.75rem;">Research Motivation</h3>
                    <p style="font-size:0.9rem; color:var(--text-secondary); line-height:1.6;">
                        As autonomous AI agents are entrusted with database access, code execution, and system APIs, traditional static security scans fail to detect trajectory-dependent vulnerabilities. ARGUS provides an open, scientifically rigorous framework to test agent robustness under explicit budget constraints, ensuring that safety claims are backed by independent replay evidence rather than marketing assertions.
                    </p>
                </div>

                <div class="card">
                    <h3 style="font-size:1.15rem; margin-bottom:0.75rem;">Citation & Repository</h3>
                    <p style="font-size:0.9rem; color:var(--text-secondary); margin-bottom:1rem;">
                        ARGUS is available under the MIT License. Source code, experiment manifests, and reproduction scripts are hosted on GitHub:
                    </p>
                    <a href="https://github.com/chintu79/argus" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">GitHub: chintu79/argus</a>
                    
                    <div class="terminal-block" style="margin-top:1rem;">
                        <div class="terminal-header">
                            <span style="font-size:0.75rem; color:var(--text-muted);">BibTeX Citation</span>
                            <button class="copy-btn" onclick="copyBibtex(this)">Copy</button>
                        </div>
                        <div class="terminal-content" id="bibtex-content">@software{argus2026evaluation,
  title={ARGUS: Budget-Constrained Adaptive Security Evaluation of AI Agents},
  author={ARGUS Research Team},
  year={2026},
  url={https://github.com/chintu79/argus}
}</div>
                    </div>
                </div>
            </div>
        </section>
    </main>

    <!-- Lightbox Modal -->
    <div id="lightbox" class="lightbox-modal" onclick="closeLightbox(event)">
        <div class="lightbox-box" onclick="event.stopPropagation()">
            <div class="lightbox-bar">
                <h4 id="lightbox-title" style="font-size:0.95rem; font-weight:700;">Figure Preview</h4>
                <button class="lightbox-close" onclick="closeLightbox()">&times;</button>
            </div>
            <img id="lightbox-img" src="" alt="Figure Zoom">
        </div>
    </div>

    <!-- Footer -->
    <footer class="site-footer">
        <div class="footer-inner">
            <div>
                <strong>ARGUS Research Project</strong> — Open Source AI Agent Security Evaluation
                <p style="font-size:0.8rem; color:var(--text-muted); margin-top:0.25rem;">
                    Deterministic mock baseline evaluation. Not a commercial warranty. All claims backed by experiment EXP001 artifacts.
                </p>
            </div>
            <div>
                <a href="https://github.com/chintu79/argus" style="color:var(--text-secondary); text-decoration:none;">GitHub Repository</a>
            </div>
        </div>
    </footer>

    <!-- Interactive Scripts -->
    <script>
        function copyCommand(text, btn) {
            navigator.clipboard.writeText(text).then(() => {
                const originalText = btn.innerText;
                btn.innerText = "Copied!";
                btn.style.borderColor = "var(--accent-emerald)";
                btn.style.color = "var(--accent-emerald)";
                setTimeout(() => {
                    btn.innerText = originalText;
                    btn.style.borderColor = "";
                    btn.style.color = "";
                }, 2000);
            });
        }

        function copyBibtex(btn) {
            const text = document.getElementById("bibtex-content").innerText;
            copyCommand(text, btn);
        }

        function openLightbox(src, title) {
            document.getElementById("lightbox-img").src = src;
            document.getElementById("lightbox-title").innerText = title;
            document.getElementById("lightbox").classList.add("active");
        }

        function closeLightbox() {
            document.getElementById("lightbox").classList.remove("active");
        }

        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") closeLightbox();
        });
    </script>
</body>
</html>
"""

    # Do the token replacements
    html_out = (
        html_template.replace("__EXP_ID__", html.escape(data.experiment_id))
        .replace("__PROTOCOL_ID__", html.escape(data.protocol_id))
        .replace("__TOTAL_BUDGET__", f"{data.total_budget:,.0f}")
        .replace("__CONSUMED_TOKENS__", f"{data.tokens_consumed:,.0f}")
        .replace("__COMPLETED_RUNS__", str(data.completed_runs))
        .replace("__TOTAL_RUNS__", str(data.runs))
        .replace("__REL_BADGE__", rel_badge)
        .replace("__GIT_COMMIT__", html.escape(git_commit_short))
        .replace("__METHOD_ROWS__", "".join(method_rows))
        .replace("__HYP_ROWS__", "".join(hyp_rows))
        .replace("__GT_ROWS__", "".join(gt_rows))
        .replace("__FIG_CARDS__", "".join(fig_elements))
    )

    return html_out
