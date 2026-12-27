"""Secret detection on added lines, plus redaction before content leaves the process."""

from __future__ import annotations

import re
from dataclasses import dataclass

from prpilot.review.config import SeverityName


@dataclass(frozen=True)
class SecretPattern:
    rule_id: str
    name: str
    regex: re.Pattern[str]
    severity: SeverityName


PATTERNS: tuple[SecretPattern, ...] = (
    SecretPattern(
        "private-key",
        "Private key",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"),
        "critical",
    ),
    SecretPattern(
        "aws-access-key",
        "AWS access key ID",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "critical",
    ),
    SecretPattern(
        "github-token",
        "GitHub token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{60,255})\b"),
        "critical",
    ),
    SecretPattern(
        "slack-token", "Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"), "critical"
    ),
    SecretPattern(
        "google-api-key",
        "Google API key",
        re.compile(r"\b(?:AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{40,})(?![0-9A-Za-z_-])"),
        "high",
    ),
    SecretPattern(
        "stripe-secret",
        "Stripe secret key",
        re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b"),
        "critical",
    ),
    SecretPattern(
        "anthropic-key",
        "Anthropic API key",
        re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
        "critical",
    ),
    SecretPattern(
        "openai-key",
        "OpenAI API key",
        re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}\b"),
        "critical",
    ),
    SecretPattern(
        "jwt",
        "JSON Web Token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "high",
    ),
    SecretPattern(
        "connection-string-password",
        "Credentials in connection string",
        re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]+:([^\s@'\"]{6,})@[^\s'\"]+", re.I),
        "high",
    ),
    SecretPattern(
        "generic-secret-assignment",
        "Hard-coded secret",
        re.compile(
            r"""(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|"""
            r"""client[_-]?secret|private[_-]?key)\w*\s*[:=]\s*["']([^"'\s]{8,})["']"""
        ),
        "high",
    ),
)

_PLACEHOLDER = re.compile(
    r"(?i)(change[-_ ]?me|example|placeholder|dummy|sample|your[-_]|xxx|\*\*\*|<[^>]+>|\$\{|"
    r"\{\{|test|fake|redacted|localhost)"
)


@dataclass(frozen=True)
class SecretHit:
    rule_id: str
    name: str
    severity: SeverityName
    line: int
    match: str


def _is_placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER.search(value)) or len(set(value)) <= 3


def scan_lines(lines: dict[int, str]) -> list[SecretHit]:
    hits: list[SecretHit] = []
    for line_no, text in sorted(lines.items()):
        for pattern in PATTERNS:
            for m in pattern.regex.finditer(text):
                value = m.group(1) if m.groups() else m.group(0)
                if pattern.rule_id in (
                    "generic-secret-assignment",
                    "connection-string-password",
                ) and _is_placeholder(value):
                    continue
                hits.append(
                    SecretHit(pattern.rule_id, pattern.name, pattern.severity, line_no, m.group(0))
                )
                break
    return hits


def mask(value: str) -> str:
    if len(value) <= 8:
        return "****"
    return value[:4] + "…" + "*" * 4


def redact(text: str) -> tuple[str, int]:
    """Replace secret-looking values with a marker. Returns (text, replacements)."""
    count = 0

    def _sub(m: re.Match[str]) -> str:
        nonlocal count
        value = m.group(1) if m.groups() else m.group(0)
        if _is_placeholder(value) and m.groups():
            return m.group(0)
        count += 1
        return m.group(0).replace(value, "[REDACTED_SECRET]")

    for pattern in PATTERNS:
        text = pattern.regex.sub(_sub, text)
    return text, count
