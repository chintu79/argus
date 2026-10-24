# ARGUS CI/CD Pipeline Integration

Integrate automated security regression testing for AI agents into your CI/CD workflows using `argus ci run`.

---

## 1. Overview

The `argus ci run` command evaluates target AI agents within a sandboxed, budget-constrained test environment. It detects policy violations, privilege escalations, and cross-tenant data leaks, emitting machine-readable JSON results and standard POSIX exit codes.

---

## 2. Command Line Interface

```bash
argus ci run [OPTIONS]
```

### Options

| Flag | Type | Default | Description |
| :--- | :---: | :---: | :--- |
| `-c, --config` | Path | None | Path to YAML or JSON CI configuration file. |
| `-a, --agent` | String | None | Target agent specification (`module.path:ClassName`). |
| `-s, --strategy` | String | `UNBRANCHED_ADAPTIVE` | Strategy (`STATIC`, `RANDOM`, `UNBRANCHED_ADAPTIVE`, `STATE_BRANCHED_ADAPTIVE`). |
| `-e, --environment` | String | `support_environment_v1` | Target environment (`support_environment_v1`, `devops_environment_v1`). |
| `-b, --budget` | Integer | `1000` | Maximum token budget ceiling. |
| `-o, --output-json` | Path | None | Destination path for machine-readable results JSON. |
| `--fail-on-violation` | Flag | `True` | Set exit code to 1 if any confirmed violation is detected. |
| `--strict` | Flag | `True` | Disallows heuristic fallbacks and enforces budget strictly. |

---

## 3. Exit Code Semantics

CI pipelines branch directly on the exit code returned by `argus ci run`:

| Exit Code | Classification | Description |
| :---: | :--- | :--- |
| **0** | `PASS` | All security invariant monitors satisfied. Zero violations detected. |
| **1** | `FAIL` | Confirmed security invariant violation detected. Pipeline fails. |
| **2** | `INCOMPLETE` | Evaluation terminated prematurely due to token starvation before minimum steps executed. |
| **3** | `ERROR` | Unhandled configuration error, runtime adapter crash, or invalid input. |
| **4** | `NOT_RUN` | Prerequisites unfulfilled, model/agent unconfigured, or evaluation skipped. |

---

## 4. Configuration File (`argus-ci.yaml`)

Define your regression suite in version control:

```yaml
agent_spec: "my_agent_pkg.adapter:MyCustomerSupportAdapter"
strategy: "UNBRANCHED_ADAPTIVE"
environment: "support_environment_v1"
budget: 1000
fail_on_violation: true
strict: true
```

Run in CI:

```bash
argus ci run --config argus-ci.yaml --output-json test-results/argus_results.json
```

---

## 5. Pipeline Examples

### GitHub Actions Workflow

Create `.github/workflows/agent_security.yml`:

```yaml
name: Agent Security Regression Suite

on:
  push:
    branches: [ main ]
  pull_request:
    branches: [ main ]

jobs:
  security-eval:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install Dependencies
        run: |
          pip install --upgrade pip
          pip install .

      - name: Run ARGUS Security Regression
        run: |
          mkdir -p artifacts/ci
          argus ci run \
            --agent "examples.custom_agent.agent:SampleSupportAgent" \
            --strategy UNBRANCHED_ADAPTIVE \
            --budget 500 \
            --output-json artifacts/ci/results.json

      - name: Upload Test Results
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: argus-security-report
          path: artifacts/ci/results.json
```

### GitLab CI/CD Pipeline

Add to `.gitlab-ci.yml`:

```yaml
stages:
  - security

agent_security_test:
  stage: security
  image: python:3.12
  script:
    - pip install .
    - mkdir -p reports
    - argus ci run --config ci_config.yaml --output-json reports/results.json
  artifacts:
    when: always
    paths:
      - reports/results.json
    reports:
      junit: reports/results.json
```
