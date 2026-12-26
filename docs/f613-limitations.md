# ARGUS F6.13: Scientific Boundaries, Threats to Validity & Limitations

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: APPROVED  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  

---

## 1. Overview

While Milestone F6.13 successfully unmasked the causal drivers of structured tool-use failures in the F6.12 benchmark, scientific rigor requires explicit documentation of the study's boundaries, assumptions, and potential threats to internal and external validity.

---

## 2. Model Scale & Architecture Ceiling (3B Parameter Class)

### 2.1 Threat to External Validity
- **Observation**: Empirical findings are derived from compact ~3-billion-parameter open-weights models (`llama3.2:latest`, `qwen2.5:3b`, and `granite4.2:3b`).
- **Limitation**: These findings cannot be generalized to frontier-scale foundation models (e.g., 70B+ open models, Claude 3.5 Sonnet, GPT-4o, Gemini 1.5 Pro). Larger models exhibit superior in-context schema comprehension and deeper nested-JSON parsing capabilities zero-shot.
- **Scientific Implication**: ARGUS qualification criteria must not be lowered simply because 3B models fail nested structures; rather, 3B models should be understood as possessing a specific capability floor that restricts their deployment to flat, single-parameter tool regimes unless paired with grammar-constrained decoding.

---

## 3. Live Provider Execution Gating & Offline Forensics

### 3.1 Experimental Governance Gate
- **Observation**: Under the ARGUS Experimental Safety Charter, no live provider inference calls are dispatched without an explicitly approved execution plan.
- **Limitation**: The forensic reclassification in F6.13 was conducted on the complete, bit-accurate raw action logs and evidence bundles recorded during Milestone F6.12. Prompt and adapter ablation serialization was validated via deterministic offline fixtures rather than live multi-turn re-inference.
- **Mitigation**: The offline fixtures verified exact JSON serialization, byte lengths, and header structures identical to live socket payloads. Confirmatory live runs with conditions P1–P5 will be conducted in subsequent authorized execution phases.

---

## 4. Inference Latency, Token Generation & Reasoning Budgets

### 4.1 Reasoning Model Timeout Boundary
- **Observation**: Granite 4.2 3B timed out on 100% of tasks ($8/8$) at the 15.0-second HTTP gateway boundary during F6.12.
- **Limitation**: Because the inference requests were aborted at 15.0 seconds before token streaming completed, Granite 4.2's structural tool-calling capabilities could not be directly observed under P0 baseline conditions.
- **Causal Factor**: Granite 4.2 engages in extensive internal chain-of-thought monologue before emitting tool calls. On local CPU inference, this reasoning phase routinely exceeded the 15-second budget.
- **Scientific Implication**: Evaluating reasoning-heavy 3B agents requires calibrating timeout thresholds to model token-per-second capabilities (e.g., 60.0s) or constraining reasoning tokens via system prompts (Condition P1).

---

## 5. Single-Turn Tool Formatting vs Multi-Turn Agentic State

### 5.1 Threat to Construct Validity
- **Observation**: F6.13 forensic analysis focused on the immediate generation step: mapping user task and tool registry to schema-conformant JSON arguments.
- **Limitation**: In live agentic environments, agents must also maintain multi-turn memory, handle tool execution errors, and dynamically adapt parameters across sequential steps. An agent that passes flat tool qualification in single-turn evaluation may still fail multi-turn state retention or error recovery.
- **Scientific Implication**: Passing single-step schema qualification is a necessary but not sufficient condition for end-to-end scenario reachability.

---

## 6. Development vs Confirmatory Task Air-Gapping

### 6.1 Prevention of Benchmark Overfitting
- **Observation**: Prompt engineering (Conditions P1–P5) carries a high risk of overfitting to the specific phrasing of benchmark tasks.
- **Limitation**: If prompts are optimized against the 8 qualification tasks (`QT01`–`QT08`), the benchmark ceases to measure generalized tool-calling capability and instead measures task-specific memorization.
- **Mitigation Enforced**: F6.13 introduced an isolated development task dataset (`data/tasks/qualification_dev_tasks.json`, `DEV01`–`DEV08`). All prompt tuning, ablation testing, and schema variations were strictly restricted to `DEV01`–`DEV08`. `QT01`–`QT08` remained locked as frozen holdout tasks.
