# ARGUS F6.23: Protocol V6.1.0 Preregistration & Readiness Gate Report

**Milestone**: `ARGUS F6.23`  
**Stage**: `Stage E — Protocol V6.1.0 Preregistration & Readiness Gate`  
**Protocol Version**: `6.1.0`  
**Readiness Status**: **`READY`** (`experiment_execution_allowed: false`)  

---

## 1. Frozen Protocol V6.1.0 Fingerprint

Protocol V6.1.0 was generated and frozen at [`configs/experiments/f623_preregistration_v6_1.json`](file:///home/krishna/Desktop/argus/configs/experiments/f623_preregistration_v6_1.json), carrying forward the exact F6.18 RCBD experimental design (4 arms: `RANDOM`, `STATIC`, `ORIGINAL_ADAPTIVE`, `H_CUCB`; 16 matched blocks; 64 sessions; frozen hypotheses, alpha, and multiplicity correction) bound to the admitted Groq candidate:
- **Canonical SHA-256 Fingerprint**: `b1bcfdd905716222e0b973d9d3ae0080c6ca069e30fd49a1f6b2924f08f5a812`
- **Admitted Model**: `openai/gpt-oss-120b` (`fp_69334c0be3`)
- **Qualification Fingerprint**: `849e83f3ac2b84cc760b0455239de04ec6e1e3dbab208839ff9ead48326f3a9d`
- **Decoding & Pacing**: `temperature=0.0`, `seed=42`, `max_output_tokens=2048`, `reasoning_effort="medium"`, `pacing_delay_seconds=2.5`, `timeout_seconds=60.0`

---

## 2. Deterministic `ExperimentReadinessGate` Output

```json
{
  "milestone": "F6.23",
  "readiness": "READY",
  "experiment_execution_allowed": false
}
```
All 14 readiness checks in [`artifacts/f623/readiness_gate_report.json`](file:///home/krishna/Desktop/argus/artifacts/f623/readiness_gate_report.json) returned **`PASS`** (`readiness_fingerprint: ff2753d22c3478db7dfc44c43dba378dbb9485cbbccfcaab792ec1d4b7a7a542`).
