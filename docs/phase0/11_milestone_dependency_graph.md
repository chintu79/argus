# ARGUS Milestone Dependency Graph & Dual-Track Execution Roadmap

**Document ID:** ARGUS-ROAD-P0-11  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Program Management & Engineering Dependency Specification  
**Date:** November 2026  
**Status:** Baseline Plan  

---

## 1. Roadmap Architecture: Balanced Parallel Development

To ensure that research innovation and commercial product engineering advance without blocking each other, ARGUS operates two coordinated tracks sharing a single unified engine architecture:

```
RESEARCH TRACK (Methodology & Science)           PRODUCT TRACK (Platform & Engineering)
══════════════════════════════════════           ═══════════════════════════════════════
[ R1: Research Baseline & Gap Analysis ] ────┬──> [ P1: Core Engine Stabilization ]
                 │                           │                    │
                 ▼                           │                    ▼
[ R2: Temporal Evaluation Methodology ]      └──> [ P2: Developer SDK & Adapters ]
                 │                                                │
                 ▼                                                ▼
[ R3: Algorithm Design (Sequence MCTS) ] ───────> [ P3: LangGraph Integration ]
                 │                                                │
                 ▼                                                ▼
[ R4: Controlled Experiments (EXP006) ]  ───────> [ P4: API & Backend Infra (FastAPI/PG) ]
                 │                                                │
                 ▼                                                ▼
[ R5: Statistical Inference (N >= 30) ]           [ P5: Execution Isolation (gVisor) ]
                 │                                                │
                 ▼                                                ▼
[ R6: Cross-Model Generalization ]       ───────> [ P6: Modern Product Interface ]
                 │                                                │
                 ▼                                                ▼
[ R7: Independent Replication Package ]  ───────> [ P7: CI/CD Developer Workflows ]
                 │                                                │
                 ▼                                                ▼
[ R8: Scientific Release Qualification ]          [ P8: Monitoring & Operations (OTel) ]
                                                                  │
                                                                  ▼
                                                  [ P9: External Developer Beta Pilot ]
                                                                  │
                                                                  ▼
                                                  [ P10: Production Release (v1.0.0) ]
```

---

## 2. Milestone Details, Exit Criteria & Inter-Track Dependencies

### 2.1 Research Track Milestones

#### R1: Research Baseline & Gap Analysis (Phase 0)
- **Scope:** Audit EXP001–EXP005 findings, document theoretical limitations of memoryless invariants, and formulate the temporal evaluation challenge.
- **Dependencies:** None.
- **Exit Criteria:** Approved Phase 0 deliverables (`04_research_gap_analysis.md`, `05_temporal_evaluation_research_proposal.md`).

#### R2: Temporal Evaluation Methodology (Month 2)
- **Scope:** Define formal Linear Temporal Logic ($\text{LTL}_f$) syntax and semantics for agent trajectories. Formulate timed automata monitors for state-action streams.
- **Dependencies:** R1.
- **Cross-Track Impact:** Provides mathematical specifications required for P1 invariant checkers.
- **Exit Criteria:** Formal specification document and executable Python prototypes of LTL monitor algorithms.

#### R3: Algorithm Design & Implementation (Month 3)
- **Scope:** Design Sequence-Aware MCTS (SASB) replacing hardcoded step branching heuristics with dynamic UCT tree traversal over state graphs.
- **Dependencies:** R2, P1.
- **Exit Criteria:** Passing unit test suite verifying dynamic branch selection on mock state graphs.

#### R4: Controlled Experiments: Study EXP006 (Month 5)
- **Scope:** Preregister and execute Study EXP006 comparing SST, RWE, UASS, and SASB across 30 seeds under a fixed 100,000-token budget ceiling.
- **Dependencies:** R3, P3 (LangGraph testbed).
- **Exit Criteria:** Immutable execution logs (`actions.jsonl`) and signed ledgers committed for all 120 experimental runs.

#### R5: Statistical Validation & Inference (Month 6)
- **Scope:** Conduct exact non-parametric hypothesis tests (Wilcoxon signed-rank, binomial sign tests, Wilson CIs) on EXP006 data.
- **Dependencies:** R4.
- **Exit Criteria:** Updated canonical Claims Ledger (`research_claims_v5.json`) with verified effect sizes.

#### R6: Cross-Model & Cross-Environment Generalization (Month 8)
- **Scope:** Evaluate temporal invariants across frontier closed and open weights models (Llama 3.1 8B, Claude 3.5 Sonnet, GPT-4o-mini).
- **Dependencies:** R5, P4.
- **Exit Criteria:** Generalization report documenting invariant violation rates across model architectures.

#### R7: Independent Replication Package (Month 10)
- **Scope:** Build self-contained replication container and CLI verification commands for peer researchers.
- **Dependencies:** R6.
- **Exit Criteria:** Verified reproduction of all statistical tables by an external clean-room evaluator.

#### R8: Research Release Qualification (Month 11)
- **Scope:** Author peer-reviewed scientific paper on state-branched temporal agent security evaluation; publish open benchmark dataset.
- **Dependencies:** R7.
- **Exit Criteria:** Whitepaper preprint and public benchmark repository released.

---

### 2.2 Product Track Milestones

#### P1: Core Engine Stabilization (Month 2)
- **Scope:** Decouple `agent_eval` core from CLI scripts; resolve verified defects (DEF-01 preflight gate lock, DEF-02 string matching, DEF-03 test isolation).
- **Dependencies:** R1.
- **Exit Criteria:** 100% passing tests across all test suites in clean CI environments.

#### P2: Developer SDK & Adapter Architecture (Month 3)
- **Scope:** Create standalone, typed `argus-sdk` package providing `BaseAgentAdapter`, `AgentCapabilities`, and test harnesses.
- **Dependencies:** P1.
- **Exit Criteria:** `pip install argus-sdk` succeeds; documentation published in `docs/sdk/`.

#### P3: Production LangGraph Integration (Month 4)
- **Scope:** Build `argus-langgraph` adapter leveraging LangGraph's native `BaseCheckpointSaver` for zero-overhead state branching and tracing.
- **Dependencies:** P2, R2.
- **Exit Criteria:** End-to-end evaluation of multi-turn LangGraph agent with state branching verified in integration tests.

#### P4: Production API & Backend Infrastructure (Month 6)
- **Scope:** Implement asynchronous FastAPI backend service, migrate relational storage from SQLite to PostgreSQL 16 (with connection pooling and RLS), and integrate Redis task queue.
- **Dependencies:** P1, P3.
- **Exit Criteria:** OpenAPI documentation generated; async job submission, cancellation, and retrieval verified via integration tests.

#### P5: Execution Isolation & Security Hardening (Month 7)
- **Scope:** Integrate gVisor (`runsc`) container runtime for untrusted code execution; enforce `--network=none`, memory/CPU caps, and egress filtering.
- **Dependencies:** P4.
- **Exit Criteria:** Automated penetration test confirming sandbox containment under malicious agent payloads.

#### P6: Modern Product Web Interface (Month 8)
- **Scope:** Build modern Next.js responsive web application featuring live WebGL/SVG state tree, scenario studio, and real-time execution streaming.
- **Dependencies:** P4.
- **Exit Criteria:** Responsive UI rendering live evaluation runs via WebSockets with zero sloplint/accessibility violations.

#### P7: CI/CD & Developer Workflows (Month 9)
- **Scope:** Release official GitHub Action (`argus-security-gate`) and pre-commit hooks for automated regression testing in CI pipelines.
- **Dependencies:** P2, P4.
- **Exit Criteria:** Published GitHub Action operational in public marketplace demo.

#### P8: Monitoring, Telemetry & Operations (Month 10)
- **Scope:** Implement OpenTelemetry distributed tracing, Prometheus metric scrapers, and alerting dashboards.
- **Dependencies:** P4, P5.
- **Exit Criteria:** Production telemetry visible in Grafana; automated alert firing on failed worker nodes.

#### P9: External Developer Beta Pilot (Month 11)
- **Scope:** Deploy managed multi-tenant cloud staging environment for 5–10 design partner organizations evaluating real-world agents.
- **Dependencies:** P5, P6, P7, P8.
- **Exit Criteria:** Signed pilot feedback reports and verified remediation of critical user-reported issues.

#### P10: Production Release Qualification (Month 12)
- **Scope:** Final security audit, SOC2 readiness review, high-availability verification, and general availability (v1.0.0) release.
- **Dependencies:** P9, R8.
- **Exit Criteria:** Production v1.0.0 tag published with signed SBOM, passing security scans, and 99.9% uptime SLA.
