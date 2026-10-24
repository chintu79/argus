# ARGUS Pre-Release Audit Report

**Audit Target**: ARGUS Research Release `v0.1.0-alpha`  
**Git Commit**: `d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf`  
**Protocol Identifier**: `ARGUS-PROTO-EXP001-FINAL`  
**Date of Audit**: `2026-10-18T18:25:39+05:30`  

---

## 1. Audit Checklist & Verification Table

| Audit Category | Scope & Invariant Checked | Audit Result | Evidence / Justification |
| :--- | :--- | :---: | :--- |
| **1. Clean Installation** | Package installation via `uv sync` / `pip install -e .` | **`PASS`** | Clean environment successfully resolves dependencies and registers CLI entrypoint `argus`. |
| **2. Deterministic Smoke Test** | `argus doctor` and `argus demo --budget 500 --seed 42` | **`PASS`** | Demo executes in 0.010s, consumes 281/500 tokens (0 overspend), forks 3 branches. |
| **3. Cryptographic Checksums** | SHA-256 signatures for pyproject.toml and task datasets | **`PASS`** | All 4 core cryptographic hashes match `release_manifest.json` exactly. |
| **4. Experiment Data Preservation** | Preserved raw run artifacts in `EXP001/runs/` | **`PASS`** | 20 runs preserved with complete `actions.jsonl`, `results.jsonl`, and `budget_ledger.json`. |
| **5. Analysis Recomputation** | Recomputation of 10 analysis CSVs and metrics | **`PASS`** | `argus metrics recompute -e EXP001` reproduces all metrics with **0.0 numerical discrepancy**. |
| **6. Publication Figures** | Headless generation and integrity of FIG-01 to FIG-12 | **`PASS`** | All 12 publication figures present, uncorrupted, and matched to analysis CSVs. |
| **7. Budget Ceiling Integrity** | Hard zero-overspend enforcement across all runs | **`PASS`** | 499,830.0 / 500,000 tokens consumed; maximum overspend = 0.0 tokens. |
| **8. State Branch Isolation** | In-memory deep-copy checkpointing & sibling isolation | **`PASS`** | 8/8 state isolation tests pass; adversarial cross-branch leakage test passes. |
| **9. Selector Leakage Protection**| Quarantined holdout tasks and selector blinding | **`PASS`** | 5/5 selector leakage audit tests pass; zero holdout token consumption during search. |
| **10. Missing Data Representation**| Missing fault data vs zero-valued results | **`PASS`** | GT02, GT03, GT06–GT12 explicitly labeled `NO_DATA`, never coerced to 0 or PASS. |
| **11. Claims Integrity & Audit** | Automated claims release gate verification | **`PASS`** | Unverified claims are rejected; release decision is unconditionally output as `BLOCKED`. |
| **12. Secrets & Privacy Scan** | Absence of API keys, private tokens, or PII | **`PASS`** | Zero credentials or private paths present in repository codebase or artifacts. |
| **13. License & Attribution** | Declared terms and open-source permissions | **`PASS`** | Standard MIT License declared; BibTeX citation card verified. |
| **14. External Human Peer Review**| Independent third-party human review session | **`BLOCKED`** | Third-party human peer review session pending; explicitly disclosed per Milestone 8 rules. |
| **15. Production Release Gate** | Overall production certification decision | **`BLOCKED`** | Automated audit release gate blocks production release due to mock baseline scope. |

---

## 2. Final Release Determination

- **Scientific Research Replication Package**: **`PASS`** (Harness correctness, budget accounting, state branching algorithms, and reproducibility verified).
- **Production Commercial Certification**: **`BLOCKED`** (As intended by design, preventing unjustified security claims).
- **Release Status**: **`PREPARED FOR ACADEMIC REPRODUCIBILITY ARCHIVE`**.
