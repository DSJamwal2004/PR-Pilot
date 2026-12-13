"""Data structures shared by review pipeline stages."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from prpilot.review.classify import FileClass
from prpilot.review.config import Category, SeverityName
from prpilot.review.diff import FileDiff

# ---------------------------------------------------------------------------
# LLM output schemas (kept free of numeric constraints: validated in code instead)
# ---------------------------------------------------------------------------


class FileNote(BaseModel):
    path: str
    note: str


class ChangeAnalysis(BaseModel):
    """Stage 1: what the PR does and where reviewers should look."""

    summary: str = Field(description="2-5 sentence factual summary of what changed.")
    intent: str = Field(description="The apparent purpose of the change.")
    change_type: Literal[
        "feature", "bugfix", "refactor", "docs", "tests", "config", "dependency", "mixed"
    ]
    risk_areas: list[str] = Field(description="Concrete areas of risk, each tied to files.")
    reviewer_focus: list[str] = Field(description="What a human reviewer should check.")
    file_notes: list[FileNote]
    description_matches_changes: Literal["yes", "partially", "no", "no_description"]
    description_gaps: str = Field(description="What the PR description omits, or empty.")
    suggested_title: str
    release_note: str = Field(description="One-line user-facing release note, or empty.")


class LLMFinding(BaseModel):
    path: str
    start_line: int
    end_line: int
    category: Category
    severity: SeverityName
    confidence: float = Field(description="0.0-1.0 probability the issue is real.")
    title: str
    description: str = Field(description="What is wrong, referring to the cited code.")
    impact: str = Field(description="Concrete consequence if not fixed.")
    suggestion: str = Field(description="How to fix it.")
    suggested_code: str = Field(
        description="Replacement code for start_line..end_line, or empty string."
    )
    evidence: str = Field(description="Exact code copied verbatim from the NEW file version.")
    introduced_by_change: bool = Field(
        description="True if the problem is in added/modified lines of this PR."
    )
    is_style_preference: bool


class TestSuggestion(BaseModel):
    target_path: str
    scenario: str
    rationale: str
    example_code: str


class ChunkReview(BaseModel):
    """Stage 2 output for one chunk of files."""

    findings: list[LLMFinding]
    test_suggestions: list[TestSuggestion]


class Verdict(BaseModel):
    index: int
    verdict: Literal["confirmed", "plausible", "rejected"]
    severity: SeverityName
    reason: str


class VerificationResult(BaseModel):
    verdicts: list[Verdict]


# ---------------------------------------------------------------------------
# Pipeline-internal structures
# ---------------------------------------------------------------------------


class FindingSource(StrEnum):
    LLM = "llm"
    RUFF = "static:ruff"
    SECRETS = "static:secrets"
    INJECTION = "static:prompt-injection"
    PATTERNS = "static:patterns"


class Verification(StrEnum):
    CONFIRMED = "confirmed"  # independently verified (second LLM pass) or deterministic tool
    PLAUSIBLE = "plausible"
    UNVERIFIED = "unverified"


@dataclass
class Finding:
    source: FindingSource
    category: str
    severity: SeverityName
    confidence: float
    path: str
    start_line: int
    end_line: int
    title: str
    description: str
    impact: str = ""
    suggestion: str = ""
    suggested_code: str = ""
    evidence: str = ""
    rule_id: str | None = None
    verification: Verification = Verification.UNVERIFIED
    verification_note: str = ""
    introduced_by_change: bool = True
    is_style: bool = False
    # Line inside the PR diff the inline comment attaches to (None → summary only).
    anchor_line: int | None = None
    validation_notes: list[str] = field(default_factory=list)
    # Line-numbered head-side code around the finding, secrets redacted:
    # [{"line": int, "text": str, "added": bool, "flagged": bool}, ...]
    code_context: list[dict[str, Any]] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        """Stable across re-runs of the same commit: path + category + normalised title."""
        norm = " ".join(self.title.lower().split())[:120]
        key = f"{self.path}|{self.category}|{self.rule_id or ''}|{norm}|{self.start_line // 5}"
        return hashlib.sha256(key.encode()).hexdigest()[:32]


@dataclass
class ReviewFile:
    diff: FileDiff
    cls: FileClass
    head_content: str | None  # None for deletions / binaries / oversize
    state: Literal["pending", "reviewed", "skipped", "failed"] = "pending"
    skip_reason: str | None = None
    # Lines GitHub accepts for comments (from GitHub's own patch) when known.
    github_commentable: set[int] | None = None

    @property
    def path(self) -> str:
        return self.diff.path

    @property
    def commentable(self) -> set[int]:
        """GitHub's own patch is authoritative for publishing when available."""
        if self.github_commentable is not None:
            return self.github_commentable
        return self.diff.commentable_lines


@dataclass
class Commit:
    sha: str
    message: str
    author: str = ""


@dataclass
class PRInfo:
    title: str
    body: str
    author: str
    base_ref: str
    head_ref: str
    number: int | None = None
    commits: list[Commit] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)


@dataclass
class UsageTotals:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens
