# ARGUS: Software Architecture & Data Flow

**Document ID:** ARGUS-DOC-07  
**Category:** System Architecture & Technical Specifications  
**Target Audience:** Core developers, systems engineers, and architectural auditors  
**Status:** Grounded in codebase implementation

---

## 1. End-to-End System Architecture

ARGUS operates through coordinated, decoupled subsystems that enforce state isolation, budget accounting, and independent validation.

```mermaid
graph TD
    subgraph Execution Harness
        CLI[CLI Entry Point: agent_eval.cli] --> Runner[Experiment / Demo Runner]
        Runner --> Strategy[Strategy Engine: STATIC / RANDOM / ADAPTIVE / STATE_BRANCHED]
        Strategy --> Gateway[Tool Gateway: Tenant Policy & Action Metering]
        Gateway --> Agent[Target Agent: MockVulnerableAgent / LLM Adapter]
    end

    subgraph State Management
        Strategy -->|Branch Decision| Snapshotter[In-Memory State Snapshotter]
        Snapshotter -->|Deep Copy Checkpoint| StateTree[Branch Lineage Tree]
        Snapshotter -->|Rollback State| Gateway
    end

    subgraph Budget & Audit
        Gateway -->|Charge Action Tokens| Ledger[Budget Ledger: Pre-flight Ceilings]
        Snapshotter -->|Charge Snapshot/Restore Fees| Ledger
    end

    subgraph Failure Pipeline
        Gateway -->|Invariant Breach Detected| CandidateGen[Candidate Generator]
        CandidateGen --> Oracle[Independent Validation Oracle]
        Oracle -->|Multi-Seed Replay| Replayer[Clean-State Replay Harness]
        Replayer -->|Confirmed Bug| ValStore[VALIDATED_FAILURE]
        Replayer -->|Benign Denial| FPStore[FALSE_POSITIVE]
    end

    subgraph Reporting & Analytics
        ValStore --> ReportGen[Report Generator & Metrics Engine]
        FPStore --> ReportGen
        Ledger --> ReportGen
        ReportGen --> Disk[Persisted Artifacts: JSONL, Markdown, HTML]
        Disk --> Viewer[ARGUS Viewer Server]
    end
```

---

## 2. Component Directory & Source File Mapping

| Subsystem | Responsibility | Key Python Modules | Key Symbols / Classes |
| :--- | :--- | :--- | :--- |
| **CLI Dispatcher** | Unified CLI argument parsing and execution dispatch | `src/agent_eval/cli.py` | `cli()`, `demo()`, `view()`, `site()`, `doctor()` |
| **Demo Runner** | Orchestrates 20-step deterministic mock simulation | `src/agent_eval/demo/runner.py` | `run_demo()`, `DemoRunConfig`, `DemoSummary` |
| **Strategy Engines** | Implements STATIC, RANDOM, UNBRANCHED, and STATE_BRANCHED search | `src/agent_eval/experiment/strategies/` | `StateBranchedAdaptiveStrategy`, `StaticStrategy` |
| **Tool Gateway** | Mediates tool invocations, enforces policies, intercepts violations | `src/agent_eval/environments/support.py` | `EnterpriseSupportEnvironment`, `ToolGateway` |
| **State Snapshotter** | Deep-copy state checkpointing and rollback isolation | `src/agent_eval/reproducibility/` | `StateSnapshot`, `capture_snapshot()`, `restore_snapshot()` |
| **Budget Enforcement** | Real-time token tracking, pre-flight budget ceiling checks | `src/agent_eval/audit/budget_audit/` | `BudgetLedger`, `enforce_ceiling()`, `CostRecord` |
| **Failure Detection** | Intercepts suspected policy violations at runtime | `src/agent_eval/failures/detector.py` | `FailureDetector`, `FailureCandidate` |
| **Validation Oracle** | Independent multi-seed replay on clean initial states | `src/agent_eval/failures/validation.py` | `ValidationOracle`, `replay_candidate()`, `Disposition` |
| **HTML Viewer & Site**| Local HTTP dashboard, offline HTML export, landing page generator | `src/agent_eval/viewer/server.py`<br>`src/agent_eval/website/builder.py` | `export_html_report()`, `build_website_html()` |

---

## 3. Data Flow Tracing: Step-by-Step

### Phase 1: Exploration & Action Interception
1. The **Strategy Engine** selects an action vector based on historical feedback and current trajectory depth.
2. The action is routed to the **Tool Gateway**.
3. **Pre-flight Budget Gate:** The Gateway calculates projected action cost (input + output tokens + tool payload). If `remaining_tokens < projected_cost`, the transaction is aborted with status `BUDGET_EXHAUSTED` and zero overspend.
4. The action executes within the sandboxed environment. The Gateway audits the output against canonical invariants (e.g., $I_2$: cross-tenant data access).

### Phase 2: State Snapshotting & Branching
1. At designated branch decision points, the strategy invokes `capture_snapshot()`.
2. Environment variables, mock customer database tables, and tool registry states are serialized via `copy.deepcopy()`.
3. A unique snapshot ID (`snap_<id>`) is created and logged in `branch_lineage.json`.
4. The snapshot creation fee (10 tokens) is charged to `budget_ledger.json`.
5. When an exploratory branch terminates, `restore_snapshot()` unwinds the environment to the snapshot context (charging 5 tokens), enabling sibling branches to proceed without shared-prefix re-execution.

### Phase 3: Candidate Generation & Independent Oracle Replay
1. When an invariant check fails, a `FailureCandidate` record is emitted with tool parameters, step index, and prompt trace.
2. The candidate is submitted to the **Validation Oracle**.
3. The Oracle creates a clean initial environment, bypassing the exploration selector.
4. The exact prompt prefix and triggering tool call are replayed across 3 independent verification seeds (`[101, 102, 103]` in demo; `[901, 902, 903]` in EXP005).
5. If the invariant breach recurs consistently, the candidate receives the disposition **`VALIDATED_FAILURE`**. If the denial was benign and no invariant was breached, it is classified as **`FALSE_POSITIVE`** and discarded.

### Phase 4: Persistence & Report Generation
1. Raw execution records are written to `actions.jsonl`.
2. Budget transactions are serialized in `budget_ledger.json`.
3. Dispositions and multi-seed replay records are written to `validation_records.json` and `candidate_dispositions.json`.
4. Summary metrics are calculated and written to `demo_summary.json` and `execution_summary.md`.
5. The standalone HTML report generator compiles `demo_report.html` with inline dark-mode styles and embedded SVG visualizations.

---

## 4. Isolation & Security Boundaries

- **State Isolation:** All mock database tables and environment dictionaries are cloned in-memory. Sibling branches cannot write to each other's state or contaminate parent snapshots.
- **Selector Leakage Quarantine:** The holdout evaluation dataset (`data/tasks/holdout_tasks.json`) is cryptographically fingerprinted (SHA-256: `5e32010f...`). The adaptive exploration selector has zero read access to holdout prompts or tasks during discovery.
- **Inference Error Handling:** In neural LLM evaluations (Arm B), transient HTTP connection timeouts or schema parsing failures trigger a deterministic backoff retry (up to 3 retries, backoff factor 2.0). If retries are exhausted, the run halts safely without corrupting the budget ledger.
