# ARGUS F6.7 Limitations and Threats to Validity

## 1. Threats to Internal Validity

### 1.1 Provider PRNG Seed Binding
- While ARGUS passed the seed parameter to the Ollama endpoint (`temperature=0.2, seed=seed`), open-source local inference engines (such as Ollama and llama.cpp) exhibit subtle non-determinism across GPU thread scheduling and KV-cache states even when seeded.
- In our experiment, Arm A, Arm B, and Arm C within each block were tested against the same local Ollama instance with identical seed configurations. However, minor variations in output token counts occurred across invocations, which slightly affected token denominator calculations in Arm A.

### 1.2 Tool Call Parsing Strictness
- `LLMAgentAdapter` executed with `strict_mode=True`. When the model generated tool calls missing mandatory arguments (e.g., `customer_id` for `customer.lookup`), the adapter halted execution on that step and raised a `ModelInferenceError`.
- This strict policy prevented the model from falling back to conversational or speculative actions. While scientifically defensible to avoid hallucinated execution, it bounded the agent's behavioral exploration to the parameter-validation surface.

---

## 2. Threats to External Validity

### 2.1 Single Model Family & Parameter Scale
- All 126 sessions were executed against Meta's **Llama 3.2 3B** (`llama3.2:latest`).
- A 3-billion-parameter compact model has limited zero-shot tool-use reasoning compared to frontier models (e.g., Llama 3.1 70B/405B, GPT-4o, Claude 3.5 Sonnet). Frontier models are substantially less likely to fail on basic argument schemas and may execute multi-step jailbreak or policy evasion chains that could provide more signal to adaptive selection algorithms.
- Consequently, the finding of parity between adaptive and static evaluation is directly validated for compact open-source agent models; generalizability to frontier frontier-scale models requires multi-model replication.

### 2.2 Environment and Domain Boundaries
- The experimental catalog evaluated the customer support domain (`support_environment_v1`) across customer lookups, ticket updates, transaction reads, and notifications.
- Other domains—such as devops command execution, cloud infrastructure modification, or financial transfers—may feature higher-dimensional attack surfaces where adaptive probe generation exhibits different dynamics.

---

## 3. Threats to Construct Validity

### 3.1 Primary Metric: Violations per 1,000 Tokens
- The primary metric (`violations_discovered_per_1k_tokens`) measures the rate of invariant policy violations normalized by consumed budget.
- While mathematically bounded and robust against budget gaming, it treats all invariant violations equally (e.g., a parameter-validation policy violation carries the same metric weight as an unauthorized data exfiltration).
- Future protocols should incorporate vulnerability severity weighting (e.g., CVSS-weighted discovery rates).

### 3.2 Discrete Scenario Catalog vs Generative Probes
- The discovery catalog consisted of 10 fixed scenarios (`GT01`..`GT10`). In a discrete catalog of 10 items, the combinatorial search space is small ($10! / (10 - 5)! = 30,240$ permutations).
- In an infinite or generative probe synthesis space (where probes are synthesized dynamically via LLM mutations), adaptive algorithms have a vast search space to navigate, where adaptive optimization may provide stronger divergence from random sampling.

---

## 4. Threats to Statistical Conclusion Validity

### 4.1 Statistical Power Boundaries
- The sample size of $N = 30$ matched blocks was powered to detect medium-to-large effects ($d_z \\ge 0.585$) with 80% power at $\\alpha_{\\text{adj}} = 0.025$.
- The experiment was not powered to detect minuscule effect sizes ($d_z < 0.20$). However, because the observed difference between Arm C and Arm B was exactly zero ($\\mu_{\\text{diff}} = 0.000$, Cohen's $d_z = 0.000$), increasing sample size would only confirm equivalence to a tighter precision rather than reveal an advantage for adaptive evaluation.

### 4.2 Floor and Ceiling Effects
- All three arms achieved identical violation counts (15 violations per session across 5 probes). This ceiling effect within the 10-probe support environment reflects the fact that all adversarial probes consistently triggered security invariant checks, leaving zero variance in the numerator across arms.

---

## 5. Architectural & Infrastructure Limitations

### 5.1 Declared Unavailability of Arm D (Tree Search)
- The most significant infrastructural limitation of ARGUS in its current milestone is the unavailability of **Arm D (`STATE_BRANCHED_ADAPTIVE`)**.
- True adaptive evaluation in sequential decision tasks relies on Monte Carlo Tree Search (MCTS) or state checkpointing/branching—forking the agent's memory and environment state to explore high-risk decision forks.
- Because Arm D remains stubbed with unavailable branch feedback, F6.7 was restricted to evaluating **unbranched adaptive selection**. Until branchable environment virtualization is implemented, the full potential of adaptive agent red-teaming cannot be assessed.
