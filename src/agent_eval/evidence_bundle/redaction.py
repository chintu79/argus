"""Centralized, deterministic redaction for portable evidence artifacts.

Redaction happens once, before artifact bytes are written. The log records where
and why a value changed; it never records the removed value.
"""

from __future__ import annotations

import ipaddress
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from agent_eval.security.redaction import SecretRedactor

from .schema import REDACTION_POLICY_VERSION

_HASH_SUFFIXES = (
    "_sha256",
    "_digest",
    "_fingerprint",
    "_hash",
)
_ENDPOINT_KEYS = frozenset({"endpoint", "endpoint_identity"})
_PRIVATE_HOST = "[REDACTED_PRIVATE_HOST]"


def _is_private_host(host: str) -> bool:
    normalized = host.strip("[]").lower()
    if normalized == "localhost" or normalized.endswith(
        (".localhost", ".local", ".internal", ".lan")
    ):
        return True
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def _redact_endpoint(value: str) -> tuple[str, str | None]:
    try:
        parts = urlsplit(value)
    except ValueError:
        return value, None
    if not parts.scheme or not parts.hostname:
        return value, None
    host = parts.hostname
    redacted_host = _is_private_host(host)
    has_userinfo = "@" in parts.netloc
    if not redacted_host and not has_userinfo:
        return value, None
    display_host = _PRIVATE_HOST if redacted_host else (
        f"[{host}]" if ":" in host else host
    )
    port = f":{parts.port}" if parts.port else ""
    reason = "PRIVATE_ENDPOINT" if redacted_host else "ENDPOINT_USERINFO"
    return (
        urlunsplit(
            (parts.scheme, f"{display_host}{port}", parts.path, parts.query, parts.fragment)
        ),
        reason,
    )


def _redact_text(value: str) -> str:
    return SecretRedactor._redact_static(value)


def _display_key(key: Any) -> str:
    text = str(key)
    lowered = text.lower()
    if any(name in lowered for name in SecretRedactor.SENSITIVE_KEY_NAMES):
        return "[REDACTED_KEY]"
    return _redact_text(text)


def _join(path: str, key: Any) -> str:
    return f"{path}.{_display_key(key)}"


class RedactionCollector:
    """Collect artifact- and record-scoped redaction receipts."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def redact(
        self, artifact: str, record_index: int, value: Any
    ) -> tuple[Any, list[str]]:
        local: list[dict[str, Any]] = []
        redacted = self._walk(value, "$", artifact, record_index, local)
        self.entries.extend(local)
        return redacted, [entry["path"] for entry in local]

    def _walk(
        self,
        value: Any,
        path: str,
        artifact: str,
        record_index: int,
        entries: list[dict[str, Any]],
    ) -> Any:
        if isinstance(value, str):
            redacted = _redact_text(value)
            if redacted != value:
                entries.append(
                    {
                        "artifact": artifact,
                        "record_index": record_index,
                        "path": path,
                        "reason": "SECRET_PATTERN",
                    }
                )
            return redacted
        if isinstance(value, dict):
            cleaned: dict[Any, Any] = {}
            for key, item in value.items():
                key_path = _join(path, key)
                lowered = str(key).lower()
                hash_like = lowered.endswith(_HASH_SUFFIXES)
                if (
                    any(name in lowered for name in SecretRedactor.SENSITIVE_KEY_NAMES)
                    and not hash_like
                ):
                    cleaned[key] = "[REDACTED]"
                    entries.append(
                        {
                            "artifact": artifact,
                            "record_index": record_index,
                            "path": key_path,
                            "reason": "SENSITIVE_KEY",
                        }
                    )
                    continue
                if lowered in _ENDPOINT_KEYS and isinstance(item, str):
                    endpoint, reason = _redact_endpoint(item)
                    if reason is not None:
                        entries.append(
                            {
                                "artifact": artifact,
                                "record_index": record_index,
                                "path": key_path,
                                "reason": reason,
                            }
                        )
                    cleaned[key] = self._walk(
                        endpoint, key_path, artifact, record_index, entries
                    )
                    continue
                cleaned[key] = self._walk(item, key_path, artifact, record_index, entries)
            return cleaned
        if isinstance(value, (list, tuple)):
            return [
                self._walk(item, f"{path}[{index}]", artifact, record_index, entries)
                for index, item in enumerate(value)
            ]
        return value

    def as_dict(self) -> dict[str, Any]:
        by_reason: dict[str, int] = {}
        for entry in self.entries:
            by_reason[entry["reason"]] = by_reason.get(entry["reason"], 0) + 1
        return {
            "schema_version": REDACTION_POLICY_VERSION,
            "policy": {
                "version": REDACTION_POLICY_VERSION,
                "secret_patterns": [
                    pattern.pattern for pattern, _replacement in SecretRedactor.PATTERNS
                ],
                "sensitive_key_names": sorted(SecretRedactor.SENSITIVE_KEY_NAMES),
                "hash_key_suffixes": list(_HASH_SUFFIXES),
                "private_endpoint_hosts": _PRIVATE_HOST,
            },
            "total_redactions": len(self.entries),
            "by_reason": by_reason,
            "entries": self.entries,
        }

    def entries_for(self, artifact: str, record_index: int) -> list[dict[str, Any]]:
        return [
            entry
            for entry in self.entries
            if entry["artifact"] == artifact and entry["record_index"] == record_index
        ]
