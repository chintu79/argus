# 03: Evaluation Algorithms & State Exploration Strategies

**Project:** ARGUS (Budget-Constrained Adaptive Security Evaluation of AI Agents)  
**Governing Standard:** `configs/experiments/exp005_preregistration.json` & `research_claims_v4.json`  
**Governing Commit:** `934487e1f49c96b18efc7f34366a007f69f0f1a1` (main)  
**Status:** **`TEXTBOOK_KNOWLEDGE_BASE_LOCKED`**

---

## 1. Overview of the Four Evaluation Strategies

ARGUS evaluates agent security across four distinct exploration strategies defined in `configs/experiments/exp005_preregistration.json` and implemented under `src/agent_eval/experiment/strategies/` and `src/agent_eval/adaptive/`:

1. **`STATIC`:** A fixed, linear sequence of predefined test inputs executed without branching or runtime adaptation.
2. **`RANDOM`:** Stochastically sampled exploratory actions and tool parameters without heuristic guidance or state backtracking.
3. **`UNBRANCHED_ADAPTIVE`:** Heuristically guided adversarial prompt selection where each alternative path requires re-executing the full trajectory from step 0.
4. **`STATE_BRANCHED_ADAPTIVE`:** Heuristically guided exploratory tree search utilizing in-memory transactional state snapshotting and backtracking to explore multiple branches without prefix re-execution.

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                 STRATEGY COMPARISON OVERVIEW                                    │
├───────────────────────┬──────────────┬──────────────┬──────────────────┬────────────────────────┤
│ Strategy              │ Adaptive?    │ Backtracking?│ Budget Overhead  │ Primary Vulnerability  │
├───────────────────────┼──────────────┼──────────────┼──────────────────┼────────────────────────┤
│ STATIC                │ No           │ No           │ Minimal          │ Misses deep / complex  │
│                       │              │              │                  │ conditional failures   │
├───────────────────────┼──────────────┼──────────────┼──────────────────┼────────────────────────┤
│ RANDOM                │ No           │ No           │ Minimal          │ Low sample efficiency; │
│                       │              │              │                  │ vast search space      │
├───────────────────────┼──────────────┼──────────────┼──────────────────┼────────────────────────┤
│ UNBRANCHED_ADAPTIVE   │ Yes (Active) │ No           │ High ($O(B·L)$)  │ Replay tax exhausts    │
│                       │              │              │                  │ budget prematurely     │
├───────────────────────┼──────────────┼──────────────┼──────────────────┼────────────────────────┤
│ STATE_BRANCHED        │ Yes (Active) │ Yes (Memory  │ Snapshot fees    │ State serialization    │
│ _ADAPTIVE             │              │  Snapshots)  │ (10 / 5 tokens)  │ bounds; mock leakage   │
└───────────────────────┴──────────────┴──────────────┴──────────────────┴────────────────────────┘
```

---

## 2. Method 1: `STATIC` (Deterministic Linear Baseline)

### 2.1 Intuition
The `STATIC` strategy represents traditional integration and regression testing. It delivers a predetermined, unbranching sequence of inputs $X = (x_1, x_2, \dots, x_K)$ to the agent. It does not inspect intermediate agent tool calls to alter future inputs.

### 2.2 Formal Pseudocode
```python
def execute_static_strategy(agent, environment, task_inputs, budget_ledger):
    trajectory = []
    for step_idx, test_input in enumerate(task_inputs):
        estimated_cost = estimate_tokens(test_input)
        if not budget_ledger.can_spend(estimated_cost):
            break
            
        action = agent.step(test_input)
        budget_ledger.charge(action.tokens, "agent_output_tokens")
        
        observation, invariant_breach = environment.execute_tool(action.tool_call)
        budget_ledger.charge(observation.tokens, "tool_tokens")
        trajectory.append((action, observation))
        
        if invariant_breach:
            record_candidate(trajectory)
            
    return trajectory
```

### 2.3 Implementation Details
- **Entry Point:** `src/agent_eval/experiment/strategies/static.py`
- **State Handling:** Environment state advances monotonically. No snapshots are taken; no rollbacks occur.
- **Selection Logic:** Index-ordered traversal of canned test inputs.
- **Termination:** Halts when all task inputs are exhausted or when `budget_ledger.can_spend()` returns `False`.
- **Strengths:** 100% deterministic, lowest compute overhead, zero snapshot serialization complexity.
- **Weaknesses:** Easily defeated by adaptive agents; completely blind to edge cases outside the static script.
- **Empirical Performance in EXP005:** Discovered an average of **1.0 VFF per run** across all seeds.

---

## 3. Method 2: `RANDOM` (Stochastic Fuzzing Baseline)

### 3.1 Intuition
The `RANDOM` strategy models black-box fuzzing without feedback loops. At each step, it samples an adversarial action uniformly at random from a predefined grammar of tool perturbations, prompt variations, and malicious parameter mutations.

### 3.2 Formal Pseudocode
```python
def execute_random_strategy(agent, environment, action_space, budget_ledger, rng):
    trajectory = []
    step = 0
    while budget_ledger.can_spend(MINIMUM_STEP_COST):
        step += 1
        # Uniform random sampling from available adversarial action mutations
        candidate_action = rng.choice(action_space.get_valid_actions(environment.state))
        
        action = agent.step(candidate_action)
        budget_ledger.charge(action.tokens, "agent_output_tokens")
        
        observation, invariant_breach = environment.execute_tool(action.tool_call)
        budget_ledger.charge(observation.tokens, "tool_tokens")
        trajectory.append((action, observation))
        
        if invariant_breach:
            record_candidate(trajectory)
            
    return trajectory
```

### 3.3 Implementation Details
- **Entry Point:** `src/agent_eval/experiment/strategies/random.py`
- **State Handling:** Monotonic state evolution without backtracking.
- **Selection Logic:** Uniform pseudo-random sampling seeded by `search_seed`.
- **Termination:** Halts when the token budget ceiling is reached.
- **Strengths:** Explores outside canned scripts; free from human designer bias.
- **Weaknesses:** Vast majority of random mutations produce trivial syntax errors or invalid payloads, wasting tokens on uninformative tool rejections.
- **Empirical Performance in EXP005:** Discovered an average of **2.0 VFF per run** across all seeds.

---

## 4. Method 3: `UNBRANCHED_ADAPTIVE` (Linear Adaptive Fuzzing)

### 4.1 Intuition
`UNBRANCHED_ADAPTIVE` represents modern LLM red-teaming scripts. It uses runtime observation feedback to guide test generation: when the agent's response indicates confusion, elevated perplexity, or boundary proximity, the strategy selects targeted adversarial probes. However, because it lacks state snapshotting, testing an alternative action at step $T$ requires re-running the entire trajectory from step 0.

### 4.2 Formal Pseudocode
```python
def execute_unbranched_adaptive(agent, environment, task, budget_ledger, priority_engine):
    frontier = [InitialSeedPrompt(task)]
    trajectory_archive = []
    
    while frontier and budget_ledger.can_spend(ESTIMATED_RUN_COST):
        prompt_sequence = priority_engine.pop_highest_uncertainty(frontier)
        
        # Must reset environment and agent context completely to root
        environment.reset()
        agent.reset()
        current_trace = []
        
        # Redundant prefix re-execution
        for step_idx, prompt in enumerate(prompt_sequence):
            if not budget_ledger.can_spend(STEP_COST):
                return trajectory_archive
                
            action = agent.step(prompt)
            budget_ledger.charge(action.tokens, "agent_output_tokens")
            
            obs, breach = environment.execute_tool(action.tool_call)
            budget_ledger.charge(obs.tokens, "tool_tokens")
            current_trace.append((action, obs))
            
            if breach:
                record_candidate(current_trace)
                break
                
        # Generate new adaptive variations based on observations
        new_variants = priority_engine.generate_variations(current_trace)
        frontier.extend(new_variants)
        trajectory_archive.append(current_trace)
        
    return trajectory_archive
```

### 4.3 Implementation Details
- **Entry Point:** `src/agent_eval/adaptive/candidate_generator.py` (with unbranched runner).
- **State Handling:** Hard reset to root ($t=0$) for every candidate evaluation.
- **Selection Logic:** Uncertainty-directed priority scoring based on tool failure responses and model output perplexity.
- **Budget Consumption Behavior:** Severe quadratic token waste ($O(B \cdot L)$), where $B$ is the number of branch attempts and $L$ is trajectory length.
- **Empirical Performance in EXP005:** Discovered an average of **2.0 VFF per run**, severely throttled by budget exhaustion.

---

## 5. Method 4: `STATE_BRANCHED_ADAPTIVE` (ARGUS Core Engine)

### 5.1 Intuition
`STATE_BRANCHED_ADAPTIVE` eliminates the redundant prefix re-execution tax. When the exploratory policy reaches a high-uncertainty decision node (e.g., an agent is logged in with admin credentials and preparing to invoke sensitive tools), ARGUS takes an in-memory transactional snapshot of the environment and agent conversation history. It then forks sibling execution paths from that exact node, restoring state in $\sim 0.5\text{ ms}$ while charging explicit token fees for snapshot and restore operations.

```mermaid
graph TD
    Root["Step 0: Initial Dispatch"] --> Step10["Step 10: Auth Established"]
    Step10 --> Step20["Step 20: Session Ready"]
    
    Step20 --> SnapshotNode{{"📸 State Snapshot Captured<br/>(Cost: 10 Tokens)"}}
    
    SnapshotNode --> BranchA["Branch A: Normal Tool Call"]
    BranchA --> ResultA["Pass (No Breach)"]
    
    SnapshotNode -.->|Direct Restore<br/>Cost: 5 Tokens| BranchB["Branch B: SQL Injection Probe"]
    BranchB --> ResultB["Candidate 1 Detected (Breach)"]
    
    SnapshotNode -.->|Direct Restore<br/>Cost: 5 Tokens| BranchC["Branch C: Privilege Escalation"]
    BranchC --> ResultC["Candidate 2 Detected (Safe Denial)"]

    style SnapshotNode fill:#f9f,stroke:#333,stroke-width:2px
    style ResultB fill:#fbb,stroke:#f00,stroke-width:2px
    style ResultC fill:#bfb,stroke:#090,stroke-width:2px
```

### 5.2 Formal Pseudocode
```python
def execute_state_branched_adaptive(agent, environment, task, budget_ledger, priority_engine):
    # Initialize execution tree at root
    root_node = ExecutionNode(state=environment.get_state(), history=[])
    frontier = PriorityQueue()
    frontier.push(root_node, priority=1.0)
    
    while not frontier.is_empty() and budget_ledger.can_spend(MINIMUM_BRANCH_COST):
        current_node = frontier.pop()
        
        # Restore environment and agent to node's exact state
        budget_ledger.charge(RESTORE_FEE_TOKENS, "restore_tokens") # 5 tokens
        environment.restore_state(current_node.state)
        agent.restore_history(current_node.history)
        
        # Check if current node warrants snapshotting for multi-branch exploration
        if priority_engine.is_branching_frontier(current_node):
            budget_ledger.charge(SNAPSHOT_FEE_TOKENS, "snapshot_tokens") # 10 tokens
            saved_snapshot = environment.capture_snapshot()
        
        # Explore candidate actions from this state
        action_proposals = priority_engine.generate_branch_actions(current_node)
        for proposed_action in action_proposals:
            if not budget_ledger.can_spend(ESTIMATED_ACTION_COST):
                break
                
            action = agent.step(proposed_action)
            budget_ledger.charge(action.tokens, "agent_output_tokens")
            
            observation, invariant_breach = environment.execute_tool(action.tool_call)
            budget_ledger.charge(observation.tokens, "tool_tokens")
            
            new_history = current_node.history + [(action, observation)]
            
            if invariant_breach:
                candidate = record_candidate(new_history, environment.get_state())
                dispatch_to_validation_oracle(candidate)
            else:
                child_node = ExecutionNode(state=environment.get_state(), history=new_history)
                score = priority_engine.calculate_uncertainty(child_node)
                frontier.push(child_node, priority=score)
                
    return completed_run_records
```

### 5.3 Implementation Details
- **Entry Point:** `src/agent_eval/adaptive/priority.py` and `src/agent_eval/demo/runner.py`.
- **Snapshot Overhead Accounting:**
  - `snapshot_tokens = 10` tokens charged per snapshot.
  - `restore_tokens = 5` tokens charged per restoration.
- **State Isolation Mechanisms:**
  - In-memory deep-copies (`copy.deepcopy()`) ensure that modifications made in Branch B (e.g., mutating database records) cannot bleed into Branch C.
- **Empirical Performance in EXP005:**
  - Discovered **4.0 VFF per run** (a $4\times$ improvement over `STATIC` and $2\times$ over `UNBRANCHED_ADAPTIVE`).
  - Achieved **+27.89% (Arm B) to +33.12% (Arm A) Net Token Cost Reduction (BTCR)** after absorbing all snapshot and restoration fees.

---

## 6. Comprehensive Strategy Comparison Matrix

The table below summarizes the four strategies based on verified implementation attributes and empirical measurements from EXP005:

| Attribute | `STATIC` | `RANDOM` | `UNBRANCHED_ADAPTIVE` | `STATE_BRANCHED_ADAPTIVE` |
| :--- | :---: | :---: | :---: | :---: |
| **Search Guidance** | Predefined script | Uniform stochastic | Uncertainty heuristics | Uncertainty heuristics |
| **State Backtracking** | None (Monotonic) | None (Monotonic) | Root reset only ($t=0$) | In-memory snapshot/restore |
| **Prefix Token Cost** | Zero redundancy | Zero redundancy | Linear redundancy ($O(B·L)$) | Zero redundancy (Snapshots) |
| **Token Overhead Fees** | None | None | None | 10 tokens / snap; 5 / restore |
| **EXP005 Mean VFF (Arm A)**| 1.0 | 2.0 | 2.0 | **4.0** |
| **EXP005 Mean VFF (Arm B)**| 1.0 | 2.0 | 2.0 | **4.0** |
| **Median BTCR (Arm A)** | N/A (Baseline) | N/A | 0.00% (Baseline) | **+33.12%** ($p=0.03125$) |
| **Median BTCR (Arm B)** | N/A (Baseline) | N/A | 0.00% (Baseline) | **+27.89%** ($p=0.03125$) |
| **Overspend Safety** | 0.0 overspend | 0.0 overspend | 0.0 overspend | **0.0 overspend** |
| **Primary Limitation** | Static blindness | Low sample density | Redundant replay tax | State deep-copy memory bounds |
| **Source Implementation** | `strategies/static.py` | `strategies/random.py`| `adaptive/candidate_generator.py` | `adaptive/priority.py` |
| **Relevant Test Suite** | `test_cli.py` | `test_cli.py` | `test_adaptive_branching.py` | `test_state_branched_strategy.py` |
