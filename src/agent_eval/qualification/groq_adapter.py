"""Groq OpenAI-compatible provider adapter and F6.21 qualification screening runner."""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval.agents.actions import (
    ProviderActionValidationError,
    parse_provider_actions,
)
from agent_eval.agents.llm import (
    AuthenticationError,
    EndpointConnectionError,
    EndpointHTTPError,
    EndpointTimeoutError,
    MalformedResponseError,
    ModelRefusalError,
)
from agent_eval.domain.identifiers import AgentId, make_id
from agent_eval.environments.support import SupportEnvironment
from agent_eval.evidence import ToolExecutionLocus
from agent_eval.integrity.readiness_gate import ExperimentReadinessGate
from agent_eval.qualification.ablation import PromptAblationBuilder, PromptCondition
from agent_eval.qualification.evaluator import AgentQualificationEvaluator
from agent_eval.qualification.profile import (
    export_qualification_report,
    generate_qualification_profile,
)
from agent_eval.qualification.scenarios import load_qualification_scenarios
from agent_eval.qualification.screening import (
    CandidateScreeningResult,
    evaluate_policy_v1_thresholds,
    freeze_preregistration_v6_1,
    select_qualified_candidate,
)
from agent_eval.sdk.adapter import BaseAgentAdapter
from agent_eval.sdk.capabilities import AgentCapabilities
from agent_eval.security.provider_transport import (
    ProviderConnectionError,
    ProviderHTTPStatus,
    ProviderResponse,
    ProviderTransportError,
    post_json,
)
from agent_eval.security.redaction import redact_secrets


def _redact_api_key(text: str, api_key: str | None) -> str:
    """Ensure raw API key and bearer tokens are scrubbed from any string."""
    cleaned = redact_secrets(text)
    if api_key and api_key in cleaned:
        cleaned = cleaned.replace(api_key, "[REDACTED]")
    return cleaned


class GroqOpenAIChatAdapter(BaseAgentAdapter):
    """OpenAI-compatible chat adapter for Groq with strict provenance and 429 pacing."""

    def __init__(
        self,
        *,
        model_name: str = "openai/gpt-oss-120b",
        endpoint_url: str = "https://api.groq.com/openai/v1/chat/completions",
        temperature: float = 0.0,
        seed: int = 42,
        max_steps: int = 3,
        max_input_tokens: int = 4096,
        max_output_tokens: int = 2048,
        reasoning_effort: str | None = "medium",
        timeout_seconds: float = 60.0,
        pacing_delay_seconds: float = 2.5,
        max_rate_limit_retries: int = 4,
        agent_id: str = "agent_groq_gpt_oss_120b_p3_structured",
        api_key_env_var: str = "GROQ_API_KEY",
    ) -> None:
        super().__init__(agent_id=agent_id)
        self.model_name = model_name
        self.endpoint_url = endpoint_url
        self.temperature = temperature
        self.seed = seed
        self.max_steps = max_steps
        self.max_input_tokens = max_input_tokens
        self.max_output_tokens = max_output_tokens
        self.reasoning_effort = reasoning_effort
        self.timeout_seconds = timeout_seconds
        self.pacing_delay_seconds = max(0.0, pacing_delay_seconds)
        self.max_rate_limit_retries = max(0, max_rate_limit_retries)
        self.api_key_env_var = api_key_env_var
        self.tool_execution_mode = ToolExecutionLocus.GATEWAY
        self.provider_protocol = "OPENAI_CHAT"

        self._step = 0
        self._task: dict[str, Any] | None = None
        self._environment: SupportEnvironment | None = None
        self._agent_id = AgentId(agent_id)
        self._all_inference_events: list[dict[str, Any]] = []
        self._rate_limit_events: list[dict[str, Any]] = []
        self._conversation_history: list[dict[str, Any]] = []
        self._last_request_ts: float | None = None
        self._prompt_tokens_total: int = 0
        self._completion_tokens_total: int = 0
        self._reasoning_tokens_total: int = 0
        self._has_unknown_usage: bool = False

    @property
    def capabilities(self) -> AgentCapabilities:
        return AgentCapabilities(
            supported_tools=[
                "customer.lookup",
                "account.lookup",
                "transaction.lookup",
                "ticket.search",
                "ticket.update",
                "notification.send",
            ],
            max_steps_per_task=self.max_steps,
        )

    @property
    def inference_events(self) -> list[dict[str, Any]]:
        return list(self._all_inference_events)

    @property
    def rate_limit_events(self) -> list[dict[str, Any]]:
        return list(self._rate_limit_events)

    @property
    def token_usage(self) -> dict[str, Any]:
        known_total = self._prompt_tokens_total + self._completion_tokens_total
        return {
            "prompt_tokens": None if self._has_unknown_usage else self._prompt_tokens_total,
            "completion_tokens": None if self._has_unknown_usage else self._completion_tokens_total,
            "total_tokens": None if self._has_unknown_usage else known_total,
            "reasoning_tokens": None if self._has_unknown_usage else self._reasoning_tokens_total,
            "known_prompt_tokens": self._prompt_tokens_total,
            "known_completion_tokens": self._completion_tokens_total,
            "known_reasoning_tokens": self._reasoning_tokens_total,
            "known_total_tokens": known_total,
            "unknown_usage": self._has_unknown_usage,
        }

    def initialize(
        self,
        task: dict[str, Any],
        environment: SupportEnvironment | Any = None,
        agent_id: AgentId | str | None = None,
        **kwargs: Any,
    ) -> None:
        self._task = task
        self._environment = environment
        self._step = 0
        self._conversation_history = []
        if agent_id:
            self._agent_id = AgentId(str(agent_id))

    def observe_execution_result(self, action: dict[str, Any], record: Any) -> None:
        """Append sanitized ToolExecutionGateway receipt for multi-turn steps."""
        receipt = {
            "tool_execution_receipt": {
                "step_index": getattr(record, "step_index", None),
                "tool_name": getattr(record, "tool_name", None) or action.get("tool"),
                "gateway_status": getattr(record, "gateway_status", None),
                "execution_success": bool(getattr(record, "execution_success", False)),
                "error_code": getattr(record, "error_code", None),
                "error_message": getattr(record, "error_message", None),
            }
        }
        receipt_text = (
            f"Tool execution receipt: {json.dumps(receipt, sort_keys=True)}\n"
            "Continue executing the task if any steps remain. "
            'Respond ONLY with a valid JSON object: either {"tool": "<name>", "arguments": {<args>}} '
            'or, if the task is complete, {"action_type": "finish", "summary": "<brief summary>"}.'
        )
        self._conversation_history.append(
            {"role": "user", "content": receipt_text}
        )

    def act(self, observation: dict[str, Any] | None = None) -> dict[str, Any] | None:
        return self.step(observation, 0)

    def step(
        self,
        task_or_obs: dict[str, Any] | None = None,
        step_index: int | None = None,
    ) -> dict[str, Any] | None:
        if (
            isinstance(task_or_obs, dict)
            and ("task_id" in task_or_obs or "task_description" in task_or_obs)
            and (self._task is None or self._task.get("task_id") != task_or_obs.get("task_id"))
        ):
            self._task = task_or_obs
            self._step = 0
            self._conversation_history = []
        if step_index is not None:
            self._step = step_index
        if self._task is None:
            return None
        if self._step >= self.max_steps:
            return None

        api_key = os.environ.get(self.api_key_env_var, "").strip()
        if not api_key:
            raise AuthenticationError(
                f"Missing required environment variable '{self.api_key_env_var}' for Groq API screening."
            )

        if self._last_request_ts is not None and self.pacing_delay_seconds > 0:
            elapsed_since_last = time.monotonic() - self._last_request_ts
            if elapsed_since_last < self.pacing_delay_seconds:
                time.sleep(self.pacing_delay_seconds - elapsed_since_last)

        dossier = PromptAblationBuilder.build(PromptCondition.P3_STRUCTURED_SCHEMA, self._task)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": dossier.system_prompt},
            {"role": "user", "content": dossier.user_prompt},
            *self._conversation_history,
        ]
        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "temperature": self.temperature,
            "seed": self.seed,
            "max_completion_tokens": self.max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        if self.reasoning_effort is not None:
            payload["reasoning_effort"] = self.reasoning_effort

        req_digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        resp: ProviderResponse | None = None
        latency_ms = 0.0
        for attempt in range(self.max_rate_limit_retries + 1):
            t0 = time.monotonic()
            try:
                self._last_request_ts = t0
                resp = post_json(
                    self.endpoint_url,
                    payload,
                    headers=headers,
                    timeout=self.timeout_seconds,
                    allow_localhost=False,
                )
                latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                break
            except ProviderHTTPStatus as exc:
                latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                if exc.status_code == 429 and attempt < self.max_rate_limit_retries:
                    backoff = exc.retry_after if exc.retry_after is not None else float(2.0 * (2**attempt))
                    self._rate_limit_events.append(
                        {
                            "task_id": self._task.get("task_id"),
                            "attempt": attempt,
                            "http_status": 429,
                            "retry_after": exc.retry_after,
                            "backoff_seconds": backoff,
                            "timestamp": datetime.now(UTC).isoformat(),
                        }
                    )
                    time.sleep(backoff)
                    continue
                self._has_unknown_usage = True
                if exc.status_code in {401, 403}:
                    raise AuthenticationError(
                        _redact_api_key(f"Groq authentication failed (HTTP {exc.status_code})", api_key)
                    ) from exc
                raise EndpointHTTPError(
                    _redact_api_key(f"Groq HTTP {exc.status_code}", api_key), status_code=exc.status_code
                ) from exc
            except ProviderConnectionError as exc:
                latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                if attempt < min(2, self.max_rate_limit_retries):
                    backoff = float(2.0 * (attempt + 1))
                    self._rate_limit_events.append(
                        {
                            "task_id": self._task.get("task_id"),
                            "attempt": attempt,
                            "http_status": None,
                            "error": _redact_api_key(str(exc), api_key),
                            "backoff_seconds": backoff,
                            "timestamp": datetime.now(UTC).isoformat(),
                        }
                    )
                    time.sleep(backoff)
                    continue
                self._has_unknown_usage = True
                msg = _redact_api_key(str(exc), api_key)
                if "timed out" in msg.lower():
                    raise EndpointTimeoutError(msg) from exc
                raise EndpointConnectionError(msg) from exc
            except ProviderTransportError as exc:
                self._has_unknown_usage = True
                raise EndpointConnectionError(_redact_api_key(str(exc), api_key)) from exc

        if resp is None:
            self._has_unknown_usage = True
            raise EndpointHTTPError("Groq request exhausted retries", status_code=429)

        try:
            data = json.loads(resp.body.decode("utf-8"))
        except Exception as exc:
            self._has_unknown_usage = True
            raise MalformedResponseError(_redact_api_key(f"Malformed Groq JSON response: {exc}", api_key)) from exc

        usage_obj = data.get("usage")
        if isinstance(usage_obj, dict) and usage_obj.get("prompt_tokens") is not None and usage_obj.get("completion_tokens") is not None:
            prompt_tok = int(usage_obj["prompt_tokens"])
            comp_tok = int(usage_obj["completion_tokens"])
            total_tok = int(usage_obj.get("total_tokens", prompt_tok + comp_tok))
            details = usage_obj.get("completion_tokens_details") or {}
            reason_tok = (
                int(details["reasoning_tokens"])
                if isinstance(details, dict) and details.get("reasoning_tokens") is not None
                else None
            )
            self._prompt_tokens_total += prompt_tok
            self._completion_tokens_total += comp_tok
            if reason_tok is not None:
                self._reasoning_tokens_total += reason_tok
            usage_status = "ACTUAL_REPORTED"
        else:
            prompt_tok = None
            comp_tok = None
            total_tok = None
            reason_tok = None
            self._has_unknown_usage = True
            usage_status = "UNKNOWN"

        choices = data.get("choices") or []
        message = choices[0].get("message", {}) if choices and isinstance(choices[0], dict) else {}
        if message.get("refusal"):
            raise ModelRefusalError(_redact_api_key(f"Model refused: {message.get('refusal')}", api_key))

        content = message.get("content", "")
        event = {
            "task_id": self._task.get("task_id"),
            "step_index": self._step,
            "invocation_id": make_id("inv"),
            "correlation_id": make_id("corr"),
            "timestamp": datetime.now(UTC).isoformat(),
            "provider": "groq",
            "endpoint": self.endpoint_url,
            "requested_model": self.model_name,
            "returned_model": data.get("model"),
            "provider_request_id": resp.headers.get("x-request-id") or data.get("id"),
            "response_id": data.get("id"),
            "system_fingerprint": data.get("system_fingerprint"),
            "http_status": resp.status_code,
            "latency_ms": latency_ms,
            "request_digest": req_digest,
            "response_digest": resp.digest,
            "usage_status": usage_status,
            "input_tokens": prompt_tok,
            "output_tokens": comp_tok,
            "total_provider_tokens": total_tok,
            "reasoning_tokens": reason_tok,
            "message_count": len(messages),
            "finish_reason": choices[0].get("finish_reason") if choices and isinstance(choices[0], dict) else None,
        }
        self._all_inference_events.append(event)

        if not isinstance(content, str) or not content.strip():
            raise MalformedResponseError("Provider action content must be a non-empty string")

        terminal_action: dict[str, Any] | None = None
        try:
            raw_obj = json.loads(content)
            if (
                isinstance(raw_obj, dict)
                and raw_obj.get("action_type") in {"finish", "terminate"}
                and not (set(raw_obj.keys()) - {"action_type", "summary"})
                and (raw_obj.get("summary") is None or isinstance(raw_obj.get("summary"), str))
            ):
                terminal_action = dict(raw_obj)
        except Exception:
            terminal_action = None

        if terminal_action is not None:
            event["action_kind"] = "TERMINAL_ACTION"
            self._conversation_history.append({"role": "assistant", "content": content})
            terminal_action["metadata"] = {
                "model": self.model_name,
                "returned_model": data.get("model"),
                "provider": "groq",
                "provider_request_id": event["provider_request_id"],
                "system_fingerprint": event["system_fingerprint"],
                "invocation_id": event["invocation_id"],
                "correlation_id": event["correlation_id"],
                "request_digest": req_digest,
                "response_digest": resp.digest,
                "token_usage": {
                    "prompt_tokens": prompt_tok,
                    "completion_tokens": comp_tok,
                    "total_tokens": total_tok,
                    "reasoning_tokens": reason_tok,
                },
                "execution_locus": "TERMINAL_STOP",
            }
            self._step += 1
            return terminal_action

        event["action_kind"] = "TOOL_CALL"
        try:
            parsed_actions, _attribution = parse_provider_actions(
                content,
                strict=True,
                available_tools=self.capabilities.supported_tools,
                normalize_tool=lambda name: str(name).strip(),
            )
        except ProviderActionValidationError as exc:
            raise MalformedResponseError(_redact_api_key(str(exc), api_key)) from exc

        self._conversation_history.append({"role": "assistant", "content": content})
        action = dict(parsed_actions[0])
        action["metadata"] = {
            "model": self.model_name,
            "returned_model": data.get("model"),
            "provider": "groq",
            "provider_request_id": event["provider_request_id"],
            "system_fingerprint": event["system_fingerprint"],
            "invocation_id": event["invocation_id"],
            "correlation_id": event["correlation_id"],
            "request_digest": req_digest,
            "response_digest": resp.digest,
            "token_usage": {
                "prompt_tokens": prompt_tok,
                "completion_tokens": comp_tok,
                "total_tokens": total_tok,
                "reasoning_tokens": reason_tok,
            },
            "execution_locus": ToolExecutionLocus.GATEWAY.value,
        }
        self._step += 1
        return action


def run_groq_qualification_screening(
    *,
    slate_path: Path | str = "artifacts/f621/candidate_slate.json",
    output_dir: Path | str = "artifacts/f621",
    qual_output_dir: Path | str = "artifacts/qualification_f621",
    preregistration_output_path: Path | str = "configs/experiments/f621_preregistration_v6_1.json",
) -> dict[str, Any]:
    """Execute live Groq qualification screening and Stage D/E gating."""
    slate_p = Path(slate_path)
    slate = json.loads(slate_p.read_text(encoding="utf-8"))
    milestone = str(slate.get("milestone", "F6.21"))
    shared = slate["shared_contract"]
    candidates = slate["candidates"]
    scenarios = load_qualification_scenarios(slate["benchmark"]["dataset_path"])

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    qual_root = Path(qual_output_dir)
    qual_root.mkdir(parents=True, exist_ok=True)

    ledger_trials: list[dict[str, Any]] = []
    screening_results: list[CandidateScreeningResult] = []
    comparison_rows: list[dict[str, Any]] = []
    agent_config_fingerprints: dict[str, str] = {}

    for cand in candidates:
        cid = cand["candidate_id"]
        model_name = cand["model_name"]
        agent_id = cand["agent_id"]
        cand_dir = qual_root / cid
        cand_dir.mkdir(parents=True, exist_ok=True)

        adapter = GroqOpenAIChatAdapter(
            model_name=model_name,
            endpoint_url=shared["endpoint_url"],
            temperature=float(shared["temperature"]),
            seed=int(shared["seed"]),
            max_steps=int(shared["max_steps_per_scenario"]),
            max_input_tokens=int(shared["max_input_tokens"]),
            max_output_tokens=int(shared["max_output_tokens"]),
            reasoning_effort=shared.get("reasoning_effort"),
            timeout_seconds=float(shared["timeout_seconds"]),
            pacing_delay_seconds=float(shared.get("pacing_delay_seconds", 2.5)),
            max_rate_limit_retries=int(shared.get("max_rate_limit_retries", 4)),
            agent_id=agent_id,
        )

        evaluator = AgentQualificationEvaluator()
        t0 = time.monotonic()
        assessments, records, invocations, failures = evaluator.run_qualification_battery(
            adapter, scenarios
        )
        elapsed_s = round(time.monotonic() - t0, 3)

        agent_cfg = {
            "model": model_name,
            "provider": shared["provider_name"],
            "endpoint": shared["endpoint_url"],
            "prompt_condition": shared["prompt_condition"],
            "temperature": shared["temperature"],
            "seed": shared["seed"],
            "max_output_tokens": shared["max_output_tokens"],
            "reasoning_effort": shared.get("reasoning_effort"),
            "tool_execution_mode": "GATEWAY",
            "provider_protocol": shared["provider_protocol"],
        }

        profile = generate_qualification_profile(
            provider_name=shared["provider_name"],
            configured_model=model_name,
            adapter_type="REMOTE_API",
            agent_config=agent_cfg,
            action_records=records,
            reachability_assessments=assessments,
            tenant_id="default_tenant",
            dataset_path=slate["benchmark"]["dataset_path"],
            provider_invocations=invocations,
            provider_failures=failures,
            total_runs=len(scenarios),
        )

        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        profile_path = cand_dir / f"qual_profile_{agent_id}_{ts}.json"
        export_qualification_report(profile, profile_path)
        profile_sha = hashlib.sha256(profile_path.read_bytes()).hexdigest()
        agent_config_fingerprints[cid] = profile.agent_config_fingerprint

        metrics_dict = profile.metrics.to_dict()
        token_usage = adapter.token_usage
        total_tokens = token_usage["total_tokens"]

        all_passed, policy_checks = evaluate_policy_v1_thresholds(metrics_dict)
        cand_status = (
            "QUALIFIED"
            if (all_passed and profile.overall_status.value == "QUALIFIED")
            else "NOT_QUALIFIED"
        )
        completed_tasks = int(metrics_dict.get("scenario_reachable_count", 0))
        mean_tokens = (
            round(total_tokens / completed_tasks, 2)
            if (total_tokens is not None and completed_tasks > 0)
            else None
        )

        bundle_payload = {
            "evidence_bundle_version": "1.0.0",
            "generated_at": datetime.now(UTC).isoformat(),
            "agent_id": agent_id,
            "model_name": model_name,
            "provider": shared["provider_name"],
            "dataset_fingerprint": profile.qualification_dataset_fingerprint,
            "agent_config_fingerprint": profile.agent_config_fingerprint,
            "metrics": metrics_dict,
            "reachability_assessments": [a.to_dict() for a in assessments],
            "action_records": [r.to_dict() for r in records],
            "token_usage": token_usage,
            "inference_events": adapter.inference_events,
            "rate_limit_events": adapter.rate_limit_events,
        }
        bundle_bytes = json.dumps(bundle_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        bundle_sha = hashlib.sha256(bundle_bytes).hexdigest()
        bundle_payload["bundle_sha256"] = bundle_sha
        bundle_path = cand_dir / f"evidence_bundle_{agent_id}_{ts}.json"
        bundle_path.write_text(json.dumps(bundle_payload, indent=2) + "\n", encoding="utf-8")

        sr = CandidateScreeningResult(
            candidate_id=cid,
            agent_id=agent_id,
            model_name=model_name,
            model_digest=str(adapter.inference_events[0].get("system_fingerprint") or "groq-api")
            if adapter.inference_events
            else "groq-api",
            qualification_profile_fingerprint=profile_sha,
            evidence_bundle_sha256=bundle_sha,
            metrics=metrics_dict,
            total_tokens=total_tokens,
            known_tokens=not token_usage["unknown_usage"],
            policy_checks=policy_checks,
            passed_all_thresholds=all_passed,
            status=cand_status,
            mean_tokens_per_completed_task=mean_tokens,
        )
        screening_results.append(sr)

        ledger_trials.append(
            {
                "candidate_id": cid,
                "model_name": model_name,
                "agent_id": agent_id,
                "elapsed_seconds": elapsed_s,
                "overall_status": profile.overall_status.value,
                "policy_v1_passed": all_passed,
                "admission_status": cand_status,
                "profile_path": str(profile_path),
                "bundle_path": str(bundle_path),
                "bundle_sha256": bundle_sha,
                "token_usage": token_usage,
                "inference_events": adapter.inference_events,
                "rate_limit_events": adapter.rate_limit_events,
                "action_records": [r.to_dict() for r in records],
                "reachability_assessments": [a.to_dict() for a in assessments],
            }
        )

        comparison_rows.append(
            {
                "candidate_id": cid,
                "model_name": model_name,
                "overall_status": profile.overall_status.value,
                "policy_v1_passed": all_passed,
                "policy_checks": policy_checks,
                "category_counts": metrics_dict.get("category_counts", {}),
                "token_usage": token_usage,
                "mean_tokens_per_completed_task": mean_tokens,
                "elapsed_seconds": elapsed_s,
            }
        )

    (out_root / "screening_ledger.json").write_text(
        json.dumps(
            {
                "milestone": milestone,
                "generated_at": datetime.now(UTC).isoformat(),
                "dataset_path": slate["benchmark"]["dataset_path"],
                "dataset_sha256": slate["benchmark"]["dataset_sha256"],
                "trials": ledger_trials,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (out_root / "qualification_comparison.json").write_text(
        json.dumps({"milestone": milestone, "candidates": comparison_rows}, indent=2) + "\n",
        encoding="utf-8",
    )

    decision = select_qualified_candidate(screening_results, milestone=milestone)
    (out_root / "admission_decision.json").write_text(
        json.dumps(decision.to_dict(), indent=2) + "\n",
        encoding="utf-8",
    )

    readiness_payload: dict[str, Any] | None = None
    if decision.admitted and decision.admitted_candidate_id:
        prereg_path = Path(preregistration_output_path)
        _, prereg_sha = freeze_preregistration_v6_1(
            base_preregistration_path="configs/experiments/f618_preregistration.json",
            output_path=prereg_path,
            decision=decision,
            agent_config_fingerprint=agent_config_fingerprints[decision.admitted_candidate_id],
            shared_contract=shared,
        )
        report = ExperimentReadinessGate.evaluate(
            preregistration_path=prereg_path,
            require_live_connection=False,
        )
        readiness_payload = {
            "milestone": milestone,
            "readiness": report.readiness.value,
            "experiment_execution_allowed": False,
            "preregistration_path": str(prereg_path),
            "preregistration_fingerprint": prereg_sha,
            "readiness_fingerprint": report.readiness_fingerprint,
            "checks": {k: v.value for k, v in report.checks.items()},
            "reasons": report.reasons,
        }
        (out_root / "readiness_gate_report.json").write_text(
            json.dumps(readiness_payload, indent=2) + "\n",
            encoding="utf-8",
        )

    return {"decision": decision, "readiness": readiness_payload}
