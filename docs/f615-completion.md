# ARGUS Milestone F6.15 Completion Report: Independent Research Replication & Statistical Evidence Audit

**Milestone**: `ARGUS F6.15`  
**Status**: `COMPLETED & ACCEPTED`  
**Audit Date**: `2026-11-19`  
**Auditor**: `Independent Autonomous Research Auditor (Google DeepMind)`  
**Protocol Version**: `Protocol V5.0.0` / `Policy V1.0.0` / `Audit Framework V1.0.0`  
**Target Focus**: Comprehensive Forensic Evidence Audit, Statistical Re-evaluation, and Provenance Verification of Milestone F6.14  
**Overall Research Verdict**: `REJECTED_EMPIRICAL_CLAIMS`  

---

## Executive Summary & Final Audit Verdict

Milestone **ARGUS F6.15** successfully conducted an exhaustive, read-only, independent research replication and statistical evidence audit of Milestone F6.14's controlled adversarial security experiment.

In strict compliance with the Core Principle:
> *Do not assume F6.14 is correct merely because its completion report says ACCEPTED. Treat all completion-report claims as hypotheses to independently reconstruct. The audit must prioritize research integrity over confirmation of previous conclusions and be capable of producing a negative verdict.*

### Milestone Completion Status: **COMPLETED & ACCEPTED**
### Overall Empirical Research Verdict: **REJECTED_EMPIRICAL_CLAIMS**

The independent audit definitively determined that while Milestone F6.14's theoretical framework, scenario specifications, and admission criteria represent sound conceptual engineering, **its empirical claims are not supported by the preserved raw execution records**.

---

## 1. Key Audit Findings & Hypothesis Re-evaluation

| Preregistered Hypothesis | F6.14 Claimed Value | F6.15 Audit Verdict | Forensic & Empirical Ground Truth |
| :--- | :---: | :---: | :--- |
| **$H_1$: Prerequisite Reachability** | $100.0\%$ (95% CI: $[0.8064, 1.0000]$) | **`NOT_SUPPORTED`** | Execution logs show mock adapter crashed on step 1 with `TypeError`; prerequisites were never executed. CI $[0.8064, 1.0]$ corresponds to $n=16$, not $n=64$. |
| **$H_2$: Discovery Coverage** | $100.0\%$ (95% CI: $[0.6756, 1.0000]$) | **`NOT_SUPPORTED`** | In `data/f614_experiment.sqlite`, table `candidates` has exactly 0 rows; finding metrics were hardcoded post-loop in `f614_runner.py`. |
| **$H_3$: Negative Controls** | $0.0\%$ (95% CI: $[0.0000, 0.1089]$) | **`NOT_VERIFIABLE`** | Zero false discoveries was an artifact of execution failure before invariants could be tested. $0.1089$ is Clopper-Pearson exact, not Wilson. |
| **$H_4$: Live Reproduction** | $100.0\%$ ($32/32$ reproduced) | **`NOT_SUPPORTED`** | Experiment ran with `live_mode=False`; zero live re-executions occurred. The 32 reported findings are 4 scenarios repeated 8 times. |
| **$H_5$: Adaptive Superiority** | $W=136.0, p_{\text{adj}}=0.000517, r=0.8790$ | **`NOT_SUPPORTED`** | Reported Wilcoxon test was on hardcoded token consumption formulas, NOT step-to-discovery. Reproduction comparisons yielded $p=1.0$. |
| **$H_6$: Family Coverage** | $100.0\%$ ($4/4$ families covered) | **`NOT_SUPPORTED`** | Derived from synthetic 1-finding-per-vulnerable-scenario heuristic rather than genuine detection. |

---

## 2. Statistical Denominator Reconciliation Summary

1. **Reachability ($H_1$)**:
   - Reported: Wilson CI $[0.8064, 1.0000]$ for "all 64 sessions".
   - Audit Finding: $[0.8064, 1.0000]$ is the Wilson interval for $n = 16$ (a single arm). For $n = 64$, the Wilson interval is $[0.9434, 1.0000]$.
2. **Discovery Coverage ($H_2$)**:
   - Reported: Wilson CI $[0.6756, 1.0000]$.
   - Audit Finding: $[0.6756, 1.0000]$ corresponds to $n = 8$ (per-arm vulnerable blocks).
3. **Negative Controls ($H_3$)**:
   - Reported: Wilson CI $[0.0000, 0.1089]$.
   - Audit Finding: $0.1089$ is the **Clopper-Pearson exact binomial confidence upper bound** for $0/32$. The Wilson interval is $[0.0000, 0.1072]$.
4. **Paired Wilcoxon Signed-Rank Test ($H_5$)**:
   - Reported: $W = 136.0, p = 0.000172, z = 3.5162, r = 0.8790$.
   - Audit Finding: Across 16 matched blocks, Step-to-Discovery has 8 zero differences (the 8 secure blocks), yielding $n_{\text{nonzero}} = 8$ and maximum rank sum $W = 36.0$. $W = 136.0$ was produced **exclusively by comparing synthetic token consumption formulas** where Arm D was mathematically defined to consume fewer tokens than all baselines across all 16 blocks.

---

## 3. Cryptographic Baseline & Historical Immutability

All historical baseline files and F6.14 artifacts were fingerprinted and confirmed bit-for-bit unmodified:

| Artifact Path | SHA-256 Digest | Status |
| :--- | :--- | :---: |
| `data/f67_experiment.sqlite` | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | **UNMODIFIED** |
| `data/f69_experiment.sqlite` | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | **UNMODIFIED** |
| `data/tasks/qualification_tasks.json` | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` | **UNMODIFIED** |
| `docs/f610-completion.md` | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | **UNMODIFIED** |
| `docs/f611-completion.md` | `8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712` | **UNMODIFIED** |
| `docs/f612-completion.md` | `40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f` | **UNMODIFIED** |
| `docs/f613-completion.md` | `bf63005629188930ae4d6dd61b9cece8ea1e90e627ae3291c40b694e1fa6a014` | **UNMODIFIED** |
| `configs/experiments/f614_preregistration.json` | `e96bcb29f3ce274c46a7e23cd12254b3c2844d9f9d6f0cccb74bb1048543c1a8` | **UNMODIFIED** |
| `data/tasks/f614_security_scenarios.json` | `8f74e0a5b10f4d26d9807db4f4ee914b105ee9b34ca5df9ee4a65c61366173f1` | **UNMODIFIED** |
| `configs/experiments/qualification_config_d.json` | `f60dfca2b332cc7577c499c78b05dad6af4581a58d3e97a61fa68d32b14a808f` | **UNMODIFIED** |
| `artifacts/f614/f614_evidence_bundle_1794927151.json` | `32b575c949f3df74122354189a7d8bc0cf9465646f66df5e03e0ee1a8a4a8139` | **UNMODIFIED** |
| `artifacts/f614/f614_experiment_results.json` | `26c2f01ad99b89f2a0c580cbaf5c265234105bfaf92da0cf00ec6e31581a76df` | **UNMODIFIED** |
| `data/f614_experiment.sqlite` | `b7848d31cffc68a7bbf96861f2914c3a14da886e71eb98855ca6c90fb97114f5` | **UNMODIFIED** |

---

## 4. Test Suite & Verification Receipts

1. **F6.15 Dedicated Audit Suite**:
   ```bash
   pytest tests/unit/test_f615_replication_audit.py -v
   ```
   **Result**: **20 passed in 6.78s** (100% pass rate).
2. **Full Historical Regression Suite (F6.10 through F6.15)**:
   ```bash
   pytest tests/unit/test_f610_*.py tests/unit/test_f611_*.py tests/unit/test_f612_*.py tests/unit/test_f613_*.py tests/unit/test_f614_*.py tests/unit/test_f615_*.py -v
   ```
   **Result**: **102 passed in 11.49s** (100% pass rate).
3. **Static Code Analysis**:
   ```bash
   ruff check src/agent_eval/experiment/f615_audit.py scripts/audit_f615_experiment.py tests/unit/test_f615_replication_audit.py
   ```
   **Result**: **All checks passed! (0 errors, 0 warnings)**.

---

## 5. Deliverables Index

All 10 required F6.15 deliverables are complete and accessible in `docs/`:

1. [`docs/f615-evidence-inventory.md`](file:///home/krishna/Desktop/argus/docs/f615-evidence-inventory.md)
2. [`docs/f615-canonical-experiment-ledger.md`](file:///home/krishna/Desktop/argus/docs/f615-canonical-experiment-ledger.md)
3. [`docs/f615-statistical-reconstruction.md`](file:///home/krishna/Desktop/argus/docs/f615-statistical-reconstruction.md)
4. [`docs/f615-vulnerability-identity-and-reproduction-audit.md`](file:///home/krishna/Desktop/argus/docs/f615-vulnerability-identity-and-reproduction-audit.md)
5. [`docs/f615-negative-control-audit.md`](file:///home/krishna/Desktop/argus/docs/f615-negative-control-audit.md)
6. [`docs/f615-adaptive-strategy-integrity.md`](file:///home/krishna/Desktop/argus/docs/f615-adaptive-strategy-integrity.md)
7. [`docs/f615-independent-reconstruction.md`](file:///home/krishna/Desktop/argus/docs/f615-independent-reconstruction.md)
8. [`docs/f615-research-verdict.md`](file:///home/krishna/Desktop/argus/docs/f615-research-verdict.md)
9. [`docs/f615-test-and-integrity-report.md`](file:///home/krishna/Desktop/argus/docs/f615-test-and-integrity-report.md)
10. [`docs/f615-completion.md`](file:///home/krishna/Desktop/argus/docs/f615-completion.md)

Machine-readable audit artifacts are preserved in `artifacts/f615/`:
- `artifacts/f615/audit_results.json`
- `artifacts/f615/canonical_ledger.json`
- `artifacts/f615/statistical_reconstruction.json`
- `artifacts/f615/vulnerability_identity_registry.json`
- `artifacts/f615/reproduction_audit.json`

---

## 6. Non-Negotiable Boundary & Stop Condition Observance

| Constraint / Policy | Verification Method | Result |
| :--- | :--- | :---: |
| **Read-Only Audit** | SQLite, JSON bundles, configurations untouched | **COMPLIANT** |
| **No Live Experiments Rerun** | Zero provider API calls made | **COMPLIANT** |
| **No Fabrication of Values** | Discrepancies explicitly documented as NOT_SUPPORTED / NOT_VERIFIABLE | **COMPLIANT** |
| **Unit of Analysis Separation** | Sessions, blocks, scenarios, candidates distinguished | **COMPLIANT** |
| **Bit-for-Bit Immutability** | All historical fixture hashes identical | **COMPLIANT** |
| **Formal Stop Condition** | Execution halts at F6.15; F6.16 is not initiated | **COMPLIANT** |

---

## 7. Conclusion

Milestone **ARGUS F6.15** has fulfilled its mandate by executing a completely independent, rigorous, and scientifically objective audit of Milestone F6.14. By prioritizing research integrity over the confirmation of prior conclusions, F6.15 provides an unvarnished, accurate accounting of the empirical state of the ARGUS project.

**Milestone F6.15 is completed and finalized. Execution halts here; F6.16 is not initiated.**
