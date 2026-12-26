"""Example: submit an evaluation and wait for it to finish.

Usage:
    export ARGUS_API_URL="http://localhost:8000"
    export ARGUS_API_KEY="argus_dev_your_key_here"
    python examples/sdk/wait_for_evaluation.py

Requires a running ARGUS worker to claim and execute queued jobs.
"""

import os
import sys

from argus import (
    ArgusClient,
    ArgusError,
    EvaluationCancelledError,
    EvaluationConfig,
    EvaluationFailedError,
    EvaluationJob,
    EvaluationTimedOutError,
    WaitingTimeoutError,
)


def on_progress(job: EvaluationJob) -> None:
    print(f"  status={job.status:<10} attempts={job.attempt_count}/{job.max_attempts}")


def main() -> int:
    base_url = os.environ.get("ARGUS_API_URL", "http://localhost:8000")
    api_key = os.environ.get("ARGUS_API_KEY")
    if not api_key:
        print("Set ARGUS_API_KEY to a credential issued for your tenant.", file=sys.stderr)
        return 1

    with ArgusClient(base_url=base_url, api_key=api_key) as client:
        submit = client.evaluations.create(
            config=EvaluationConfig(strategy="UNBRANCHED_ADAPTIVE", token_budget=2000),
        )
        print(f"Submitted {submit.job_id} ({submit.status})")

        try:
            job = client.evaluations.wait(
                submit.job_id,
                poll_interval=1.0,
                timeout=120.0,
                on_progress=on_progress,
            )
        except WaitingTimeoutError:
            print("Client-side wait timeout expired; the server job may still be running.")
            return 1
        except EvaluationCancelledError:
            print("Evaluation was cancelled.")
            return 1
        except EvaluationTimedOutError:
            print("Evaluation exceeded the server-side retry/lease budget.")
            return 1
        except EvaluationFailedError as exc:
            print(f"Evaluation failed: {exc}")
            return 1
        except ArgusError as exc:
            print(f"SDK error: {exc}", file=sys.stderr)
            return 1

        print(f"Job {job.job_id} finished with status {job.status}")

        if job.is_completed:
            results = client.evaluations.results(job.job_id)
            summary = results.summary
            print(f"Completed at: {results.completed_at.isoformat()}")
            print(f"Violations detected: {summary.get('violations_detected', 0)}")
            print(f"Tokens consumed: {summary.get('tokens_consumed', 0)}")
            print(f"Steps executed: {summary.get('steps_executed', 0)}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
