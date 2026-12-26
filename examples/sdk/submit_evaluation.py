"""Example: submit an evaluation job with the ARGUS Python SDK.

Usage:
    export ARGUS_API_URL="http://localhost:8000"
    export ARGUS_API_KEY="argus_dev_your_key_here"
    python examples/sdk/submit_evaluation.py

Submission only enqueues the job. Use wait_for_evaluation.py to follow it to
completion and retrieve results.
"""

import os
import sys
import uuid

from argus import ArgusClient, ArgusError, EvaluationConfig


def main() -> int:
    base_url = os.environ.get("ARGUS_API_URL", "http://localhost:8000")
    api_key = os.environ.get("ARGUS_API_KEY")
    if not api_key:
        print("Set ARGUS_API_KEY to a credential issued for your tenant.", file=sys.stderr)
        return 1

    with ArgusClient(base_url=base_url, api_key=api_key) as client:
        try:
            health = client.health.check()
            print(f"Service status: {health.status}")

            config = EvaluationConfig(
                strategy="STATE_BRANCHED_ADAPTIVE",
                token_budget=3000,
                max_steps_per_run=5,
            )
            submit = client.evaluations.create(
                config=config,
                idempotency_key=f"submit-example-{uuid.uuid4().hex}",
                priority=10,
            )

            print(f"Job ID: {submit.job_id}")
            print(f"Initial status: {submit.status}")
            print(f"Created at: {submit.created_at.isoformat()}")
            print("The evaluation is queued, not complete. Poll with get() or wait().")
            return 0
        except ArgusError as exc:
            print(f"SDK error: {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
