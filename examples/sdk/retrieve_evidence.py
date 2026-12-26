"""Example: retrieve results, evidence, and download a permitted artifact.

Usage:
    export ARGUS_API_URL="http://localhost:8000"
    export ARGUS_API_KEY="argus_dev_your_key_here"
    export ARGUS_JOB_ID="job_your_completed_job_id"   # optional
    python examples/sdk/retrieve_evidence.py
"""

import json
import os
import sys
from pathlib import Path

from argus import ArgusClient, ArgusError, IncompleteEvaluationError, NotFoundError


def main() -> int:
    base_url = os.environ.get("ARGUS_API_URL", "http://localhost:8000")
    api_key = os.environ.get("ARGUS_API_KEY")
    if not api_key:
        print("Set ARGUS_API_KEY to a credential issued for your tenant.", file=sys.stderr)
        return 1

    with ArgusClient(base_url=base_url, api_key=api_key) as client:
        try:
            job_id = os.environ.get("ARGUS_JOB_ID")
            if not job_id:
                page = client.evaluations.list(status="COMPLETED", limit=1, offset=0)
                if not page.items:
                    print("No completed jobs found for this tenant.")
                    return 0
                job_id = page.items[0].job_id

            job = client.evaluations.get(job_id)
            print(f"Job {job.job_id}: {job.status}")
            if not job.is_completed:
                print("Results are only available for completed jobs.")
                return 1

            results = client.evaluations.results(job_id)
            print(f"Completed at: {results.completed_at.isoformat()}")
            print("Summary:")
            print(json.dumps(results.summary, indent=2, default=str))

            evidence = client.evaluations.evidence(job_id)
            print("Evidence metadata:")
            print(json.dumps(evidence.evidence_metadata, indent=2, default=str))
            print(f"Reproduce with: {evidence.reproducibility_reference.get('reproduce_command')}")

            dest = Path("report.json")
            saved = client.evaluations.download_artifact(job_id, "report.json", dest_path=dest)
            print(f"Downloaded report to {saved}")
            return 0
        except NotFoundError:
            print(f"Job {job_id} was not found for this tenant.")
            return 1
        except IncompleteEvaluationError:
            print("The evaluation has not completed yet.")
            return 1
        except ArgusError as exc:
            print(f"SDK error: {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
