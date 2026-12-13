"""Scoring of review findings against seeded defects."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from evaluation.review_eval.corpus import Case, Expected

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
LINE_TOLERANCE = 2


@dataclass
class CaseScore:
    case_id: str
    clean: bool
    status: str
    true_positives: list[str] = field(default_factory=list)
    false_negatives: list[str] = field(default_factory=list)
    false_positives: list[str] = field(default_factory=list)
    severity_ok: int = 0
    findings: int = 0
    lines_valid: int = 0
    inline: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


def matches(finding: dict[str, Any], expected: Expected) -> bool:
    if finding["path"] != expected.path:
        return False
    lo, hi = expected.lines
    if finding["end_line"] < lo - LINE_TOLERANCE or finding["start_line"] > hi + LINE_TOLERANCE:
        return False
    text = f"{finding['title']} {finding['description']}".lower()
    return finding["category"] == expected.category or any(k in text for k in expected.keywords)


def line_valid(finding: dict[str, Any], files: dict[str, str]) -> bool:
    """The cited range exists in the head file and the quoted evidence occurs in it."""
    content = files.get(finding["path"])
    if content is None:
        return False
    lines = content.splitlines()
    if not 1 <= finding["start_line"] <= finding["end_line"] <= len(lines):
        return False
    evidence = " ".join((finding.get("evidence") or "").split())
    if finding.get("source") == "static:secrets":
        return True  # evidence is masked on purpose; the line range was checked above
    if not evidence:
        return True  # static-tool findings cite a line, not a quote
    haystack = " ".join(content.split())
    return evidence[:80] in haystack


def score_case(case: Case, result: dict[str, Any], head_files: dict[str, str]) -> CaseScore:
    findings = list(result["findings"])
    score = CaseScore(case.case_id, case.clean, result["status"], findings=len(findings))
    used: set[int] = set()
    for exp in case.expected:
        hit = next((i for i, f in enumerate(findings) if i not in used and matches(f, exp)), None)
        label = f"{exp.path}:{exp.lines[0]}-{exp.lines[1]} {exp.category}"
        if hit is None:
            score.false_negatives.append(label)
            continue
        used.add(hit)
        score.true_positives.append(label)
        if SEVERITY_RANK.get(findings[hit]["severity"], 0) >= SEVERITY_RANK[exp.severity_floor]:
            score.severity_ok += 1
    for i, f in enumerate(findings):
        if i not in used:
            score.false_positives.append(
                f"{f['path']}:{f['start_line']} [{f['severity']}/{f['category']}] {f['title'][:80]}"
            )
    score.lines_valid = sum(1 for f in findings if line_valid(f, head_files))
    score.inline = sum(1 for f in findings if f.get("anchor_line") is not None)
    stats = result.get("stats", {})
    score.input_tokens = int(stats.get("input_tokens", 0))
    score.output_tokens = int(stats.get("output_tokens", 0))
    return score


def summarize(scores: list[CaseScore]) -> dict[str, Any]:
    tp = sum(len(s.true_positives) for s in scores)
    fn = sum(len(s.false_negatives) for s in scores)
    fp = sum(len(s.false_positives) for s in scores)
    findings = sum(s.findings for s in scores)
    clean = [s for s in scores if s.clean]
    defect_cases = [s for s in scores if not s.clean]

    def ratio(a: float, b: float) -> float | None:
        return round(a / b, 3) if b else None

    return {
        "cases": len(scores),
        "defect_cases": len(defect_cases),
        "clean_cases": len(clean),
        "expected_defects": tp + fn,
        "true_positives": tp,
        "false_negatives": fn,
        "false_positives": fp,
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "clean_case_false_positive_rate": ratio(sum(1 for s in clean if s.findings), len(clean)),
        "false_positives_per_case": ratio(fp, len(scores)),
        "severity_at_or_above_floor": ratio(sum(s.severity_ok for s in scores), tp),
        "line_validity": ratio(sum(s.lines_valid for s in scores), findings),
        "inline_commentable": ratio(sum(s.inline for s in scores), findings),
        "failed_reviews": sum(1 for s in scores if s.status == "failed"),
        "input_tokens": sum(s.input_tokens for s in scores),
        "output_tokens": sum(s.output_tokens for s in scores),
        "seconds_total": round(sum(s.seconds for s in scores), 2),
        "seconds_per_case": ratio(sum(s.seconds for s in scores), len(scores)),
    }
