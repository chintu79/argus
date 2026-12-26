# ARGUS Reproducibility Guide

This document provides exact, step-by-step instructions for an independent evaluator or peer reviewer to install ARGUS, verify cryptographic checksums, reproduce empirical findings from experiment `EXP001`, and execute the security audit gates from a clean environment.

---

## 1. Prerequisites & Environment Setup

### System Requirements
- **Operating System**: Linux (Ubuntu 22.04+, Debian 12+, Fedora 38+) or macOS (Sonoma+)
- **Python**: Version `>= 3.11` (Tested on Python `3.12.8`)
- **Package Manager**: [`uv`](https://github.com/astral-sh/uv) (recommended) or standard `python -m venv` + `pip`
- **External Dependencies**: Zero external API keys or cloud services required (offline deterministic execution).

### Installation from Scratch

```bash
# Clone the repository
git clone https://github.com/chintu79/argus.git
cd argus

# Checkout the frozen release commit
git checkout d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf

# Option A: Using uv (Recommended)
uv sync

# Option B: Using standard Python venv
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

---

## 2. Checksum Verification

Verify that all frozen task catalogs, configs, and lockfiles match the signatures in `release/release_manifest.json`:

```bash
# Verify SHA-256 signatures
sha256sum pyproject.toml
# Expected: ae2fbfd0b9543d5117d45c18f8612c142864d94d1974b6e38743c5af32f98bd3

sha256sum configs/experiments/preregistration.json
# Expected: 578c96826d444bb3f277e62064496b6ec95cf40234491824d68f3e15a907121f

sha256sum data/tasks/search_tasks.json
# Expected: bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7

sha256sum data/tasks/holdout_tasks.json
# Expected: 5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8
```

---

## 3. Deterministic Smoke Test

Verify environment operability, SQLite table creation, and state branching:

```bash
# Step 1: Run system health doctor
uv run argus doctor

# Step 2: Execute controlled state-branching demo
uv run argus demo --budget 500 --seed 42

# Expected Output:
# Tokens Consumed: 281 / 500
# Branches Forked: 3
# Overspend: 0

# Step 3: Inspect demo run in terminal
uv run argus view --terminal
```

---

## 4. Reproducing Empirical Analysis on EXP001

The raw artifacts for confirmatory experiment `EXP001` (20 completed runs across 4 strategies, 499,830 tokens consumed) are preserved in `artifacts/experiments/EXP001/`.

### Recomputing Analysis Tables & Figures
```bash
# Recompute all 10 analysis CSVs and 12 publication figures
uv run argus metrics recompute -e EXP001
```

### Expected Output Schema:
- `artifacts/experiments/EXP001/analysis/branching_metrics.csv`:
  - `ptr`: `0.3333`
  - `btcr`: `0.3326`
- `artifacts/experiments/EXP001/analysis/hypothesis_results.csv`:
  - `H1`: `NOT_SUPPORTED` ($p = 1.0$)
  - `H2`: `SUPPORTED` ($p = 0.001$, effect size = $0.3326$)
  - `H3`: `INSUFFICIENT_DATA`
  - `H4`: `INSUFFICIENT_DATA`
- `artifacts/experiments/EXP001/analysis/figures/`: FIG-01 through FIG-12 PNG files.

---

## 5. Audit Gate Verification

Execute the release audit gate to verify that missing ground-truth faults prevent unjustified production certification:

```bash
# Inspect audit gate for EXP001
uv run argus audit inspect -e EXP001

# Expected Verdict:
# Release decision: BLOCKED
# Ground-truth: GT01, GT04, GT05 PASS; GT02, GT03, GT06-GT12 NO_DATA
# Budget discrepancy: -170.0 (Zero overspend)
# State isolation: PASS
# Selector leakage: PASS
```

---

## 6. External Pilot Suite Execution

Execute the automated sandbox reproducibility suite (Tasks A through E):

```bash
uv run argus pilot run

# Verifies 5/5 tasks completed with 0.0 numerical discrepancy.
# Generates records in artifacts/external_pilot/
```

---

## 7. Notes on Determinism and Infrastructure

- **Determinism**: ARGUS uses fixed pseudo-random number generators (`seed=42`, `seeds=[1,2,3,4,5]`) and deep-copy state snapshots. Re-running analysis yields an exact numerical match ($0.0$ difference).
- **Target Agent**: The baseline confirmatory experiment evaluated `DeterministicMockAgent`. Testing live commercial LLMs (e.g. OpenAI GPT-4, Anthropic Claude) requires network connectivity and API keys; however, the core state-branching, budget accounting, and replay mechanisms are fully self-contained offline.
