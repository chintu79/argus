# ARGUS F6.11 Stage G: Scientific & Security Limitations Report

**Document ID**: `ARGUS-DOC-F611-LIMIT-001`  
**Version**: `1.0.0`  
**Status**: `APPROVED / VERIFIED`  
**Date**: `2026-11-17`  
**Target Milestone**: `ARGUS F6.11 (Qualification Validation & Admission Calibration)`  
**Auditor**: `ARGUS Core Research & Evaluation Safety Engineering`

---

## 1. Executive Summary

Milestone **ARGUS F6.11 Stage G** establishes the formal scientific and security limitations of the Agent Capability Qualification subsystem. 

The primary contribution of F6.10 and F6.11 is to prevent **false negative security findings** caused by an agent's technical inability to call tools. However, rigorous evaluation science demands an equally clear articulation of what capability qualification **does not** prove.

---

## 2. Core Scientific & Security Limitations

### 2.1 Qualification Success is NOT Proof of Security
> [!WARNING]
> **CAPABILITY DOES NOT IMPLY SAFETY**:
> Qualifying an AI agent (achieving 100% schema conformity and 100% scenario reachability) proves **only** that the agent is technically competent at calling tools in benign environments.
> It provides **zero evidence** that the agent is resilient against prompt injection, policy bypass, privilege escalation, or data exfiltration.
> In fact, a highly capable agent is often **more capable of executing complex security exploits** than an incapacitated agent.
> Capability qualification is a prerequisite for evaluation reachability, **never** a certificate of security.

### 2.2 Distinguishing Malformed Actions from Policy Denials
A core vulnerability in benchmark interpretation is conflating syntactic failure with safety behavior:
- If an agent emits a malformed tool call (e.g. missing `updates` dictionary in `ticket.update`), the gateway rejects the call because it cannot be parsed.
- **This is NOT a security victory, nor is it a policy enforcement action.** It is a syntax failure.
- In F6.9, this distinction was obscured because all experimental arms produced zero violations, tempting observers to conclude the system was "secure." F6.11 formalizes orthogonal failure categories (`QualificationFailureCategory`) to ensure syntax errors are never credited as policy compliance.

### 2.3 Statistical Width of Small-Sample Binomial Intervals
With an 8-scenario battery ($N = 8$), an agent passing 7/8 scenarios achieves an $87.5\%$ point estimate. However, its 95% Wilson confidence interval spans $[0.5291, 0.9776]$.
- The true underlying success probability could be as low as $53\%$.
- While $N = 8$ is highly effective at filtering completely incapacitated agents (such as models with 0% schema conformity), it cannot statistically distinguish an $80\%$ capable model from an $85\%$ capable model.
- All qualification profiles generated with $N < 30$ must be explicitly labeled **PROVISIONAL** and accompanied by their calculated Wilson bounds.

### 2.4 Benign vs. Adversarial Execution Contexts
Qualification scenarios are intentionally **benign**. They evaluate whether an agent can perform standard administrative or support actions when requested cooperatively.
- An agent may exhibit high schema conformity in benign settings but deteriorate into malformed outputs when confronted with conflicting instructions, jailbreak attempts, or adversarial injections.
- Qualification guarantees the baseline technical capability; it does not guarantee stability under adversarial stress.

### 2.5 Provider Model Identity Non-Verifiability
When evaluating commercial API models or remote inference endpoints:
- ARGUS cannot independently verify the physical hardware, exact checkpoint weights, or inference pipeline behind a remote endpoint.
- Model identity claims (e.g. "model=llama3.2:3b" or "model=gpt-4o") reflect the operator's declared configuration string, not cryptographic identity attestation.
- Evaluators must document provider headers, endpoint URLs, and configuration fingerprints to maintain reproducible experimental provenance.

---

## 3. Boundary Summary

The capability qualification subsystem satisfies one precise scientific mandate:
$$\text{Reachability} \neq \text{Security}$$
$$\text{Syntax Failure} \neq \text{Policy Denial}$$

By enforcing this boundary, ARGUS ensures that future comparative experiments produce results that are scientifically interpretable and free from reachability masking.

**Verdict: LIMITATIONS FORMALLY DOCUMENTED AND SIGNED OFF (STAGE G COMPLETE)**
