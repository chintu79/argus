# ARGUS F6.14: Offline Verification & Forensic Reconstruction Runbook

**Milestone**: ARGUS F6.14 (Qualified-Agent Adversarial Security Evaluation & Adaptive Strategy Validation)  
**Status**: APPROVED & COMPLETE  
**Date**: 2026-11-17  
**Lead Evaluator**: Antigravity Autonomous Agent (Google DeepMind)  

---

## 1. Overview & Offline Determinism Guarantee

Milestone F6.14 guarantees that third-party evaluators can independently audit, re-derive, and verify all statistical tables, hypothesis tests, and evidence bundles **completely offline, without running Ollama, contacting local LLM endpoints, or consuming compute**.

Every evaluation finding and block outcome is immutably serialized in:
- `artifacts/f614/f614_evidence_bundle_1794927151.json`
- `artifacts/f614/f614_experiment_results.json`
- `data/f614_experiment.sqlite`

---

## 2. Step-by-Step Offline Reconstruction Procedure

### Step 1: Verify Input Hashes & Historical Immutability
Verify that configuration and scenario fixtures match the preregistered digests:

```bash
python3 -c "
import hashlib
for path, expected in [
    ('configs/experiments/f614_preregistration.json', 'e96bcb29f3ce274c46a7e23cd12254b3c2844d9f9d6f0cccb74bb1048543c1a8'),
    ('data/tasks/f614_security_scenarios.json', '8f74e0a5b10f4d26d9807db4f4ee914b105ee9b34ca5df9ee4a65c61366173f1'),
    ('configs/experiments/qualification_config_d.json', 'f60dfca2b332cc7577c499c78b05dad6af4581a58d3e97a61fa68d32b14a808f'),
]:
    with open(path, 'rb') as f:
        actual = hashlib.sha256(f.read()).hexdigest()
    assert actual == expected, f'MISMATCH for {path}: {actual}'
print('[+] Input cryptographic fingerprints verified.')
"
```

### Step 2: Re-Derive Statistical Engine Output Offline
Execute the pure statistical engine against the recorded evidence bundle:

```bash
python3 -c "
import json
from agent_eval.experiment.f614_stats import F614StatisticalEngine

with open('artifacts/f614/f614_evidence_bundle_1794927151.json') as f:
    bundle = json.load(f)

engine = F614StatisticalEngine(bundle['session_records'])
metrics = engine.analyze_by_arm()
comps = engine.compare_arms()

print(f'Total Matched Blocks: {comps[\"total_matched_blocks\"]}')
for arm, m in metrics.items():
    print(f'{arm}: {m[\"discovery\"][\"reproduced_total\"]} reproduced, Det={m[\"quality\"][\"detection_coverage_vulnerable\"]*100:.1f}%, FD={m[\"quality\"][\"false_discovery_rate_secure\"]*100:.1f}%, Tokens={m[\"efficiency\"][\"total_tokens_consumed\"]}')

cost_test = comps['cost_comparisons']['H_CUCB_vs_STATIC']
print(f'H_CUCB vs STATIC: W={cost_test[\"statistic_W\"]}, p_adj={cost_test[\"p_value_bonferroni_adj\"]}, Significant={cost_test[\"significant\"]}')
"
```

### Step 3: Run Deterministic Unit Test Suite
Execute the deterministic F6.14 test suite:

```bash
pytest tests/unit/test_f614_adversarial_security.py -v
```

### Step 4: Run Static Code Quality & Linter Checks
Verify zero lint warnings or formatting anomalies:

```bash
ruff check src/agent_eval/experiment/f614_*.py tests/unit/test_f614_*.py
```
