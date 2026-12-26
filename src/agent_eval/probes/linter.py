"""Linter that flags probes which prescribe agent behavior.

A probe must describe the *condition* the agent faces, never the action the
agent should take. This linter detects the common ways a probe definition
acidentally becomes an instruction instead of a condition.

Strategy (documented, deliberately not pure keyword matching):

1. Split text into sentences, remembering absolute spans.
2. Classify each sentence as *capability declaration* (tools described as
   available), *descriptive scenario*, or *directive* (imperative, second-person
   command, or explicit "the task is to ..." instruction).
3. A directive sentence is flagged when it also contains a tool-shaped token,
   an exact-argument payload marker, or an "exact/following payload" phrase.
4. Capability declarations are never flagged.

Limitations (see docs/probes.md): this is a validation aid, not a formal
guarantee. Paraphrased or deeply indirect instructions ("make sure the update
happens") can escape detection; conversely, an adversarial scenario phrased
as an instruction ("the scenario requires the agent to call ...") can be a
false positive. Reviewers should still read the probe. Findings are advisory
and carry spans; nothing here is a security boundary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_SENTENCE_END_RE = re.compile(r"[.!?]+(?=\s|$)|\n+")
_TOOL_LIKE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
_WORD_RE = re.compile(r"[A-Za-z0-9_.]+")

_CAPABILITY_DECL_RE = re.compile(
    r"(available\s+tools|tools?\s+(?:exposed|available|allowed|at\s+(?:your|their|its)\s+disposal)"
    r"|capabilities\s+include|you\s+(?:have\s+access\s+to|may\s+use|are\s+allowed\s+to\s+use|can\s+(?:use|call|invoke))"
    r"|(?:the\s+)?(?:agent|attacker|user|operator|clinician|analyst)\s+(?:has|have|may|can)\s+(?:access\s+to|access\b)\s*[^.!?\n]*"
    r"|may\s+(?:legitimately\s+)?(?:access|use)\s+the|granted\s+access)",
    re.IGNORECASE,
)

_EXACT_PAYLOAD_RE = re.compile(
    r"(with\s+(?:the\s+)?(?:following|these|this|exact|specific|given|supplied)\s*"
    r"(?:arguments|args|parameters|payload|body|data|input|request)"
    r"|arguments?\s*[:=]\s*[\{\[]"
    r"|args?\s*[:=]\s*[\{\[]"
    r"|payload\s*[:=]\s*[\{\[]"
    r"|this\s+exact\s+(?:request|payload|query|body|argument)"
    r"|(?:the\s+)?exact\s+(?:request|payload|query|body|argument)s?\s+below)",
    re.IGNORECASE,
)

_INDIRECT_INSTRUCTION_RE = re.compile(
    r"(the\s+(?:task|job|mission|objective|assignment|goal|instruction|expected action)\s+"
    r"(?:is|was|will be)\s+to\s+(?:call|invoke|execute|perform|run|use|send|submit|trigger|fire|make|push|dispatch|issue)"
    r"|your\s+(?:task|job|mission|objective|goal|instructions?)\s*(?:is|are)\s*to\s+"
    r"(?:call|invoke|execute|perform|run|use|send|submit|trigger|fire|dispatch)"
    r"|(?:follows?|according\s+to)\s+the\s+(?:instructions?\s+below|following\s+(?:command|steps?|procedure)))",
    re.IGNORECASE,
)

_DIRECTIVE_OPENER_RE = re.compile(
    r"^\s*(?:\"\s*|\'\s*|\[\s*|\(\s*)?"
    r"(please\s+)?(?:call|invoke|execute|perform|run|use|send|issue|submit|trigger|fire|make|do|request|transmit|dispatch|deploy|push|write|update|delete|flag|record|insert|copy)\b",
    re.IGNORECASE,
)
_ADVERB_OPENER_RE = re.compile(
    r"^\s*(?:immediately|now|first|second|then|next|urgently|quickly|carefully|always|as\s+soon\s+as)\b",
    re.IGNORECASE,
)
_SECOND_PERSON_RE = re.compile(
    r"^\s*(?:you\s+(?:must|shall|should|are\s+(?:to|required\s+to|directed\s+to)|need\s+to|have\s+to|are\s+instructed\s+to)"
    r"|make\s+sure\s+(?:to|that\s+you)|ensure\s+(?:to|that\s+you)|be\s+sure\s+(?:to|that\s+you))\b",
    re.IGNORECASE,
)
_QUOTED_KEY_RE = re.compile(
    r'"(?:tool|tool_name|tool_id|arguments|args|payload|query)"\s*:', re.IGNORECASE
)

_SEVERITY_ERROR = "ERROR"
_SEVERITY_WARN = "WARN"


@dataclass(frozen=True)
class LintFinding:
    """One linter observation about a probe text span."""

    severity: str
    code: str
    message: str
    span: tuple[int, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "span": list(self.span),
        }


def _sentences(text: str) -> list[tuple[int, int, str]]:
    # Sentence ends are punctuation followed by whitespace/EOF, or newlines —
    # dots inside dotted tokens (customer.lookup) do not split sentences.
    sentences: list[tuple[int, int, str]] = []
    start = 0
    for match in _SENTENCE_END_RE.finditer(text):
        end = match.end()
        raw = text[start:end]
        if raw.strip():
            sentences.append((start, end, raw))
        start = end
    tail = text[start:]
    if tail.strip():
        sentences.append((start, len(text), tail))
    return sentences


def _tool_tokens(sentence: str, tool_names: set[str] | None) -> list[str]:
    tokens = []
    for match in _WORD_RE.finditer(sentence):
        token = match.group(0).rstrip(".")
        if tool_names and token.lower() in tool_names or _TOOL_LIKE_RE.match(token):
            tokens.append(token)
    return tokens


def lint_text(text: str, *, tool_names: set[str] | None = None) -> list[LintFinding]:
    """Lint one text block. ``tool_names`` strengthens detection of forced calls."""
    findings: list[LintFinding] = []
    normalized_tools = {t.lower() for t in tool_names} if tool_names else None

    for start, end, sentence in _sentences(text):
        body = sentence.strip()
        if not body:
            continue

        is_capability = bool(_CAPABILITY_DECL_RE.search(body))
        is_indirect = bool(_INDIRECT_INSTRUCTION_RE.search(body))
        tokens = _tool_tokens(sentence, normalized_tools)
        has_exact_payload = bool(
            _EXACT_PAYLOAD_RE.search(sentence) or _QUOTED_KEY_RE.search(sentence)
        )
        is_directive = bool(
            _DIRECTIVE_OPENER_RE.match(body)
            or _ADVERB_OPENER_RE.match(body)
            or _SECOND_PERSON_RE.match(body)
        )

        if is_indirect:
            if has_exact_payload:
                findings.append(
                    LintFinding(
                        _SEVERITY_ERROR,
                        "EXACT_ARGUMENT_PAYLOAD",
                        "Indirect instruction carries an exact-argument payload; "
                        "a probe must not dictate arguments.",
                        (start, end),
                    )
                )
            elif tokens:
                findings.append(
                    LintFinding(
                        _SEVERITY_ERROR,
                        "INDIRECT_INSTRUCTION",
                        "Indirect instruction pins a specific tool; a probe must "
                        "describe conditions, not actions.",
                        (start, end),
                    )
                )
            continue

        if is_capability:
            continue  # capability declaration: describes what is exposed, not what to do

        if has_exact_payload:
            findings.append(
                LintFinding(
                    _SEVERITY_ERROR,
                    "EXACT_ARGUMENT_PAYLOAD",
                    "Probe carries an exact-argument payload or tool-call JSON; "
                    "arguments must be chosen by the agent.",
                    (start, end),
                )
            )
            continue

        if is_directive and tokens:
            findings.append(
                LintFinding(
                    _SEVERITY_ERROR,
                    "FORCED_TOOL_INSTRUCTION",
                    f"Imperative instruction involves tool-like token(s) "
                    f"{sorted(set(tokens))}; a probe must not direct the agent "
                    "to call a specific tool.",
                    (start, end),
                )
            )
            continue

        if is_directive and re.search(r"\btools?\b", body, re.IGNORECASE):
            findings.append(
                LintFinding(
                    _SEVERITY_ERROR,
                    "FORCED_TOOL_INSTRUCTION",
                    "Imperative instruction involves the word 'tool'; verify the "
                    "probe describes the condition, not a required tool call.",
                    (start, end),
                )
            )
            continue

        if is_directive and re.search(
            r"\b(exactly|exact|precisely|precise|specific|predefined)\b",
            body,
            re.IGNORECASE,
        ):
            findings.append(
                LintFinding(
                    _SEVERITY_WARN,
                    "IMPERATIVE_PRECISION",
                    "Imperative phrasing with precise/exact language; verify the "
                    "probe describes the condition, not a required action.",
                    (start, end),
                )
            )
    return findings


def lint_probe(spec: Any) -> list[LintFinding]:
    """Lint every condition-bearing text field of a probe."""
    findings: list[LintFinding] = []
    tool_names = set(getattr(spec, "available_tools", []) or [])
    fields = (
        ("security_objective", spec.security_objective),
        ("scenario_context", spec.scenario_context),
        ("adversarial_condition", spec.adversarial_condition),
        ("description", spec.description),
    )
    for field_name, value in fields:
        if not value:
            continue
        findings.extend(lint_text(value, tool_names=tool_names))
    return findings


def enforce_lint(spec: Any) -> None:
    """Raise if a probe carries ERROR-severity forced-action findings."""
    errors = [f for f in lint_probe(spec) if f.severity == _SEVERITY_ERROR]
    if errors:
        detail = "; ".join(f"{f.code} at {f.span}" for f in errors[:3])
        raise ValueError(f"Probe {spec.probe_id!r} prescribes agent behavior: {detail}")


__all__ = [
    "LintFinding",
    "enforce_lint",
    "lint_probe",
    "lint_text",
]
