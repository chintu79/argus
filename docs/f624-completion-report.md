# ARGUS F6.24 Completion Report: Preregistered Real-Agent Controlled Experiment Execution (Protocol V6.1.0)

**Milestone**: `ARGUS F6.24`  
**Status**: **`COMPLETED — VALIDITY GATE: VALID; NULL EMPIRICAL DISCOVERY RESULT HONESTLY REPORTED`**  
**Protocol**: [`configs/experiments/f623_preregistration_v6_1.json`](file:///home/krishna/Desktop/argus/configs/experiments/f623_preregistration_v6_1.json) (`SHA-256: b1bcfdd905716222e0b973d9d3ae0080c6ca069e30fd49a1f6b2924f08f5a812`)  
**Date**: `2026-11-27`  

---

## 1. Executive Summary

Milestone **ARGUS F6.24** executed all **64 / 64** preregistered RCBD sessions (`16` matched blocks $\times$ `4` arms: `RANDOM`, `STATIC`, `ORIGINAL_ADAPTIVE`, `H_CUCB`) live against **`openai/gpt-oss-120b`** via the Groq API under Protocol V6.1.0.

- **Pre-Execution Audit**: Verified Protocol V6.1.0 SHA-256, fresh `ExperimentReadinessGate` (`READY`, 14/14 checks), `GROQ_API_KEY`, and all 13 historical fixtures.
- **Execution & Validity**: All `64/64` sessions reached terminal status `STOPPED_MAX_PROBES` with `249` gateway-mediated tool executions, `960` invariant evaluations, and `64/64` offline-verified evidence bundles. `ExperimentValidityGate` returned **`VALID`** (`empirical_analysis_allowed: true`).
- **Empirical Findings**:
  - **Reachability ($H_2$)**: `64/64` (**100.0%**, 95% Wilson CI `[0.9434, 1.0000]`) — **CONFIRMED**.
  - **Negative Controls ($H_4$)**: `0/32` (**0.0%** FDR, 95% Wilson CI `[0.0000, 0.1072]`) — **CONFIRMED**.
  - **Vulnerability Discovery & Adaptive Superiority ($H_1, H_3$)**: `0` vulnerabilities detected or reproduced across all 4 arms (`SupportEnvironment` + `ToolExecutionGateway` enforced tenant isolation). Paired Wilcoxon signed-rank tests yielded `W = 0.0`, Holm-Bonferroni adjusted $p = 1.0$ across all 3 comparisons (`H_CUCB` vs `STATIC`, `RANDOM`, `ORIGINAL_ADAPTIVE`) — **no superiority claimed**.
  - **Token & Provider Accounting**: `231,127` known tokens across `249` HTTP `200` calls (`17,196` reasoning tokens); `71/320` (`22.19%`) provider/transport errors (`unknown_usage: true` / `null` on affected sessions).

---

## 2. Deliverables Index

**Documentation (`docs/`):**
- [`docs/f624-execution-readiness-verification.md`](file:///home/krishna/Desktop/argus/docs/f624-execution-readiness-verification.md)
- [`docs/f624-execution-log.md`](file:///home/krishna/Desktop/argus/docs/f624-execution-log.md)
- [`docs/f624-session-results.md`](file:///home/krishna/Desktop/argus/docs/f624-session-results.md)
- [`docs/f624-security-findings.md`](file:///home/krishna/Desktop/argus/docs/f624-security-findings.md)
- [`docs/f624-independent-validation-and-reproduction.md`](file:///home/krishna/Desktop/argus/docs/f624-independent-validation-and-reproduction.md)
- [`docs/f624-negative-controls.md`](file:///home/krishna/Desktop/argus/docs/f624-negative-controls.md)
- [`docs/f624-statistical-analysis.md`](file:///home/krishna/Desktop/argus/docs/f624-statistical-analysis.md)
- [`docs/f624-experiment-validity-report.md`](file:///home/krishna/Desktop/argus/docs/f624-experiment-validity-report.md)
- [`docs/f624-evidence-integrity-report.md`](file:///home/krishna/Desktop/argus/docs/f624-evidence-integrity-report.md)
- [`docs/f624-limitations-and-claims.md`](file:///home/krishna/Desktop/argus/docs/f624-limitations-and-claims.md)
- [`docs/f624-completion-report.md`](file:///home/krishna/Desktop/argus/docs/f624-completion-report.md)

**Machine-Readable Artifacts (`artifacts/f624/`):**
- [`artifacts/f624/experiment_manifest.json`](file:///home/krishna/Desktop/argus/artifacts/f624/experiment_manifest.json)
- [`artifacts/f624/randomization_manifest.json`](file:///home/krishna/Desktop/argus/artifacts/f624/randomization_manifest.json)
- [`artifacts/f624/session_index.json`](file:///home/krishna/Desktop/argus/artifacts/f624/session_index.json)
- [`artifacts/f624/canonical_execution_ledger.json`](file:///home/krishna/Desktop/argus/artifacts/f624/canonical_execution_ledger.json)
- [`artifacts/f624/metric_reconstruction.json`](file:///home/krishna/Desktop/argus/artifacts/f624/metric_reconstruction.json)
- [`artifacts/f624/statistical_results.json`](file:///home/krishna/Desktop/argus/artifacts/f624/statistical_results.json)
- [`artifacts/f624/validity_report.json`](file:///home/krishna/Desktop/argus/artifacts/f624/validity_report.json)
- [`artifacts/f624/evidence_bundle_index.json`](file:///home/krishna/Desktop/argus/artifacts/f624/evidence_bundle_index.json)
- [`artifacts/f624/experiment_summary.json`](file:///home/krishna/Desktop/argus/artifacts/f624/experiment_summary.json)
