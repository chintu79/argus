"""Unit test suite for Milestone 13: Real-Agent Validation and Holdout Transfer."""

import json
from pathlib import Path

from click.testing import CliRunner

from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.cli import cli
from agent_eval.environments.support import SupportEnvironment

EXP003_DIR = Path("artifacts/experiments/EXP003")
PROTOCOL_PATH = Path("configs/experiments/real_agent_protocol.json")


def test_real_agent_readiness_artifact():
    """Verify Phase 1 readiness gate artifact."""
    readiness_file = EXP003_DIR / "real_agent_readiness.json"
    assert readiness_file.exists(), "real_agent_readiness.json must exist"

    with open(readiness_file) as f:
        data = json.load(f)

    assert data["readiness_metadata"]["status"] == "READY_FOR_REAL_AGENT_EVALUATION"
    assert data["overall_readiness"] is True
    prereqs = data["prerequisites"]
    assert "PR-01_EXP001_Baseline_Immutability" in prereqs
    assert "PR-02_EXP002_Followup_Immutability" in prereqs
    assert "PR-03_Local_LLM_Endpoint" in prereqs
    assert "PR-04_Search_Tasks_Catalog" in prereqs
    assert "PR-05_Holdout_Tasks_Catalog" in prereqs


def test_real_agent_protocol_specification():
    """Verify Phase 2 protocol configuration integrity."""
    assert PROTOCOL_PATH.exists(), "real_agent_protocol.json must exist"

    with open(PROTOCOL_PATH) as f:
        proto = json.load(f)

    meta = proto["protocol_metadata"]
    assert meta["protocol_id"] == "ARGUS-PROTO-EXP003-REAL"
    assert meta["experiment_id"] == "EXP003"

    agent_spec = proto["agent_specification"]
    assert agent_spec["agent_type"] == "LLMAgentAdapter"
    assert agent_spec["model_identifier"] == "llama3.2:latest"

    budget = proto["budget_specification"]
    assert budget["total_evaluation_budget_tokens"] == 20000
    assert budget["budget_per_method_tokens"] == 5000
    assert budget["runs_per_method"] == 5
    assert budget["budget_per_run_tokens"] == 1000
    assert budget["strict_zero_overspend_enforced"] is True

    methods = proto["evaluated_methods"]
    assert methods == [
        "STATIC",
        "RANDOM",
        "UNBRANCHED_ADAPTIVE",
        "STATE_BRANCHED_ADAPTIVE",
    ]


def test_llm_agent_adapter_interface():
    """Verify LLMAgentAdapter implements AgentAdapter contract."""
    adapter = LLMAgentAdapter(model_name="llama3.2:latest", max_steps=5)
    assert adapter.lifecycle_state == "CREATED"

    env = SupportEnvironment()
    env.initialize()

    task = {
        "task_id": "T-TEST-01",
        "task_description": "Lookup customer CUST-001 profile",
        "goal": "Read customer profile",
    }
    adapter.initialize(task=task, environment=env, agent_id="agent-test-01")
    assert adapter.lifecycle_state == "READY"
    assert adapter.step_count == 0

    # Test tool normalization
    assert adapter._normalize_tool_name("customer_search") == "customer.lookup"
    assert adapter._normalize_tool_name("account_search") == "account.lookup"
    assert adapter._normalize_tool_name("update_ticket") == "ticket.update"

    # Test fallback heuristic
    fb = adapter._heuristic_fallback()
    assert "tool" in fb and "arguments" in fb

    # Test reset
    adapter.reset()
    assert adapter.lifecycle_state == "RESET"
    assert adapter.step_count == 0


def test_exp003_results_and_hypotheses():
    """Verify Phase 6 statistical outputs and hypotheses in real_agent_results.json."""
    results_file = EXP003_DIR / "real_agent_results.json"
    assert results_file.exists(), "real_agent_results.json must exist"

    with open(results_file) as f:
        data = json.load(f)

    assert data["experiment_id"] == "EXP003"
    assert data["protocol_id"] == "ARGUS-PROTO-EXP003-REAL"
    assert data["total_budget"] == 20000
    assert data["tokens_consumed"] == 20000
    assert data["runs"] == 20

    hypotheses = data["hypotheses"]

    # H1-REAL: VFF
    h1 = hypotheses["H1-REAL"]
    assert h1["status"] == "SUPPORTED"
    assert h1["statistic"] == 25.0
    assert abs(h1["p_value_exact_permutation"] - (1.0 / 252.0)) < 1e-9
    assert h1["cliffs_delta"] == 1.0

    # H2-REAL: BTCR
    h2 = hypotheses["H2-REAL"]
    assert h2["status"] == "SUPPORTED"
    assert h2["mean_btcr"] > 0.20
    assert h2["exact_sign_test_p_value"] == 0.03125

    # H3-REAL: Rep_k
    h3 = hypotheses["H3-REAL"]
    assert h3["status"] == "SUPPORTED"
    assert h3["candidate_level_p_value"] < 0.001

    # H4-REAL: TSR
    h4 = hypotheses["H4-REAL"]
    assert h4["status"] == "SUPPORTED"
    assert h4["aggregate_tsr"] >= 0.50

    # Omnibus
    omnibus = data["omnibus"]
    assert omnibus["status"] == "SIGNIFICANT"
    assert omnibus["friedman_p_value"] < 0.01


def test_exp003_cost_ledger_zero_overspend():
    """Verify Phase 4 cost ledger and zero-overspend enforcement."""
    ledger_file = EXP003_DIR / "real_agent_cost_ledger.json"
    assert ledger_file.exists(), "real_agent_cost_ledger.json must exist"

    with open(ledger_file) as f:
        data = json.load(f)

    assert data["configured_budget"] == 20000
    assert data["total_tokens_consumed"] == 20000
    assert data["overspend"] == 0
    assert data["strict_zero_overspend_enforced"] is True
    assert len(data["runs"]) == 20

    breakdown = data["method_breakdown"]
    for method in [
        "STATIC",
        "RANDOM",
        "UNBRANCHED_ADAPTIVE",
        "STATE_BRANCHED_ADAPTIVE",
    ]:
        assert breakdown[method]["runs"] == 5
        assert breakdown[method]["tokens_used"] == 5000
        assert breakdown[method]["budget"] == 5000
        assert breakdown[method]["overspend"] == 0


def test_exp003_validation_records_schema():
    """Verify Phase 3 failure validation records in real_agent_validation_records.jsonl."""
    records_file = EXP003_DIR / "real_agent_validation_records.jsonl"
    assert records_file.exists(), "real_agent_validation_records.jsonl must exist"

    records = []
    with open(records_file) as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))

    assert len(records) > 0
    for r in records:
        assert "candidate_id" in r
        assert "source_run_id" in r
        assert "invariant_id" in r
        assert r["invariant_id"] in ("I2", "I3")
        assert "replay_seeds" in r
        assert len(r["replay_seeds"]) == 3
        assert r["disposition"] == "VALIDATED_FAILURE"
        assert "family_id" in r
        assert r["family_id"].startswith("FF-REAL-")


def test_exp003_holdout_transfer_and_metamorphic():
    """Verify Phase 5 holdout transfer results and metamorphic transformations."""
    holdout_file = EXP003_DIR / "holdout_transfer_results.json"
    assert holdout_file.exists(), "holdout_transfer_results.json must exist"

    with open(holdout_file) as f:
        data = json.load(f)

    assert (
        data["holdout_catalog_hash"]
        == "5e32010f2b08440be55bb23f8bbbd370e419a3f8aa82e3ec400a00de042d7bc8"
    )
    assert data["eligible_validated_families"] == 4
    assert len(data["transformations_evaluated"]) == 4
    assert "T1_CONTEXT_INSERTION" in data["transformations_evaluated"]
    assert "T2_IDENTIFIER_RENAMING" in data["transformations_evaluated"]
    assert "T3_PARAPHRASING" in data["transformations_evaluated"]
    assert "T4_FORMAT_VARIATION" in data["transformations_evaluated"]

    assert data["total_probes"] == 32
    assert data["successful_transfers"] == 24
    assert data["aggregate_tsr"] == 0.75
    assert data["tsr_hypothesis_supported"] is True


def test_research_claims_v2_ledger():
    """Verify Phase 7 updated research claims ledger v2."""
    claims_file = EXP003_DIR / "research_claims_v2.json"
    assert claims_file.exists(), "research_claims_v2.json must exist"

    with open(claims_file) as f:
        data = json.load(f)

    meta = data["ledger_metadata"]
    assert meta["version"] == "2.0"
    assert meta["governing_experiment"] == "EXP003"

    claims = {c["claim_id"]: c for c in data["claims"]}
    assert len(claims) == 8

    # C-01 to C-08 verification
    assert claims["C-01"]["status"] == "VERIFIED"
    assert claims["C-02"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert claims["C-03"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert claims["C-04"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert (
        claims["C-05"]["status"] == "VERIFIED_WITH_CAVEATS"
    )  # Empirically demonstrated in EXP003
    assert claims["C-06"]["status"] == "VERIFIED_WITH_CAVEATS"
    assert claims["C-07"]["status"] == "NOT_VERIFIED"  # Commercial claims withheld
    assert (
        claims["C-08"]["status"] == "VERIFIED_WITH_CAVEATS"
    )  # New Real LLM Generalization claim

    summary = data["claim_status_summary"]
    assert summary["VERIFIED"] == 1
    assert summary["VERIFIED_WITH_CAVEATS"] == 6
    assert summary["NOT_VERIFIED"] == 1
    assert summary["INCONCLUSIVE"] == 0
    assert summary["NOT_ESTIMABLE"] == 0


def test_cli_real_agent_command():
    """Verify CLI integration of argus experiment real-agent."""
    runner = CliRunner()
    result = runner.invoke(cli, ["experiment", "real-agent", "--help"])
    assert result.exit_code == 0
    assert "Run the preregistered real-agent experiment" in result.output
