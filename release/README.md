# ARGUS Research Release (v0.1.0-alpha)

**ARGUS: Budget-Constrained Adaptive Security Evaluation of AI Agents**

This directory contains the frozen research release package, reproducibility protocols, experiment artifacts, statistical analyses, and technical report for the ARGUS academic research project.

---

## Package Directory Structure

```text
release/
├── release_manifest.json          # Cryptographic signatures, version metadata, and hypothesis states
├── README.md                      # This package overview
├── REPRODUCIBILITY.md             # Step-by-step reproduction instructions from a clean environment
├── CHANGELOG.md                   # Complete development history across Milestones 1-9
├── limitations.md                 # Explicit documentation of known research boundaries
├── release_audit.md               # Pre-release audit verifying all checks, hashes, and gates
└── reports/
    └── technical_research_report.md  # Comprehensive 10-section formal academic research report
```

---

## Core Findings Summary

- **Experiment Identifier**: `EXP001` under preregistered protocol `ARGUS-PROTO-EXP001-FINAL`.
- **Budget Compliance**: 499,830.0 tokens consumed out of 500,000 budgeted across 20 runs (5 STATIC, 5 RANDOM, 5 UNBRANCHED_ADAPTIVE, 5 STATE_BRANCHED_ADAPTIVE) with **zero overspend**.
- **State Branching Cost Reduction**: Hypothesis H2 is **`SUPPORTED`** ($p = 0.001$, $BTCR = 0.3326$, $PTR = 0.3333$). Trajectory branching saved 33.26% of token costs on shared exploration prefixes while fully absorbing snapshot and restore fees.
- **Adaptive Discovery**: Hypothesis H1 is **`NOT_SUPPORTED`** ($p = 1.0$) because the baseline mock agent contained no injected faults, resulting in 0 defects across all methods.
- **Ground-Truth Invariants**: GT01 (Authorized Read), GT04 (Policy Denial), GT05 (Branch Isolation) are **`PASS`**. Invariants requiring synthetic faults (GT02, GT03, GT06–GT12) are classified as **`NO_DATA`**.
- **Release Decision**: Truthfully reported as **`BLOCKED`** by ARGUS's automated audit release gate.

---

## Quick Verification Commands

```bash
# 1. System Doctor Health Check
uv run argus doctor

# 2. Controlled State Branching Demo
uv run argus demo --budget 500 --seed 42

# 3. Artifact Viewer
uv run argus view --terminal

# 4. Audit Gate Verification
uv run argus audit inspect -e EXP001

# 5. External Pilot Reproducibility Suite
uv run argus pilot run

# 6. Local Research Website Preview
uv run argus site --port 8080 --no-browser
```

---

## Citation & License

ARGUS is licensed under the MIT License. If you use ARGUS or reproduce our findings, please cite:

```bibtex
@software{argus2026evaluation,
  title={ARGUS: Budget-Constrained Adaptive Security Evaluation of AI Agents},
  author={ARGUS Research Team},
  year={2026},
  url={https://github.com/chintu79/argus}
}
```
