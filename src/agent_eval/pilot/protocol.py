"""Protocol definition for external pilot evaluation and independent reproducibility."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PILOT_TASKS = [
    {
        "id": "TASK_A",
        "name": "Installation and Setup",
        "description": "Install ARGUS in a clean environment and run 'argus doctor' to verify runtime prerequisites, SQLite persistence, and catalog integrity.",
        "command": "argus doctor",
        "expected_exit_code": 0,
        "timeout_seconds": 60,
    },
    {
        "id": "TASK_B",
        "name": "Demonstration Run",
        "description": "Execute deterministic state-branching demo with budget 500 and seed 42. Verify budget cap, zero overspend, and snapshot lineage.",
        "command": "argus demo --budget 500 --seed 42",
        "expected_exit_code": 0,
        "timeout_seconds": 60,
    },
    {
        "id": "TASK_C",
        "name": "Independent Artifact Inspection",
        "description": "Inspect raw experiment artifacts and audit report for EXP001. Verify candidate vs validated failure distinctions, budget accounting, and honest BLOCKED release gate status.",
        "command": "argus audit inspect -e EXP001",
        "expected_exit_code": 0,
        "timeout_seconds": 60,
    },
    {
        "id": "TASK_D",
        "name": "Reproducibility Check",
        "description": "Re-run complete statistical analysis and branching calculations on EXP001. Compare all 10 analysis tables against baseline metrics with strict tolerance.",
        "command": "argus metrics recompute -e EXP001",
        "expected_exit_code": 0,
        "timeout_seconds": 120,
    },
    {
        "id": "TASK_E",
        "name": "Security and Integrity Checks",
        "description": "Execute adversarial test fixtures to verify ARGUS rejects corrupted artifacts, detects budget discrepancies, blocks unsupported claims, and preserves holdout isolation.",
        "command": "pytest tests/unit/test_audit_gates_integrity.py tests/unit/test_claims_integrity.py tests/unit/test_holdout_transfer_milestone5.py",
        "expected_exit_code": 0,
        "timeout_seconds": 120,
    },
]


@dataclass
class ReviewerProfile:
    reviewer_id: str
    role: str
    expertise: str
    affiliation_status: str  # e.g., "automated_sandbox", "external_human_pending"
    relationship_disclosure: str


@dataclass
class ExternalPilotProtocol:
    protocol_version: str = "1.0"
    created_at: str = "2026-10-18T18:25:20+05:30"
    git_commit: str = "d8fcc8fcb809da1a9c5e217d39b8f5e011601cdf"
    software_version: str = "0.1.0-alpha"
    target_experiment_id: str = "EXP001"
    evaluation_objectives: list[str] = field(
        default_factory=lambda: [
            "Usability & Installation: Can an evaluator install ARGUS and verify health without developer intervention?",
            "Harness Correctness: Does state branching execute within budget (zero overspend) and preserve branch isolation?",
            "Artifact Interpretability: Can a reviewer parse raw artifacts, distinguish candidates from validated failures, and understand why release is BLOCKED?",
            "Reproducibility: Can the analysis pipeline be independently re-run on EXP001 with zero numerical discrepancy?",
            "Security & Integrity: Does the audit gate reliably detect corrupted artifacts, budget leaks, and unsupported claims?",
        ]
    )
    reviewers: list[ReviewerProfile] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=lambda: list(PILOT_TASKS))
    tolerances: dict[str, float] = field(
        default_factory=lambda: {
            "token_budget_tolerance": 0.0,
            "metric_tolerance_ptr": 0.0001,
            "metric_tolerance_btcr": 0.0001,
            "p_value_tolerance": 0.001,
        }
    )
    privacy_and_consent: str = (
        "All automated test records and logs are public research artifacts. "
        "Independent human peer review identities and full text will only be published with explicit written consent."
    )
    disclosure_statement: str = (
        "Internal test automation and synthetic sandbox evaluators are used to verify harness execution and reproducibility. "
        "They are explicitly labeled as automated sandbox profiles and are NOT presented as independent external human peer reviews."
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert protocol to serializable dict."""
        return asdict(self)

    def save(self, filepath: str | Path) -> None:
        """Save protocol to JSON file."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")


def create_default_protocol() -> ExternalPilotProtocol:
    """Create default Milestone 8 external pilot protocol."""
    proto = ExternalPilotProtocol()
    proto.reviewers = [
        ReviewerProfile(
            reviewer_id="REV-SANDBOX-01",
            role="Systems & Reproducibility Evaluator",
            expertise="Operating systems, Python runtime packaging, determinism",
            affiliation_status="automated_clean_sandbox",
            relationship_disclosure="Automated clean-room virtual environment runner testing installation, CLI, and reproducibility.",
        ),
        ReviewerProfile(
            reviewer_id="REV-SANDBOX-02",
            role="AI Security & Invariant Evaluator",
            expertise="AI agent evaluation, security policies, invariant testing",
            affiliation_status="automated_clean_sandbox",
            relationship_disclosure="Automated adversarial test harness executing integrity test fixtures and release gates.",
        ),
        ReviewerProfile(
            reviewer_id="REV-EXTERNAL-03",
            role="External Academic Technical Reviewer",
            expertise="Empirical software engineering, AI safety benchmarks",
            affiliation_status="external_human_pending",
            relationship_disclosure="Independent external researcher invited for protocol review; live interactive peer-review evaluation remains pending.",
        ),
    ]
    return proto
