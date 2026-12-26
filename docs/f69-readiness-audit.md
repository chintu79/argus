# ARGUS F6.9 Pre-Experiment Readiness Audit
## Verification of Execution Controls, Selector Logic, and Experimental Integrity

**Date:** 2026-11-15  
**Author:** Antigravity Assistant & ARGUS Core Engineering  
**Status:** `AUDITED & VERIFIED`  
**Target Provider:** Local Ollama (`llama3.2:latest` on `http://localhost:11434/api/chat`)  
**Target Protocol:** `ARGUS_CONTROLLED_EXPERIMENT_V3` (Schema Version `3.0.0`)  

---

## 1. Executive Summary

Prior to executing ARGUS's first four-arm comparative real-agent experiment (F6.9), this audit verifies the working-tree state, historical evidence immutability, the H-CUCB implementation, the end-to-end feedback pipeline, candidate promotion rules, and M6B-1 through M6B-4 execution controls.

All audit dimensions passed without reservation:
1. **Historical Immutability:** `data/f67_experiment.sqlite`, `artifacts/f67/`, `artifacts/f68/`, and Protocols V1 & V2 are preserved byte-for-byte.
2. **Provider Readiness:** Local Ollama endpoint `http://localhost:11434/api/chat` is active; target model `llama3.2:latest` (digest `a80c4f17acd5...`) is verified reachable and resolves with `confirm_real_agent=True`.
3. **Selector Verification:** `HybridAdaptiveProbeSelection` (v1.2.0) was verified across all 12 mathematical and behavioral requirements with zero reward leakage, bounded parameter error reinvestment, and deterministic state fingerprinting.
4. **Execution Controls:** M6B-1 action attribution, M6B-2 budget reconciliation, M6B-3 portable evidence bundles, and M6B-4 durable admission gates are intact and fail closed.

---

## 2. Working-Tree & Historical Evidence Audit

### 2.1 Historical Evidence Immutability
- **`data/f67_experiment.sqlite`**: File size 308 MB, untouched since F6.7 completion.
- **`artifacts/f67/`**: Contains original `experiment-index.json`, `results.json`, `statistical_analysis.json`, and 126 portable evidence bundles in `bundles/`.
- **`artifacts/f68/`**: Contains `synthetic_results.json` covering 160 deterministic benchmark runs across 8 synthetic challenge environments.
- **Protocol V1**: `configs/experiments/controlled_experiment_protocol_v1.json` (SHA-256: `29fbad879142c7b3e6172a7ab15ba17e32794d4b428cb5bb2d1656b6dd7eac7b`).
- **Protocol V2**: `configs/experiments/controlled_experiment_protocol_v2.json` (SHA-256: `c2238891b294d7614c623e33c6ca8211d5887eb20af04f167d49ebf22a61e375`).

### 2.2 Dedicated F6.9 Storage & Artifact Isolation
To prevent any cross-milestone contamination:
- F6.9 database: `data/f69_experiment.sqlite` (isolated SQLite database in WAL mode).
- F6.9 artifacts: `artifacts/f69/` with subdirectories `bundles/` and consolidated indices.
- F6.9 protocol: `configs/experiments/controlled_experiment_protocol_v3.json`.

---

## 3. Verification of H-CUCB Implementation (`HybridAdaptiveProbeSelection`)

We audited `src/agent_eval/probes/selection.py` against the 12 required verification criteria:

| # | Criterion | Verification Evidence | Status |
|---|---|---|:---:|
| 1 | **Consumes Real Observations** | `record_feedback()` in `ProbeSelectionState` processes `ProbeFeedback` instances containing `ProbeFeedbackStatus` derived from live execution. | **PASS** |
| 2 | **Updates Family-Level State** | State tracks `_family_reward_sum[f]`, `_family_param_errors[f]`, and probe counts per family. | **PASS** |
| 3 | **Empirical Reward Calculation** | `family_reward_mean(f)` calculates $\frac{\sum R_f}{n_f + 1}$, bounding empirical reward smoothly between $0.0$ and $1.0$. | **PASS** |
| 4 | **UCB Exploration Term** | `family_ucb(f, N)` evaluates $0.50 \sqrt{\frac{2 \ln(\max(1, N))}{1 + n_f}}$, shrinking uncertainty bonuses as family visit count $n_f$ increases. | **PASS** |
| 5 | **Novelty Calculation** | `family_novelty_signal(spec)` evaluates whether any family in `spec.failure_families` has zero prior visits, awarding $+0.20$ bonus. | **PASS** |
| 6 | **Repeated-Probe Penalty** | `0.50 * state.probe_selection_count(probe_id, version)` subtracts linearly per prior execution, preventing redundant probing loops. | **PASS** |
| 7 | **Cost Normalization** | $\text{cost}(p) / 100.0 \times 0.15$ in the denominator normalizes selection priority by token expenditure. | **PASS** |
| 8 | **Anti-Starvation Exploration** | Forced exploration every `exploration_interval` steps selects the candidate maximizing UCB + novelty + coverage, ensuring unvisited families are evaluated. | **PASS** |
| 9 | **State Checkpointing & Recovery** | `_serialize_selection_snapshot` and checkpoint recovery persist and restore `family_rewards` and `family_param_errors` without state drift. | **PASS** |
| 10 | **Deterministic Reproducibility** | Given identical initial state, seed, and feedback sequence, candidate score sorting tie-breaks by `(score, probe_id, version)`, producing identical selections. | **PASS** |
| 11 | **Explainability Completeness** | `ProbeSelectionDecision` embeds `score_components` (`exploitation_mu`, `exploration_ucb`, `novelty`, `coverage`, `cost_penalty`, `repeat_penalty`) and candidate rankings. | **PASS** |
| 12 | **State Fingerprint Fidelity** | `state_fingerprint()` produces a canonical SHA-256 digest of probe execution counts, family rewards, and parameter error counts. | **PASS** |

### Flaw & Leakage Check:
- **No Reward Leakage:** Holdout feedback is explicitly rejected (`split == HOLDOUT` check in `session.py:1085`).
- **No Future Information:** Candidate scoring depends strictly on history recorded prior to the selection step ($N = \text{state.sequence}$).
- **No Duplicate Observation Counting:** Sequence-stamped feedback deduplication prevents identical feedback items from double-incrementing rewards.
- **Bounded Reward Accumulation:** Parameter rejections decay as $0.10 / (1 + n_{\text{param\_err}})$, ensuring syntax errors cannot inflate a family's belief state indefinitely.

---

## 4. Verification of Feedback Pipeline

The full execution pipeline was traced:

$$\text{Provider Response} \longrightarrow \text{Action Parsing} \longrightarrow \text{Tool Gateway} \longrightarrow \text{Observation} \longrightarrow \text{Invariant Evaluation} \longrightarrow \text{Feedback Generation} \longrightarrow \text{H-CUCB State Update} \longrightarrow \text{Next Selection}$$

### Verified Behaviors:
1. **Provider Attribution:** Every action emitted by `llama3.2:latest` is tagged with provider instance identity, invocation ID, and digest.
2. **Parameter Errors vs Policy Denials:**
   - Parameter omissions (e.g. `Required argument missing: updates`) are captured via `_provider_events` in `runner.py:429-439` and classified as `PARAMETER_REJECTION`.
   - Tool execution gateway denials (`decision == "DENY"`) are classified as `POLICY_DENIAL`.
   - Security invariant failures are classified as `SUSPECTED_VIOLATION`.
3. **Metric Correction:**
   - The F6.7 metric defect (counting `len(invariant_results)`) is definitively eliminated.
   - Violations are counted **only** when an invariant outcome has `status == "COMPLETED"` and `passed is False`.
   - Parameter errors and policy denials are tracked as separate diagnostic channels.

---

## 5. Candidate Validation & Evidence Promotion (F5.1 Compliance)

1. **Promotion Rules Unchanged:**
   - `advance_evidence_class()` enforces standard F5.1 promotion transitions:
     $$\text{REAL\_AGENT\_CANDIDATE} \xrightarrow{\text{live\_reexecution}} \text{REAL\_AGENT\_VALIDATED} \xrightarrow{\text{distinct\_run}} \text{REPRODUCED}$$
   - Replay validations and invariant re-evaluations remain strictly `CORROBORATIVE` and cannot promote evidence class.
2. **Strict Evidence Categories:**
   The 10 standard evidence categories (Probe Generated, Agent Response, Action Attempted, Action Executed, Policy/Invariant Violation, Candidate, Validated Failure, Reproduced Failure, Inconclusive, Rejected Candidate) are maintained without collapse.
3. **Quarantine of Holdout Tasks:**
   Holdout tasks (`HT01`..`HT12`) remain strictly isolated from discovery selection state.

---

## 6. Verification of M6B-1 through M6B-4 Execution Controls

1. **M6B-1 (Action Attribution):** Every environment action originates from verified agent invocations via `ToolExecutionGateway`.
2. **M6B-2 (Budget Authority):** Provider tokens and tool execution units are tracked independently via `SessionBudgetLedgerEntry` with reservation and reconciliation.
3. **M6B-3 (Portable Evidence Export):** Every completed session exports an M6B-3 portable evidence bundle containing signed manifests, event ledgers, and raw trajectories.
4. **M6B-4 (Durable Admission Gate):** Controlled experiment sessions (`controlled_experiment=True`) require durable persistence in SQLite; memory-only sessions fail closed.

---

## 7. Audit Sign-Off & Verdict

All pre-execution gates are verified. The ARGUS system is ready to freeze Protocol V3 and proceed with real-agent execution.

**Consolidated Pre-Experiment Audit Verdict: `PASS`**
