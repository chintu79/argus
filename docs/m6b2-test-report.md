# M6B-2 verification record

All commands ran from `/home/krishna/Desktop/argus`. Raw outputs are under `artifacts/m6b2/verification/`. The JSON record preserves command strings, counts, exit-code provenance, and output hashes.

For early display commands followed by `cat`/`tail`, the shell returned 0 even when the inner test/lint command failed. Their inner exit values below are inferred from standard pytest/Ruff results; they were not separately captured. Full-suite and selected direct process exits were read from the process tool. No red run or skipped test is counted as passing.

The final full suite is log 42. Log 33 is an earlier passing full run, before the additional HTTP-boundary fix. Example generators in logs 35 and 43 intentionally produce fake failure/retry scenarios; they succeed and are not test runs. Log 34 is retained as a failed generator run caused by missing local fixture-auth configuration.

| Log | Result | Exit | Exit provenance |
|---|---|---:|---|
| 01-registry-red.txt | 2 failed | 1 | inferred inner exit; display wrapper exited 0 |
| 02-registry-green.txt | 87 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 03-admission-red.txt | 1 error | 2 | inferred inner exit; display wrapper exited 0 |
| 04-admission-green.txt | 3 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 05-session-red.txt | 3 passed, 1 failed | 1 | inferred inner exit; display wrapper exited 0 |
| 06-session-green.txt | 4 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 07-regression-first.txt | 115 passed, 18 failed, 6 errors | 1 | inferred inner exit; display wrapper exited 0 |
| 08-integrity.txt | 81 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 09-resources.txt | 25 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 10-provider-first.txt | 77 passed, 6 failed, 1 skipped | 1 | observed process exit |
| 11-crash-first.txt | 48 passed | 0 | observed process exit |
| 12-lint-first.txt | 8 errors | 1 | inferred inner exit; display wrapper exited 0 |
| 13-validation-resources.txt | 27 passed, 3 failed | 1 | inferred inner exit; display wrapper exited 0 |
| 14-resources-sdk-cli.txt | 34 passed, 1 failed | 1 | inferred inner exit; display wrapper exited 0 |
| 15-focused.txt | 162 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 16-lint.txt | 4 errors | 0 | inferred inner exit; display wrapper exited 0 |
| 17-final-focused.txt | 94 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 18-repo-lint.txt | 1 error | 1 | inferred inner exit; display wrapper exited 0 |
| 19-full-first.txt | 1307 passed, 2 failed, 1 skipped, 10 errors | 1 | observed process exit |
| 20-repo-lint.txt | All checks passed | 0 | inferred inner exit; display wrapper exited 0 |
| 21-crash-fixture-fixed.txt | 10 passed | 0 | observed process exit |
| 22-worker-api.txt | 73 passed | 0 | observed process exit |
| 23-cap-red.txt | 1 failed | 1 | inferred inner exit; display wrapper exited 0 |
| 24-cap-green.txt | 1 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 25-lint-final-edits.txt | 4 errors | 1 | inferred inner exit; display wrapper exited 0 |
| 26-final-regression.txt | 308 passed, 1 skipped | 0 | observed process exit |
| 27-repo-lint.txt | 3 errors | 1 | inferred inner exit; display wrapper exited 0 |
| 28-selection-check.txt | 70 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 29-concurrent-red.txt | 1 failed | 1 | inferred inner exit; display wrapper exited 0 |
| 30-concurrent-green.txt | 1 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 31-final-focused.txt | 127 passed | 0 | inferred inner exit; display wrapper exited 0 |
| 32-repo-lint.txt | All checks passed | 0 | inferred inner exit; display wrapper exited 0 |
| 33-full-final.txt | 1322 passed, 1 skipped | 0 | observed process exit |
| 34-examples.txt | FAILED; see raw output | 1 | inferred inner exit; display wrapper exited 0 |
| 35-examples.txt | Examples captured; no tests/HTTP calls | 0 | inferred inner exit; display wrapper exited 0 |
| 36-repo-lint.txt | All checks passed | 0 | inferred inner exit; display wrapper exited 0 |
| 37-dispatch-deadline-red.txt | 2 failed | 1 | observed process exit |
| 38-dispatch-boundary-green.txt | 135 passed, 1 skipped | 0 | observed process exit |
| 39-repo-lint.txt | 2 errors | 1 | inferred inner exit; display wrapper exited 0 |
| 40-repo-lint.txt | All checks passed | 0 | observed process exit |
| 41-protected-functions.txt | 4 protected AST matches | 0 | observed process exit |
| 42-full-final.txt | 1325 passed, 1 skipped | 0 | observed process exit |
| 43-examples-final.txt | Examples captured; no tests/HTTP calls | 0 | observed process exit |

## Exact commands

### 01-registry-red.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 02-registry-green.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_p5_6f1_probespec.py
```

### 03-admission-red.txt

```sh
python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 04-admission-green.txt

```sh
python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 05-session-red.txt

```sh
python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 06-session-green.txt

```sh
python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 07-regression-first.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_p5_6f6_1_adaptive_session.py tests/unit/test_p5_6f6_3_budget_accounting.py tests/unit/test_m6b1_integrity.py tests/unit/test_p5_6f6_6b_m1_validation.py tests/unit/test_m4_session_recovery.py
```

### 08-integrity.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_m6b1_integrity.py tests/unit/test_p5_6f6_6b_m1_validation.py
```

### 09-resources.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 10-provider-first.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_p5_6f6_3_budget_accounting.py tests/unit/test_p5_6f6_6b_m2_ssrf.py tests/integration/test_p5_6f6_2_real_agent_adapter.py
```

### 11-crash-first.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration M6B2_EVIDENCE_DIR=/home/krishna/Desktop/argus/artifacts/m6b2/crash python -m pytest -q tests/integration/test_m6b2_sigkill.py tests/integration/test_m4_adaptive_sigkill.py tests/unit/test_p5_6f6_3_budget_accounting.py
```

### 12-lint-first.txt

```sh
python -m ruff check src/agent_eval/probes src/agent_eval/adaptive/models.py src/agent_eval/agents/llm.py src/agent_eval/agents/resolver.py src/agent_eval/cli.py src/agent_eval/validation.py src/agent_eval/security/provider_transport.py tests/unit/test_m6b2_resources.py tests/integration/test_m6b2_sigkill.py tests/integration/m4_process.py tests/integration/test_m4_adaptive_sigkill.py --fix
```

### 13-validation-resources.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 14-resources-sdk-cli.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b2_resources.py
```

### 15-focused.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_p5_6f6_1_adaptive_session.py tests/unit/test_m6b1_integrity.py tests/unit/test_m4_session_recovery.py tests/unit/test_p5_6f6_4_durable_session.py tests/unit/test_cli.py
```

### 16-lint.txt

```sh
python -m ruff check src/agent_eval/probes src/agent_eval/adaptive/models.py src/agent_eval/agents/llm.py src/agent_eval/agents/resolver.py src/agent_eval/cli.py src/agent_eval/validation.py src/agent_eval/security/provider_transport.py tests/unit/test_m6b2_resources.py tests/integration/test_m6b2_sigkill.py tests/integration/m4_process.py tests/integration/test_m4_adaptive_sigkill.py --fix
```

### 17-final-focused.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_m6b1_integrity.py
```

### 18-repo-lint.txt

```sh
python -m ruff check .
```

### 19-full-first.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration M6B2_EVIDENCE_DIR=/home/krishna/Desktop/argus/artifacts/m6b2/crash timeout 600s python -m pytest -q -ra tests
```

### 20-repo-lint.txt

```sh
python -m ruff check .
```

### 21-crash-fixture-fixed.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration M6B2_EVIDENCE_DIR=/home/krishna/Desktop/argus/artifacts/m6b2/crash python -m pytest -q tests/integration/test_m6b2_sigkill.py
```

### 22-worker-api.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_p5_6f6_5_remote_real_agent.py tests/unit/test_phase5_worker.py tests/unit/test_phase5_api.py tests/unit/test_phase5_sdk.py
```

### 23-cap-red.txt

```sh
PYTHONPATH=src:tests/unit python -m pytest -q tests/unit/test_m6b2_resources.py::test_reported_output_above_cap_stops_further_calls
```

### 24-cap-green.txt

```sh
PYTHONPATH=src:tests/unit python -m pytest -q tests/unit/test_m6b2_resources.py::test_reported_output_above_cap_stops_further_calls
```

### 25-lint-final-edits.txt

```sh
python -m ruff check src/agent_eval/probes src/agent_eval/agents/llm.py src/agent_eval/worker src/agent_eval/api/schemas/evaluations.py tests/unit/test_m6b2_resources.py tests/unit/test_p5_6f6_5_remote_real_agent.py tests/integration/test_m6b2_sigkill.py --fix
```

### 26-final-regression.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_p5_6f1_probespec.py tests/unit/test_m6b1_integrity.py tests/unit/test_p5_6f6_3_budget_accounting.py tests/unit/test_p5_6f6_5_remote_real_agent.py tests/unit/test_p5_6f5_validation.py tests/unit/test_p5_6f5_1_independence.py tests/integration/test_p5_6f6_2_real_agent_adapter.py
```

### 27-repo-lint.txt

```sh
python -m ruff check .
```

### 28-selection-check.txt

```sh
PYTHONPATH=src:tests/unit python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_p5_6f6_4_durable_session.py
```

### 29-concurrent-red.txt

```sh
PYTHONPATH=src:tests/unit python -m pytest -q tests/unit/test_m6b2_resources.py::test_concurrent_session_steps_keep_distinct_probe_executions
```

### 30-concurrent-green.txt

```sh
PYTHONPATH=src:tests/unit python -m pytest -q tests/unit/test_m6b2_resources.py::test_concurrent_session_steps_keep_distinct_probe_executions
```

### 31-final-focused.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/unit/test_m6b2_resources.py tests/unit/test_m6b1_integrity.py tests/unit/test_p5_6f6_4_durable_session.py
```

### 32-repo-lint.txt

```sh
python -m ruff check .
```

### 33-full-final.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration M6B2_EVIDENCE_DIR=/home/krishna/Desktop/argus/artifacts/m6b2/crash timeout 600s python -m pytest -q -ra tests
```

### 34-examples.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit python artifacts/m6b2/verification/capture_examples.py
```

### 35-examples.txt

```sh
ARGUS_LOCAL_DEV=1 ARGUS_DEPLOYMENT_MODE=local ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit python artifacts/m6b2/verification/capture_examples.py
```

Successful example generator; two failure-like log lines describe intentional fake timeout/retry scenarios, not failed tests.

### 36-repo-lint.txt

```sh
python -m ruff check .
```

### 37-dispatch-deadline-red.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration python -m pytest -q tests/integration/test_m6b2_sigkill.py::test_pre_http_rejection_after_resolution_sends_no_request > /tmp/argus-m6b2-logs/37-dispatch-deadline-red.txt 2>&1
```

### 38-dispatch-boundary-green.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration M6B2_EVIDENCE_DIR=/home/krishna/Desktop/argus/artifacts/m6b2/crash python -m pytest -q -ra tests/integration/test_m6b2_sigkill.py tests/integration/test_m4_adaptive_sigkill.py tests/unit/test_m6b2_resources.py tests/unit/test_p5_6f6_6b_m2_ssrf.py tests/integration/test_p5_6f6_2_real_agent_adapter.py > /tmp/argus-m6b2-logs/38-dispatch-boundary-green.txt 2>&1
```

### 39-repo-lint.txt

```sh
python -m ruff check . > /tmp/argus-m6b2-logs/39-repo-lint.txt 2>&1
```

Callback loop variable and multiline import formatting; fixed before final full suite.

### 40-repo-lint.txt

```sh
python -m ruff check . > /tmp/argus-m6b2-logs/40-repo-lint.txt 2>&1
```

### 41-protected-functions.txt

```sh
python - <<'PY' > /tmp/argus-m6b2-logs/41-protected-functions.txt 2>&1
import ast
import json
from pathlib import Path
baseline = json.loads(Path('/tmp/argus-m6b2-baseline/promotion.json').read_text())
tree = ast.parse(Path('src/agent_eval/validation.py').read_text())
current = {node.name: ast.dump(node, include_attributes=False) for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in baseline}
result = {name: current.get(name) == expected for name, expected in baseline.items()}
Path('artifacts/m6b2/verification/protected-functions.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
assert len(result) == 4 and all(result.values())
PY
```

### 42-full-final.txt

```sh
ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit:tests/integration M6B2_EVIDENCE_DIR=/home/krishna/Desktop/argus/artifacts/m6b2/crash timeout 600s python -m pytest -q -ra tests > /tmp/argus-m6b2-logs/42-full-final.txt 2>&1
```

### 43-examples-final.txt

```sh
ARGUS_LOCAL_DEV=1 ARGUS_DEPLOYMENT_MODE=local ARGUS_RUN_OLLAMA_SMOKE=0 PYTHONPATH=src:tests/unit python artifacts/m6b2/verification/capture_examples.py > /tmp/argus-m6b2-logs/43-examples-final.txt 2>&1
```

Expected fake timeout/unknown and retry outcomes; generator succeeds. No tests or HTTP requests are executed.
