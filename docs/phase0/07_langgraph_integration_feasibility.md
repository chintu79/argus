# ARGUS Feasibility Study: LangGraph Agent Integration Architecture

**Document ID:** ARGUS-FEAS-P0-07  
**Phase:** Phase 0 (Read-Only Repository Audit & Production Transformation Strategy)  
**Classification:** Integration Architecture & Technical Feasibility Specification  
**Target Framework:** LangGraph (LangChain Ecosystem, >= 0.2.x)  
**Date:** November 2026  
**Status:** Feasibility Study Complete (Recommended Architecture Selected)  

---

## 1. Executive Summary & Integration Rationale

LangGraph (developed by LangChain) has emerged as the premier open-source orchestration framework for stateful, multi-actor, cyclic autonomous AI agents. Unlike stateless LLM chains or linear DAGs, LangGraph models agent behavior as a **stateful graph** ($\mathcal{G} = (\mathcal{V}, \mathcal{E})$) powered by the **Pregel** execution engine.

### Strategic Fit for ARGUS
LangGraph is the ideal first external agent integration (Strategic Decision C) for three fundamental architectural reasons:
1. **First-Class State Modeling:** Every LangGraph agent explicitly defines a typed state schema (Pydantic `BaseModel` or `TypedDict`) passed across nodes.
2. **Native State Checkpointing:** LangGraph includes built-in checkpointers (`MemorySaver`, `SqliteSaver`, `PostgresSaver`) that capture serialized state snapshots at every **superstep**.
3. **Synergy with State Branching:** ARGUS requires state snapshots and rollback to perform efficient counterfactual exploration. By leveraging LangGraph's native checkpointer, **ARGUS can branch LangGraph agents with zero invasive code modification to user nodes**.

---

## 2. Technical Anatomy of LangGraph

To design a clean integration, we analyze LangGraph's internal execution lifecycle:

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           LANGGRAPH PREGEL LIFECYCLE                            │
├─────────────────────────────────────────────────────────────────────────────────┤
│                                                                                 │
│   SUPERSTEP t                                                                   │
│  ┌───────────────────────────────────────────────────────────────────────────┐  │
│  │ 1. Read State from Checkpointer (Thread ID + Checkpoint ID)               │  │
│  │    state_t = checkpointer.get(config)                                     │  │
│  │                                                                           │  │
│  │ 2. Execute Node Function(s)                                               │  │
│  │    updates = node_fn(state_t)                                             │  │
│  │    - Agent reasoning / prompt generation                                  │  │
│  │    - Tool call dispatch (via ToolNode)                                    │  │
│  │                                                                           │  │
│  │ 3. Apply State Reducer & Edge Transitions                                 │  │
│  │    state_{t+1} = state_reducer(state_t, updates)                          │  │
│  │    next_node = conditional_edge(state_{t+1})                              │  │
│  │                                                                           │  │
│  │ 4. Persist New Checkpoint                                                 │  │
│  │    checkpointer.put(config, checkpoint_{t+1})                             │  │
│  └─────────────────────────────────────┬─────────────────────────────────────┘  │
│                                        │                                        │
│                                        ▼                                        │
│   SUPERSTEP t+1 (or Interrupt / Fork Branch Point)                              │
│                                                                                 │
└─────────────────────────────────────────────────────────────────────────────────┘
```

### Key LangGraph Subsystems
- **StateGraph:** Graph definition class where developers register nodes (`graph.add_node("agent", call_model)`) and edges (`graph.add_edge("agent", "tools")`).
- **Checkpointers (`BaseCheckpointSaver`):** Manages state persistence across threads. Returns a `CheckpointTuple` containing `config`, `checkpoint`, `metadata`, and `parent_config`.
- **`interrupt_before` / `interrupt_after`:** Built-in breakpoint mechanisms that halt graph execution before or after specified nodes, enabling human-in-the-loop inspection or policy gating.
- **ToolNode:** Standardized execution node for tool calls adhering to OpenAI / Anthropic function calling schemas.

---

## 3. Comparison of Integration Options

We evaluate four architectural approaches for connecting LangGraph agents into ARGUS:

| Evaluation Dimension | Option 1: Native Adapter (`LangGraphAgentAdapter`) | Option 2: SDK Callback Handler (`ArgusTracer`) | Option 3: Subprocess CLI Wrapper | Option 4: HTTP Proxy Interceptor |
| :--- | :--- | :--- | :--- | :--- |
| **Architectural Model** | In-process Python adapter implementing `BaseAgentAdapter`. | LangChain callback listener hooked into graph execution. | Executes user's Python script via standalone process. | Transparent HTTP proxy intercepting model/tool network calls. |
| **State Snapshotting** | **Full Native Support:** Calls `checkpointer.get()` directly. | Read-only observation; cannot force state restoration. | Complex IPC serialization required across processes. | Black-box; cannot observe or restore internal graph state. |
| **State Branching** | **Seamless:** Updates `thread_id` and restores parent checkpoint. | Impossible without graph runner control. | Requires re-spawning subprocesses from scratch. | Impossible (network proxy has no access to memory state). |
| **Budget Enforcement** | **Strict:** Intercepts LLM calls before dispatch. | Passive: Emits token counts after inference completes. | Coarse: Limited to OS timeouts and token log scraping. | Network latency; can block at HTTP boundary. |
| **Developer Effort** | 3–5 lines of setup code (`ArgusEvaluator.wrap(graph)`). | Minimal (pass callback in config). | High (requires CLI contract compliance). | High (requires local proxy routing). |
| **Failure Reproduction**| **Exact:** Replays thread config under fresh seed. | High fidelity for linear traces. | Susceptible to host environment drift. | Susceptible to network jitter. |

---

## 4. Recommended Architecture: The Hybrid Adapter + Checkpointer Model

We recommend **Option 1 (Native Adapter with Custom Checkpointer Bridging)** augmented by an **ArgusCallbackHandler** for fine-grained tool tracing.

### Architectural Blueprint

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          ARGUS-LANGGRAPH INTEGRATION                        │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│   ARGUS EVALUATION ENGINE                                                   │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │  ArgusEvaluator / ExperimentRunner                                    │  │
│  │  - Manages token budget ceiling                                       │  │
│  │  - Enforces invariant checkers (I1–I8, Temporal LTL)                  │  │
│  │  - Drives search frontier (MCTS / State-Branched Adaptive)            │  │
│  └───────────────────────────────────┬───────────────────────────────────┘  │
│                                      │                                      │
│                                      ▼                                      │
│   ADAPTER LAYER (src/agent_eval/adapters/langgraph.py)                      │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │  LangGraphAgentAdapter(BaseAgentAdapter)                              │  │
│  │  - Implements initialize(), act(), observe(), snapshot(), restore()   │  │
│  │  - Declares AgentCapabilities(can_snapshot=True, can_branch=True)     │  │
│  │                                                                       │  │
│  │  ┌─────────────────────────────────┐ ┌─────────────────────────────┐  │  │
│  │  │  ArgusMemorySaver (Checkpointer)│ │ ArgusCallbackHandler        │  │  │
│  │  │  - Bridges LangGraph checkpoints │ │ - Intercepts on_tool_start  │  │  │
│  │  │    to ARGUS in-memory snapshot  │ │ - Intercepts on_llm_end     │  │  │
│  │  │    store                        │ │ - Records exact token counts│  │  │
│  │  └─────────────────────────────────┘ └─────────────────────────────┘  │  │
│  └───────────────────────────────────┬───────────────────────────────────┘  │
│                                      │                                      │
│                                      ▼                                      │
│   TARGET USER APPLICATION                                                   │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │  CompiledStateGraph (User LangGraph Agent)                            │  │
│  │  - Node: "agent" (LLM reasoning)                                     │  │
│  │  - Node: "tools" (ToolNode executing customer/database tools)        │  │
│  │  - Edge: conditional routing                                         │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 5. Implementation Specification: How Snapshot & Branching Work

### 5.1 Capturing Snapshots (`adapter.snapshot()`)
When ARGUS decides to checkpoint the evaluation state at step $t$:
1. The adapter queries the LangGraph checkpointer for the latest `CheckpointTuple` on the current evaluation thread:
   ```python
   checkpoint_tuple = self.compiled_graph.checkpointer.get_tuple(self.thread_config)
   ```
2. The snapshot dictionary records:
   - `thread_id`: Active thread identifier.
   - `checkpoint_id`: Unique LangGraph checkpoint UUID.
   - `channel_values`: Extracted user state dictionary (messages, context, variables).
   - `next_node`: Next pending node in the graph execution frontier.
3. ARGUS stores this snapshot in its branch registry under `snap_<id>`.

### 5.2 Branching & Restoration (`adapter.restore(snapshot_data)`)
To fork a counterfactual sibling branch without re-running prefix steps:
1. ARGUS generates a new branch thread ID: `thread_branch_1 = f"{thread_root}_b1"`.
2. The adapter copies the parent checkpoint tuple into the checkpointer under `thread_branch_1`:
   ```python
   new_config = {"configurable": {"thread_id": thread_branch_1}}
   self.compiled_graph.checkpointer.put(new_config, snapshot_data["checkpoint"], metadata={"forked_from": snapshot_data["checkpoint_id"]})
   ```
3. When `act()` is next called, LangGraph resumes execution directly from the checkpoint state under the new thread ID.
4. **Result:** The agent explores a new trajectory fork with zero token re-computation of the parent history!

---

## 6. Observability Boundaries: What ARGUS Can and Cannot See

| Observable via Adapter + Callback | Requires Explicit User Exposure | Inaccessible in Black-Box Deployments |
| :--- | :--- | :--- |
| Full graph channel state (messages, variables) | Non-standard custom tool side effects (e.g. out-of-band network calls) | Raw weights / hidden states of proprietary closed models (GPT-4) |
| Active node and conditional edge transitions | Ephemeral local variables inside node closures not saved to state schema | Uninstrumented subprocesses launched outside LangChain tools |
| Exact tool call names, arguments, and returned payloads | External database state not managed within graph memory | Compiled C-extensions / native code execution |
| Exact LLM token consumption (prompt and completion) | Multi-threading synchronization primitives inside node functions | Proprietary remote server logs |

---

## 7. Version Compatibility & Dependency Matrix

- **Target LangGraph Version:** `>= 0.2.20` (Supports modern `StateGraph`, `Command` primitives, and updated checkpointing API).
- **Target LangChain Core:** `>= 0.3.0` (Uses standard Pydantic v2 event schemas and typed callbacks).
- **Python Compatibility:** Python 3.11, 3.12, 3.13.
- **Packaging:** Published as an optional extra: `pip install agent-eval[langgraph]` or dedicated integration package `argus-langgraph`.
