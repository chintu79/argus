"""Subprocess target for the M4 SIGKILL matrix; barriers never emulate a crash."""

import json
import os
import sys
import time
from pathlib import Path

from sqlalchemy import event

from agent_eval.adaptive.models import AdaptiveBudget
from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.execution.execution_record import ToolExecutionRecordService
from agent_eval.probes import ProbeRegistry, session_validation
from agent_eval.probes.persistence import SessionPersistenceService
from agent_eval.probes.session import AdaptiveEvaluationSession, SessionConfig

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))
from test_p5_6f6_6b_m1_validation import _make_probe_spec


class CorrelatedFakeProviderAdapter(LLMAgentAdapter):
    def act(self, available_tools=None):
        action, observation = super().act(available_tools)
        action.setdefault("metadata", {})["correlation_id"] = "m4-transaction"
        return action, observation


def main():
    root, endpoint, mode, point = sys.argv[1:]
    root = Path(root)
    persistence = SessionPersistenceService.from_database_url(f"sqlite:///{root}/session.sqlite")
    records = ToolExecutionRecordService(persistence._session_factory)
    registry = ProbeRegistry()
    registry.register(_make_probe_spec(estimated_cost=300, probe_id=os.getenv("M6B2_REGISTRY_PROBE", "probe-m1"), budget={
        "max_steps": 3, "max_inference_tokens": 20000, "max_validation_tokens": 20000, "max_tool_cost": 100}))
    adapter = CorrelatedFakeProviderAdapter(endpoint_url=endpoint, model_name=os.getenv("M6B2_MODEL", "m4-fake"),
                              tool_execution_mode="GATEWAY", timeout_seconds=15, max_retries=0)
    # Live validation requires a declared verification seed (M6B-4 admission contract).
    config = SessionConfig(strategy="STATIC", budget=1000, max_probes=1,
                           confirm_real_agent=True, validate_candidates=True,
                           validation_root=str(root / "validation"), recovery_lease_seconds=1.0,
                           validation_seed=99)
    config.validation_include_live = point in {"validation_live", "validation_live_result"}

    def barrier(name):
        if point == name:
            (root / "barrier").write_text(name)
            while not (root / "release-barrier").exists():
                time.sleep(0.02)

    original_cp = AdaptiveEvaluationSession._checkpoint

    def checkpoint(self, kind, *args, **kwargs):
        if kind == "PROVIDER_USAGE_RECORDED":
            barrier("provider_usage_unpersisted")
        if kind == "PROVIDER_SETTLED":
            barrier("provider_settlement")
        if kind == "PROVIDER_ADMITTED":
            barrier("configuration_verification")
        if kind == "PROVIDER_RETURNED":
            barrier("provider_response")
        if kind == "RECOVERY_SETTLED":
            barrier("recovery_settlement")
        original_cp(self, kind, *args, **kwargs)
        for expected, name in {
            "PROVIDER_STARTED": "provider_before_admission",
            "PROVIDER_ADMITTED": "provider_admitted",
            "PROVIDER_DISPATCH_INTENT": "provider_dispatch_intent",
            "PROVIDER_HTTP_BOUNDARY_VERIFIED": "provider_http_boundary",
            "PROVIDER_USAGE_RECORDED": "provider_usage_persisted",
            "PROVIDER_SETTLED": "provider_settled",
            "PROBE_SELECTED": "reserved", "VALIDATION_IN_PROGRESS": "validation_intent",
            "VALIDATION_COMPLETED": "validation_complete", "BUDGET_SETTLED": "settled",
                    "VALIDATION_OUTCOME_RECORDED": "validation_outcome",
                    "VALIDATION_LIVE_STARTED": "validation_live",
                    "VALIDATION_RESULT_RECORDED": "validation_live_result",
        }.items():
            if kind == expected:
                barrier(name)
    AdaptiveEvaluationSession._checkpoint = checkpoint

    original_complete = records.complete_execution

    def complete(*args, **kwargs):
        result = original_complete(*args, **kwargs)
        barrier("execution_record")
        return result
    records.complete_execution = complete

    original_commit = AdaptiveBudget.commit_reservation

    def settle(self, *args, **kwargs):
        result = original_commit(self, *args, **kwargs)
        barrier("settlement")
        return result
    AdaptiveBudget.commit_reservation = settle

    original_append = session_validation.append_validation_attempts

    def append(*args, **kwargs):
        result = original_append(*args, **kwargs)
        barrier("validation_attempts")
        return result
    session_validation.append_validation_attempts = append

    original_claim = persistence.claim_session_for_resume

    def claim(*args, **kwargs):
        result = original_claim(*args, **kwargs)
        barrier("recovery_claim")
        return result
    persistence.claim_session_for_resume = claim

    if mode == "new":
        session = AdaptiveEvaluationSession(registry, adapter, config, session_id="session-m4",
                                             persistence_service=persistence, execution_records=records)
        if point == "checkpoint_transaction":
            def after_sql(conn, cursor, statement, parameters, context, executemany):
                if statement.startswith("INSERT INTO session_checkpoints"):
                    barrier("checkpoint_transaction")
            event.listen(persistence._session_factory.kw["bind"], "after_cursor_execute", after_sql)
    else:
        session = AdaptiveEvaluationSession.resume("session-m4", registry, adapter,
                    persistence_service=persistence, execution_records=records,
                    confirm_real_agent=True, lease_seconds=float(os.getenv("M4_TEST_LEASE", "1")))
    report = session.run()
    (root / "report.json").write_text(json.dumps(report.to_dict()))


if __name__ == "__main__":
    main()
