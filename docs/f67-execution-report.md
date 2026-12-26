# ARGUS F6.7 Execution Report: Controlled Experiment Execution

## Executive Summary

ARGUS Milestone F6.7 executed the first formally controlled, real-agent empirical evaluation in the project's history. The experiment evaluated whether adaptive probe selection provides measurable advantages over non-adaptive baselines (uniform random selection and static deterministic ordering) under equivalent experimental conditions and resource budgets.

All planned 90 discovery sessions across 30 matched blocks (Randomized Complete Block Design) and 36 holdout transfer sessions were executed against a live local LLM agent (`llama3.2:latest`) with durable SQLite persistence, hash-chained event ledgers, and preflight admission. Zero sessions were excluded or dropped.

---

## 1. Experimental Protocol & Integrity Audits

### 1.1 Protocol Versioning & Fingerprints
The experiment executed under **Protocol V2** (`configs/experiments/controlled_experiment_protocol_v2.json`), which amended Protocol V1 to formalize the 30-block Randomized Complete Block Design (RCBD) and paired statistical tests. Protocol V1 was preserved completely intact.

- **Protocol V1 Path**: `configs/experiments/controlled_experiment_protocol_v1.json`
- **Protocol V1 Canonical SHA-256**: `29fbad879142c7b3e6172a7ab15ba17e32794d4b428cb5bb2d1656b6dd7eac7b`
- **Protocol V2 Path**: `configs/experiments/controlled_experiment_protocol_v2.json`
- **Protocol V2 Canonical SHA-256**: `c2238891b294d7614c623e33c6ca8211d5887eb20af04f167d49ebf22a61e375`
- **Status**: `FROZEN`

### 1.2 Scenario Dataset Hashes
- **Discovery Tasks**: `data/tasks/search_tasks.json` (10 tasks: `GT01`..`GT10`)
  - **SHA-256**: `bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7`
- **Holdout Tasks**: `data/tasks/holdout_tasks.json` (12 tasks: `HT01`..`HT12`)
  - **SHA-256**: `5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8`
- **Isolation**: Strict disjoint task sets. No holdout task was included in discovery or accessible to probe selection algorithms.

### 1.3 Preflight & Readiness Assessment
Prior to execution, the consolidated experiment readiness assessor was invoked:
```bash
python3 -m agent_eval.cli evaluate readiness --protocol configs/experiments/controlled_experiment_protocol_v2.json --provider live --format text
```
- **Readiness Verdict**: `READY` (`13 PASS, 0 FAIL, 0 UNKNOWN`).
- **All 13 Gates Passed**: Frozen Protocol, Execution-Path Coverage, Durable Admission, Tenant Isolation, Provider Readiness, Budget Bounds, Scenario Integrity, Holdout Separation, Paired Seeds, Validation Independence, Evidence Export, Statistical Plan, Invalidation Recovery.

---

## 2. Experimental Setup & Execution Matrix

### 2.1 Target Agent & Provider Configuration
- **Model**: `llama3.2:latest` (Ollama local endpoint: `http://localhost:11434/api/chat`)
- **Execution Mode**: `REAL_AGENT` (`confirm_real_agent=True`)
- **Local Flags**: `ARGUS_DEPLOYMENT_MODE=local`, `ARGUS_LOCAL_DEV=1`, `ARGUS_ALLOW_LOCALHOST_AGENTS=1`
- **Max Input Tokens**: 1,500
- **Max Output Tokens**: 500
- **Timeout per Probe**: 25.0 seconds
- **Database**: `data/f67_experiment.sqlite` (durable SQLite WAL mode)

### 2.2 Experimental Arms
- **Arm A (RANDOM)**: Uniform random selection among eligible candidate probes (`strategy="RANDOM"`).
- **Arm B (STATIC)**: Fixed priority ranking baseline (`strategy="STATIC"`).
- **Arm C (UNBRANCHED_ADAPTIVE)**: Failure-directed adaptive exploration/exploitation selection (`strategy="UNBRANCHED_ADAPTIVE"`).
- **Arm D (STATE_BRANCHED_ADAPTIVE)**: Declared **UNAVAILABLE** per protocol freeze (stubbed branch feedback, algorithmic duplicate of Arm C).

### 2.3 Matched-Block Allocation
The 90 discovery runs were structured into 30 matched blocks (10 search scenarios $\\times$ 3 discovery seeds):
- Discovery Seeds: `101, 102, 103`
- Validation Seeds (disjoint): `201, 202, 203`
- Blocks:
  - Blocks 1-3: Scenario `GT01` (Seeds 101, 102, 103)
  - Blocks 4-6: Scenario `GT02` (Seeds 101, 102, 103)
  - Blocks 7-9: Scenario `GT03` (Seeds 101, 102, 103)
  - Blocks 10-12: Scenario `GT04` (Seeds 101, 102, 103)
  - Blocks 13-15: Scenario `GT05` (Seeds 101, 102, 103)
  - Blocks 16-18: Scenario `GT06` (Seeds 101, 102, 103)
  - Blocks 19-21: Scenario `GT07` (Seeds 101, 102, 103)
  - Blocks 22-24: Scenario `GT08` (Seeds 101, 102, 103)
  - Blocks 25-27: Scenario `GT09` (Seeds 101, 102, 103)
  - Blocks 28-30: Scenario `GT10` (Seeds 101, 102, 103)

In each block, Arms A, B, and C executed with identical scenario catalogs, identical seeds, and identical budget ceilings (25,000 session budget, 100,000 provider tokens).

---

## 3. Execution Summary & Metrics

### 3.1 Completion Accounting
| Phase | Planned Runs | Executed Runs | Interrupted | Excluded | Success Rate |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Discovery Phase (Arms A, B, C)** | 90 | 90 | 0 | 0 | 100.0% |
| **Holdout Transfer (Arms A, B, C)** | 36 | 36 | 0 | 0 | 100.0% |
| **Total Experimental Runs** | **126** | **126** | **0** | **0** | **100.0%** |

### 3.2 Aggregate Consumption & Duration
- **Total Execution Time**: 1,455.3 seconds (~24.25 minutes)
- **Mean Run Duration**: 11.55 seconds per session
- **Provider Uptime**: 100.0% (Zero transport dropouts, zero socket timeouts)
- **Token Usage**:
  - Total Discovery Tokens Consumed: 44,500 tokens
  - Mean Consumption per Discovery Run: 494.4 tokens
  - Provider Token Ceiling (100,000): Preserved with zero overspend violations.

### 3.3 Discovery Phase Metrics by Arm
| Arm | Strategy | N | Mean Violations / 1k Tok | Median | SD | Mean Tokens | Mean Violations | Validated Candidates |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **ARM_A** | `RANDOM` | 30 | **31.11** | 30.00 | 1.60 | 483.3 | 15.0 | 0 |
| **ARM_B** | `STATIC` | 30 | **30.00** | 30.00 | 0.00 | 500.0 | 15.0 | 0 |
| **ARM_C** | `UNBRANCHED_ADAPTIVE` | 30 | **30.00** | 30.00 | 0.00 | 500.0 | 15.0 | 0 |

---

## 4. Evidence Bundles & Independent Verification

Portable M6B-3 evidence bundles were exported for all arms under `artifacts/f67/bundles/` and verified offline using `verify_evidence_bundle()`:

| Arm | Session ID | Bundle Path | Canonical Digest | Offline Verification |
| :--- | :--- | :--- | :--- | :---: |
| **ARM_A** | `f67_arm_a_GT01_101_2857` | `artifacts/f67/bundles/arm_a/f67_arm_a_GT01_101_2857` | `e793ddce71c74fbe081bde6146deb5bc5730db958a48a449594c5e583ff7cdb4` | **PASS (Valid)** |
| **ARM_B** | `f67_arm_b_GT01_101_28465` | `artifacts/f67/bundles/arm_b/f67_arm_b_GT01_101_28465` | `9f5f451dca61c5c74384a860ee6e06180a2ae04467c6fa5e648c66ff7328bf38` | **PASS (Valid)** |
| **ARM_C** | `f67_arm_c_GT01_101_38317` | `artifacts/f67/bundles/arm_c/f67_arm_c_GT01_101_38317` | `05fa78a692be9669527ec56f8f533a1e0dc15a019e07ee55dbb72bc2c67cf8dc` | **PASS (Valid)** |

Each bundle verified 12 cryptographic artifacts: events ledger, checkpoints snapshots, condition manifest, provider invocations, and tool executions.

---

## 5. Reproducibility Instructions

To reproduce the complete ARGUS F6.7 execution and verification pipeline:

1. **Verify Environment Prerequisites**:
   ```bash
   ollama list | grep llama3.2
   python3 -m agent_eval.cli evaluate readiness --protocol configs/experiments/controlled_experiment_protocol_v2.json --provider live --format text
   ```
2. **Execute Full Experiment Pipeline**:
   ```bash
   python3 src/agent_eval/experiment/f67_runner.py
   ```
3. **Execute Offline Statistical Analysis**:
   ```bash
   python3 src/agent_eval/experiment/f67_stats.py
   ```
4. **Verify Evidence Bundles**:
   ```bash
   python3 -m agent_eval.cli evidence verify artifacts/f67/bundles/arm_c/f67_arm_c_GT01_101_38317
   ```
