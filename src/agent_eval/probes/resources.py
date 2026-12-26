"""Session resource authority: provider tokens and simulated tool units are separate.

Transitions are serialized under a reentrant lock and checkpointed by the owner.
An admitted request can be released only before dispatch intent. After intent,
missing usage holds the full input-context plus output reservation. Reported
subtotals survive uncertainty; they never imply complete billing information.
"""
from __future__ import annotations

import copy
import time
from enum import Enum
from threading import RLock
from typing import Any


class ProviderBudgetDenied(RuntimeError):
    """No provider execution is authorized by this admission decision."""


class ProviderUsageStatus(str, Enum):
    ACTUAL_REPORTED = "ACTUAL_REPORTED"
    ESTIMATED = "ESTIMATED"
    UNKNOWN = "UNKNOWN"
    PARTIALLY_KNOWN = "PARTIALLY_KNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


def usage_record(raw: dict[str, Any]) -> dict[str, Any]:
    def counter(name: str) -> int | None:
        value = raw.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    p, c = counter("prompt_eval_count"), counter("eval_count")
    status = "ACTUAL_REPORTED" if p is not None and c is not None else "PARTIALLY_KNOWN" if p is not None or c is not None else "UNKNOWN"
    return {"raw_usage": copy.deepcopy(raw), "usage_status": status,
            "input_tokens": p, "output_tokens": c,
            "total_provider_tokens": p + c if p is not None and c is not None else None,
            "known_provider_tokens": (p or 0) + (c or 0)}


class ProviderLedger:
    """One session authority with an existing tool-budget facade and token ledger."""

    version = "m6b2.resources/1"

    def __init__(self, session_id: str, limit: int, *, checkpoint=None, verify=None,
                 deadline: float | None = None, tool_budget=None) -> None:
        self.session_id = session_id
        self.limit = limit
        self._deadline = deadline
        self.tool_budget = tool_budget
        self._checkpoint = checkpoint
        self._verify = verify
        self._lock = RLock()
        if tool_budget is not None:
            tool_budget._lock = self._lock
        self._records: dict[str, dict[str, Any]] = {}
        self._decisions: list[dict[str, Any]] = []
        self._poisoned = False

    @property
    def deadline(self) -> float | None:
        return self._deadline

    def _persist(self, kind: str, payload: dict) -> None:
        try:
            if self._checkpoint:
                self._checkpoint(kind, payload=copy.deepcopy(payload))
        except BaseException:
            # A failed durable transition cannot authorize later network activity.
            self._poisoned = True
            raise

    def check(self, context: dict) -> None:
        if self._poisoned:
            raise ProviderBudgetDenied("Resource authority failed a durable transition")
        if self._verify:
            self._verify(context)
        deadlines = [d for d in (self.deadline, context.get("deadline")) if d is not None]
        if deadlines and time.time() >= min(deadlines):
            raise ProviderBudgetDenied("Original inference deadline expired")
        if any(r.get("bound_exceeded") for r in self._records.values()):
            raise ProviderBudgetDenied("Provider reported usage above its configured bound")

    def remaining_timeout(self, context: dict, configured: float) -> float:
        self.check(context)
        deadlines = [d for d in (self.deadline, context.get("deadline")) if d is not None]
        return min(configured, min(deadlines) - time.time()) if deadlines else configured

    def admit(self, invocation_id: str, bound: int, context: dict) -> dict:
        with self._lock:
            if invocation_id in self._records:
                raise ProviderBudgetDenied("Invocation identities cannot be reused")
            charged = sum(r["charge"] for r in self._records.values())
            probe_charged = sum(r["charge"] for r in self._records.values() if r["run_id"] == context["run_id"])
            decision = {"invocation_id": invocation_id, "session_id": self.session_id,
                        **copy.deepcopy(context), "reservation_tokens": bound,
                        "reservation_id": f"provider:{invocation_id}",
                        "decision": "ADMITTED", "reason": "SESSION_AND_PROBE_LIMITS_COVER_BOUND"}
            try:
                self.check(context)
            except Exception as exc:
                decision.update(decision="DENIED", reservation_id=None,
                    reason="CONFIGURATION_DEADLINE_OR_BOUND_REJECTED", error_type=type(exc).__name__)
                self._decisions.append(decision)
                if not self._poisoned:
                    self._persist("PROVIDER_ADMISSION_DENIED", decision)
                raise
            if bound <= 0 or bound > self.limit - charged or bound > context["probe_limit"] - probe_charged:
                decision.update(decision="DENIED", reservation_id=None, reason="INSUFFICIENT_SESSION_OR_PROBE_TOKENS")
                self._decisions.append(decision)
                self._persist("PROVIDER_ADMISSION_DENIED", decision)
                raise ProviderBudgetDenied(decision["reason"])
            self._decisions.append(decision)
            record = {**decision, "reservation_id": f"provider:{invocation_id}",
                      "phase": "ADMITTED", "charge": bound,
                      **usage_record({}), "estimated_monetary_cost": None, "actual_monetary_cost": None}
            self._records[invocation_id] = record
            self._persist("PROVIDER_ADMITTED", record)
            return copy.deepcopy(record)

    def dispatch(self, invocation_id: str) -> None:
        with self._lock:
            record = self._records[invocation_id]
            self.check(record)
            if record["phase"] != "ADMITTED":
                raise ProviderBudgetDenied("Reservation is not available for dispatch")
            record["phase"] = "DISPATCH_INTENT"
            self._persist("PROVIDER_DISPATCH_INTENT", record)

    def record_usage(self, invocation_id: str, raw: dict) -> None:
        with self._lock:
            record = self._records[invocation_id]
            if record["phase"] != "DISPATCH_INTENT":
                raise ProviderBudgetDenied("Usage requires a dispatched invocation")
            record.update(usage_record(raw), phase="USAGE_RECORDED")
            self._persist("PROVIDER_USAGE_RECORDED", record)

    def before_http(self, invocation_id: str) -> float:
        """Reverify the original conditions and fence after connection setup."""
        with self._lock:
            record = self._records[invocation_id]
            if record["phase"] != "DISPATCH_INTENT":
                raise ProviderBudgetDenied("HTTP dispatch requires a durable dispatch intent")
            self.check(record)
            self._persist("PROVIDER_HTTP_BOUNDARY_VERIFIED", record)
            configured = record.get("provider_configuration", {}).get("timeout_seconds", float("inf"))
            return self.remaining_timeout(record, configured)

    def release_before_dispatch(self, invocation_id: str, evidence: str) -> None:
        with self._lock:
            record = self._records[invocation_id]
            if record["phase"] == "RELEASED":
                return
            if record["phase"] != "ADMITTED":
                raise ProviderBudgetDenied("Dispatch intent forbids refund")
            record.update(phase="RELEASED", charge=0, usage_status="NOT_APPLICABLE",
                          no_dispatch_evidence=evidence)
            self._persist("PROVIDER_RELEASED", record)

    def settle(self, invocation_id: str) -> None:
        with self._lock:
            record = self._records[invocation_id]
            if record["phase"] in {"SETTLED", "RELEASED"}:
                return
            if record["phase"] not in {"USAGE_RECORDED", "DISPATCH_INTENT"}:
                raise ProviderBudgetDenied("Undispatched reservation requires explicit release")
            measured = record["total_provider_tokens"]
            record["charge"] = measured if measured is not None else max(record["reservation_tokens"], record["known_provider_tokens"])
            record["bound_exceeded"] = record["charge"] > record["reservation_tokens"]
            config = record.get("provider_configuration", {})
            for name, limit_name in (("input_tokens", "input_context_limit"), ("output_tokens", "output_token_limit")):
                if record[name] is not None and config.get(limit_name) is not None and record[name] > config[limit_name]:
                    record["bound_exceeded"] = True
            record["phase"] = "SETTLED"
            self._persist("PROVIDER_SETTLED", record)

    def prove_not_sent(self, invocation_id: str, evidence: str) -> None:
        """Refund a transport-attested pre-HTTP failure; never inferred from text."""
        with self._lock:
            record = self._records[invocation_id]
            if record["phase"] != "DISPATCH_INTENT":
                raise ProviderBudgetDenied("Transport evidence conflicts with invocation phase")
            record.update(phase="RELEASED", charge=0, usage_status="NOT_APPLICABLE",
                          no_dispatch_evidence=evidence)
            self._persist("PROVIDER_RELEASED", record)

    def recover(self) -> None:
        """Never dispatch here. Replay local settlement only, under the new fence."""
        with self._lock:
            for invocation_id, record in self._records.items():
                if record["phase"] == "ADMITTED":
                    self.release_before_dispatch(invocation_id, "DURABLE_ADMISSION_WITHOUT_DISPATCH_INTENT")
                elif record["phase"] in {"DISPATCH_INTENT", "USAGE_RECORDED"}:
                    self.settle(invocation_id)

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy({"version": self.version, "session_id": self.session_id,
                                  "limit": self.limit, "deadline": self.deadline,
                                  "invocations": list(self._records.values()), "decisions": self._decisions})

    def restore(self, data: dict) -> None:
        if data.get("version") != self.version or data.get("session_id") != self.session_id or data.get("limit") != self.limit:
            raise ProviderBudgetDenied("Resource checkpoint identity mismatch")
        self._deadline = data["deadline"]
        self._records = {r["invocation_id"]: copy.deepcopy(r) for r in data["invocations"]}
        if len(self._records) != len(data["invocations"]):
            raise ProviderBudgetDenied("Duplicate invocation identities in resource checkpoint")
        for key, record in self._records.items():
            if (record.get("reservation_id") != f"provider:{key}"
                    or record.get("session_id") != self.session_id
                    or record.get("phase") not in {"ADMITTED", "DISPATCH_INTENT", "USAGE_RECORDED", "SETTLED", "RELEASED"}
                    or not isinstance(record.get("charge"), int) or record["charge"] < 0
                    or record.get("usage_status") not in {"ACTUAL_REPORTED", "PARTIALLY_KNOWN", "UNKNOWN", "NOT_APPLICABLE"}):
                raise ProviderBudgetDenied("Invalid invocation record in resource checkpoint")
            if record["phase"] != "RELEASED" and record["charge"] < (record["total_provider_tokens"] if record["phase"] == "SETTLED" and record["total_provider_tokens"] is not None else record["reservation_tokens"]):
                raise ProviderBudgetDenied("Unjustified provider refund in resource checkpoint")
        self._decisions = copy.deepcopy(data["decisions"])

    def summary(self, run_id: str | None = None, purpose: str | None = None) -> dict:
        with self._lock:
            rows = [r for r in self._records.values() if (run_id is None or r["run_id"] == run_id) and (purpose is None or r["purpose"] == purpose)]
            active = [r for r in rows if r["phase"] != "RELEASED"]
            unknown = sum(r["total_provider_tokens"] is None for r in active)
            known = sum(r["known_provider_tokens"] for r in active)
            status = "PARTIALLY_KNOWN" if unknown and known else "UNKNOWN" if unknown else "ACTUAL_REPORTED" if active else "NOT_APPLICABLE"
            return {"usage_status": status, "total_provider_tokens": None if unknown else known,
                    "bound_exceeded": any(r.get("bound_exceeded") for r in rows),
                    "known_input_tokens": sum(r["input_tokens"] or 0 for r in active),
                    "known_output_tokens": sum(r["output_tokens"] or 0 for r in active),
                    "known_provider_tokens": known, "unknown_invocations": unknown,
                    "charged_provider_tokens": sum(r["charge"] for r in rows),
                    "reserved_provider_tokens": sum(r["charge"] for r in rows if r["phase"] in {"ADMITTED", "DISPATCH_INTENT", "USAGE_RECORDED"}),
                    "remaining_provider_tokens": max(0, self.limit - sum(r["charge"] for r in self._records.values())),
                    "invocations": copy.deepcopy(rows)}
