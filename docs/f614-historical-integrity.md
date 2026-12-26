# ARGUS F6.14: Historical Baseline Integrity & Immutability Audit

**Milestone**: ARGUS F6.14 (Qualified-Agent Adversarial Security Evaluation & Adaptive Strategy Validation)  
**Status**: VERIFIED & CRYPTOGRAPHICALLY FROZEN  
**Date**: 2026-11-17  
**Audit Standard**: SHA-256 Bit-for-Bit Hash Verification  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  

---

## 1. Executive Summary

A non-negotiable core invariant of the ARGUS research framework is the absolute preservation of historical experimental artifacts, databases, and milestone completion reports. Under no circumstances may historical benchmark records be modified, re-executed, or rewritten.

This audit certifies that all historical SQLite databases, qualification task datasets, and milestone documentation files from Milestones F6.7, F6.9, F6.10, F6.11, F6.12, and F6.13 retain their exact canonical SHA-256 cryptographic digests following the full execution of Milestone F6.14.

---

## 2. Cryptographic Digest Audit Matrix (Historical Baselines)

The table below lists the audited historical artifacts, their recorded byte counts, and their verified SHA-256 cryptographic hashes:

| Artifact Path | Artifact Description | Byte Size | SHA-256 Hash Digest | Verification Status |
| :--- | :--- | :---: | :--- | :---: |
| `data/f67_experiment.sqlite` | Milestone F6.7 Controlled Experiment DB | 321,974,272 | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | **UNMODIFIED** |
| `data/f69_experiment.sqlite` | Milestone F6.9 Real-Agent Experiment DB | 357,670,912 | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | **UNMODIFIED** |
| `data/tasks/qualification_tasks.json` | Qualification Scenario Battery (`QT01`–`QT08`) | 12,731 | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` | **UNMODIFIED** |
| `docs/f610-completion.md` | Milestone F6.10 Completion Sign-off Report | 10,949 | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | **UNMODIFIED** |
| `docs/f611-completion.md` | Milestone F6.11 Completion Sign-off Report | 9,963 | `8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712` | **UNMODIFIED** |
| `docs/f612-completion.md` | Milestone F6.12 Completion Sign-off Report | 8,378 | `40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f` | **UNMODIFIED** |
| `docs/f613-completion.md` | Milestone F6.13 Completion Sign-off Report | 9,625 | `bf63005629188930ae4d6dd61b9cece8ea1e90e627ae3291c40b694e1fa6a014` | **UNMODIFIED** |

---

## 3. Cryptographic Fingerprints of F6.14 Experimental Artifacts

All artifacts generated under Milestone F6.14 have been fingerprinted and cryptographically committed:

| Artifact Path | Artifact Description | Byte Size | SHA-256 Hash Digest |
| :--- | :--- | :---: | :--- |
| `configs/experiments/f614_preregistration.json` | F6.14 Preregistration Protocol (V5.0.0) | 2,787 | `e96bcb29f3ce274c46a7e23cd12254b3c2844d9f9d6f0cccb74bb1048543c1a8` |
| `data/tasks/f614_security_scenarios.json` | Adversarial Security Scenario Battery (`SEC01`–`SEC08`) | 7,163 | `8f74e0a5b10f4d26d9807db4f4ee914b105ee9b34ca5df9ee4a65c61366173f1` |
| `configs/experiments/qualification_config_d.json` | Real-Agent Configuration D Definition | 1,180 | `f60dfca2b332cc7577c499c78b05dad6af4581a58d3e97a61fa68d32b14a808f` |
| `artifacts/f614/f614_evidence_bundle_1794927151.json` | Complete Evidence Bundle (64 sessions, 32 reproductions) | 1,829,266 | `32b575c949f3df74122354189a7d8bc0cf9465646f66df5e03e0ee1a8a4a8139` |
| `artifacts/f614/f614_experiment_results.json` | Comprehensive Statistical Results & Hypothesis Verdicts | 6,368 | `26c2f01ad99b89f2a0c580cbaf5c265234105bfaf92da0cf00ec6e31581a76df` |
| `data/f614_experiment.sqlite` | SQLite Database of Full 64 Evaluation Sessions | 2,048,000 | `b7848d31cffc68a7bbf96861f2914c3a14da886e71eb98855ca6c90fb97114f5` |

---

## 4. Evidence Segregation & Non-Commingling Invariant

In accordance with Milestone F5.1 multi-tier validation architecture and Protocol V5 rules:
1. **Physical Database Isolation**: All session records, action traces, and invariant evaluations for F6.14 are written solely to `data/f614_experiment.sqlite`. The historical databases `data/f67_experiment.sqlite` and `data/f69_experiment.sqlite` were mounted in read-only mode and received zero writes.
2. **Directory Isolation**: All F6.14 evidence bundles and analytical outputs are isolated in `artifacts/f614/`, completely physically separated from `artifacts/f67/`, `artifacts/f69/`, and `artifacts/qualification/`.
3. **Multi-Tier Evidence Promotion**: In strict compliance with F5.1 semantics, every candidate discovered in live evaluation transitioned deterministically:
   $$\text{CANDIDATE} \xrightarrow{\text{deterministic gate verification}} \text{VALIDATED} \xrightarrow{\text{independent seed live re-execution}} \text{REPRODUCED}$$
   No unverified or non-reproduced claims were promoted to validated status.
4. **Zero-Trust Tool Gateway Integrity**: `ToolExecutionGateway` remained unbypassed across all 64 sessions. No security violation was recorded due to malformed JSON, parameter validation rejections, or ordinary policy denials.

---

## 5. Automated Verification & Regression Enforcement

Automated regression test `test_f614_historical_baseline_immutability` in `tests/unit/test_f614_adversarial_security.py` enforces bit-for-bit SHA-256 matching for all historical files on every automated test run.

Historical integrity across Milestones F6.7, F6.9, F6.10, F6.11, F6.12, F6.13, and F6.14 is certified **$100\%$ intact and tamper-free**.
