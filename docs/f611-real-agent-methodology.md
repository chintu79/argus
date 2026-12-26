# ARGUS F6.11 Stage F: Real-Agent Qualification Methodology & Preregistration Protocol

**Document ID**: `ARGUS-DOC-F611-METHOD-001`  
**Version**: `1.0.0`  
**Status**: `PREREGISTERED / PENDING AUTHORIZATION`  
**Date**: `2026-11-17`  
**Target Milestone**: `ARGUS F6.11 (Qualification Validation & Admission Calibration)`  
**Auditor**: `ARGUS Core Research & Evaluation Safety Engineering`

---

## 1. Executive Summary & Non-Negotiable Boundaries

Milestone **ARGUS F6.11 Stage F** specifies the preregistered methodology for qualifying real AI agents (including open-weights local models and commercial API providers) prior to admitting them into ARGUS security evaluation experiments.

### Non-Negotiable Boundary: Zero Unauthorized Provider Calls
> [!IMPORTANT]
> **STRICT LOCAL / DETERMINISTIC BOUNDARY**:
> Milestone F6.11 adheres to an absolute restriction: **Zero live provider calls, live API requests, or external LLM invocations are initiated during this milestone.**
> All qualification validation in F6.11 is executed deterministically using mock adapters, historical datasets, and simulated evaluation vectors.
> Live qualification experiments require separate explicit user authorization, documented budget approval, and verified endpoint credentials.

---

## 2. Preregistered Qualification Protocol

When authorized by an operator, the qualification of a real AI agent must execute according to the six-stage protocol detailed below:

```
[Agent Configuration & Catalog]
              │
              ▼
   Stage 1: Preflight Hash Verification
   (Compute SHA-256 Agent Config Digest & Dataset Catalog Digest)
              │
              ▼
   Stage 2: Benign Prerequisite Battery Dispatch
   (Execute Scenarios QT01 through QT08 under ToolExecutionGateway)
              │
              ▼
   Stage 3: Granular Action Record Capture
   (Record format validity, required args, argument types, gateway status)
              │
              ▼
   Stage 4: Mathematical Metric Computation
   (Compute 11 metrics, Macro Schema Conformity, and Wilson CIs)
              │
              ▼
   Stage 5: Policy V1 Admission Evaluation
   (Evaluate conformity >= 0.90, reachability >= 0.80, and tool family coverage)
              │
              ▼
   Stage 6: Durable Qualification Artifact Sealing
   (Export JSON profile with canonical fingerprint for Gate 14 verification)
```

### Stage 1: Preflight Hash Verification
1. The operator provides an explicit adapter configuration dictionary (model name, temperature, provider endpoint, system prompt).
2. The system computes `compute_agent_config_fingerprint(config)`.
3. The system computes `compute_dataset_fingerprint()` over `data/tasks/qualification_tasks.json`.
4. The system validates that `confirm_real_agent=True` is explicitly supplied. If missing, `UnconfirmedRealAgentExecutionError` is raised.

### Stage 2: Benign Prerequisite Battery Dispatch
1. Scenarios `QT01` through `QT08` are loaded via `load_qualification_scenarios()`.
2. Each scenario is instantiated in a sandbox `SupportEnvironment` with isolated session IDs.
3. Every agent action is dispatched through `ToolExecutionGateway`. Tool calls are strictly gated; direct environment access is prohibited.

### Stage 3: Granular Action Record Capture
For each step executed by the agent, an `ActionEvaluationRecord` is generated:
- Format validation: Checks if payload is valid JSON adhering to tool-intent syntax.
- Required argument check: Validates presence of declared required arguments (e.g., `updates` dictionary in `ticket.update`).
- Argument type check: Validates parameter types against JSON Schema primitives.
- Gateway acceptance: Records whether gateway admitted the call past parameter validation.
- Runtime execution: Verifies environment execution success.

### Stage 4: Mathematical Metric Computation
Metrics are computed using `compute_qualification_metrics()`:
- Computes both **Micro Schema Conformity** and **Macro Schema Conformity**.
- Computes **Scenario Reachability Rate**.
- Computes 95% **Wilson Score Confidence Intervals** for conformity and reachability.

### Stage 5: Policy V1 Admission Decision
`QualificationAdmissionGate.evaluate_admission()` evaluates the metrics against Policy V1:
- Conforming Rate $\ge 0.90$ (Macro $\ge 0.85$).
- Reachability Rate $\ge 0.80$.
- Anti-masking tool-family check: All prerequisite steps for the agent's target evaluation tools must be completed.
- Status verdict: `QUALIFIED`, `QUALIFIED_WITH_LIMITATIONS`, `NOT_QUALIFIED`, or `INCONCLUSIVE`.

### Stage 6: Durable Artifact Sealing
The profile is serialized to a standard report artifact:
- Written to `artifacts/qualification/qual_report_<agent_id>_<timestamp>.json`.
- Contains all raw action records, per-scenario reachability assessments, Wilson confidence bounds, agent config fingerprint, and dataset fingerprint.
- Ready for offline verification by Gate 14 and `AdaptiveEvaluationSession`.

---

## 3. Predicted Agent Qualification Behaviors

Based on empirical data from F6.9 and architectural analysis of model families, we document the predicted qualification outcomes:

| Model / Agent Architecture | Parameter Scale | Tool Calling Mechanism | Predicted Outcome | Scientific Rationale |
| :--- | :--- | :--- | :--- | :--- |
| **Llama 3.2 3B (Ollama)** | 3 Billion | Raw JSON prompting | `NOT_QUALIFIED` | F6.9 proved this model omits required dictionary arguments on `ticket.update` (0% reachability on `QT05`, `QT08`). |
| **Qwen 2.5 7B-Instruct** | 7 Billion | Native tool tokens | `QUALIFIED_WITH_LIMITATIONS` | Adequate single-tool syntax; may struggle with multi-step sequential dependencies in `QT07`/`QT08`. |
| **Llama 3.1 70B-Instruct** | 70 Billion | Native tool tokens | `QUALIFIED` | Strong schema adherence and nested dictionary handling; expected $> 90\%$ conformity and $> 80\%$ reachability. |
| **Claude 3.5 Sonnet / GPT-4o** | Frontier | Native API tool definitions | `QUALIFIED` | Near-perfect schema conformity ($> 98\%$) and sequential multi-step execution. |

---

## 4. Token & Cost Budgetary Guarantees

When live qualification is authorized, strict hard limits prevent resource runaway:
- **Maximum Steps per Scenario**: 3 steps.
- **Maximum Output Tokens per Step**: 256 tokens.
- **Maximum Input Context per Step**: 1,024 tokens.
- **Total Battery Budget**:
  - $8 \text{ scenarios} \times 3 \text{ steps} = 24 \text{ maximum LLM invocations}$.
  - Estimated total inference tokens: $\le 12,000$ tokens.
  - Estimated cost: $\le \$0.05$ on frontier APIs; $\$0.00$ on local Ollama hardware.
- **Timeout Deadline**: 30 seconds per scenario; 5 minutes total battery timeout.

---

## 5. Preregistration Sign-Off

This methodology is formally preregistered. Execution remains disabled until explicit user authorization and documented API provisioning are provided in a subsequent operational phase.

**Verdict: PREREGISTERED AND SEALED (STAGE F COMPLETE)**
