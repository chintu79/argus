# ARGUS: Evidence-Based Troubleshooting & Diagnostics Guide

**Document ID:** ARGUS-DOC-09  
**Category:** Troubleshooting & Operations  
**Target Audience:** Operators, presenters, and support engineers  
**Status:** Field-verified across rehearsal phases

---

## 1. Quick Diagnostic Checklist

Before attempting complex remediation, run the built-in system doctor:

```bash
python3 -m agent_eval.cli doctor
```

This verifies:
1. Python version compatibility ($\ge 3.11$).
2. SQLite database connectivity and schema tables.
3. Task catalog SHA-256 integrity against frozen hashes.
4. Artifact directory filesystem write permissions.

---

## 2. Common Symptoms, Causes, & Remediation

### 1. `ModuleNotFoundError: No module named 'agent_eval'`
- **Symptom:** CLI command immediately exits with Python import error.
- **Root Cause:** Current working directory is not the repository root, or editable package installation was omitted.
- **Diagnostic Command:** `pwd && python3 -c "import agent_eval"`
- **Safe Remediation:**
  ```bash
  cd /home/krishna/Desktop/argus
  export PYTHONPATH=/home/krishna/Desktop/argus/src:$PYTHONPATH
  # Or reinstall in editable mode:
  pip install -e .
  ```

### 2. Browser Cannot Open Web Viewer (`view --port 8080`)
- **Symptom:** `OSError: [Errno 98] Address already in use: ('127.0.0.1', 8080)`.
- **Root Cause:** A previous viewer session or other background process is occupying port 8080.
- **Diagnostic Command:** `lsof -i :8080`
- **Safe Remediation (Recommended):** Bypass HTTP servers entirely by exporting a standalone static HTML report:
  ```bash
  python3 -m agent_eval.cli view --run-dir artifacts/demo/latest --export-html demo_report.html
  xdg-open demo_report.html
  ```
- **Alternative:** Specify an alternative port:
  ```bash
  python3 -m agent_eval.cli view --port 8085
  ```

### 3. Demo Run Appears Frozen or Takes > 5 Seconds
- **Symptom:** Command hangs waiting for external network or inference response.
- **Root Cause:** Accidental invocation of neural experiment command (`experiment real-agent`) instead of deterministic offline demo (`demo`).
- **Diagnostic Command:** Inspect running processes: `ps aux | grep agent_eval`
- **Safe Remediation:**
  1. Terminate the process: `Ctrl+C`.
  2. Launch the approved offline deterministic demo:
     ```bash
     python3 -m agent_eval.cli demo --budget 500 --seed 42 --view
     ```

### 4. Broken Symlink at `artifacts/demo/latest`
- **Symptom:** `FileNotFoundError: [Errno 2] No such file or directory: 'artifacts/demo/latest/run.json'`
- **Root Cause:** An interrupted demo execution left a broken filesystem symlink.
- **Diagnostic Command:** `ls -l artifacts/demo/latest`
- **Safe Remediation:**
  ```bash
  rm -rf artifacts/demo/latest
  python3 -m agent_eval.cli demo --budget 500 --seed 42 --view --output-dir artifacts/demo
  ```

### 5. Task Catalog Hash Mismatch Warning
- **Symptom:** `doctor` reports `Task Catalog Integrity: FAIL (Hash Mismatch)`.
- **Root Cause:** Local accidental edit to `data/tasks/search_tasks.json` or `data/tasks/holdout_tasks.json`.
- **Diagnostic Command:** `sha256sum data/tasks/*.json`
- **Safe Remediation:** Restore the frozen task catalog files from git history:
  ```bash
  git checkout data/tasks/search_tasks.json data/tasks/holdout_tasks.json
  ```

### 6. Out-of-Memory Errors During Neural Evaluation (30B+ Models)
- **Symptom:** System kernel invokes OOM killer; Ollama crashes.
- **Root Cause:** Models exceeding 30B parameters require $\ge 18.55\text{ GiB}$ of memory. Host system has insufficient free RAM/VRAM.
- **Status:** In accordance with ARGUS research policy, high-parameter models are formally classified as **`NOT_RUN`**. Do not attempt local execution of 30B+ models on memory-constrained hardware.

---

## 3. Emergency Presentation Fallbacks

If the live presentation host machine encounters hardware or display failure:

1. **Hot-Standby Offline Backup Report:**
   - Path: [`artifacts/demo/backup/demo_report_backup.html`](file:///home/krishna/Desktop/argus/artifacts/demo/backup/demo_report_backup.html)
   - Verified byte-for-byte identical to latest rehearsal output (16,610 bytes, zero CDN calls).
   - Can be opened immediately in any browser on any backup device.
2. **Printed Judge Handout:**
   - Path: [`artifacts/audits/phase34_judge_handout.md`](file:///home/krishna/Desktop/argus/artifacts/audits/phase34_judge_handout.md)
   - One-page summary containing all approved research evidence, architecture diagrams, and limitations.
