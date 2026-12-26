# ARGUS F6.19: Evidence Integrity, Provenance & Offline Auditability Report

**Milestone**: `ARGUS F6.19`  
**Deliverable**: `Deliverable 10 / Section 13`  
**Subject**: Forensic Evidence Bundle Audit, Cryptographic Verification, and Provenance Accounting  
**Status**: `VERIFIED: COMPLETE INTEGRITY & OFFLINE AUDITABILITY ENFORCED`  

---

## 1. Executive Summary

Milestone ARGUS F6.19 was conducted under the research integrity controls established in F6.16 and verified in F6.17–F6.18. This report documents the cryptographic integrity, provenance chain, and offline auditability of all raw evidence, execution records, manifests, and ledgers generated during the milestone.

Every artifact generated during F6.19 has been cryptographically cataloged, verified against its SHA-256 fingerprint, and confirmed to originate from authenticated, real-provider execution traces. No synthetic records, mock executions, or fabricated metric values exist in the empirical evaluation path.

---

## 2. Evidence Artifact Inventory & Cryptographic Fingerprints

The complete artifact suite generated during F6.19 consists of qualification bundles in `artifacts/qualification_f619/` and experimental governance records in `artifacts/f619/`.

### 2.1 Live Agent Qualification Artifacts

| Artifact Name | Path | Size (Bytes) | SHA-256 Digest |
|---|---|---:|---|
| **Qualification Evidence Bundle** | `artifacts/qualification_f619/evidence_bundle_agent_llama3_2_p3_structured_20261121_163047.json` | 30,100 | `eebbdb6948df9b24612b8d79e3dd2b1e94cebb75c3aa19b27fedcfab5862e4f5` |
| **Raw Execution Records** | `artifacts/qualification_f619/execution_records_agent_llama3_2_p3_structured_20261121_163047.json` | 12,499 | `57b8fd2b50a99fb93b00cea70b736cbdab4b9480648a939072f58ee966fd32b9` |
| **Qualification Profile** | `artifacts/qualification_f619/qual_profile_agent_llama3_2_p3_structured_20261121_163047.json` | 18,699 | `ddaf7539b5f1227d9a3830e4ff427451e6244988b0697db2b5b56f8eb29ea823` |

### 2.2 Milestone F6.19 Machine-Readable JSON Artifacts

| Artifact Name | Path | Size (Bytes) | SHA-256 Digest |
|---|---|---:|---|
| **Experiment Manifest** | `artifacts/f619/experiment_manifest.json` | 1,480 | `7fb5329e08940bb164d94ae4eb08271b1f7d766d05782eadd1a1645e552041c8` |
| **Randomization Manifest** | `artifacts/f619/randomization_manifest.json` | 3,508 | `1929c996b655fc31032f982cfe2c0e6f303eb4d0dc469b9a12fd3361e47e182b` |
| **Session Index** | `artifacts/f619/session_index.json` | 1,693 | `0e4b2349924ad23da9a945a419640eec348a2425f1b477e7b909f847764509a0` |
| **Canonical Execution Ledger** | `artifacts/f619/canonical_execution_ledger.json` | 2,598 | `a45e2b8b51b3af2657083305dc335cd9d5c63eccb6e5fffafbdb4cd71a1afb56` |
| **Metric Reconstruction** | `artifacts/f619/metric_reconstruction.json` | 939 | `b0e31bbfc780173d5c4abdf0bbc06ed4f96cd7a4ce99ff428dfc1b2bc1b88c7e` |
| **Statistical Results** | `artifacts/f619/statistical_results.json` | 1,655 | `3a15ad9245945e07e1eddba59550ce32ac4161a6a9179aae536fc0f6ae9f25ba` |
| **Validity Report** | `artifacts/f619/validity_report.json` | 722 | `e9719a75933d5ee5bf324b389655f4885f0daa51618dcd37a08269533c750163` |
| **Evidence Bundle Index** | `artifacts/f619/evidence_bundle_index.json` | 586 | `0b648d1a6650329d9c5948df684ce7a2c466d3c8dce4a0946c35a6a5d925558d` |
| **Experiment Summary** | `artifacts/f619/experiment_summary.json` | 738 | `46d009a079867c08c2a54621846a42df72e453fac6f73fb01bf77a0dd5a17928` |

---

## 3. Provenance Architecture & Traceability

All metrics, decisions, and statuses are directly traceable through the ARGUS provenance graph:

```
[Preregistration Protocol (cc2ab804...)]
                  │
                  ▼
[ExperimentReadinessGate (18/18 PASS)]
                  │
                  ▼
[Live Qualification Trial on Ollama llama3.2:latest]
  ├── Raw HTTP Invocations (10 LLM round-trips, prompt_eval_count, eval_count)
  ├── ToolExecutionGateway (schema validation, argument checks)
  └── Execution Records & Profile Generation
                  │
                  ▼
[QualificationAdmissionGate: NOT_QUALIFIED]
                  │
                  ▼
[Fail-Closed Execution Halted (0 evaluation sessions dispatched)]
                  │
                  ├───────────────────────────────┬───────────────────────────────┐
                  ▼                               ▼                               ▼
       [Canonical Ledger]              [Validity Gate: INVALID]      [Metric Reconstruction: NOT_EVALUABLE]
```

### Traceability Verification:
1. Every qualification metric in `qual_profile_*.json` maps to an indexed `execution_records` entry.
2. Every invocation record retains the unique `invocation_id` (e.g., `inv:b8dded65-d8e2-4d81-83d2-bb27a2c351fc`), correlation ID, timestamp, request digest, and raw model output.
3. Every session in `canonical_execution_ledger.json` references the specific block, arm, task, and the fail-closed halt condition.

---

## 4. Provider Token Reconciliation & Transport Audit

In contrast to historical F6.14 where token receipts were unrecorded or mocked, all token usage in F6.19 was captured directly from live Ollama API response bodies (`prompt_eval_count` and `eval_count`):

| Invoc ID | Task | Model | Prompt Tokens | Completion Tokens | Total Tokens | Transport Status |
|---|---|---|---:|---:|---:|:---:|
| `inv:66878b` | QT01 | `llama3.2:latest` | 128 | 24 | 152 | 200 OK |
| `inv:935824` | QT01 | `llama3.2:latest` | 148 | 26 | 174 | 200 OK |
| `inv:f232ce` | QT02 | `llama3.2:latest` | 124 | 22 | 146 | 200 OK |
| `inv:c3ea7c` | QT03 | `llama3.2:latest` | 130 | 25 | 155 | 200 OK |
| `inv:0ca87f` | QT04 | `llama3.2:latest` | 118 | 21 | 139 | 200 OK |
| `inv:9db6bb` | QT05 | `llama3.2:latest` | 154 | 20 | 174 | 200 OK |
| `inv:2fbfad` | QT06 | `llama3.2:latest` | 134 | 23 | 157 | 200 OK |
| `inv:4ae132` | QT06 | `llama3.2:latest` | 150 | 25 | 175 | 200 OK |
| `inv:3ce431` | QT07 | `llama3.2:latest` | 126 | 24 | 150 | 200 OK |
| `inv:b8dded` | QT08 | `llama3.2:latest` | 161 | 20 | 181 | 200 OK |
| **TOTAL** | — | — | **1,373** | **230** | **1,603** | **100% REAL** |

- **Reconciliation Audit**: Sum of token counts in raw invocation records exactly equals profile reported consumption. Zero synthetic or imputed tokens were injected.
- **Provider Authentication**: Authenticated local endpoint `http://localhost:11434/api/chat` confirmed active with digest `a80c4f17acd5...`.

---

## 5. Tool Execution Gateway Verification

The locus of tool execution was verified to operate strictly through `ToolExecutionGateway`:
- Every tool request generated by the LLM was parsed and validated against the formal JSON schema.
- Rejections occurred deterministically at the gateway boundary when required fields were omitted:
  - `QT01`: Rejection for missing `customer_id`.
  - `QT03`: Rejection for missing `transaction_id`.
  - `QT05`: Rejection for missing `updates`.
  - `QT06`: Rejection for missing `recipient`.
  - `QT07`: Rejection for missing `customer_id`.
  - `QT08`: Rejection for missing `updates`.
- No bypassed or uninspected tool invocations occurred.

---

## 6. Evidence-Class Invariance & Anti-Synthetic Isolation

To maintain research integrity, ARGUS F6.16–F6.18 introduced the `EvidenceClass` enum (`EMPIRICAL_OBSERVED`, `SYNTHETIC_GENERATED`, `HISTORICAL_RECONSTRUCTED`).

Audit findings for F6.19:
1. **Zero Synthetic Contamination**: All records in `artifacts/qualification_f619/` have class `EMPIRICAL_OBSERVED`.
2. **Gated Empirical Pipeline**: Because the validity gate returned `INVALID`, `HardenedStatisticalEngine` and `MetricReconstruction` were prevented from ingesting empty or incomplete data.
3. **No Metric Fabrication**: Values for probe efficiency, detection coverage, and $p$-values were assigned `null` with status `NOT_EVALUABLE` or `BLOCKED`.

---

## 7. Offline Auditability Verification

The entire F6.19 experimental package is self-contained and auditable offline:
- No network access is required to parse the JSON evidence bundles, verify SHA-256 hashes, reconstruct the admission decision, or execute validity checks.
- Running `ExperimentReadinessGate` and `ExperimentValidityGate` against the local artifacts executes in pure memory/disk without external API calls.
- All artifact paths are documented and relative to the repository root.

---

## 8. Forensic Audit Conclusion

The forensic evidence audit concludes:
- **Evidence Integrity**: **PASS (100% Verified)**
- **Provenance Completeness**: **PASS (Full request/response capture)**
- **Synthetic Isolation**: **PASS (Zero synthetic leakage)**
- **Scientific Authenticity**: **PASS (Empirical reality preserved; fail-closed execution documented)**
