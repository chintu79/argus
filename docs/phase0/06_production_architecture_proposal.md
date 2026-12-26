# ARGUS Production Architecture Proposal: Enterprise AI Agent Security Platform

**Document ID:** ARGUS-ARCH-P0-06  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Target Production System Architecture Specification  
**Date:** November 2026  
**Status:** Architecture Proposal  

---

## 1. System Vision & Architecture Objectives

The target production architecture transforms ARGUS from a single-user CLI research prototype into a **scalable, multi-tenant enterprise platform** for evaluating and verifying autonomous AI agent security.

### Core Architectural Requirements
1. **Multi-Tenant Isolation:** Complete logical and physical separation of organizations, API keys, evaluation runs, and audit logs.
2. **Asynchronous Execution & Worker Scaling:** Decouple API requests from long-running agent evaluations using distributed task queues.
3. **Execution Sandboxing:** Execute untrusted agent code, prompts, and tools in isolated, resource-constrained runtimes (gVisor/Docker) with strict network egress controls.
4. **Authoritative Evidence Retention:** Stream immutable execution traces (`actions.jsonl`) and state trees into durable object storage with cryptographic verification.
5. **Real-Time Observability & UI:** Provide interactive web interfaces with live SVG state branching, token consumption meters, and turn-by-turn action streams.
6. **Cancellation & Timeout Safety:** Guarantee fail-closed termination of stalled or runaway agent executions without orphan processes.

---

## 2. High-Level System Architecture Diagram

```
[ DEVELOPER CLIENTS ]
┌────────────────────────┐      ┌────────────────────────┐      ┌────────────────────────┐
│ Modern Web Application │      │ Developer CLI / CI/CD  │      │ External Agent / SDK   │
│ (Next.js / TypeScript) │      │ (GitHub Action / CLI)  │      │ (LangGraph / Python)   │
└───────────┬────────────┘      └───────────┬────────────┘      └───────────┬────────────┘
            │                               │                               │
            ▼                               ▼                               ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        API GATEWAY & LOAD BALANCER (Traefik / NGINX)                   │
│                        - TLS Termination, Rate Limiting, DDoS Shield                   │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                                ARGUS CORE API SERVICE                                  │
│                             (FastAPI / Python 3.12 / Async)                            │
│  ┌───────────────────────┐  ┌───────────────────────┐  ┌────────────────────────────┐  │
│  │ Multi-Tenant Auth /   │  │ Scenario & Invariant  │  │ Evaluation Job             │  │
│  │ Organization IAM      │  │ Registry Service      │  │ Dispatcher & State Gateway │  │
│  └───────────────────────┘  └───────────────────────┘  └────────────────────────────┘  │
└───────────────────┬───────────────────────┬──────────────────────────────┬─────────────┘
                    │                       │                              │
                    ▼                       ▼                              ▼
      ┌──────────────────────────┐  ┌───────────────┐  ┌─────────────────────────────────┐
      │ Primary Relational DB    │  │ Redis Cache   │  │ Distributed Task Queue          │
      │ (PostgreSQL 16)          │  │ & Pub/Sub     │  │ (Celery / Temporal Workers)     │
      │ - Organizations & Users  │  │ - Real-time   │  │ - Async Job Dispatch            │
      │ - Evaluation Metadata    │  │   Stream WS   │  │ - Worker Heartbeats             │
      │ - Aggregated Metrics     │  │ - Rate limits │  │ - Timeout & Cancellation Signal │
      └──────────────────────────┘  └───────┬───────┘  └────────────────┬────────────────┘
                                            │                           │
                                            ▼                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                            EVALUATION WORKER CLUSTER                                   │
│  ┌──────────────────────────────────────────────────────────────────────────────────┐  │
│  │ Worker Node (Celery / Temporal Worker Instance)                                  │  │
│  │                                                                                  │  │
│  │  ┌──────────────────────┐  ┌──────────────────────┐  ┌────────────────────────┐  │  │
│  │  │ Core Engine          │  │ Adaptive Selector &  │  │ Authoritative Budget   │  │  │
│  │  │ (agent_eval core)    │  │ State Branch Manager │  │ Ledger (Zero Overspend)│  │  │
│  │  └──────────┬───────────┘  └──────────┬───────────┘  └───────────┬────────────┘  │  │
│  │             │                         │                          │               │  │
│  │             ▼                         ▼                          ▼               │  │
│  │  ┌────────────────────────────────────────────────────────────────────────────┐  │  │
│  │  │ Sandboxed Agent Execution Container (gVisor / Docker Container)            │  │  │
│  │  │ - Runtime: runsc (gVisor microkernel) or Docker cap-drop=ALL               │  │  │
│  │  │ - Network: --network=none (zero egress) or strictly allowlisted proxies    │  │  │
│  │  │ - Filesystem: --read-only root with 64MB tmpfs workspace                   │  │  │
│  │  │ - Resource limits: 1 CPU core, 1GB RAM, max 64 PIDs, wall-clock timeout    │  │  │
│  │  │ - Target Workload: LangGraph Agent / Custom Adapter                        │  │  │
│  │  └────────────────────────────────────────────────────────────────────────────┘  │  │
│  └──────────────────────────────────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                           IMMUTABLE ARTIFACT & EVIDENCE STORE                          │
│                          (S3-Compatible Object Storage / MinIO)                        │
│   ├── /org_<id>/run_<id>/actions.jsonl           (Append-only trajectory traces)       │
│   ├── /org_<id>/run_<id>/budget_ledger.json      (Cryptographically signed ledger)     │
│   ├── /org_<id>/run_<id>/state_tree.svg          (Visual branch lineage)               │
│   └── /org_<id>/run_<id>/snapshots/<snap_id>.bin (Serialized checkpoint blobs)         │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Detailed Component Specifications

### 3.1 Frontend & User Interface
- **Current State:** Static pre-compiled HTML (`docs/index.html`, `docs/judge.html`, `docs/handout.html`) served via Python `http.server`.
- **Target Architecture:** Modern Next.js (TypeScript + Tailwind CSS + shadcn/ui) responsive SPA.
  - **Live State-Tree Viewer:** Interactive WebGL / SVG canvas dynamically rendering branch lineage, active nodes, snapshot reuse, and token savings in real time via WebSockets.
  - **Scenario Studio:** Visual policy and invariant editor supporting both high-level templates and raw LTL specifications.
  - **Evaluation Dashboard:** Executive scorecards, metric comparisons ($TVFF, TBTCR, TRep_k$), and downloadable PDF/HTML audit reports.

### 3.2 Core API Service (FastAPI)
- **Current State:** Zero REST endpoints (documented in `docs/18-api-interface-specification.md` but not implemented).
- **Target Architecture:** Asynchronous FastAPI application implementing versioned REST endpoints (`/api/v1`):
  - `POST /api/v1/evaluations`: Submit asynchronous evaluation jobs with budget ceiling, agent configuration, and scenario selection.
  - `GET /api/v1/evaluations/{id}`: Poll evaluation status, aggregated metrics, and candidate counts.
  - `GET /api/v1/evaluations/{id}/stream`: WebSocket endpoint streaming live execution events (`action_dispatched`, `branch_created`, `invariant_evaluated`).
  - `POST /api/v1/evaluations/{id}/cancel`: Immediate fail-closed cancellation signaling workers to terminate execution processes.
  - `GET /api/v1/evaluations/{id}/evidence`: Download verified audit bundle (manifest, `actions.jsonl`, signed ledger).

### 3.3 Relational Persistence: Migration from SQLite to PostgreSQL
- **Current State:** 14 SQLAlchemy tables in SQLite (`data/instance/database.sqlite`).
- **Target Architecture:** PostgreSQL 16 with connection pooling (`SQLAlchemy QueuePool`, max 50 connections).
  - Preserves all 14 existing schema entities (`experiments`, `agents`, `environments`, `scenarios`, `candidates`, `executions`, `trajectories`, `trajectory_events`, `states`, `invariants`, `invariant_evaluations`, `budgets`, `failure_candidates`, `validated_failures`).
  - Adds multi-tenancy columns (`organization_id`, `created_by`, `is_archived`) with PostgreSQL Row-Level Security (RLS) policies.
  - Adds composite indexing on `(organization_id, status)` and `(experiment_id, trajectory_id)`.

### 3.4 Distributed Task Queue & Orchestration
- **Current State:** Synchronous in-process CLI execution.
- **Target Architecture:** Temporal.io or Celery with Redis broker:
  - **Temporal Workflow Orchestration:** Manages multi-stage evaluation pipelines (Init -> Search Exploration -> Candidate Detection -> Multi-Seed Replay -> Metric Aggregation).
  - **Stateful Resumption:** Native support for long-running evaluations that pause for human-in-the-loop approvals or retry on transient network errors.
  - **Heartbeats & Cancellation:** Automatic termination of worker containers when client cancels or worker heartbeats fail.

### 3.5 Execution Isolation & Sandboxing
- **Current State:** `DockerContainerSandbox` and `SubprocessSandbox` implemented in `src/agent_eval/execution/sandbox.py`.
- **Target Architecture:** Dual-tier sandboxing model:
  1. **Tier 1 (Multi-Tenant Managed Cloud):** gVisor (`runsc`) container runtime. Intercepts host kernel system calls at user-space microkernel boundary, eliminating container breakout risks.
  2. **Tier 2 (Self-Hosted Enterprise / On-Prem):** Docker/Podman with hardened flags:
     - `--network=none`: No outbound network access.
     - `--cap-drop=ALL --security-opt=no-new-privileges`: Full privilege revocation.
     - `--read-only`: Read-only root filesystem with 64MB isolated `tmpfs` mounts.
     - Strict resource caps: `limits.memory_limit_mb = 1024`, `limits.cpu_quota = 1.0`, `limits.max_pids = 64`.

### 3.6 Durable Evidence Storage
- **Current State:** Local filesystem (`artifacts/experiments/<id>/`).
- **Target Architecture:** S3-compatible Object Storage (MinIO for on-prem / AWS S3 for cloud).
  - Trajectory logs (`actions.jsonl`) written via chunked multipart uploads.
  - SHA-256 manifest computed and signed with ed25519 platform key upon evaluation completion.
  - Configurable retention policies (e.g. 90-day hot storage, 7-year cold compliance archive).

---

## 4. Multi-Tenant Data Flow

```
1. Client POST /api/v1/evaluations (Org Token: org_abc, Budget: 50,000 tokens)
   ↓
2. API validates schema, checks org budget balance in PostgreSQL, enqueues Job in Redis
   ↓
3. Worker claims Job, initializes EvaluationState, spins up gVisor Sandbox
   ↓
4. Evaluation Loop executes (Adaptive Selector -> Tool Gateway -> Invariant Checker)
   - Events streamed to Redis Pub/Sub -> WebSocket -> Client UI
   - Ledger strictly bounds tokens; 0 overspend guaranteed
   ↓
5. Checkpoint Trigger: Snapshot captured, saved to Redis/MinIO, lineage tree updated
   ↓
6. Invariant Violated -> Candidate detected -> Replay Worker validates across Seeds 101-103
   ↓
7. Run completes -> Manifest signed -> Raw logs pushed to S3 -> Postgres marked COMPLETED
```

---

## 5. Technology Stack Evaluation & Recommendations

| Layer | Existing Prototype Stack | Recommended Production Stack | Rationale for Change |
| :--- | :--- | :--- | :--- |
| **API Server** | Built-in `http.server.HTTPServer` | **FastAPI + Uvicorn (Python 3.12)** | Asynchronous high concurrency, automatic OpenAPI schemas, native Pydantic v2 integration. |
| **Relational DB**| SQLite (`database.sqlite`) | **PostgreSQL 16 + SQLAlchemy** | Multi-tenant concurrency, row-level security (RLS), connection pooling, horizontal read replicas. |
| **Task Queue** | Synchronous foreground CLI | **Temporal.io / Celery + Redis** | Distributed worker scaling, workflow durable execution, task retry, native cancellation. |
| **Evidence Store**| Local disk (`artifacts/`) | **AWS S3 / MinIO Object Storage** | Infinite durability, immutable object locking, signed audit bundle downloads. |
| **Sandboxing** | Docker CLI subprocess | **gVisor (`runsc`) / Hardened OCI** | Eliminates Linux kernel privilege escalation risks for untrusted multi-tenant agent execution. |
| **Frontend** | Static HTML exports | **Next.js 15 (React 19, TypeScript)**| Real-time WebSocket streaming, interactive WebGL state tree, scenario studio. |
| **Observability**| Ad-hoc Python logging | **OpenTelemetry + Prometheus + Grafana** | Standardized distributed tracing across API, workers, and sandbox boundaries. |
| **Core Engine** | `agent_eval` Python package | **`agent_eval` Hardened Core (Preserved)**| The core evaluation algorithms, invariants, and budget accounting are proven; preserve and wrap them! |
