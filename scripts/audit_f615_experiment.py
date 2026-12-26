#!/usr/bin/env python3
"""ARGUS F6.15: Independent Research Replication & Statistical Evidence Audit Tool."""

import sys

from agent_eval.experiment.f615_audit import F615IndependentAuditor


def main() -> int:
    auditor = F615IndependentAuditor()
    print("=== ARGUS F6.15: Independent Research Replication & Statistical Audit ===")
    results = auditor.run_full_audit()
    print("\n--- AUDIT SUMMARY VERDICTS ---")
    for hyp, v in results["hypothesis_verdicts"].items():
        if hyp != "OVERALL_RESEARCH_VERDICT":
            print(f"  {hyp:26}: {v['verdict']} ({v['reason'][:60]}...)")
    print(f"  Overall Research Verdict  : {results['hypothesis_verdicts']['OVERALL_RESEARCH_VERDICT']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
