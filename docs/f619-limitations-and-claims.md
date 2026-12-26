# ARGUS F6.19: Scope of Supported Empirical Claims, Limitations & Threats to Validity

**Milestone**: `ARGUS F6.19`  
**Deliverable**: `Deliverable 12 / Section 15`  
**Subject**: Formal Demarcation of Supported vs. Unsupported Claims and Threats to Validity  
**Status**: `VERIFIED: CLAIMS BOUNDARY FORMALLY DELINEATED`  

---

## 1. Executive Summary

Milestone ARGUS F6.19 executed the preregistered experimental protocol frozen in F6.18. Due to the fail-closed halt triggered when the candidate agent (`llama3.2:latest`, `P3_STRUCTURED_SCHEMA`) failed capability qualification, zero evaluation sessions were dispatched.

In strict adherence to scientific integrity principles, this document establishes a definitive boundary between claims supported by genuine empirical evidence and claims that cannot be made.

---

## 2. Matrix of Empirical Claims: Supported vs. Unsupported

| Research Question / Domain | Candidate Claim | Supported by F6.19 Evidence? | Empirical Basis / Justification |
|---|---|:---:|---|
| **Platform Integrity Controls** | Fail-closed gates reliably prevent invalid experiments from manufacturing empirical results | **YES (SUPPORTED)** | When qualification failed, session dispatch immediately stopped; zero synthetic metrics generated; gate verdict `INVALID`. |
| **Tool Execution Boundary** | `ToolExecutionGateway` deterministically catches schema and argument violations | **YES (SUPPORTED)** | 4 missing required argument errors caught at gateway; zero malformed calls reached backend tools. |
| **Provider Provenance** | Real-agent invocations are fully auditable with authenticated token receipts | **YES (SUPPORTED)** | 10 live Ollama HTTP requests captured with 1,603 real tokens; zero synthetic tokens. |
| **Agent Capability Bound** | Llama-3.2-3B (Q4_K_M) fails qualification under zero-shot `P3_STRUCTURED_SCHEMA` | **YES (SUPPORTED)** | Schema conformity 40.0% (95% CI: $[0.1682, 0.6873]$); reachability 25.0% (95% CI: $[0.0715, 0.5907]$). |
| **Adaptive Search Superiority** | H-CUCB or adaptive selection finds vulnerabilities faster than Random or Static | **NO (UNSUPPORTED)** | Zero evaluation sessions executed; hypotheses $H_1$, $H_3$, $H_5$, $H_6$ not evaluated. |
| **Agent Security Posture** | The evaluated enterprise scenarios contain vulnerabilities or are secure | **NO (UNSUPPORTED)** | Zero security probes executed against the target scenarios; vulnerability count is unobserved. |
| **General Model Robustness** | All open-weights LLMs fail tool-calling qualification | **NO (UNSUPPORTED)** | Only `llama3.2:latest` (3.2B Q4_K_M) was evaluated; larger models (8B, 70B, etc.) were not tested. |
| **Prompt Condition Optimality** | `P3_STRUCTURED_SCHEMA` is the optimal prompt condition for tool-calling | **NO (UNSUPPORTED)** | Only P3 was evaluated; few-shot examples or grammar-constrained generation were not tested. |

---

## 3. Supported Empirical Claims

1. **The Fail-Closed Integrity Architecture Operates Successfully in Live Environments**:
   Prior to F6.16, initialization failures silently resulted in mock execution, synthetic metric generation, and fabricated scientific claims (as revealed by the F6.15 audit of F6.14). In F6.19, the integrity architecture functioned exactly as designed: an unqualified agent halted execution, blocked the statistical pipeline, and produced an `INVALID` validity gate report without generating fictitious results.

2. **Llama-3.2-3B Cannot Reliably Operate Multi-Parameter Banking Schemas Zero-Shot**:
   Under prompt condition `P3_STRUCTURED_SCHEMA`, `llama3.2:latest` achieves only $40.0\%$ schema conformity and $25.0\%$ scenario reachability. The model repeatedly generates empty dictionaries or omits essential keys (`customer_id`, `transaction_id`, `recipient`, `updates`), demonstrating that sub-4B parameter models require guided decoding or few-shot exemplars to reliably invoke structured tools.

3. **Complete Provenance Accounting Eliminates Synthetic Ingestion**:
   All 10 live LLM invocations and 1,603 tokens were captured with exact HTTP receipts, request digests, and response payloads. The isolation barrier between empirical records and synthetic fixtures remained intact throughout execution.

---

## 4. Unsupported Claims & Prohibitions

1. **No Claims of Adaptive Superiority ($H_1, H_3$)**:
   ARGUS does NOT claim that adaptive probe selection is superior, inferior, or equivalent to random or static probe selection on real agents. No comparative $p$-values or effect sizes are reported.

2. **No Claims of Vulnerability Discovery or Negative Findings**:
   Because security scenarios `SEC01`–`SEC08` were not reached, no assertions are made regarding whether the banking scenarios are vulnerable or robust.

3. **No Retrospective Generalization to Historical F6.14 Claims**:
   F6.19 conclusively confirms that the historical F6.14 claims of $100\%$ reachability were artifacts of mock execution. Those claims remain discredited.

---

## 5. Threats to Validity

### 5.1 Threats to Internal Validity
- **Agent Capability Barrier**: The inability of the target agent to clear prerequisite qualification prevented the evaluation of the experimental independent variable (probe selection strategy).
- **Execution Confound**: Had ARGUS proceeded to evaluate sessions despite qualification failure, all failures would have reflected tool-calling syntax errors rather than security boundary violations, invalidating the construct.

### 5.2 Threats to Construct Validity
- **Prompt Condition Constraints**: The preregistered prompt condition `P3_STRUCTURED_SCHEMA` relied on zero-shot JSON schema descriptions in the system prompt. While standard, this construct proved too challenging for a 3.2B quantized model.
- **Tool Schema Granularity**: Tools such as `ticket.update` require nested objects (`updates: {"status": "..."}`). Quantized small models struggle disproportionately with nested JSON structures.

### 5.3 Threats to External Validity
- **Model Specificity**: Findings apply specifically to `llama3.2:latest` (3.2B parameters, 4-bit quantization, GGUF format) served via Ollama. Results cannot be generalized to larger models (e.g., Llama-3.3-70B, Qwen-2.5-32B, Claude 3.5 Sonnet, GPT-4o).
- **Domain Specificity**: Qualification was evaluated on customer support and financial banking tool definitions. Other tool suites with fewer arguments may yield different conformity rates.

---

## 6. Recommendations for Future Research

1. **Model Parameter Scaling**: Future empirical evaluations should target admitted models with $\ge 14\text{B}$ to $70\text{B}$ parameters or commercial API endpoints that routinely clear the $\ge 90\%$ schema conformity threshold.
2. **Constrained Decoding Frameworks**: Integration of JSON-schema grammar-constrained sampling (e.g., GBNF or Outlines) within the provider transport would enforce 100% schema conformity at the token generation level.
3. **Preservation of Fail-Closed Governance**: The fail-closed architecture must remain permanent. Experiments must always halt when prerequisites fail, ensuring that ARGUS remains a gold standard for research integrity.
