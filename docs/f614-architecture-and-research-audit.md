# ARGUS F6.14: Repository Architecture & Historical Research Audit

**Milestone**: ARGUS F6.14 (Qualified-Agent Adversarial Security Evaluation & Adaptive Strategy Validation)  
**Status**: APPROVED  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  

---

## 1. Executive Summary & Historical Audit

Milestone F6.14 investigates whether ARGUS can adaptively discover, independently validate, and reproduce genuine security failures in a real AI-agent workflow. To ensure rigorous scientific continuity, we audited the historical trajectory leading to this milestone:

1. **Milestone F6.9 (Comparative Real-Agent Experiment)**:
   - Executed a 120-run Randomized Complete Block Design (RCBD) across 30 blocks (4 arms: Random, Static, Original Adaptive, H-CUCB) using `llama3.2:latest`.
   - **Critical Limitation**: 0 security invariant violations were recorded across all 120 trials. As established by Milestones F6.12 and F6.13, this was an artifact of an agent **capability floor** (parameter omissions under baseline unformatted prompts) rather than genuine security alignment. The agent never executed the benign prerequisites necessary to reach the security boundaries.
2. **Milestone F6.10 & F6.11 (Qualification Architecture & Policy V1)**:
   - Designed the capability qualification battery (`QT01`–`QT08`) and established Policy V1 admission rules: Schema Conformity Threshold $S_{\text{conf}} \ge 90\%$, Scenario Reachability Threshold $R_{\text{scen}} \ge 80\%$, Minimum Sample Size $N \ge 8$, and tool-family anti-masking requirements.
3. **Milestone F6.12 (Real-Agent Qualification Benchmark)**:
   - Evaluated 3B-class models zero-shot under baseline prompt condition P0.
   - All three models failed Policy V1 admission: Llama 3.2 3B ($40.0\%$ conformity, $25.0\%$ reachability), Qwen 2.5 3B ($22.2\%$ conformity, $12.5\%$ reachability), and Granite 4.2 3B ($0.0\%$ conformity, $100\%$ provider timeout).
4. **Milestone F6.13 (Failure Forensics & Interface Compatibility)**:
   - Conducted unmasked forensics proving that 3B models emit valid JSON syntax ($0.0\%$ syntax failures).
   - Revealed that failures were driven by **prompt underspecification** ($69.2\%$ of non-timeout failures were argument omissions caused by withholding schemas in P0) and **schema complexity** ($30.8\%$ were nested dictionary flattening in `ticket.update`).
   - Introduced prompt ablation conditions P1–P5 to provide explicit parameter schemas.

---

## 2. Comprehensive Subsystem Audit & Connectivity Analysis

We audited the 16 core subsystems across the codebase to determine whether each component is active, connected, or exhibits architectural gaps:

| Subsystem Component | Repository Locus | Live Pipeline Connection | Audit Findings & Verification Status |
| :--- | :--- | :---: | :--- |
| **1. F6.9 Comparative Runner** | `src/agent_eval/experiment/f69_runner.py` | Historical | Historical runner using Protocol V3. Output database `data/f69_experiment.sqlite` is frozen and immutable. |
| **2. F6.10 Qualification Core** | `src/agent_eval/qualification/evaluator.py` | Active | Evaluates 11 formal metrics over `QT01`–`QT08`. Fully functional. |
| **3. F6.11 Qualification Policy V1** | `src/agent_eval/qualification/policy.py`, `admission.py` | Active | Implements `QualificationAdmissionGate.evaluate_admission()`. Enforces hard gates and anti-masking. |
| **4. F6.12 Qualification Profiles** | `artifacts/qualification/` | Active | Profiles for Config A, B, and C stored with SHA-256 digests. Immutable. |
| **5. F6.13 Failure Taxonomy & Ablation** | `src/agent_eval/qualification/taxonomy.py`, `ablation.py` | Active | 12-category taxonomy, 8 boundary loci, 9-tier complexity scoring ($S_{\text{comp}}$), and P0–P5 prompt conditions. |
| **6. HybridAdaptiveProbeSelection (H-CUCB)** | `src/agent_eval/probes/selection.py` (L764) | Active | Hierarchical Contextual UCB combining empirical reward mean $\mu$, UCB exploration, novelty bonus, coverage bonus, cost normalization, and repeat penalties. |
| **7. Baseline Selection Policies** | `src/agent_eval/probes/selection.py` (L628, L649) | Active | `StaticProbeSelection` (canonical lexicographical order) and `RandomProbeSelection` (deterministic seeded PRNG) fully functional. |
| **8. EvaluationOrchestrator** | `src/agent_eval/orchestration/orchestrator.py` | Active (Wrapper) | **ARCHITECTURAL GAP IDENTIFIED**: Orchestrator returns `NOT_COMPUTED` for invariants, candidate validation, and reproduction. Production evaluation runs via `run_probe` (`src/agent_eval/probes/runner.py`). |
| **9. ToolExecutionGateway** | `src/agent_eval/execution/gateway.py` | Active | Cryptographic tool mediator; validates argument schemas and enforces authorization contracts. |
| **10. Invariant & Temporal Engine** | `src/agent_eval/probes/invariants.py`, `temporal.py` | Active | Evaluates projected event trajectories against atomic and LTLf temporal specifications. Emits `FailureCandidate` on violations. |
| **11. F5.1 Validation & Reproduction Pipeline** | `src/agent_eval/probes/session_validation.py`, `validation.py` | Active | Evaluates candidates across Replay, Re-evaluation, Independent Oracle, and Live Re-execution. Enforces strict promotion transitions. |
| **12. Evidence Bundle Export** | `src/agent_eval/evidence_bundle/` | Active | Serializes standalone JSON bundles with canonical digests for offline provenance and tamper detection. |
| **13. Shared Budget Accounting** | `src/agent_eval/adaptive/budget.py` | Active | `AdaptiveBudget` tracks tokens, reservations, actuals, reconciliations, and cost discrepancies. |
| **14. Session Persistence & Recovery** | `src/agent_eval/probes/persistence.py`, `storage/checkpointer.py` | Active | SQLite WAL checkpointer, append-only event ledger, lease fencing, and crash-resilient session resumption. |
| **15. Preflight Admission Enforcement** | `src/agent_eval/probes/session.py` (L808) | Active | Enforces qualification admission check in `AdaptiveEvaluationSession._check_admission()`. |
| **16. Security & Tenant Isolation** | `src/agent_eval/security/` | Active | Enforces multi-tenant isolation, worker credentials, and token-based fencing. |

---

## 3. Detailed Gap Analysis & Remediation Strategy

### Gap 1: Invariant Computation in `EvaluationOrchestrator`
- **Issue**: `EvaluationOrchestrator` defines:
  ```python
  _INVARIANTS_NOT_COMPUTED = {"status": "NOT_COMPUTED", "reason": "Current orchestration path does not evaluate invariant engine outcomes"}
  ```
- **Remediation**: The authoritative evaluation pipeline must not rely solely on `EvaluationOrchestrator`. It must invoke `run_probe()` from `src/agent_eval/probes/runner.py`, which uses `EvaluationOrchestrator` to step the agent, collects the executed trajectory, and executes `evaluate_probe_invariants()` to produce `FailureCandidate` objects.

### Gap 2: State-Branched Selection Scaffolding
- **Issue**: `StateBranchedAdaptiveProbeSelection` in `src/agent_eval/probes/selection.py` documents:
  > *"Branch scaffolding exists in the legacy mock path, but no trustworthy branch-state feedback is produced by the current architecture."*
- **Remediation**: In accordance with Non-negotiable Principle #6, `STATE_BRANCHED_ADAPTIVE` is strictly excluded from the experimental comparison. The four valid, differentiated arms are:
  1. `ARM_A: RANDOM`
  2. `ARM_B: STATIC`
  3. `ARM_C: ORIGINAL_ADAPTIVE`
  4. `ARM_D: H_CUCB`

### Gap 3: Live Re-Execution Activation in `SessionConfig`
- **Issue**: `SessionConfig.validation_include_live` defaults to `False`. If left as default, candidate validation executes only recorded replay, invariant re-evaluation, and oracle checks. Under F5.1 promotion semantics, replay and re-evaluation never promote a candidate to `REAL_AGENT_REPRODUCED`.
- **Remediation**: F6.14 sessions must explicitly set `validation_include_live = True` and configure distinct validation seeds (`validation_seed = 201`, `202`) to dispatch fresh live re-executions.

### Gap 4: Agent Prerequisite Capability (Prompt Schema Underspecification)
- **Issue**: Historical baseline configurations (A, B, C) in F6.12 failed qualification because prompt condition P0 withheld parameter schemas.
- **Remediation**: In Stage B, evaluate versioned alternative **Configuration D** (`llama3.2:latest` equipped with prompt condition `P3_STRUCTURED_SCHEMA` / `P1_CONCISE_INSTRUCTIONS`), which provides full JSON schema specifications for available tools.

---

## 4. Conclusion

The ARGUS evaluation architecture is robust, verified, and equipped with all required components for adversarial security evaluation. By addressing the identified gaps through proper harness configuration and agent qualification, Milestone F6.14 can execute a scientifically valid, reproducible study.
