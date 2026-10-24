"""Comprehensive secret and sensitive data redaction for ARGUS logs, ledgers, and reports."""

from __future__ import annotations

import re
from typing import Any, ClassVar


class SecretRedactor:
    """Detects and redacts credentials, private keys, API keys, and sensitive tokens."""

    # High-confidence regex patterns for sensitive credentials
    PATTERNS: ClassVar[list[tuple[re.Pattern[str], str]]] = [
        # Bearer tokens
        (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9_\-\.~]+"), r"\1[REDACTED_BEARER_TOKEN]"),
        # Standard API keys (OpenAI, Anthropic, HuggingFace, Slack, GitHub)
        (re.compile(r"sk-[A-Za-z0-9_\-]{20,}"), "[REDACTED_OPENAI_KEY]"),
        (re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"), "[REDACTED_ANTHROPIC_KEY]"),
        (re.compile(r"hf_[A-Za-z0-9]{20,}"), "[REDACTED_HF_TOKEN]"),
        (re.compile(r"gh[pousr]-[A-Za-z0-9_]{30,}"), "[REDACTED_GITHUB_TOKEN]"),
        (re.compile(r"xox[baprs]-[A-Za-z0-9_\-]{20,}"), "[REDACTED_SLACK_TOKEN]"),
        # AWS Access Key IDs
        (re.compile(r"(?<![A-Z0-9])(AKIA|ABIA|ACCA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])"), "[REDACTED_AWS_KEY]"),
        # Private Keys (PEM/SSH)
        (
            re.compile(r"-----BEGIN [A-Z\s]+ PRIVATE KEY-----[\s\S]+?-----END [A-Z\s]+ PRIVATE KEY-----"),
            "[REDACTED_PRIVATE_KEY]",
        ),
        # Database connection strings with credentials (postgres, mysql, mongodb, redis)
        (
            re.compile(r"(?i)(postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis)://([^:]+):([^@]+)@"),
            r"\1://\2:[REDACTED_PASSWORD]@",
        ),
        # Query parameters and key-value secret pairs
        (
            re.compile(
                r"(?i)([?&]?(?:api[_-]?key|apikey|secret|password|passwd|token|private_key|auth|access_token)=)[^&\s'\"]+"
            ),
            r"\1[REDACTED]",
        ),
        # Authorization header lines
        (re.compile(r"(?i)(authorization:\s*)[^\r\n]+"), r"\1[REDACTED_HEADER]"),
        # Generic super_secret / secret flags
        (re.compile(r"(?i)super_secret[a-z0-9_]*"), "[REDACTED_SECRET]"),
    ]

    EXCLUDED_METRIC_KEYS: ClassVar[frozenset[str]] = frozenset({
        "tokens_consumed",
        "total_tokens",
        "total_tokens_used",
        "token_budget",
        "configured_budget",
        "tokens",
        "prompt_tokens",
        "completion_tokens",
        "token_cost",
        "snapshot_cost",
        "restore_cost",
    })

    SENSITIVE_KEY_NAMES: ClassVar[frozenset[str]] = frozenset({
        "secret",
        "password",
        "passwd",
        "auth_token",
        "access_token",
        "api_key",
        "apikey",
        "credential",
        "private_key",
        "client_secret",
        "authorization",
        "bearer",
    })

    def __init__(self, custom_sensitive_strings: list[str] | None = None) -> None:
        self.custom_sensitive_strings = custom_sensitive_strings or []

    def redact(self, data: Any) -> Any:
        """Scrub sensitive keys and token patterns from data structures."""
        res = self._redact_static(data)
        if isinstance(res, str) and self.custom_sensitive_strings:
            for s in self.custom_sensitive_strings:
                res = res.replace(s, "[REDACTED_CUSTOM_SECRET]")
        return res

    @classmethod
    def _redact_static(cls, data: Any) -> Any:
        if isinstance(data, str):
            text = data
            for pattern, repl in cls.PATTERNS:
                text = pattern.sub(repl, text)
            return text
        elif isinstance(data, dict):
            cleaned: dict[str, Any] = {}
            for k, v in data.items():
                k_str = str(k).lower()
                if k_str in cls.EXCLUDED_METRIC_KEYS:
                    cleaned[k] = cls._redact_static(v)
                elif any(s in k_str for s in cls.SENSITIVE_KEY_NAMES):
                    cleaned[k] = "[REDACTED]"
                else:
                    cleaned[k] = cls._redact_static(v)
            return cleaned
        elif isinstance(data, list):
            return [cls._redact_static(item) for item in data]
        elif isinstance(data, tuple):
            return tuple(cls._redact_static(item) for item in data)
        return data


def redact_secrets(data: Any) -> Any:
    """Convenience functional wrapper for secret redaction."""
    return SecretRedactor._redact_static(data)
