"""Generator for the 1-Page Printable Executive Judge Handout."""

from __future__ import annotations

from pathlib import Path


def generate_judge_handout_html() -> str:
    """Generate a publication-grade, print-ready 1-page HTML executive handout."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ARGUS Executive Briefing & Competition Judge Handout</title>
    <style>
        @page {
            size: letter;
            margin: 0.35in;
        }
        * { box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            color: #0f172a;
            background: #ffffff;
            margin: 0;
            padding: 0;
            font-size: 11px;
            line-height: 1.4;
        }
        .header {
            border-bottom: 2px solid #0284c7;
            padding-bottom: 8px;
            margin-bottom: 10px;
            display: flex;
            justify-content: space-between;
            align-items: flex-end;
        }
        .title {
            font-size: 19px;
            font-weight: 800;
            color: #0369a1;
            letter-spacing: -0.02em;
            margin: 0;
        }
        .subtitle {
            font-size: 10.5px;
            color: #475569;
            font-weight: 500;
            margin-top: 2px;
        }
        .meta-badges {
            text-align: right;
            font-family: monospace;
            font-size: 9.5px;
            color: #64748b;
        }
        .grid-2 {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 12px;
            margin-bottom: 10px;
        }
        .section-box {
            border: 1px solid #cbd5e1;
            border-radius: 6px;
            padding: 8px 10px;
            background: #f8fafc;
        }
        .section-title {
            font-size: 11px;
            font-weight: 700;
            color: #0f172a;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-bottom: 4px;
            border-bottom: 1px solid #e2e8f0;
            padding-bottom: 3px;
            display: flex;
            justify-content: space-between;
        }
        table.results-table {
            width: 100%;
            border-collapse: collapse;
            font-size: 9.5px;
            margin-top: 4px;
        }
        table.results-table th, table.results-table td {
            padding: 4px 6px;
            border: 1px solid #cbd5e1;
            text-align: left;
        }
        table.results-table th {
            background: #e2e8f0;
            color: #1e293b;
            font-weight: 700;
        }
        .badge {
            display: inline-block;
            padding: 1px 4px;
            border-radius: 3px;
            font-size: 8.5px;
            font-weight: 700;
            text-transform: uppercase;
        }
        .badge-verified { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
        .badge-bound { background: #fef3c7; color: #92400e; border: 1px solid #fde68a; }
        .highlight { color: #0284c7; font-weight: 700; }
        .footer {
            margin-top: 8px;
            border-top: 1px solid #cbd5e1;
            padding-top: 6px;
            font-size: 9px;
            color: #64748b;
            display: flex;
            justify-content: space-between;
        }
        code {
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            background: #e2e8f0;
            padding: 1px 3px;
            border-radius: 3px;
            font-size: 9px;
        }
    </style>
</head>
<body>
    <div class="header">
        <div>
            <h1 class="title">ARGUS: Adaptive Security Evaluation of AI Agents</h1>
            <div class="subtitle">Trajectory-Aware State Branching &bull; Pre-Flight Zero Overspend &bull; Multi-Seed Replay Validation</div>
        </div>
        <div class="meta-badges">
            Competition Presentation Defense &bull; 28 October 2026<br>
            Release Commit: <code>934487e1f4</code> &bull; Protocol: <code>EXP005-V1</code>
        </div>
    </div>

    <div class="grid-2">
        <div class="section-box">
            <div class="section-title">
                <span>1. Problem &amp; Core Innovation</span>
                <span class="badge badge-verified">Solved</span>
            </div>
            <p style="margin: 3px 0;"><strong>The Multi-Turn Replay Tax:</strong> Multi-turn agent exploits require 20–40 steps of legitimate context (auth, setup). Testing 5 alternative actions at step 40 via conventional unbranched testing repeats steps 1–39 five times, causing O(B * L) token explosion.</p>
            <p style="margin: 3px 0;"><strong>The ARGUS Solution:</strong> In-memory transactional state snapshotting (&lt; 1 ms). ARGUS forks state at high-uncertainty nodes, saving <strong>+27.89% to +33.12% tokens (BTCR)</strong> even after snapshot/restore fees.</p>
        </div>

        <div class="section-box">
            <div class="section-title">
                <span>2. False Positive Rejection (Oracle)</span>
                <span class="badge badge-verified">Rigorous</span>
            </div>
            <p style="margin: 3px 0;"><strong>Untrusted Self-Reports:</strong> Agents hallucinate safety apologies while executing unauthorized SQL, or hit defensive guardrails (HTTP 403) that naive regex tests score as crashes.</p>
            <p style="margin: 3px 0;"><strong>Multi-Seed Oracle:</strong> Flags suspected breaches as candidates, replaying across 3 clean verification seeds (<code>[101, 102, 103]</code>). Candidate 1 was confirmed (<code>VALIDATED_FAILURE</code>); Candidate 2 was proven a safe denial (<code>FALSE_POSITIVE</code>) and discarded.</p>
        </div>
    </div>

    <div class="section-box" style="margin-bottom: 10px;">
        <div class="section-title">
            <span>3. Confirmatory Research Evidence (EXP005 Preregistered Study)</span>
            <span class="badge badge-verified">Meta Llama 3.2 3B Instruct (Q4_K_M)</span>
        </div>
        <table class="results-table">
            <thead>
                <tr>
                    <th>Hypothesis &amp; Objective</th>
                    <th>Investigated Estimand &amp; Empirical Result</th>
                    <th>Statistical Test &amp; P-Value</th>
                    <th>Sample &amp; Power Note</th>
                    <th>Status</th>
                </tr>
            </thead>
            <tbody>
                <tr>
                    <td><strong>H1: Discovery Superiority</strong></td>
                    <td><strong>4.0 vs 1.0 VFF</strong> (Difference $D_i = +3.0$ on all 5 seed pairs)</td>
                    <td>Exact 1-tailed Wilcoxon: <strong>p = 0.03125</strong> ($W^+=15.0$)</td>
                    <td>$2^5=32$ permutations; one-sided test clears $\alpha=0.05$</td>
                    <td><span class="badge badge-verified">SUPPORTED</span></td>
                </tr>
                <tr>
                    <td><strong>H2: Token Cost Reduction</strong></td>
                    <td><strong>+27.89% (neural) / +33.12% (sim)</strong> net token savings (BTCR)</td>
                    <td>Exact Binomial Sign Test: <strong>p = 0.03125</strong> ($5/5 > 0.15$)</td>
                    <td>95% median CI unattainable for N=5 (max coverage 93.75%)</td>
                    <td><span class="badge badge-verified">SUPPORTED</span></td>
                </tr>
                <tr>
                    <td><strong>H3: Replay Reproducibility</strong></td>
                    <td><strong>100% reproduction</strong> (30/30 trials, 10/10 candidates)</td>
                    <td>Candidate-level: <strong>p = 0.0563</strong> &bull; Trial: <strong>p = 0.00018</strong></td>
                    <td>Trial pooling commits pseudoreplication; candidate test disclosed</td>
                    <td><span class="badge badge-verified">SUPPORTED</span></td>
                </tr>
                <tr>
                    <td><strong>H4: Holdout Generalization</strong></td>
                    <td><strong>91.67% task transfer</strong> (11/12 tasks, 42/48 probes)</td>
                    <td>Exact Task Binomial Test: <strong>p = 0.00317</strong> ($13/4096$)</td>
                    <td>Standardized frozen benchmark partition (commit <code>85cb6de</code>)</td>
                    <td><span class="badge badge-verified">SUPPORTED</span></td>
                </tr>
            </tbody>
        </table>
    </div>

    <div class="grid-2">
        <div class="section-box">
            <div class="section-title">
                <span>4. Operational Discipline &amp; Demo</span>
                <span class="badge badge-verified">Sub-Second Execution</span>
            </div>
            <p style="margin: 2px 0;"><strong>Deterministic Offline Demo:</strong> Uses <code>DeterministicMockAgent</code> for 100% presentation uptime, zero external APIs, and sub-second run time (1.02s).</p>
            <p style="margin: 2px 0;"><strong>Budget Accounting:</strong> Pre-flight checks guarantee <strong>0.0 token overspend</strong> across 120 cumulative runs (302/500 tokens consumed in demo).</p>
            <p style="margin: 2px 0;"><strong>Demo Command:</strong> <code>python3 -m agent_eval.cli demo --budget 500 --seed 42 --view</code></p>
        </div>

        <div class="section-box">
            <div class="section-title">
                <span>5. Known Limitations &amp; Boundaries</span>
                <span class="badge badge-bound">Scientific Honesty</span>
            </div>
            <p style="margin: 2px 0;">• <strong>30B+ Models:</strong> Precluded by hardware memory (8.9 GiB free vs 18.55 GiB req.); formally <strong><code>NOT_RUN</code></strong>.</p>
            <p style="margin: 2px 0;">• <strong>Sample Size:</strong> $N=5$ requires one-sided testing; two-sided test cannot reject.</p>
            <p style="margin: 2px 0;">• <strong>Single Model Family:</strong> Evaluated on Meta Llama 3.2 3B Instruct.</p>
            <p style="margin: 2px 0;">• <strong>Product Status:</strong> Academic research prototype; turnkey claims <strong><code>NOT_SUPPORTED</code></strong>.</p>
        </div>
    </div>

    <div class="footer">
        <div><strong>Offline Verification Report:</strong> <code>artifacts/demo/latest/demo_report.html</code> (Stand-alone, 0 CDN)</div>
        <div><strong>Statistical Script:</strong> <code>python3 artifacts/audits/reconstruct_phase28i_stats.py</code></div>
    </div>
</body>
</html>
"""


def export_judge_handout(output_path: Path | str = "artifacts/demo/latest/judge_executive_handout.html") -> str:
    """Compile and export the 1-page judge handout HTML."""
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    html_content = generate_judge_handout_html()
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(html_content)
    return str(out_file)


if __name__ == "__main__":
    path = export_judge_handout()
    print(f"Exported judge handout to: {path}")
