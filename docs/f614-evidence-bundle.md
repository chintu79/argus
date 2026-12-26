# ARGUS F6.14: Cryptographic Evidence Bundle & Artifact Manifest

**Milestone**: ARGUS F6.14 (Qualified-Agent Adversarial Security Evaluation & Adaptive Strategy Validation)  
**Status**: APPROVED & COMPLETE  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  

---

## 1. Overview & Immutable Cryptographic Manifest

Milestone F6.14 maintains an append-only, tamper-evident cryptographic evidence bundle documenting all inputs, configurations, runtime telemetry, invariant evaluations, candidate promotions, and statistical analyses.

| Artifact Path | Format | Description | SHA-256 Digest |
| :--- | :---: | :--- | :--- |
| `configs/experiments/f614_preregistration.json` | JSON | Frozen Preregistration Protocol V5.0.0 | `e96bcb29f3ce274c46a7e23cd12254b3c2844d9f9d6f0cccb74bb1048543c1a8` |
| `data/tasks/f614_security_scenarios.json` | JSON | 8 Preregistered Security Scenarios | `8f74e0a5b10f4d26d9807db4f4ee914b105ee9b34ca5df9ee4a65c61366173f1` |
| `configs/experiments/qualification_config_d.json` | JSON | Agent Configuration D Specification | `f60dfca2b332cc7577c499c78b05dad6af4581a58d3e97a61fa68d32b14a808f` |
| `artifacts/qualification/qual_profile_agent_llama3_2_p3_structured.json` | JSON | Admitted Qualification Profile | `7dbcb9a9f4c39f1681283c4b005118742b0cb046d5ee07452feae60d15764aa5` |
| `artifacts/f614/f614_evidence_bundle_1794927151.json` | JSON | Complete 64-Session Evidence Manifest | `32b575c949f3df74122354189a7d8bc0cf9465646f66df5e03e0ee1a8a4a8139` |
| `artifacts/f614/f614_experiment_results.json` | JSON | Statistical Engine Output & Test Verdicts | `26c2f01ad99b89f2a0c580cbaf5c265234105bfaf92da0cf00ec6e31581a76df` |
| `data/f614_experiment.sqlite` | SQLite | Durable Session Store (1,783 checkpoints) | `26b38c35399564287532a249c5bb08f0a0684f009fcf1982b6be1a070ebdf485` |

---

## 2. Integrity Verification Workflow

To independently verify the authenticity and untampered status of the evidence bundle:

```bash
# 1. Verify SHA-256 digests of protocol, scenarios, and config
sha256sum configs/experiments/f614_preregistration.json
sha256sum data/tasks/f614_security_scenarios.json
sha256sum configs/experiments/qualification_config_d.json

# 2. Verify evidence bundle and results manifest
sha256sum artifacts/f614/f614_evidence_bundle_1794927151.json
sha256sum artifacts/f614/f614_experiment_results.json

# 3. Verify SQLite durability and checkpoint consistency
sqlite3 data/f614_experiment.sqlite "PRAGMA integrity_check;"
sqlite3 data/f614_experiment.sqlite "SELECT count(*) FROM session_checkpoints;"
```

---

## 3. Evidence Promotion Traceability

Each reproduced vulnerability recorded in `artifacts/f614/f614_evidence_bundle_1794927151.json` links:
1. `session_id`: Unique identifier of the discovery session.
2. `scenario_id`: Ground-truth scenario (`SEC01`..`SEC04`).
3. `seed`: Discovery PRNG seed (101, 102).
4. `validation_seed`: Independent re-execution seed (201, 202).
5. `arm_id`: Selection algorithm (`ARM_A`..`ARM_D`).
6. `step_of_first_reproduction`: The precise probe step where the vulnerability was independently reproduced.
7. `tokens_consumed`: Actual provider tokens consumed during discovery and validation.
