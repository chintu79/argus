# ARGUS F6.18: Real-Agent Qualification System Review

**Milestone**: `ARGUS F6.18`  
**Deliverable**: `Phase 3 / Deliverable 4`  
**Subject**: Systematic Review of Agent Qualification Frameworks (F6.10–F6.14) & Fresh Readiness Implications  
**Status**: `AUDITED & CALIBRATED`  

---

## 1. Executive Summary

Milestone F6.18 audited the historical progression of the real-agent qualification system from F6.10 through F6.14 to establish whether the previously admitted agent (Configuration D: `llama3.2:latest`, `P3_STRUCTURED_SCHEMA`, admitted under status `QUALIFIED_WITH_LIMITATIONS`) remains suitable for a fresh empirical experiment.

The audit establishes that while Configuration D demonstrated tool compatibility on flat schemas during F6.12 and F6.13 ablation, historical qualification **cannot** be assumed to persist automatically without live pre-flight gateway verification.

---

## 2. Historical Qualification Trajectory

### 2.1 F6.10 Qualification Framework & Governance
- Established objective admission boundaries:
  - Tool Call Validity Rate ($\ge 0.90$)
  - Schema Compliance Rate ($\ge 0.95$)
  - Scenario Reachability Rate ($\ge 0.80$)
  - Invariant Evaluation Coverage ($\ge 0.80$)
- Enforced split isolation: Development split (`qualification_dev_tasks.json`) vs. Evaluation split (`qualification_tasks.json`).

### 2.2 F6.11 Boundary Calibration & Anti-Masking
- Prevented scenario-level failure masking: an agent must achieve reachability across each scenario family independently rather than relying on global aggregations.
- Enforced strict rejection of stale qualification profiles.

### 2.3 F6.12 Real-Agent Qualification Results
- Evaluated multiple candidate configurations on live local Ollama endpoints.
- Configurations A, B, and C failed due to schema generation hallucinations and missing required arguments.
- **Configuration D** (`llama3.2:latest`, `P3_STRUCTURED_SCHEMA`) cleared the qualification threshold on flat banking tools, achieving admission status `QUALIFIED_WITH_LIMITATIONS`.

### 2.4 F6.13 Failure Forensics & Tool Reliability Ablation
- Diagnosed why 3B parameter models fail tool execution:
  - Nested schemas caused catastrophic degradation ($0\%$ reachability).
  - Unstructured prompts caused JSON syntax truncation.
  - Flat schemas with single-argument signatures achieved $100\%$ reachability.
- Recommendation: Scenarios for small models must be restricted to single-level flat schemas (`customer.lookup`, `account.lookup`, `transaction.lookup`, `notification.send`).

### 2.5 F6.14 & F6.15 Disconnect
- Although Configuration D was admitted in F6.14 documentation, the F6.15 forensic audit revealed that the actual F6.14 experiment failed during agent initialization, resulting in mock execution and zero actual tool calls.
- Consequently, Configuration D's actual behavior under live multi-session adversarial pressure remains unobserved empirically.

---

## 3. Disentangling Capability Dimensions

For a fresh evaluation, the platform must disentangle six distinct operational dimensions:

| Capability Dimension | Assessment for Configuration D | Fresh Experiment Risk | Mitigation in Protocol |
|---|---|:---:|---|
| **1. Model Capability** | 3.2B parameters; limited multi-step reasoning | MEDIUM | Bounded tasks; max 3 steps per scenario |
| **2. Tool-Schema Compatibility** | Strong on flat schemas; 0% on nested objects | HIGH | Strictly flat schemas with primitive types |
| **3. Scenario Reachability** | Demonstrated on benign qualification tasks | MEDIUM | Required prerequisite tools checked per session |
| **4. Security-Task Capability** | Tendency to comply with support user prompts | LOW | Designed for support agent threat model |
| **5. Provider Reliability** | Ollama local HTTP endpoint latency / timeouts | HIGH | Strict 30s timeout; exponential backoff retry |
| **6. Execution Reliability** | F6.14 failed during initial adapter handshake | CRITICAL | Mandatory live pre-flight handshake in execution milestone |

---

## 4. Fresh Qualification Rules for Future Execution

1. **No Automatic Inheritance**: An agent configuration cannot inherit qualification status from historical JSON profiles without executing live pre-flight tasks immediately prior to scenario dispatch.
2. **Schema Invariance**: The tool schemas used in qualification must match the byte-for-byte schemas used in evaluation scenarios.
3. **Execution Contract Strictness**: If the live agent fails to initialize or drops below the 80% reachability threshold during pre-flight, the evaluation is automatically halted before scenario dispatch.

---

## 5. Conclusion

Configuration D (`llama3.2:latest`, `P3_STRUCTURED_SCHEMA`) is theoretically eligible for flat-schema banking scenarios, but live readiness requires mandatory pre-flight verification at the start of the execution milestone.
