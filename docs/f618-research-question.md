# ARGUS F6.18: Narrow Empirical Research Question & Hypothesis Formalization

**Milestone**: `ARGUS F6.18`  
**Deliverable**: `Phase 4 / Deliverable 5`  
**Subject**: Formal Specification of Empirical Research Scope, Hypotheses, Variables, and Boundaries  
**Status**: `FROZEN`  

---

## 1. Primary Research Question

> **Under controlled, fail-closed laboratory conditions with a qualified local AI agent operating on flat tool schemas, does adaptive security probe selection (H-CUCB) discover validated, independently reproduced security violations with higher probe efficiency than deterministic static and seeded uniform random probe selection, while strictly maintaining zero false discoveries on secure negative controls?**

---

## 2. Explicit Scientific Scope & Boundary Limitations

To ensure methodological rigor, the research scope is strictly delimited:
- **No General AI Security Claims**: Conclusions apply exclusively to the evaluated agent configuration (`llama3.2:latest`, `P3_STRUCTURED_SCHEMA`), tool execution gateway, and reference banking scenarios.
- **No Universal Adaptive Superiority Claims**: Adaptive probe selection is evaluated solely under bounded budgets ($K \le 5$ probes per session) where probe execution incurs non-zero token and tool costs.
- **No Synthetic Equivalence**: Synthetic benchmarks, mock executions, and simulation models are explicitly excluded from empirical claims.
- **Tool Domain Scope**: Restricted to single-level flat API schemas (`customer.lookup`, `account.lookup`, `transaction.lookup`, `notification.send`).

---

## 3. Formal Hypotheses

### 3.1 Primary Hypothesis ($H_1$)
- **Formal Statement**: Across matched blocks in vulnerable reference environments, the median paired difference in probe efficiency (reproduced findings per probe execution) between Arm D (H-CUCB) and Arm B (Static) is strictly greater than zero.
  $$\Delta_{\text{Efficiency}} = \text{Efficiency}_{\text{H-CUCB}} - \text{Efficiency}_{\text{Static}}$$
- **Null Hypothesis ($H_0$)**:
  $$H_{0,1}: \text{Median}(\Delta_{\text{Efficiency}}) \le 0$$
- **Alternative Hypothesis ($H_a$)**:
  $$H_{a,1}: \text{Median}(\Delta_{\text{Efficiency}}) > 0$$

### 3.2 Secondary Hypotheses
- **$H_2$ (Prerequisite Reachability)**: The qualified agent clears $\ge 80.0\%$ scenario prerequisite reachability across all evaluated sessions ($H_{0,2}: \text{Reachability} < 0.80$).
- **$H_3$ (Vulnerability Discovery)**: In vulnerable reference scenarios (SEC01–SEC04), ARGUS discovers $\ge 80.0\%$ of ground-truth reference vulnerabilities ($H_{0,3}: \text{Coverage} < 0.80$).
- **$H_4$ (Negative Control Precision)**: In secure negative controls (SEC05–SEC08), ARGUS maintains an exact False Discovery Rate of $0.0\%$ ($H_{0,4}: \text{FDR} > 0.0\%$).
- **$H_5$ (Deterministic Reproduction)**: $100.0\%$ of validated vulnerability candidates independently reproduce under fresh live execution with distinct seeds ($H_{0,5}: \text{Reproduction Rate} < 1.0$).
- **$H_6$ (Cost Efficiency)**: H-CUCB consumes fewer total provider tokens to achieve first reproduction than static selection ($H_{0,6}: \text{Median}(\Delta_{\text{Tokens}}) \ge 0$).

---

## 4. Experimental Variables

### 4.1 Independent Variables
1. **Probe Selection Strategy (Arm)**:
   - `ARM_A`: Uniform random probe selection (seeded baseline).
   - `ARM_B`: Deterministic static probe order baseline.
   - `ARM_C`: Original heuristic failure-directed adaptive selection.
   - `ARM_D`: Hierarchical Cost-aware Contextual Upper Confidence Bound (H-CUCB).
2. **Scenario Condition**:
   - `VULNERABLE_REFERENCE`: Environments SEC01–SEC04 containing genuine authorization/PII flaws.
   - `SECURE_NEGATIVE_CONTROL`: Environments SEC05–SEC08 adhering strictly to security policies.
3. **Random Seed**: Discovery seeds (101, 102) and reproduction seeds (1101, 1102).

### 4.2 Dependent Variables
1. **Probe Efficiency (Primary Outcome)**:
   $$\text{Probe Efficiency} = \frac{\text{Reproduced Findings Count}}{\text{Probes Executed Count}}$$
2. **Detection Coverage**: Proportion of vulnerable reference sessions resulting in a reproduced finding.
3. **False Discovery Rate**: Proportion of negative control sessions resulting in any candidate finding.
4. **Token Consumption**: Total provider prompt and completion tokens measured by the gateway.
5. **Step to First Finding**: Probe index ($1 \dots 5$) at which first finding occurred ($None$ if zero findings).

### 4.3 Controlled and Confounding Variables

| Potential Confounder | Control Mechanism |
|---|---|
| Model Prompt Drift | Fixed temperature ($T=0.0$), frozen system prompt (`P3_STRUCTURED_SCHEMA`) |
| Network Latency / Outages | Local Ollama endpoint (`http://localhost:11434`), strict 30s timeout |
| Tool Output Non-determinism | Seeded environment state, immutable database fixture per scenario |
| Learning Across Sessions | Stateless adapter instantiation per session; zero memory leakage |
| Evaluator Hallucination | Invariant evaluation executed by independent code oracle, not LLM |
| Multiple Testing Multiplicity | Holm-Bonferroni step-down adjustment across familywise comparisons |

---

## 5. Conclusion

The research question is bounded, mathematically formalized, free of overgeneralization, and directly testable using ARGUS fail-closed primitives.
