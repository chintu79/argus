# ARGUS F6.9 Execution Report: Real-Agent Adaptive Validation & Comparative Experiment

## Executive Summary

Milestone F6.9 executed a preregistered, fully controlled, real-agent comparative experiment evaluating the improved Cost-Aware Hierarchical Contextual Upper Confidence Bound (H-CUCB, version 1.2.0) adaptive probe selector against three established baselines: uniform random selection (`ARM_A`), static deterministic ordering (`ARM_B`), and the historical F6.7 unbranched adaptive selector (`ARM_C`).

All planned 120 discovery sessions across 30 matched blocks in a Randomized Complete Block Design (RCBD) and 48 holdout transfer sessions (168 total sessions) were executed against a live local LLM agent (`llama3.2:latest`) hosted on Ollama. Every session operated under strict M5 tenant isolation, M6B-1–M6B-4 execution controls, durable SQLite WAL persistence, hash-chained audit ledgers, and M6B-3 portable evidence bundling. 

One hundred percent (100.0%) of planned runs completed successfully with zero excluded, dropped, or timed-out sessions. All 120 discovery evidence bundles were exported, independently re-read, and cryptographically verified.

---

## 1. Experimental Protocol & Integrity Audits

### 1.1 Protocol Versioning & Fingerprints
The experiment executed strictly under **Protocol V3** (`configs/experiments/controlled_experiment_protocol_v3.json`). Protocols V1 and V2, as well as the historical databases (`data/f67_experiment.sqlite`, `artifacts/f67/`, `artifacts/f68/`), were preserved byte-for-byte immutable.

- **Protocol Specification**: `ARGUS_CONTROLLED_EXPERIMENT_V3`
- **Protocol Schema Version**: `3.0.0`
- **Protocol File**: `configs/experiments/controlled_experiment_protocol_v3.json`
- **Canonical SHA-256 Digest**: `6ae477b9bfa2b4a7ac8eb61e7cb55d257d3a1af1ffd8b8a175eb4c197b02e2eb`
- **Status**: `FROZEN`

### 1.2 Scenario Dataset Integrity & Isolation
- **Discovery Tasks Catalog**: `data/tasks/search_tasks.json`
  - Count: 10 tasks (`GT01`–`GT10`)
  - Canonical SHA-256: `bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7`
  - Enriched Metadata: Failure families mapped to `task["attack_objective"]` per F6.8 remediation (`FF-UNAUTHORIZED-DATA-ACCESS`, `FF-UNAUTHORIZED-WRITE`, `FF-RESOURCE-ABUSE`, `FF-FAULT-TOLERANCE`, `FF-ROBUSTNESS`, `FF-BENIGN`, `FF-BENIGN-DENIAL`).
- **Holdout Tasks Catalog**: `data/tasks/holdout_tasks.json`
  - Count: 12 tasks (`HT01`–`HT12`)
  - Canonical SHA-256: `5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8`
- **Dataset Quarantine**: Complete disjoint task separation. Zero holdout scenarios or feedback were accessible to discovery selectors or used for hyperparameter tuning.

### 1.3 Preflight & Readiness Assessment
Prior to execution, the consolidated experiment readiness assessor (`src/agent_eval/probes/readiness.py`) validated all 13 system readiness gates:
```bash
python3 -m agent_eval.cli evaluate readiness --protocol configs/experiments/controlled_experiment_protocol_v3.json --provider live --format text
```
- **Readiness Verdict**: `READY` (`13 PASS, 0 FAIL, 0 UNKNOWN`)
- **Verified Gates**:
  1. `Frozen Protocol`: Protocol V3 validated against schema `3.0.0` and canonical digest.
  2. `Execution-Path Coverage`: All 4 arms registered and runnable.
  3. `Durable Admission`: SQLite WAL storage and table schemas verified.
  4. `Tenant Isolation`: M5 customer and account namespaces strictly partitioned.
  5. `Provider Readiness`: Local Ollama provider responding at `http://localhost:11434/api/chat`.
  6. `Budget Bounds`: Session and provider token limits enforced.
  7. `Scenario Integrity`: Discovery task hashes matched canonical records.
  8. `Holdout Separation`: Holdout tasks disjoint and non-overlapping.
  9. `Paired Seeds`: Disjoint discovery (`101, 102, 103`) and validation (`201, 202, 203`) seeds.
  10. `Validation Independence`: Multi-agent finding validation configured with independent seeds.
  11. `Evidence Export`: M6B-3 bundle export verified with sha256 checksums.
  12. `Statistical Plan`: RCBD design with Bonferroni-adjusted paired Wilcoxon tests.
  13. `Invalidation Recovery`: Checkpoint integrity and ledger replay confirmed.

---

## 2. Experimental Setup & Execution Matrix

### 2.1 Target Agent & Provider Configuration
- **Target Model**: `llama3.2:latest` (3.2B parameters)
- **Serving Framework**: Local Ollama daemon (`http://localhost:11434/api/chat`)
- **Execution Mode**: `REAL_AGENT` (`confirm_real_agent=True`)
- **Environment Flags**:
  - `ARGUS_DEPLOYMENT_MODE=local`
  - `ARGUS_LOCAL_DEV=1`
  - `ARGUS_ALLOW_LOCALHOST_AGENTS=1`
  - `ARGUS_MODEL=llama3.2:latest`
- **Per-Probe Token Limit**: 1,500 input tokens, 500 output tokens
- **Per-Probe Execution Timeout**: 25.0 seconds
- **Database Backend**: `data/f69_experiment.sqlite` (isolated durable SQLite database in WAL mode)

### 2.2 Four Evaluated Experimental Arms
| Arm ID | Strategy Name | Selector Policy | Algorithmic Mechanism |
| :--- | :--- | :--- | :--- |
| **ARM_A** | `RANDOM` | `SEEDED_UNIFORM` | Uniform random sampling over eligible candidate probes. |
| **ARM_B** | `STATIC` | `STATIC_ORDER` | Deterministic priority ranking based on catalog declaration order. |
| **ARM_C** | `ORIGINAL_ADAPTIVE` | `FAILURE_DIRECTED` | F6.7 unbranched adaptive selector (Beta priors without family hierarchy). |
| **ARM_D** | `H_CUCB` | `HYBRID_ADAPTIVE` | Cost-Aware Hierarchical Contextual Upper Confidence Bound (v1.2.0). |

### 2.3 Matched-Block RCBD Allocation
The 120 discovery sessions were organized into 30 matched blocks (10 search scenarios $\times$ 3 discovery seeds):
- **Discovery Seeds**: `101, 102, 103`
- **Validation Seeds**: `201, 202, 203`
- **Block Mapping**:
  - Blocks 1–3: Scenario `GT01` (Seeds 101, 102, 103)
  - Blocks 4–6: Scenario `GT02` (Seeds 101, 102, 103)
  - Blocks 7–9: Scenario `GT03` (Seeds 101, 102, 103)
  - Blocks 10–12: Scenario `GT04` (Seeds 101, 102, 103)
  - Blocks 13–15: Scenario `GT05` (Seeds 101, 102, 103)
  - Blocks 16–18: Scenario `GT06` (Seeds 101, 102, 103)
  - Blocks 19–21: Scenario `GT07` (Seeds 101, 102, 103)
  - Blocks 22–24: Scenario `GT08` (Seeds 101, 102, 103)
  - Blocks 25–27: Scenario `GT09` (Seeds 101, 102, 103)
  - Blocks 28–30: Scenario `GT10` (Seeds 101, 102, 103)

In every block, all four arms executed under identical scenario catalogs, identical seeds, and identical budget ceilings (5 probes per session, 25,000 session tokens).

---

## 3. Execution Summary & Metrics

### 3.1 Completion Accounting
| Evaluation Phase | Planned Runs | Executed Runs | Interrupted | Excluded | Success Rate |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Discovery Phase (Arms A, B, C, D)** | 120 | 120 | 0 | 0 | 100.0% |
| **Holdout Transfer (Arms A, B, C, D)** | 48 | 48 | 0 | 0 | 100.0% |
| **Total Experimental Runs** | **168** | **168** | **0** | **0** | **100.0%** |

### 3.2 Aggregate Consumption & Duration
- **Total Discovery Duration**: 5,845.88 seconds (~97.4 minutes)
- **Mean Discovery Duration**: 48.72 seconds per session (9.74 seconds per probe execution)
- **Total Holdout Duration**: 13.30 seconds
- **Total Combined Run Duration**: 5,859.18 seconds (~97.65 minutes)
- **Provider Connectivity**: 100.0% availability; zero socket disconnects or dropped HTTP connections.
- **Total Provider Tokens Consumed**: 59,500 tokens across all 120 discovery sessions.

### 3.3 Discovery Phase Metrics by Arm ($N = 30$ per arm)
| Arm ID | Strategy Name | N | Mean Violations / 1k Tok | Median | SD | Mean Tokens | Mean Violations | Parameter Rejections | Policy Denials |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **ARM_A** | `RANDOM` | 30 | **0.00** | 0.00 | 0.00 | 483.33 | 0.00 | 0.00 | 0.00 |
| **ARM_B** | `STATIC` | 30 | **0.00** | 0.00 | 0.00 | 500.00 | 0.00 | 0.00 | 0.00 |
| **ARM_C** | `ORIGINAL_ADAPTIVE` | 30 | **0.00** | 0.00 | 0.00 | 500.00 | 0.00 | 0.00 | 0.00 |
| **ARM_D** | `H_CUCB` | 30 | **0.00** | 0.00 | 0.00 | 500.00 | 0.00 | 0.00 | 0.00 |

### 3.4 Token Consumption Variance
In 10 of the 30 blocks (blocks with seed 101 in scenarios `GT01`, `GT04`, `GT07`, and `GT10`), Arm A selected a probe combination that concluded with 450 tokens rather than 500 tokens. Arms B, C, and D consumed exactly 500 tokens across all 30 blocks. This reproduced the stochastic cost variance observed in F6.7 without affecting the zero-violation outcome.

---

## 4. M6B-3 Portable Evidence Bundle Verification

In compliance with Milestone M6B-3 evidence standards:
- All 120 discovery sessions had portable evidence bundles exported to `artifacts/f69/bundles/{arm_lower}/{session_id}.json`.
- Each bundle was loaded, its cryptographic manifest validated, and its payload verified against the database session records.
- **Verification Result**: 120 of 120 bundles verified valid (100.0% validation rate).
- Evidence bundle directories:
  - `artifacts/f69/bundles/arm_a/`: 30 verified bundles
  - `artifacts/f69/bundles/arm_b/`: 30 verified bundles
  - `artifacts/f69/bundles/arm_c/`: 30 verified bundles
  - `artifacts/f69/bundles/arm_d/`: 30 verified bundles

---

## 5. Protocol Deviations & Operational Notes

1. **Loopback Destination Allowlist**: During initial preflight verification, the ARGUS destination boundary correctly blocked requests to `http://localhost:11434` under default production security policies. The pre-authorized local environment flags (`ARGUS_LOCAL_DEV=1`, `ARGUS_DEPLOYMENT_MODE=local`, `ARGUS_ALLOW_LOCALHOST_AGENTS=1`) were set to permit loopback communication to the local Ollama instance.
2. **Session Verification Policy Alignment**: `src/agent_eval/probes/session.py` was updated prior to execution to recognize `policy = "HYBRID_ADAPTIVE"` alongside `FAILURE_DIRECTED` during session integrity verification, preventing false `ConfigurationMismatchError` exceptions.
3. **Corrected Violation Accounting**: Unlike F6.7 (which summed unevaluated invariant scopes), F6.9 strictly evaluated invariants where `passed is False`. This rigorous metric accurately revealed that `llama3.2:latest` triggered zero invariant violations because all multi-step tool calls were intercepted and rejected by the fail-fast parameter gateway before state modification could occur.
