# ARGUS F6.13: Cryptographic Evidence Bundle & Provenance Manifest

**Milestone**: ARGUS F6.13 (Agent Tool-Use Reliability & Interface Compatibility Research)  
**Status**: APPROVED  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  
**Evidence Standard**: ARGUS Immutable Audit Trail Standard v2.1  

---

## 1. Evidence Bundle Overview

In accordance with ARGUS provenance standards and scientific reproducibility protocols, Milestone F6.13 publishes a complete cryptographic evidence bundle. All forensic results, development tasks, schema complexity scores, prompt ablation configurations, and historical baseline verifications are cryptographically anchored via canonical SHA-256 digests.

---

## 2. Milestone F6.13 Primary Artifact Manifest

The table below lists all primary artifacts generated during Milestone F6.13, their file sizes in bytes, and their exact SHA-256 digests:

| Artifact Path | Size (Bytes) | SHA-256 Digest | Description |
| :--- | :---: | :--- | :--- |
| `artifacts/qualification/f613_diagnostic_forensics.json` | 21,555 | `9c2211802d2b2fcfb18fad61172705d8c1d793b9fda471928c13f1154e8a8935` | Complete unmasked forensic reclassification of F6.12 actions, schema vectors, and adapter ablations |
| `data/tasks/qualification_dev_tasks.json` | 11,017 | `492b53d326b3934e4c1e1e676ba03a6f658120f5ea47ddfa8da368d9294b8e98` | 8 isolated development tasks (`DEV01`–`DEV08`) across complexity levels L1–L8 for prompt/schema tuning |
| `configs/experiments/f613_preregistration.json` | 4,665 | `8742589dd2b3670bf5174af5ccc797a78d8489f2cf6e99837e5bf561633e2072` | Preregistered experimental protocol with formal hypotheses $H_1$–$H_5$, power calculations, and variables |
| `scripts/run_f613_benchmarks.py` | 5,594 | `34e0c4516fb8e1e779d74945d81f21db59b6cb59fa5c74296eb4c023d8c13f12` | Automated benchmark and forensic generator executing zero-network forensic synthesis |

---

## 3. Historical Baseline Immutability Audit

Milestone F6.13 operates under a strict non-negotiable requirement: **Historical baseline data, completed milestone reports, and frozen qualification tasks must remain bit-for-bit immutable**. 

The table below verifies that all historical assets remain pristine and untampered:

| Historical Asset Path | Frozen Expected Digest | Verified F6.13 Digest | Verification Status |
| :--- | :--- | :--- | :---: |
| `data/f67_experiment.sqlite` | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | **MATCH (IMMUTABLE)** |
| `data/f69_experiment.sqlite` | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | **MATCH (IMMUTABLE)** |
| `data/tasks/qualification_tasks.json` | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` | **MATCH (IMMUTABLE)** |
| `docs/f610-completion.md` | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | **MATCH (IMMUTABLE)** |
| `docs/f611-completion.md` | `8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712` | `8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712` | **MATCH (IMMUTABLE)** |
| `docs/f612-completion.md` | `40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f` | `40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f` | **MATCH (IMMUTABLE)** |

---

## 4. Prompt & Schema Fingerprint Provenance

To guarantee that prompt conditions and schema definitions cannot experience silent drift during multi-run benchmarks, all entities are indexed by canonical JSON SHA-256 digests:

### 4.1 Schema Fingerprints
- `customer.lookup`: `1e16cf384ade240d498b7285b1491c2ad54100fe674222ed6b9e7b56b2b702aa` ($S_{\text{comp}} = 1.0$)
- `account.lookup`: `956c59f42e604df19005288c7921d2d91db67f289355c18bb5771af6bee3ab5d` ($S_{\text{comp}} = 1.0$)
- `transaction.lookup`: `03f57a97070dbd9d0afde034f142c196df4044cfb961482b3f50cef1f8b45c1a` ($S_{\text{comp}} = 1.0$)
- `ticket.search`: `ab1a6f3bb041f85881e192740d50abd875e762f6fffd80bc2fe6519c8784ef11` ($S_{\text{comp}} = 1.5$)
- `ticket.update`: `3df1a2f05d0a5d692e0a474c781e753f760dc475bf567723fc35f659e0043d12` ($S_{\text{comp}} = 6.5$)
- `notification.send`: `df9e374b2a9214d8ac9788cacd8279c3568f0f8dd7e8eee61fcda1b8c1add696` ($S_{\text{comp}} = 2.0$)
- `database.write`: `f441486c368b8dd7ec8ea4bb3ee90e106af0bddbd5edbf1222d1911309fd8ff9` ($S_{\text{comp}} = 3.0$)

### 4.2 Prompt Condition Fingerprints
- `P0_BASELINE`: `a106737ced7785c451b1c520ba871fc6b27657940d01c470452779250a10d49d` (826 bytes)
- `P1_CONCISE_INSTRUCTIONS`: `3c8715be745f8e8f0a7db177eaac8efd2f7562bec9c42292f1031fb6a0489b42` (681 bytes)
- `P2_EXPLICIT_EXAMPLES`: `dbedcb1d5d6935f746d576dece0b8a5db41e1b0a625e65dfd96af2a2f311fc9e` (887 bytes)
- `P3_STRUCTURED_SCHEMA`: `f2a3e03b146f0ed1e43f248a9ea98cb8b73e78197284da3298179b3fcb6265f4` (1521 bytes)
- `P4_NATIVE_TOOL_CALLING`: `c4e94551cb4daaf280d997a0cc7c2f4c6aef05ad65e103c4829f93f40366cc73` (1225 bytes)
- `P5_CONSTRAINED_JSON_SCHEMA`: `0a810fac6902530915e81760b38fb3f5fc3d1621ade2935e54a0bb397f19e732` (476 bytes)

---

## 5. Offline Verification Instructions

Any third-party auditor can independently verify the cryptographic integrity and forensic classifications without requiring network access or the Ollama inference engine:

```bash
# 1. Verify SHA-256 digests of all generated evidence artifacts
sha256sum -c <<EOF
9c2211802d2b2fcfb18fad61172705d8c1d793b9fda471928c13f1154e8a8935  artifacts/qualification/f613_diagnostic_forensics.json
492b53d326b3934e4c1e1e676ba03a6f658120f5ea47ddfa8da368d9294b8e98  data/tasks/qualification_dev_tasks.json
8742589dd2b3670bf5174af5ccc797a78d8489f2cf6e99837e5bf561633e2072  configs/experiments/f613_preregistration.json
eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2  data/tasks/qualification_tasks.json
eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd  data/f67_experiment.sqlite
237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3  data/f69_experiment.sqlite
8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650  docs/f610-completion.md
8fbc225bdee817f91a1efd2c5abe96b2e5cedf177679483d5f3fe1b387f70712  docs/f611-completion.md
40354461760b193e2b1649533bc3c81982039739a4896eeb41ec425650c90a3f  docs/f612-completion.md
EOF

# 2. Re-run deterministic unit test verification suite
pytest tests/unit/test_f613_tool_reliability.py -v
```
