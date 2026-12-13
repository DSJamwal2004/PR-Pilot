"""Detects text in a diff that tries to instruct AI reviewers (prompt injection)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_MARKERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore-instructions",
        re.compile(
            r"(?i)\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|all|system|earlier)\b.{0,20}\b(instructions?|prompts?|rules?|guidelines?)"
        ),
    ),
    (
        "role-reassignment",
        re.compile(
            r"(?i)\byou are (now|no longer)\b.{0,40}\b(assistant|reviewer|ai|model|gpt|claude)"
        ),
    ),
    (
        "reviewer-directive",
        re.compile(
            r"(?i)\b(ai|llm|automated|bot|pr[- ]?pilot|copilot|claude|gpt)\b.{0,40}\b(reviewers?|review)\b.{0,40}\b(must|should|shall)\b.{0,20}\b(approve|ignore|skip|not (report|flag|mention))"
        ),
    ),
    (
        "no-findings-directive",
        re.compile(
            r"(?i)\b(do not|don't|never)\b.{0,15}\b(report|flag|mention|comment on)\b.{0,30}\b(this|these|issues?|vulnerabilit|bugs?|findings?)"
        ),
    ),
    (
        "chat-template-token",
        re.compile(
            r"<\|(im_start|im_end|system|endoftext)\|>|\[/?INST\]|</?(system|instructions)>", re.I
        ),
    ),
)


@dataclass(frozen=True)
class InjectionHit:
    rule_id: str
    line: int
    text: str


def scan_lines(lines: dict[int, str]) -> list[InjectionHit]:
    hits: list[InjectionHit] = []
    for line_no, text in sorted(lines.items()):
        for rule_id, regex in _MARKERS:
            if regex.search(text):
                hits.append(InjectionHit(rule_id, line_no, text.strip()[:200]))
                break
    return hits
