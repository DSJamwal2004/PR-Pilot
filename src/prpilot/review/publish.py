"""Render a stored review into GitHub review payloads (pure functions, no I/O).

Model-generated text is untrusted when rendered: HTML is escaped, ``@mentions`` are
neutralised so PR-Pilot never pings people, and bodies are truncated to GitHub limits.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any

from prpilot.review.config import SEVERITY_RANK, ReviewSettings, Severity

MAX_BODY_CHARS = 60_000
MAX_COMMENT_CHARS = 8_000
SEVERITY_ICON = {
    "critical": "🔴",
    "high": "🟠",
    "medium": "🟡",
    "low": "🔵",
    "info": "⚪",
}
_MENTION = re.compile(r"(?<![\w`])@([A-Za-z0-9][A-Za-z0-9-]{0,38})")


def safe_md(text: str, limit: int = 4000) -> str:
    text = html.escape(text or "", quote=False)
    text = _MENTION.sub(lambda m: "@​" + m.group(1), text)
    return text[:limit] + ("…" if len(text) > limit else "")


def _code_block(code: str, lang: str = "") -> str:
    fence = "```"
    while fence in code:
        fence += "`"
    return f"{fence}{lang}\n{code}\n{fence}"


@dataclass
class FindingView:
    """Minimal fields needed to render a finding (from DB rows or pipeline objects)."""

    id: str
    path: str
    start_line: int
    end_line: int
    anchor_line: int | None
    severity: str
    category: str
    confidence: float
    verification: str
    title: str
    description: str
    impact: str
    suggestion: str
    suggested_code: str
    source: str
    status: str = "open"


@dataclass
class PublishPlan:
    body: str
    comments: list[dict[str, Any]] = field(default_factory=list)
    inline_finding_ids: list[str] = field(default_factory=list)
    summary_only_finding_ids: list[str] = field(default_factory=list)
    excluded_finding_ids: list[str] = field(default_factory=list)


def _meets(severity: str, minimum: str) -> bool:
    return SEVERITY_RANK[Severity(severity)] >= SEVERITY_RANK[Severity(minimum)]


def render_comment(f: FindingView, commentable: set[int] | None) -> dict[str, Any] | None:
    if f.anchor_line is None:
        return None
    badge = f"{SEVERITY_ICON.get(f.severity, '')} **{f.severity.upper()}** · {f.category}"
    if f.verification != "confirmed":
        badge += f" · {f.verification}"
    parts = [f"{badge}\n\n**{safe_md(f.title, 300)}**", safe_md(f.description)]
    if f.impact:
        parts.append(f"**Impact:** {safe_md(f.impact, 1500)}")
    if f.suggestion:
        parts.append(f"**Suggestion:** {safe_md(f.suggestion, 1500)}")

    comment: dict[str, Any] = {"path": f.path, "line": f.anchor_line, "side": "RIGHT"}
    lines_ok = commentable is not None and all(
        n in commentable for n in range(f.start_line, f.end_line + 1)
    )
    if (
        f.suggested_code
        and lines_ok
        and f.anchor_line == f.end_line
        and f.end_line - f.start_line < 30
    ):
        # GitHub "suggested change": replaces start_line..line exactly.
        parts.append(_code_block(f.suggested_code, "suggestion"))
        if f.start_line < f.end_line:
            comment["start_line"] = f.start_line
            comment["start_side"] = "RIGHT"
    elif f.suggested_code:
        parts.append("Suggested code:\n" + _code_block(f.suggested_code))
    parts.append(
        f"<sub>PR-Pilot · {f.source} · confidence {f.confidence:.0%} · "
        "reply or resolve as you see fit</sub>"
    )
    body = "\n\n".join(parts)
    comment["body"] = body[:MAX_COMMENT_CHARS]
    return comment


def build_publish_plan(
    *,
    head_sha: str,
    overall_risk: str | None,
    summary: dict[str, Any] | None,
    findings: list[FindingView],
    test_suggestions: list[dict[str, Any]],
    limitations: list[str],
    stats: dict[str, Any],
    settings: ReviewSettings,
    commentable: dict[str, set[int]] | None,
    include_inline: bool,
    review_url: str | None = None,
) -> PublishPlan:
    plan = PublishPlan(body="")
    eligible = [
        f
        for f in findings
        if f.status != "dismissed" and _meets(f.severity, settings.publish_min_severity)
    ]
    plan.excluded_finding_ids = [f.id for f in findings if f not in eligible]
    eligible.sort(key=lambda f: (-SEVERITY_RANK[Severity(f.severity)], f.path, f.start_line))

    if include_inline:
        for f in eligible:
            if len(plan.comments) >= settings.max_inline_comments:
                plan.summary_only_finding_ids.append(f.id)
                continue
            file_lines = commentable.get(f.path) if commentable is not None else None
            if commentable is not None and (file_lines is None or f.anchor_line not in file_lines):
                plan.summary_only_finding_ids.append(f.id)
                continue
            comment = render_comment(f, file_lines)
            if comment is None:
                plan.summary_only_finding_ids.append(f.id)
            else:
                plan.comments.append(comment)
                plan.inline_finding_ids.append(f.id)
    else:
        plan.summary_only_finding_ids = [f.id for f in eligible]

    by_id = {f.id: f for f in eligible}
    counts = stats.get("severity_counts", {})
    lines = ["## PR-Pilot review", ""]
    risk = (overall_risk or "unknown").upper()
    lines.append(
        f"**Overall risk: {risk}** · "
        + " · ".join(f"{SEVERITY_ICON[s]} {counts.get(s, 0)} {s}" for s in SEVERITY_ICON)
        + f" · commit `{head_sha[:10]}`"
    )
    if summary:
        lines += ["", "### Summary", safe_md(str(summary.get("summary", "")), 3000)]
        if summary.get("reviewer_focus"):
            lines += ["", "**Reviewers should check:**"]
            lines += [f"- {safe_md(str(x), 300)}" for x in summary["reviewer_focus"][:8]]
        if summary.get("description_matches_changes") in ("no", "partially", "no_description"):
            gaps = safe_md(str(summary.get("description_gaps", "")), 800)
            if gaps:
                lines += ["", f"**PR description:** {gaps}"]

    if plan.summary_only_finding_ids:
        lines += ["", "### Findings not posted inline"]
        for fid in plan.summary_only_finding_ids:
            f = by_id[fid]
            lines.append(
                f"- {SEVERITY_ICON[f.severity]} **{safe_md(f.title, 200)}** — "
                f"`{f.path}:{f.start_line}` ({f.category}): {safe_md(f.description, 400)}"
            )
    if test_suggestions:
        lines += ["", "### Suggested tests"]
        for t in test_suggestions[:5]:
            lines.append(
                f"- `{t.get('target_path', '')}`: {safe_md(str(t.get('scenario', '')), 300)}"
            )
    if limitations:
        lines += ["", "<details><summary>Review limitations</summary>", ""]
        lines += [f"- {safe_md(x, 400)}" for x in limitations[:15]]
        lines += ["", "</details>"]
    reviewed = stats.get("files_reviewed", 0)
    total = stats.get("files_total", 0)
    footer = (
        f"<sub>Automated review of {reviewed}/{total} files. Findings are suggestions for a "
        "human reviewer; PR-Pilot never approves or blocks PRs."
    )
    if review_url:
        footer += f" [Full review]({review_url})"
    lines += ["", footer + "</sub>"]
    plan.body = "\n".join(lines)[:MAX_BODY_CHARS]
    return plan
