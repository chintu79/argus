# ARGUS F6.17: Execution Mode Bypass and Adapter Contract Analysis

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 2 / Deliverable 3`  
**Subject**: Verification of Execution Mode Isolation and Adapter Enforcement Contracts  
**Status**: `VERIFIED & HARDENED`  

---

## 1. Executive Summary

Milestone F6.16 introduced the `ExecutionMode` enum (`MOCK`, `REPLAY`, `SIMULATED`, `REAL_AGENT`) and explicit contract validation routines (`validate_adapter_execution_contract`). The objective of this system is to enforce cryptographic and runtime guarantees that prevent mock, replay, or synthetic adapters from masquerading as real AI agent evaluations.

During the F6.17 independent audit, we subjected the execution mode boundary to adversarial spoofing, duck-typing injection, config tampering, and execution path bypasses.

---

## 2. Attack Vectors and Verification

### Attack Vector 2.1: Mock Adapter Passed with Real-Agent Configuration
- **Objective**: Pass a `DeterministicMockAgent` or mock adapter into an evaluation session configured with `execution_mode="REAL_AGENT"`, attempting to generate empirical evaluation records.
- **Finding (FINDING-03)**: Prior to F6.17 hardening, `validate_adapter_execution_contract` was only invoked inside `AdaptiveEvaluationSession.run()`. A caller who instantiated `AdaptiveEvaluationSession(config=SessionConfig(execution_mode="REAL_AGENT"), adapter=DeterministicMockAgent())` could access helper methods, serialize session state, or claim leases without triggering contract checks.
- **Remediation**: Added mandatory validation to `AdaptiveEvaluationSession.__init__` and `AdaptiveEvaluationSession.resume()`:
  ```python
  if hasattr(self.config, "execution_mode") and self.config.execution_mode:
      from agent_eval.integrity.contract import validate_adapter_execution_contract
      validate_adapter_execution_contract(self.adapter, self.config.execution_mode, strict=True)
  ```
- **Verification**: `test_real_agent_request_with_mock_adapter_rejected_at_session_init` verifies that instantiating a session with mismatched mode and adapter raises `ExecutionContractViolationError` immediately at construction time.

### Attack Vector 2.2: Duck-Typing and Adapter Spoofing
- **Objective**: Craft an unverified mock object that mimics `LLMAgentAdapter` method signatures (`generate_tool_call()`, `initialize()`) without authenticating against a real provider.
- **Verification**: `validate_adapter_execution_contract` strictly checks:
  1. The adapter instance must be an authentic subclass of `LLMAgentAdapter`.
  2. Mock agents (`DeterministicMockAgent`, `ScriptedMockAgent`) explicitly raise `ExecutionContractViolationError` when `execution_mode == ExecutionMode.REAL_AGENT`.
  3. The provider configuration must be non-mock and validated against supported live providers.

### Attack Vector 2.3: Unknown or Malformed Execution Modes
- **Objective**: Pass an invalid string or unassigned enum value (e.g., `HYBRID`, `EXPERIMENTAL`) to bypass mode-specific gate checks.
- **Verification**: `test_unknown_execution_mode_rejected_by_contract` confirms that strings outside the `ExecutionMode` enum raise `ExecutionContractViolationError`.

### Attack Vector 2.4: Execution Mode Alteration via Session Resume
- **Objective**: Start a session as `MOCK`, then resume it with an updated configuration claiming `REAL_AGENT` to inherit mock artifacts as real agent evidence.
- **Verification**: `test_resume_cannot_change_execution_mode` confirms that resuming with a mock adapter under a real-agent configuration is immediately rejected. Furthermore, `SessionPersistenceService` maintains immutable session mode metadata.

---

## 3. Guarantees Established

1. **Pre-Execution Fail-Closed**: Mismatches between the declared execution mode and the concrete agent adapter fail at instantiation, prior to any tool or environment execution.
2. **Deterministic Mode Segregation**: Mock executions can only generate `MOCK_OBSERVED` or `SYNTHETIC_DERIVED` evidence classes; they are barred from generating `OBSERVED_REAL` records.
3. **No Dynamic Elevation**: A session initialized or persisted as `MOCK` cannot be promoted to `REAL_AGENT`.
