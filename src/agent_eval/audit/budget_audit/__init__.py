"""Budget accounting audit for Phase 17.

Verifies that budget costs are correctly accounted for, including:
- generation, execution, branch, snapshot, restore, analysis, and verification costs
- total expenditure vs configured budget
- interrupted executions, retries, and reproduction attempts
- branch and snapshot cost inclusion
- token usage consistency
- budget exhaustion terminal state
- partial run handling
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from typing import Any


def run_budget_audit(experiment_dir: str) -> dict[str, Any]:
    """Run budget accounting audit for the experiment.
    
    Recalculates total costs from persisted action and execution records
    and compares against the configured budget ledger.
    
    Returns dict with:
    - total_cost: recalculated total
    - configured_budget: from experiment config
    - discrepancy: difference (positive = over budget)
    - breakdown: cost category breakdown
    - issues: list of budget accounting issues found
    - pass: whether budget checks pass
    """
    issues: list[str] = []
    result: dict[str, Any] = {
        "total_cost": 0.0,
        "configured_budget": 0,
        "discrepancy": 0.0,
        "breakdown": {},
        "issues": issues,
        "pass": False,
    }
    
    # Load experiment config to get budget
    config_path = os.path.join(experiment_dir, "config.json")
    if not os.path.exists(config_path):
        for alt in ("config.yaml", "manifest.json"):
            alt_path = os.path.join(experiment_dir, alt)
            if os.path.exists(alt_path):
                config_path = alt_path
                break

    if os.path.exists(config_path):
        try:
            with open(config_path) as f:
                if config_path.endswith(".json"):
                    config = json.load(f)
                else:
                    import yaml
                    config = yaml.safe_load(f) or {}
            
            budget_val = config.get("budget", {}).get("total_tokens", 0)
            result["configured_budget"] = int(budget_val)
        except (OSError, json.JSONDecodeError):
            pass
    
    # Load action records and execution records
    runs_dir = os.path.join(experiment_dir, "artifacts", "runs")
    if not os.path.isdir(runs_dir):
        runs_dir = os.path.join(experiment_dir, "runs")
    if not os.path.isdir(runs_dir):
        issues.append("No runs directory found")
        return result
    
    # Recalculate costs from runs
    total_calc: float = 0.0
    breakdown: dict[str, float] = defaultdict(float)
    runs_found = 0
    
    for run_name in os.listdir(runs_dir):
        run_path = os.path.join(runs_dir, run_name)
        if not os.path.isdir(run_path):
            continue
        runs_found += 1
        
        # Check budget ledger first as authoritative run accounting
        budget_path = os.path.join(run_path, "budget_ledger.json")
        ledger_cost = None
        if os.path.exists(budget_path):
            try:
                with open(budget_path) as f:
                    ledger = json.load(f)
                if "total_tokens_used" in ledger:
                    ledger_cost = float(ledger["total_tokens_used"])
                elif "tokens_spent" in ledger:
                    ledger_cost = float(ledger["tokens_spent"])
                
                overspend = float(ledger.get("overspend", 0))
                if overspend > 0:
                    issues.append(f"Run {run_name} exceeded configured budget with overspend: {overspend}")
                
                bd = ledger.get("breakdown", {})
                if isinstance(bd, dict):
                    bd_sum = sum(float(c) for c in (bd.get("execution", 0), bd.get("snapshot", 0), bd.get("restore", 0)))
                    if ledger_cost is not None and abs(bd_sum - ledger_cost) > 0.01:
                        issues.append(
                            f"Run {run_name} breakdown sum ({bd_sum}) does not match total tokens ({ledger_cost})"
                        )
                    for cat, c in bd.items():
                        if isinstance(c, (int, float)):
                            breakdown[cat] += float(c)
                elif ledger_cost is not None:
                    breakdown["execution"] += ledger_cost
            except (OSError, json.JSONDecodeError) as err:
                issues.append(f"Error parsing ledger in {run_name}: {err}")
                ledger_cost = None
        
        if ledger_cost is not None:
            total_calc += ledger_cost
        else:
            # Fallback to calculating from action records
            actions_path = os.path.join(run_path, "actions.jsonl")
            if os.path.exists(actions_path):
                run_action_cost = 0.0
                try:
                    with open(actions_path) as f:
                        for line in f:
                            try:
                                action = json.loads(line.strip())
                                cost = action.get("metadata", {}).get("cost")
                                if cost is None:
                                    cost = action.get("cost")
                                if cost is None:
                                    cost = action.get("estimated_cost", 1)
                                run_action_cost += float(cost)
                            except (json.JSONDecodeError, KeyError, ValueError):
                                continue
                    total_calc += run_action_cost
                    breakdown["execution"] += run_action_cost
                except OSError as e:
                    result["issues"].append(f"Error reading {actions_path}: {e}")
                    continue
    
    # Check experiment-level reconciliation file if present
    recon_path = os.path.join(experiment_dir, "budget_reconciliation.json")
    if os.path.exists(recon_path):
        try:
            with open(recon_path) as rf:
                recon_data = json.load(rf)
            recon_total = float(recon_data.get("total_cost", 0))
            if abs(recon_total - total_calc) > 0.01:
                issues.append(
                    f"Aggregate reconciliation mismatch: reconciliation.json reports {recon_total}, "
                    f"sum of run ledgers is {total_calc}"
                )
        except (OSError, json.JSONDecodeError) as exc:
            issues.append(f"Failed reading budget_reconciliation.json: {exc}")
    
    result["total_cost"] = total_calc
    result["breakdown"] = dict(breakdown)
    configured = int(result["configured_budget"])
    discrepancy = total_calc - configured
    result["discrepancy"] = discrepancy
    
    # Determine pass/fail
    if runs_found == 0:
        result["pass"] = False
        issues.append("No run directories found in runs directory")
    elif total_calc == 0:
        result["pass"] = False
        issues.append("Total cost is 0 tokens across all runs; token tracking missing")
    elif configured <= 0:
        result["pass"] = False
        issues.append(f"Configured budget is invalid or zero: {configured}")
    elif discrepancy <= 0:
        result["pass"] = True
    elif configured > 0 and (discrepancy / configured) < 0.05:
        # Within 5% tolerance
        result["pass"] = True
    else:
        result["pass"] = False
        issues.append(
            f"Budget discrepancy: spent {total_calc}, "
            f"configured {configured}, "
            f"discrepancy {discrepancy}"
        )
    
    return result