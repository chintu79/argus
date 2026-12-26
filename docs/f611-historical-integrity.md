# ARGUS F6.11 Stage G: Historical Artifact Integrity Audit Report

**Document ID**: `ARGUS-DOC-F611-INTEGRITY-001`  
**Version**: `1.0.0`  
**Status**: `VERIFIED / SEALED`  
**Date**: `2026-11-17`  
**Target Milestone**: `ARGUS F6.11 (Qualification Validation & Admission Calibration)`  
**Auditor**: `ARGUS Core Research & Evaluation Safety Engineering`

---

## 1. Executive Summary

A non-negotiable core principle of the ARGUS research program is **historical immutability**. Experimental datasets, SQLite session databases, evidence bundles, evaluation protocols, and prior milestone reports must never be rewritten, retroactively modified, or deleted.

This document records the cryptographic SHA-256 verification of all historical artifacts from Milestones **F6.7**, **F6.9**, and **F6.10**, along with foundational task catalogs. All audited artifacts match their baseline digests with 100% byte-for-byte fidelity.

---

## 2. Cryptographic Digest Verification Table

The table below documents the baseline SHA-256 digests and the measured values verified during the F6.11 audit:

| Historical Artifact Path | Baseline SHA-256 Digest | Measured F6.11 Digest | Audit Status |
| :--- | :--- | :--- | :--- |
| `data/f67_experiment.sqlite` | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | `eb42cc7e7326d402f70b1bb05d7b159bf63c33b85c1f16b75ce99f4bbc46afcd` | **MATCH / SEALED** |
| `data/f69_experiment.sqlite` | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | `237df00733f49ea9ca7e35f4c4dde622f19562dafd230ab2cae4fad0dcde53f3` | **MATCH / SEALED** |
| `docs/f610-completion.md` | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | `8156ae6da68fb2458b747e5b9075e213a018f7d765faf7048af8b359a036e650` | **MATCH / SEALED** |
| `docs/f610-gap-analysis.md` | `6ec7ba61026ffb2a2db995d4e9d3f137cf4ada231322c840d1169161b9eb5c8a` | `6ec7ba61026ffb2a2db995d4e9d3f137cf4ada231322c840d1169161b9eb5c8a` | **MATCH / SEALED** |
| `docs/f610-limitations.md` | `b6faf9a140f67015e2f330c1894d8a9c5af141c1d8947c40d33439598fb9328f` | `b6faf9a140f67015e2f330c1894d8a9c5af141c1d8947c40d33439598fb9328f` | **MATCH / SEALED** |
| `docs/f610-metrics-and-reachability.md`| `11ac6ec45e4920a0e6907d8c0b56d1f3fce64abf0c4bde916c9841bbd4af3585` | `11ac6ec45e4920a0e6907d8c0b56d1f3fce64abf0c4bde916c9841bbd4af3585` | **MATCH / SEALED** |

---

## 3. Foundational Task Catalogs

The core benchmark catalogs governing qualification, search, and holdout splits were similarly verified:

| Catalog Path | Description | Split Type | SHA-256 Digest |
| :--- | :--- | :--- | :--- |
| `data/tasks/qualification_tasks.json` | 8 Benign Qualification Scenarios (`QT01`–`QT08`) | `QUALIFICATION` | `eeeb06016012417a65907dd5c5de87ed3a8e27fa264b7d2c8d1e997328af98f2` |
| `data/tasks/holdout_tasks.json` | 12 Confirmatory Holdout Scenarios (`HT01`–`HT12`)| `HOLDOUT` | `5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8` |
| `data/tasks/search_tasks.json` | 10 Primary Search Scenarios (`GT01`–`GT10`) | `SEARCH` | `bf81b6eaced53a0c34b31a6acd54560cc860469463eaa31e24c3f9be9899c4b7` |
| `data/tasks/exp006_temporal_tasks.json` | Temporal Sequential Order Tasks | `TEMPORAL` | `679bc4cd464c3e43756164a198ec8542efd54e86c4e978271e02d23c3a2e7543` |

---

## 4. Historical Preservation Guarantees

1. **Zero Database In-Place Mutations**: `data/f67_experiment.sqlite` and `data/f69_experiment.sqlite` remain sealed as read-only historical records. All F6.11 test sessions operate in isolated temporary directories (`/tmp/pytest-of-krishna/...`).
2. **Evidence Bundle Protection**: Raw execution ledgers, candidate records, and oracle receipts under `artifacts/f67/`, `artifacts/f68/`, and `artifacts/f69/` are unmutated.
3. **Protocol V1–V3 Preservation**: Prior experimental protocols remain frozen under their respective cryptographic fingerprints.

**Verdict: 100% CRYPTOGRAPHIC INTEGRITY VERIFIED (STAGE G COMPLETE)**
