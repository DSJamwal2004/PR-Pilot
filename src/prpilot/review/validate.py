"""Deterministic validation of model-proposed findings.

A finding survives only if it refers to a file in the review, to lines that exist, and its
quoted evidence can be found in the file. It is then re-anchored to a line GitHub accepts
for inline comments, severity is calibrated, and duplicates are merged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from prpilot.review.config import SEVERITY_RANK, ReviewSettings, Severity, SeverityName
from prpilot.review.diff import LineKind
from prpilot.review.models import (
    Finding,
    FindingSource,
    LLMFinding,
    ReviewFile,
    Verification,
)

_WS = re.compile(r"\s+")
_ELLIPSIS = re.compile(r"^(\.\.\.|…|# \.\.\.|// \.\.\.)$")
ALWAYS_KEEP_CATEGORIES = {"security", "guideline"}


@dataclass
class Rejection:
    path: str
    title: str
    reason: str


@dataclass
class ValidationReport:
    accepted: list[Finding] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip()


def _normalize_path(path: str) -> str:
    path = path.strip().strip("`").replace("\\", "/")
    for prefix in ("./", "a/", "b/"):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    return path


def locate_evidence(evidence: str, lines: list[str], claimed_start: int) -> tuple[int, int] | None:
    """Find evidence lines in ``lines`` (1-indexed); return (start, end) nearest the claim."""
    ev_lines = [
        _norm(line)
        for line in evidence.splitlines()
        if _norm(line) and not _ELLIPSIS.match(_norm(line))
    ]
    # Strip diff markers / line-number prefixes the model may have copied.
    cleaned: list[str] = []
    for ev in ev_lines:
        ev = re.sub(r"^\d+\s+[+\- ]?", "", ev) if re.match(r"^\d+\s", ev) else ev
        if ev[:1] in "+-" and len(ev) > 1 and ev[1] == " ":
            ev = ev[2:]
        cleaned.append(_norm(ev))
    ev_lines = [e for e in cleaned if e]
    if not ev_lines:
        return None
    normalized = [_norm(line) for line in lines]

    first = ev_lines[0]
    candidates = [i for i, text in enumerate(normalized, 1) if first and first in text]
    if not candidates and len(first) > 30:
        candidates = [i for i, text in enumerate(normalized, 1) if text and text in first]
    best: tuple[int, int] | None = None
    best_score = -1.0
    for start in candidates:
        matched = 0
        cursor = start
        for ev in ev_lines:
            window = normalized[cursor - 1 : cursor + 3]
            hit = next(
                (j for j, text in enumerate(window) if ev in text or (text and text in ev)), None
            )
            if hit is not None:
                matched += 1
                cursor += hit + 1
        ratio = matched / len(ev_lines)
        score = ratio - abs(start - claimed_start) / 10_000
        if ratio >= 0.6 and score > best_score:
            best_score = score
            best = (start, max(start, cursor - 1))
    return best


def anchor_for(start: int, end: int, commentable: set[int], max_distance: int = 3) -> int | None:
    for line in range(end, start - 1, -1):
        if line in commentable:
            return line
    for distance in range(1, max_distance + 1):
        for line in (end + distance, start - distance):
            if line in commentable:
                return line
    return None


def _cap(severity: SeverityName, cap: SeverityName) -> SeverityName:
    if SEVERITY_RANK[Severity(severity)] > SEVERITY_RANK[Severity(cap)]:
        return cap
    return severity


def validate_llm_findings(
    proposed: list[LLMFinding],
    files: dict[str, ReviewFile],
    settings: ReviewSettings,
) -> ValidationReport:
    report = ValidationReport()
    for raw in proposed:
        path = _normalize_path(raw.path)
        rf = files.get(path)
        if rf is None:
            report.rejected.append(
                Rejection(raw.path, raw.title, "file is not part of this review")
            )
            continue
        if rf.head_content is None:
            report.rejected.append(
                Rejection(path, raw.title, "file has no reviewable head content")
            )
            continue
        lines = rf.head_content.splitlines()
        start, end = sorted((raw.start_line, raw.end_line))
        notes: list[str] = []

        located = locate_evidence(raw.evidence, lines, start)
        if located is None:
            # Evidence may legitimately quote a removed line (e.g. a deleted check).
            removed = [
                ln.text for h in rf.diff.hunks for ln in h.lines if ln.kind is LineKind.REMOVED
            ]
            if locate_evidence(raw.evidence, removed, 1) is not None and 1 <= start <= len(lines):
                notes.append("evidence quotes removed code")
            else:
                report.rejected.append(
                    Rejection(path, raw.title, "quoted evidence not found in the file")
                )
                continue
        else:
            if located[0] != start:
                notes.append(
                    f"line numbers corrected from {start}-{end} to {located[0]}-{located[1]}"
                )
            span = max(0, min(end - start, 40))
            start = located[0]
            end = max(located[1], min(start + span, len(lines)))

        if start < 1 or end > len(lines):
            report.rejected.append(Rejection(path, raw.title, "line range outside the file"))
            continue

        added = set(rf.diff.added_lines)
        in_hunks = set(rf.diff.commentable_lines)
        touches_added = any(line in added for line in range(start, end + 1))
        touches_hunk = any(line in in_hunks for line in range(start, end + 1))
        introduced = raw.introduced_by_change and touches_hunk
        if not touches_hunk and raw.introduced_by_change:
            notes.append("finding is outside the changed hunks")

        severity: SeverityName = raw.severity
        category = raw.category
        if raw.is_style_preference or category == "style":
            severity = _cap(severity, "low")
        if category == "documentation":
            severity = _cap(severity, "low")
        if not touches_hunk:
            # Pre-existing code: keep only substantial issues, as non-inline observations.
            if SEVERITY_RANK[Severity(severity)] < SEVERITY_RANK[Severity.HIGH]:
                report.rejected.append(
                    Rejection(path, raw.title, "pre-existing issue outside the change")
                )
                continue
        confidence = min(max(raw.confidence, 0.0), 1.0)
        if confidence < settings.min_confidence and category not in ALWAYS_KEEP_CATEGORIES:
            report.rejected.append(
                Rejection(path, raw.title, f"confidence {confidence:.2f} below threshold")
            )
            continue
        # Correctness bugs and security issues are always in scope; other categories
        # must be among the configured focus areas.
        if category not in settings.focus and category not in (
            ALWAYS_KEEP_CATEGORIES | {"bug", "style", "documentation"}
        ):
            report.rejected.append(
                Rejection(path, raw.title, f"category '{category}' not in focus")
            )
            continue

        finding = Finding(
            source=FindingSource.LLM,
            category=category,
            severity=severity,
            confidence=confidence,
            path=path,
            start_line=start,
            end_line=end,
            title=raw.title.strip()[:200],
            description=raw.description.strip(),
            impact=raw.impact.strip(),
            suggestion=raw.suggestion.strip(),
            suggested_code=raw.suggested_code.rstrip() if touches_added else "",
            evidence=raw.evidence.strip()[:2000],
            introduced_by_change=introduced,
            is_style=raw.is_style_preference,
            validation_notes=notes,
        )
        finding.anchor_line = anchor_for(start, end, rf.commentable) if touches_hunk else None
        report.accepted.append(finding)
    return report


_VERIFICATION_RANK = {
    Verification.CONFIRMED: 2,
    Verification.PLAUSIBLE: 1,
    Verification.UNVERIFIED: 0,
}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]{3,}", text.lower())}


def _similar(a: Finding, b: Finding) -> bool:
    if a.path != b.path:
        return False
    if a.start_line > b.end_line + 2 or b.start_line > a.end_line + 2:
        return False
    if a.rule_id and a.rule_id == b.rule_id:
        return True
    # Different tools flagging the same category on the same lines describe one problem
    # (e.g. secret scanner + ruff S105, or the model + ruff S608).
    if a.source != b.source and a.category == b.category:
        return True
    # Two static rules firing on the same lines in the same category are one problem
    # (e.g. ruff S110 try/except/pass and BLE001 blind except on one handler).
    if a.source is b.source and a.source is not FindingSource.LLM and a.category == b.category:
        return True
    ta, tb = (
        _tokens(a.title + " " + a.description[:200]),
        _tokens(b.title + " " + b.description[:200]),
    )
    jaccard = len(ta & tb) / max(1, len(ta | tb))
    return jaccard >= 0.35 or (a.category == b.category and jaccard >= 0.15)


def _strength(f: Finding) -> tuple[int, int, float]:
    return (_VERIFICATION_RANK[f.verification], SEVERITY_RANK[Severity(f.severity)], f.confidence)


def deduplicate(findings: list[Finding]) -> tuple[list[Finding], int]:
    """Merge findings that describe the same problem at the same place."""
    kept: list[Finding] = []
    merged = 0
    for f in sorted(findings, key=_strength, reverse=True):
        dup = next((k for k in kept if _similar(k, f)), None)
        if dup is None:
            kept.append(f)
            continue
        merged += 1
        # Keep the richer explanation if the stronger one is a terse static finding.
        if dup.source is not FindingSource.LLM and f.source is FindingSource.LLM:
            dup.impact = dup.impact or f.impact
            if len(f.description) > len(dup.description):
                dup.description = f"{dup.description}\n\n{f.description}"
            dup.suggestion = dup.suggestion or f.suggestion
            dup.suggested_code = dup.suggested_code or f.suggested_code
        dup.validation_notes.append(f"merged duplicate from {f.source.value}")
    kept.sort(key=lambda f: (-SEVERITY_RANK[Severity(f.severity)], f.path, f.start_line))
    return kept, merged
