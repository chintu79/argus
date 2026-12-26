"""Integration test verifying worker crash recovery under SIGKILL and lease recovery."""

from __future__ import annotations

import signal
import subprocess
import sys
import time

from agent_eval.queue import JobQueueRepository, JobStatus

WORKER_SUBPROCESS_SCRIPT = """
import sys
import time
from agent_eval.queue import JobQueueRepository

db_path = sys.argv[1]
repo = JobQueueRepository(db_path)

job = repo.claim_next_job(worker_id="crash-worker-proc", lease_duration_seconds=2)
if job:
    print(f"CLAIMED:{job.job_id}:{job.fencing_token}", flush=True)
    # Simulate worker freezing or executing heavy computation until killed
    time.sleep(60)
else:
    print("NO_JOB", flush=True)
"""


def test_worker_crash_recovery_after_sigkill(tmp_path):
    """Test that a worker terminated with SIGKILL is safely recovered by lease expiration."""
    db_file = str(tmp_path / "worker_crash.db")
    repo = JobQueueRepository(db_file)

    # Enqueue a target job
    job = repo.enqueue_job({"eval_task": "resilience-audit"}, max_attempts=3)
    target_job_id = job.job_id

    # Spawn worker subprocess
    proc = subprocess.Popen(
        [sys.executable, "-c", WORKER_SUBPROCESS_SCRIPT, db_file],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    # Wait for worker to claim the job
    claimed_line = ""
    start_wait = time.time()
    while time.time() - start_wait < 10.0:
        line = proc.stdout.readline().strip()
        if line.startswith("CLAIMED:"):
            claimed_line = line
            break
        time.sleep(0.05)

    assert claimed_line, "Worker subprocess failed to claim job within 10 seconds"
    _, claimed_id, initial_token_str = claimed_line.split(":")
    assert claimed_id == target_job_id
    initial_token = int(initial_token_str)

    # Verify job is in RUNNING status in the database
    status1 = repo.get_job_status(target_job_id)
    assert status1.status == JobStatus.RUNNING
    assert status1.worker_id == "crash-worker-proc"

    # Abruptly terminate worker with SIGKILL (kill -9)
    proc.send_signal(signal.SIGKILL)
    proc.wait()
    assert proc.returncode != 0

    # Wait for the short 2-second worker lease to expire
    time.sleep(2.2)

    # Recover expired jobs in parent process
    recovered = repo.recover_expired_jobs()
    assert len(recovered) == 1
    assert recovered[0].job_id == target_job_id
    assert recovered[0].status == JobStatus.QUEUED.value
    assert recovered[0].worker_id is None
    assert recovered[0].fencing_token > initial_token

    # Verify a new healthy worker can claim the recovered job
    replacement_job = repo.claim_next_job(worker_id="healthy-worker-proc", lease_duration_seconds=30)
    assert replacement_job is not None
    assert replacement_job.job_id == target_job_id
    assert replacement_job.attempt_count == 2
    assert replacement_job.fencing_token > recovered[0].fencing_token

    # Complete the job cleanly
    done = repo.complete_job(
        job_id=replacement_job.job_id,
        worker_id="healthy-worker-proc",
        fencing_token=replacement_job.fencing_token,
        result_summary={"recovered": True, "verdict": "PASS"},
    )
    assert done.status == JobStatus.COMPLETED.value
    assert done.result_summary_json == {"recovered": True, "verdict": "PASS"}
