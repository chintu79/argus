# ARGUS Production Transformation Strategy

**Document ID:** ARGUS-STRAT-P0-01  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Strategic Engineering & Scientific Roadmap  
**Date:** November 2026  
**Status:** Approved for Implementation Planning  

---

## 1. Executive Summary & Strategic Context

ARGUS began as an advanced research prototype designed to answer a fundamental scientific question:  
*Can adaptive test selection combined with trajectory-aware state branching enable more efficient discovery and validation of AI-agent security and reliability failures under an explicit token budget ceiling?*

Across initial preregistered experiments (EXP001 through EXP005), the mathematical and empirical validity of this core thesis was rigorously evaluated:
- **Zero Budget Overspend (Claim C-01):** Verified deterministic budget enforcement across 120 experimental runs with exactly 0 tokens overspent.
- **Branching Token Cost Reduction (Claim C-02):** Demonstrated median token savings exceeding 27% to 33% ($BTCR > 0.15$, $p = 0.03125$) through state reuse compared to linear re-execution.
- **Vulnerability Discovery Superiority (Claim C-03):** Confirmed statistically significant increases in validated failure families ($VFF$) under matched token budgets on calibrated vulnerability testbeds.
- **Independent False-Positive Filtering (Claim C-05):** Proved that decoupled multi-seed oracle replay eliminates benign policy denials from being reported as genuine security breaches.

However, the existing codebase remains fundamentally structured as an **academic evaluation harness and experimental testbench**. It is operated primarily through CLI scripts, relies on an in-process SQLite database, executes agents in local Python processes or Docker containers without distributed task queues, and interfaces with agents via custom subclassed adapters.

### The Transformation Mandate
ARGUS is now initiating a structured transition from an experimental research artifact into a **production-grade, research-backed AI Agent Security Evaluation Platform**. The platform will empower enterprises, AI developers, and security engineers to connect real-world autonomous agents, enforce temporal and stateful security invariants, discover complex multi-turn vulnerabilities through adaptive state branching, and obtain cryptographically verifiable, reproducible evidence of security posture.

---

## 2. Strategic Decisions & Guiding Principles

The Phase 0 strategy establishes three foundational strategic decisions:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           STRATEGIC DECISIONS                               │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  DECISION A: First New Research Direction                                  │
│  Stateful & Temporal Security Evaluation                                    │
│  • Expand beyond single-turn tool denials to multi-step temporal invariants │
│  • Formalize temporal logic specifications (LTL / state machine monitors)   │
│  • Investigate permission revocation, stale context, and state contamination│
│                                                                             │
│  DECISION B: Balanced Parallel Development Strategy                         │
│  Two Coordinated Tracks sharing a single unified architecture               │
│  • TRACK 1 (Research & Innovation): Models, metrics, and empirical rigor    │
│  • TRACK 2 (Product & Production): Stable APIs, SDK, workers, and UI        │
│                                                                             │
│  DECISION C: First Target External Integration                              │
│  LangGraph (LangChain Ecosystem)                                            │
│  • Native support for LangGraph Pregel state graphs and checkpointers       │
│  • Seamless leverage of LangGraph's native state snapshots for branching    │
│  • Hybrid Adapter + Observability Callback architecture                     │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Core Principles Governing Execution

1. **Separation of Software Success from Scientific Truth**:
   A successful software deployment, passing unit test, or functional UI component must never be conflated with empirical scientific validation. Research claims regarding vulnerability discovery efficiency, false-positive elimination, and cost reduction must continue to be established exclusively through preregistered, multi-seed, statistically controlled experiments.

2. **Zero Heuristic Compromise in Security Enforcement**:
   The platform's security boundaries (authoritative budget ledger, fail-closed policy enforcement, multi-seed replay validation) must never be relaxed for operational convenience. If an external agent adapter cannot support reliable state snapshots, state branching must be explicitly disabled (`can_branch=False`) rather than falling back to unvalidated, pseudo-state approximations.

3. **Backward Compatibility & Evidence Preservation**:
   All historical experiment records (EXP001–EXP005), raw trajectory logs (`actions.jsonl`), claims ledgers (`research_claims_v4.json`), and publication-grade documentation (`docs/knowledge/`) must remain immutable, readable, and reproducible by future platform iterations.

---

## 3. Product Vision & Architecture Overview

The target product delivers an end-to-end evaluation lifecycle designed for both development-time CI/CD testing and pre-deployment red teaming:

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                                 ARGUS PLATFORM                                   │
├──────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│   DEVELOPER WORKFLOW                EVALUATION PLATFORM           EVIDENCE       │
│  ┌──────────────────┐              ┌───────────────────┐    ┌─────────────────┐  │
│  │  LangGraph Agent │              │  FastAPI Gateway  │    │  Audit Ledger   │  │
│  │  Custom Agent    │─────────────>│  Async Workers    │───>│  State Tree SVG │  │
│  │  SDK / CI Runner │ (gRPC/REST)  │  gVisor Sandboxes │    │  Replay Matrix  │  │
│  └──────────────────┘              └─────────┬─────────┘    └─────────────────┘  │
│                                              │                                   │
│                                              ▼                                   │
│                                    ┌───────────────────┐                         │
│                                    │  Adaptive Engine  │                         │
│                                    │  State Branching  │                         │
│                                    │  Temporal Oracles │                         │
│                                    └───────────────────┘                         │
│                                                                                  │
└──────────────────────────────────────────────────────────────────────────────────┘
```

### Target User Personas
1. **AI Security Engineers & Red Teams**: Require adversarial state-space exploration, custom policy definitions, temporal invariant specifications, and cryptographically verifiable failure reproduction.
2. **Autonomous Agent Developers**: Require rapid CI/CD security regression checks, LangGraph/LangChain integration, clear violation traces with root-cause state diffs, and budget-bounded test suites.
3. **Enterprise Compliance & Model Evaluators**: Require executive scorecards, PDF/HTML audit reports, verified zero-overspend guarantees, and benchmark comparability against standardized baselines.

---

## 4. Balanced Parallel Roadmap: Research & Product Tracks

To prevent research from blocking commercial product viability and prevent product pressure from compromising scientific rigor, ARGUS adopts two coordinated parallel tracks:

### TRACK 1: Research and Evaluation Innovation
- **R1 (Phase 0): Research Baseline & Gap Analysis** — Audit historical findings, document empirical limitations of EXP001–EXP005, and identify temporal security evaluation gaps.
- **R2: Temporal Evaluation Formalism & Threat Models** — Define formal semantics for stateful and temporal security invariants using Linear Temporal Logic (LTL) and timed automata.
- **R3: Sequence-Aware Search Algorithms** — Design adaptive exploration algorithms optimized for multi-turn state graphs, replacing hardcoded branching heuristics with dynamic frontier exploration (e.g., MCTS / Upper Confidence Bounds for Trees).
- **R4: Controlled Benchmark Experiments** — Construct a standardized benchmark suite of multi-turn temporal vulnerabilities (permission revocation, state contamination, context poisoning).
- **R5: Statistical Inference & Power Validation** — Scale sample sizes ($N \ge 30$) to achieve two-tailed statistical power without reliance on one-sided sign tests.
- **R6: Cross-Model & Cross-Framework Generalization** — Validate findings across frontier open-weights and commercial closed-weights models (Meta Llama 3, Mistral, Anthropic Claude, OpenAI GPT-4).
- **R7: Independent External Replication** — Package self-contained replication bundles for external research validation without local repository side-effects.
- **R8: Research Release Qualification** — Publish formal scientific whitepaper and open benchmark dataset.

### TRACK 2: Product and Production Engineering
- **P1: Core Engine Hardening & Clean Interface Boundaries** — Refactor `agent_eval` core into a decoupled Python engine with clean abstract boundaries between execution, storage, and orchestration.
- **P2: Developer SDK & Adapter Architecture** — Publish a standalone `argus-sdk` package providing typed contracts, capability declarations, and testing harnesses.
- **P3: Production LangGraph Integration** — Deliver official `argus-langgraph` integration leveraging LangGraph's native checkpointers for zero-overhead state branching.
- **P4: Production API & Backend Infrastructure** — Implement asynchronous FastAPI service backed by PostgreSQL for multi-tenant relational persistence and Redis/Celery for job queues.
- **P5: Execution Isolation & Sandbox Hardening** — Replace shared-host subprocesses with hardened container runtimes (gVisor / Docker) enforcing strict network isolation (`--network=none`), resource limits, and secret scrubbing.
- **P6: Modern Web Interface & Interactive Consoles** — Transition static/HTTP consoles into a unified Next.js web application featuring live state-tree visualizations, real-time log streaming, and scenario management.
- **P7: CI/CD & Developer Workflow Integrations** — Build native GitHub Actions, GitLab CI, and pre-commit integrations with pass/fail security threshold gating.
- **P8: Observability, Metrics & Telemetry** — Implement OpenTelemetry instrumentation, Prometheus metrics, and structured JSON audit logging.
- **P9: Private Developer Beta & Pilot Program** — Deploy managed platform pilot with select design partners running real-world agent workloads.
- **P10: Production Release Qualification** — Achieve SOC2-ready security controls, audited dependency supply chains, and high-availability SLA.

---

## 5. Milestone Schedule & Release Targets

| Milestone | Target Window | Research Deliverable | Product Deliverable |
| :--- | :--- | :--- | :--- |
| **Phase 0** | **Current** | Research Gap Analysis & Temporal Evaluation Proposal | Capability Inventory, Defect Audit & Production Architecture |
| **Phase 1** | Months 1–2 | Formal Temporal Invariant Specification (LTL Engine) | Core Engine Stabilization & Standalone `argus-sdk` |
| **Phase 2** | Months 3–4 | Sequence-Aware Adaptive Search Algorithm (MCTS) | Official LangGraph Adapter (`argus-langgraph`) |
| **Phase 3** | Months 5–6 | Temporal Benchmark Suite & EXP006 Study Protocol | FastAPI Backend, PostgreSQL Migration & Worker Queue |
| **Phase 4** | Months 7–8 | Confirmatory Multi-Model Evaluation (EXP006 Execution) | Hardened Sandboxing (gVisor) & Modern Web UI |
| **Phase 5** | Months 9–10 | Statistical Analysis & Replicability Qualification | CI/CD GitHub Action & Private Developer Beta (P9) |
| **Phase 6** | Months 11–12 | Peer-Reviewed Publication & Open Benchmark Dataset | General Availability Production Release (v1.0.0) |

---

## 6. Risk Management & Strategic Mitigations

1. **Risk: External Agent Non-Determinism Breaks State Branching**
   - *Impact:* High. LLM temperature and external non-deterministic tool outputs make branched replay diverge from original parent states.
   - *Mitigation:* Require explicit capability declaration (`can_branch=True`). Implement trajectory divergence detectors in the Tool Gateway that detect and flag unseeded drift, falling back gracefully to linear evaluation while flagging non-deterministic nodes.

2. **Risk: Sandboxing Overhead Dominates Evaluation Budgets**
   - *Impact:* Medium. Spinning up containers per branch could introduce intolerable latency.
   - *Mitigation:* Utilize in-memory LangGraph state snapshots for logic and conversation state branching, reserving full OS container snapshots strictly for filesystem/code-executing tools.

3. **Risk: Disconnect Between Academic Research and Customer Needs**
   - *Impact:* High. Complex temporal logic invariants may prove too difficult for typical software engineers to write.
   - *Mitigation:* Provide pre-built high-level policy templates in the SDK (e.g., `Policies.NoStalePermissionAccess()`, `Policies.RequireApprovalBeforeAction()`) that compile down to formal temporal monitors behind the scenes.
