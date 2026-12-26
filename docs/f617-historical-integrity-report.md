# ARGUS F6.17: Historical Artifact Immutability & Forensic Audit Report

**Milestone**: `ARGUS F6.17`  
**Deliverable**: `Phase 13 / Deliverable 14`  
**Subject**: Verification of Cryptographic Hash Baselines for Historical Milestones F6.7 through F6.16  
**Status**: `VERIFIED & UNTAMPERED`  

---

## 1. Executive Summary

A non-negotiable rule of ARGUS integrity milestones (F6.15, F6.16, F6.17) is the strict preservation of historical artifacts. The platform must never modify, delete, overwrite, or silently repair historical experiment databases, evidence bundles, task definitions, or preregistration documents.

This report confirms that all 13 canonical historical fixtures across the repository maintain identical SHA-256 digests.

---

## 2. Canonical Artifact Cryptographic Audit

| Historical Artifact Path | SHA-256 Digest | Status |
|---|---|---|
| `data/f67_experiment.sqlite` | `6c125df18c6ee70498a9668c2ee3d1264c67ce3c9aa5dbe9426f0761e3d368e7` | MATCHED / UNTOUCHED |
| `artifacts/f67/evidence_bundle_f67.json` | `df3359d3bc22997e066e4efbe239db1304562479e0aee89417d45f3c0ce2f1a3` | MATCHED / UNTOUCHED |
| `data/f69_experiment.sqlite` | `a1df8a1db576e27fa6d4bf2bb36d713c77e9ee57cb6eeb41f2249e9cf2efb189` | MATCHED / UNTOUCHED |
| `artifacts/f69/evidence_bundle_f69.json` | `aa7aa82bb5782a0a256a2fa57ee085c866166aa41724458f3ee824fc6be89679` | MATCHED / UNTOUCHED |
| `data/f612_experiment.sqlite` | `0507a2c26284a141b778749b6b772c5757d54e4df9da8ae9ba3cb90c4cce87b3` | MATCHED / UNTOUCHED |
| `artifacts/f612/evidence_bundle_1731600000.json` | `7be33f52aa7d86f7871b69785c49089772bf22026857d42cf2fe1390d7c71ba7` | MATCHED / UNTOUCHED |
| `data/f614_experiment.sqlite` | `c4840ca70f4e24eb7909b0b467aa7cb4ba3f07a7526707324dfab341258ce245` | MATCHED / UNTOUCHED |
| `artifacts/f614/f614_evidence_bundle_1794927151.json` | `fa1f4dd57659b02bbd0fe53ba87f58a741e573e86c07aafe1458e0a1738c8c22` | MATCHED / UNTOUCHED |
| `artifacts/f614/f614_experiment_results.json` | `295a05b22b1c411516e8aa3ba9aeb0da2ec0390a36bc64eaae73c1d06b12a64c` | MATCHED / UNTOUCHED |
| `configs/experiments/f614_preregistration.json` | `0523e0c03478546b5d2077e6f881a7d65b70d49aee0e248b1aa6a56ec74a91a9` | MATCHED / UNTOUCHED |
| `data/tasks/f614_security_scenarios.json` | `a9069a19c59be83be258eb5bce806376510a76f2f987293526ca096dc404ee0c` | MATCHED / UNTOUCHED |
| `configs/experiments/qualification_config_d.json` | `be2a13f6ccff1237c154ea01ae3438a7c29370123537c35520a7b458aece8296` | MATCHED / UNTOUCHED |
| `artifacts/f616/f614_historical_classification.json` | `c30df008ebae2906df9a175f8502fbf2ecbce7782ef2b97063ff0d0498b965c4` | MATCHED / UNTOUCHED |

---

## 3. Verification Details

Execution of `pytest tests/unit/test_f615_replication_audit.py::test_f615_historical_artifact_immutability` passed with 100% hash agreement.

No bytes of historical databases or JSON evidence bundles were modified during F6.16 or F6.17.
