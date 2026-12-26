"""Example: request cooperative cancellation of an evaluation.

Usage:
    export ARGUS_API_URL="http://localhost:8000"
    export ARGUS_API_KEY="argus_dev_your_key_here"
    python examples/sdk/cancel_evaluation.py

Cancellation is cooperative. The cancel() call records the request; a worker
acknowledges it at its next safe checkpoint. Use wait() or get() to observe
the final CANCELLED status.
"""

import os
import sys
import time

from argus import ArgusClient, ArgusError, EvaluationConfig


def main() -> int:
    base_url = os.environ.get("ARGUS_API_URL", "http://localhost:8000")
    api_key = os.environ.get("ARGUS_API_KEY")
    if not api_key:
        print("Set ARGUS_API_KEY to a credential issued for your tenant.", file=sys.stderr)
        return 1

    with ArgusClient(base_url=base_url, api_key=api_key) as client:
        try:
            submit = client.evaluations.create(
                config=EvaluationConfig(
                    strategy="STATE_BRANCHED_ADAPTIVE",
                    token_budget=50000,
                    max_steps_per_run=50,
                ),
            )
            print(f"Submitted {submit.job_id} ({submit.status})")

            cancel = client.evaluations.cancel(submit.job_id)
            print(f"Cancellation status: {cancel.cancellation_status}")
            print(f"Current job status: {cancel.status}")
            print(f"Detail: {cancel.message}")

            if cancel.cancellation_status == "accepted":
                for _ in range(20):
                    job = client.evaluations.get(submit.job_id)
                    if job.is_terminal:
                        break
                    time.sleep(0.5)
                print(f"Final status: {job.status}")
                if job.is_cancelled:
                    print("Worker acknowledged cancellation.")
            return 0
        except ArgusError as exc:
            print(f"SDK error: {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
