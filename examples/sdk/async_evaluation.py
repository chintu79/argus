"""Example: submit and await several evaluations concurrently.

Usage:
    export ARGUS_API_URL="http://localhost:8000"
    export ARGUS_API_KEY="argus_dev_your_key_here"
    python examples/sdk/async_evaluation.py

Requires a running ARGUS worker to claim and execute queued jobs.
"""

import asyncio
import os
import sys
import uuid

from argus import ArgusError, AsyncArgusClient, EvaluationConfig


async def run_evaluation(client: AsyncArgusClient, index: int) -> None:
    submit = await client.evaluations.create(
        config=EvaluationConfig(strategy="STATIC", token_budget=1000),
        idempotency_key=f"async-example-{index}-{uuid.uuid4().hex}",
    )
    print(f"[{index}] submitted {submit.job_id}")

    try:
        job = await client.evaluations.wait(
            submit.job_id,
            poll_interval=0.5,
            timeout=60.0,
            raise_on_failure=False,
        )
    except ArgusError as exc:
        print(f"[{index}] SDK error: {exc}")
        return

    print(f"[{index}] {job.job_id} finished with status {job.status}")
    if job.is_completed:
        results = await client.evaluations.results(job.job_id)
        print(f"[{index}] violations={results.summary.get('violations_detected', 0)}")


async def main() -> int:
    base_url = os.environ.get("ARGUS_API_URL", "http://localhost:8000")
    api_key = os.environ.get("ARGUS_API_KEY")
    if not api_key:
        print("Set ARGUS_API_KEY to a credential issued for your tenant.", file=sys.stderr)
        return 1

    async with AsyncArgusClient(base_url=base_url, api_key=api_key) as client:
        await asyncio.gather(*(run_evaluation(client, index) for index in range(2)))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
