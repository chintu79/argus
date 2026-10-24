# ARGUS Changelog

All notable changes to the ARGUS research framework are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [0.1.0-alpha] - 2026-10-18

### Milestone 9: Research Release & Reproducibility Package
- **Release Manifest**: Created `release/release_manifest.json` freezing version `0.1.0-alpha`, git commit `d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf`, and SHA-256 signatures for pyproject.toml and task catalogs.
- **Reproducibility Package**: Created `release/` bundle containing `README.md`, `REPRODUCIBILITY.md`, `limitations.md`, and `release_audit.md`.
- **Technical Research Report**: Formal 10-section academic research report in `release/reports/technical_research_report.md`.
- **Automated Test Suite**: Added `tests/unit/test_release_package.py`, expanding test coverage to 128 passing tests.

### Milestone 8: External Pilot Evaluation & Independent Reproducibility
- **External Pilot Protocol**: Created `external_pilot_protocol.json` defining 5 tasks (Tasks A through E) and 3 evaluator profiles.
- **Pilot Execution Engine**: Added `agent_eval.pilot.runner` and CLI command `argus pilot run`.
- **Reproducibility Comparison**: Validated 0.0 numerical discrepancy across all primary metrics on experiment `EXP001`.
- **Ethical Reviewer Disclosure**: Explicitly disclosed that automated sandbox tests passed 100%, while independent third-party human peer review remains pending (`BLOCKED: external evaluation not conducted`).

### Milestone 7: Public Launch Website & Documentation Hub
- **Zero-Dependency Web Suite**: Created `agent_eval.website` generating standalone responsive HTML5/CSS3/SVG documentation at `docs/index.html`.
- **CLI Website Server**: Added `argus site` command supporting local HTTP preview (`--port`) and static export (`--export`).
- **Live Experiment Ingestion**: Dynamically populates results dashboard from verified `EXP001` artifacts and embeds all 12 publication figures with a lightbox zoom modal.

### Milestone 6: Protocol Freeze & Confirmatory Experiment
- **Protocol Freeze**: Published `configs/experiments/preregistration.json` locking seed assignments, budget caps, and metric formulas.
- **Confirmatory Experiment (EXP001)**: Executed 20 runs across STATIC, RANDOM, UNBRANCHED_ADAPTIVE, and STATE_BRANCHED_ADAPTIVE under 500,000 token budget.
- **Empirical Findings**: Verified H2 (BTCR = 0.3326, $p = 0.001$), confirmed H1 NOT_SUPPORTED ($p = 1.0$), and enforced release gate decision as BLOCKED.

### Milestone 5: Holdout Transfer & Metamorphic Testing
- **Holdout Quarantining**: Separated search scenarios from hidden holdout scenarios with cryptographic hashing.
- **Selector Leakage Audit**: Implemented strict audit verifying the test selector has zero visibility into holdout tasks.
- **Metamorphic Validation**: Added prompt transformation testing evaluating semantic invariance.

### Milestone 4: Controlled Pilot & Comparative Harness
- **Method Parity**: Standardized budget partitioning across all four evaluation strategies.
- **Budget Parity Audit**: Enforced identical token limits and calibrated tool execution costs.

### Milestone 3: Ground Truth, Statistics & Evidence Audit
- **Ground-Truth Invariants**: Implemented 12-fixture evaluator (GT01–GT12) checking authorized reads, policy denials, and branch isolation.
- **Statistical Pipeline**: Created `agent_eval.analysis.runner` generating 10 analysis CSVs and 12 publication figures (`FIG-01` to `FIG-12`).
- **Claims Audit**: Implemented automated release gate preventing unsubstantiated research claims.

### Milestone 2: State Branching Repair & Budget Ledgers
- **State Isolation**: Resolved branch mutation leakage using deep-copy state snapshots.
- **Budget Ledger**: Enforced strict pre-action budget checking with hard zero-overspend guarantees.
- **Candidate Replay**: Built independent multi-seed replay engine to filter false positives.

### Milestone 1: Framework Inception & CLI
- Initial architecture: Click CLI, database migrations, deterministic demo runner, terminal viewer, and HTML report export.
