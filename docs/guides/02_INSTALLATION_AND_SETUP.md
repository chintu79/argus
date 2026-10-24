# ARGUS: Installation and Environment Setup

**Document ID:** ARGUS-DOC-02  
**Category:** Setup & Operations  
**Target Audience:** Developers, researchers, and evaluation engineers  
**Status:** Verified on Linux x86_64

---

## 1. System Requirements & Prerequisites

ARGUS is tested and supported on Linux, macOS, and WSL2.

### Tested Baseline Environment
- **Operating System:** Linux x86_64 (`Fedora Linux 44`, kernel `7.2.11-200.fc44.x86_64`)
- **Python Version:** Python `>= 3.11` (Tested with Python `3.14.8` and `3.12.x`)
- **Hardware Minimum (Mock Demo):** 2 CPU cores, 2 GB RAM, 500 MB disk space.
- **Hardware Minimum (Local Neural LLM):** 4 CPU cores, 16 GB system RAM (or NVIDIA GPU with 8+ GB VRAM).

### Core Dependencies
Defined in `pyproject.toml`:
- `pydantic>=2.5.0`
- `sqlalchemy>=2.0.0`
- `pandas>=2.2.0`
- `numpy>=1.26.0`
- `scipy>=1.11.0`
- `click>=8.0.0`
- `pyyaml>=6.0.1`
- `matplotlib>=3.8.0`
- `seaborn>=0.13.0`
- Optional web/viewer components: `fastapi>=0.115.0`, `uvicorn>=0.30.0`, `jinja2>=3.1.6`, `rich>=15.0.0`.

---

## 2. Installation Options

### Option A: Using `uv` (Strongly Recommended)
`uv` provides fast, reproducible virtual environment management:

```bash
# 1. Install uv if not already present
curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. Clone the repository and navigate to root
git clone https://github.com/chintu79/argus.git
cd argus

# 3. Synchronize virtual environment from pyproject.toml
uv sync

# 4. Activate the virtual environment
source .venv/bin/activate
```

### Option B: Using Standard Python `venv` & `pip`
```bash
# 1. Clone repository
git clone https://github.com/chintu79/argus.git
cd argus

# 2. Create isolated virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install in editable mode
pip install --upgrade pip
pip install -e .
```

---

## 3. Post-Installation Verification

Run the built-in system doctor to verify environment readiness, SQLite database connectivity, and task dataset digests:

```bash
python3 -m agent_eval.cli doctor
```

### Expected Output Signature:
```
========================================================================
                       ARGUS SYSTEM DOCTOR
========================================================================
  [  OK  ]  Python Runtime            Python 3.14.8 meets >= 3.11 requirement
  [  OK  ]  Database Persistence      Database active at data/instance/database.sqlite
  [  OK  ]  Task Catalog Integrity    All 2 task datasets match frozen SHA-256 signatures
  [  OK  ]  Artifact Storage          Artifact directory artifacts writable
------------------------------------------------------------------------
  Result: PASS — Environment is operational and ready for evaluation.
========================================================================
```

Verify CLI entry point aliases:
```bash
argus --help
agent-eval --help
```

---

## 4. Database Setup & Initialization

ARGUS stores agents, environments, scenarios, candidates, trajectories, invariants, and validated failures in an SQLite database (default: `./data/instance/database.sqlite`).

```bash
# Initialize SQLite database and create all persistence tables
python3 -m agent_eval.cli db init

# Inspect database table connectivity and schema status
python3 -m agent_eval.cli db status
```

To cleanly reset the local SQLite database at any time:
```bash
python3 -m agent_eval.cli db reset --yes
```

---

## 5. Optional: Setting Up Local Neural LLM (Ollama)

*Note: The primary competition demonstration and mock experiments do NOT require Ollama. This step is only necessary if you intend to reproduce the neural LLM experiment (EXP005 Arm B).*

1. **Install Ollama:**
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   ```
2. **Pull the Evaluated Model:**
   ```bash
   ollama pull llama3.2:latest
   ```
3. **Verify Local Inference Endpoint:**
   ```bash
   curl http://localhost:11434/api/tags
   ```

---

## 6. Directory Structure Reference

```
argus/
├── configs/                     # Frozen experiment configurations
│   └── experiments/             # Protocols (exp005_preregistration.json, etc.)
├── data/                        # Task catalogs and local instance storage
│   ├── instance/                # SQLite database (database.sqlite)
│   └── tasks/                   # Frozen search & holdout task catalogs
├── docs/                        # Complete project documentation & landing page
│   ├── guides/                  # User guides, reproduction manuals, playbooks
│   └── index.html               # Standalone self-contained landing page
├── artifacts/                   # Output directory for runs, audits, and reports
│   ├── demo/                    # Demo outputs (latest/, backup/)
│   └── experiments/             # Raw experiment outputs (EXP001 - EXP005)
├── src/                         # Core Python package (agent_eval)
│   └── agent_eval/              # Adaptive engines, gateway, audit, viewer
├── tests/                       # Automated test suites (unit, regression)
└── pyproject.toml               # Packaging & dependency specifications
```

---

## 7. Common Installation Errors & Remediation

| Symptom / Error | Root Cause | Remediation Command |
| :--- | :--- | :--- |
| `ModuleNotFoundError: No module named 'agent_eval'` | Working directory is not repo root or editable install was skipped | Run `export PYTHONPATH=/home/krishna/Desktop/argus/src:$PYTHONPATH` or `pip install -e .` |
| `pydantic.errors.PydanticImportError` | Outdated Pydantic version (< 2.5) installed | Run `pip install --upgrade "pydantic>=2.5.0"` |
| `sqlite3.OperationalError: no such table` | Database has not been initialized | Run `python3 -m agent_eval.cli db init` |
| `Task catalog hash mismatch` | `data/tasks/search_tasks.json` was edited | Discard local changes: git checkout data/tasks/ |
