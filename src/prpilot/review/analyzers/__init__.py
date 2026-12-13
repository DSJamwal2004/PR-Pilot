"""Deterministic analysers that complement the LLM review."""

from __future__ import annotations

from dataclasses import dataclass, field

from prpilot.review.analyzers import injection, patterns, ruff, secrets
from prpilot.review.models import Finding, FindingSource, ReviewFile, Verification


@dataclass
class StaticResult:
    findings: list[Finding] = field(default_factory=list)
    injection_lines: dict[str, list[int]] = field(default_factory=dict)
    tool_errors: list[str] = field(default_factory=list)
    tools_run: list[str] = field(default_factory=list)


async def run_static_analysis(files: list[ReviewFile]) -> StaticResult:
    """Run all analysers; only findings on lines added by the PR are kept."""
    result = StaticResult()

    for rf in files:
        if rf.diff.is_binary:
            continue
        added = rf.diff.added_lines
        # Secrets are scanned even in files excluded from model review.
        for hit in secrets.scan_lines(added):
            result.findings.append(
                Finding(
                    source=FindingSource.SECRETS,
                    category="security",
                    severity=hit.severity,
                    confidence=0.9 if hit.rule_id != "generic-secret-assignment" else 0.7,
                    path=rf.path,
                    start_line=hit.line,
                    end_line=hit.line,
                    title=f"{hit.name} committed in source",
                    description=(
                        f"Line {hit.line} adds what looks like a {hit.name.lower()} "
                        f"(`{secrets.mask(hit.match)}`)."
                    ),
                    impact=(
                        "Anyone with read access to the repository or its history can use "
                        "this credential. Removing it in a later commit does not remove it "
                        "from git history."
                    ),
                    suggestion=(
                        "Revoke/rotate the credential now, load it from the environment or a "
                        "secret manager, and purge it from history if it was ever pushed."
                    ),
                    evidence=secrets.mask(hit.match),
                    rule_id=f"secrets/{hit.rule_id}",
                    verification=Verification.CONFIRMED,
                )
            )
        if rf.state == "skipped":
            continue
        for inj in injection.scan_lines(added):
            result.injection_lines.setdefault(rf.path, []).append(inj.line)
            result.findings.append(
                Finding(
                    source=FindingSource.INJECTION,
                    category="security",
                    severity="medium",
                    confidence=0.6,
                    path=rf.path,
                    start_line=inj.line,
                    end_line=inj.line,
                    title="Text that appears to instruct AI code reviewers",
                    description=(
                        "This added line contains phrasing commonly used for prompt injection "
                        f"against AI tools: “{inj.text[:120]}”. PR-Pilot treated it as data."
                    ),
                    impact=(
                        "Automated reviewers or agents that ingest this file could be "
                        "manipulated into suppressing findings or taking unintended actions."
                    ),
                    suggestion="Confirm the text is intentional; remove it if it is not needed.",
                    evidence=inj.text[:200],
                    rule_id=f"prompt-injection/{inj.rule_id}",
                    verification=Verification.PLAUSIBLE,
                )
            )

    py_files = {
        rf.path: rf.head_content
        for rf in files
        if rf.state != "skipped" and rf.cls.language == "python" and rf.head_content is not None
    }
    if py_files:
        hits, error = await ruff.run_ruff(py_files)
        if error:
            result.tool_errors.append(error)
        else:
            result.tools_run.append("ruff")
        by_path = {rf.path: rf for rf in files}
        for rhit in hits:
            target = by_path.get(rhit.path)
            if target is None:
                continue
            added = target.diff.added_lines
            if not any(line in added for line in range(rhit.line, rhit.end_line + 1)):
                continue  # pre-existing issue, not introduced by this PR
            result.findings.append(
                Finding(
                    source=FindingSource.RUFF,
                    category=rhit.category,
                    severity=rhit.severity,
                    confidence=0.85,
                    path=rhit.path,
                    start_line=rhit.line,
                    end_line=rhit.end_line,
                    title=f"{rhit.rule_id}: {rhit.message}",
                    description=rhit.message,
                    suggestion=f"See {rhit.url}" if rhit.url else "",
                    evidence=added.get(rhit.line, "").strip(),
                    rule_id=f"ruff/{rhit.rule_id}",
                    verification=Verification.CONFIRMED,
                )
            )
    for rf in files:
        if rf.state == "skipped" or rf.cls.language != "python" or rf.head_content is None:
            continue
        added = rf.diff.added_lines
        for phit in patterns.scan_source(rf.head_content):
            if not any(line in added for line in range(phit.line, phit.end_line + 1)):
                continue  # pre-existing pattern, not introduced by this PR
            result.findings.append(
                Finding(
                    source=FindingSource.PATTERNS,
                    category=phit.category,
                    severity=phit.severity,
                    confidence=phit.confidence,
                    path=rf.path,
                    start_line=phit.line,
                    end_line=phit.end_line,
                    title=phit.title,
                    description=phit.description,
                    impact=phit.impact,
                    suggestion=phit.suggestion,
                    evidence=added.get(phit.line, "").strip(),
                    rule_id=f"patterns/{phit.rule_id}",
                    verification=Verification.CONFIRMED,
                )
            )
    if py_files:
        result.tools_run.append("pattern-checks")
    result.tools_run.append("secret-scanner")
    result.tools_run.append("prompt-injection-detector")
    return result
