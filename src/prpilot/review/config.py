"""Review configuration: defaults ← repository settings (DB) ← ``.prpilot.yml`` (base commit).

``.prpilot.yml`` is always read from the PR's **base** commit, so a pull request can never
loosen the rules it is reviewed under. Publishing policy is only configurable by repository
admins through the API (never by the file), because it controls external side effects.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator

REPO_CONFIG_FILENAMES = (".prpilot.yml", ".prpilot.yaml", ".github/prpilot.yml")
MAX_GUIDELINES_CHARS = 8000


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        return SEVERITY_RANK[self]


SEVERITY_RANK: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}

SeverityName = Literal["critical", "high", "medium", "low", "info"]

Category = Literal[
    "bug",
    "security",
    "performance",
    "error_handling",
    "concurrency",
    "resource_management",
    "maintainability",
    "architecture",
    "testing",
    "documentation",
    "style",
    "guideline",
]

ALL_FOCUS: list[str] = [
    "bug",
    "security",
    "performance",
    "error_handling",
    "concurrency",
    "resource_management",
    "maintainability",
    "architecture",
    "testing",
]

PRESETS: dict[str, list[str]] = {
    "balanced": ALL_FOCUS,
    "security": ["security", "bug", "error_handling"],
    "correctness": ["bug", "error_handling", "concurrency", "resource_management", "testing"],
    "performance": ["performance", "resource_management", "concurrency", "bug"],
    "architecture": ["architecture", "maintainability", "bug"],
}


class CustomRule(BaseModel):
    id: str = Field(max_length=64)
    description: str = Field(max_length=1000)
    severity: SeverityName = "medium"
    paths: list[str] = Field(default_factory=list)


class PublishMode(StrEnum):
    MANUAL = "manual"  # never publish without a human approving
    AUTO_SUMMARY = "auto_summary"  # automatically post the summary comment only
    AUTO_REVIEW = "auto_review"  # automatically post summary + inline comments


class ReviewSettings(BaseModel):
    """Effective review configuration for one review run."""

    preset: str = "balanced"
    focus: list[str] = Field(default_factory=lambda: list(ALL_FOCUS))
    exclude_paths: list[str] = Field(default_factory=list)
    include_generated: bool = False
    review_tests: bool = True
    min_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    guidelines: str = ""
    rules: list[CustomRule] = Field(default_factory=list)

    # Publishing / automation (repository admins only; not settable from .prpilot.yml)
    publish_mode: PublishMode = PublishMode.MANUAL
    publish_min_severity: SeverityName = "low"
    max_inline_comments: int = Field(default=25, ge=0, le=50)
    auto_review: bool = False
    review_drafts: bool = False

    @field_validator("focus")
    @classmethod
    def _valid_focus(cls, v: list[str]) -> list[str]:
        unknown = set(v) - set(ALL_FOCUS)
        if unknown:
            raise ValueError(f"unknown focus areas: {sorted(unknown)}")
        return v or list(ALL_FOCUS)

    @field_validator("guidelines")
    @classmethod
    def _cap_guidelines(cls, v: str) -> str:
        return v[:MAX_GUIDELINES_CHARS]


FILE_ALLOWED_KEYS = {
    "preset",
    "focus",
    "exclude_paths",
    "include_generated",
    "review_tests",
    "min_confidence",
    "guidelines",
    "rules",
}


class RepoConfigError(ValueError):
    pass


def parse_repo_config(text: str) -> dict[str, Any]:
    """Parse ``.prpilot.yml`` into a dict of allowed overrides (unknown keys reported)."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise RepoConfigError(f"invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise RepoConfigError("top level must be a mapping")
    data = data.get("review", data)
    if not isinstance(data, dict):
        raise RepoConfigError("'review' must be a mapping")
    ignored = sorted(set(data) - FILE_ALLOWED_KEYS)
    overrides = {k: v for k, v in data.items() if k in FILE_ALLOWED_KEYS}
    if ignored:
        overrides["_ignored_keys"] = ignored
    return overrides


def resolve_settings(
    repo_settings: dict[str, Any] | None,
    file_overrides: dict[str, Any] | None,
) -> tuple[ReviewSettings, list[str]]:
    """Merge layers; returns settings and human-readable notes about the merge."""
    notes: list[str] = []
    merged: dict[str, Any] = {}
    if repo_settings:
        merged.update(repo_settings)
    if file_overrides:
        ignored = file_overrides.pop("_ignored_keys", None)
        if ignored:
            notes.append(f".prpilot.yml keys ignored (not allowed in repo file): {ignored}")
        preset = file_overrides.get("preset")
        if preset and "focus" not in file_overrides and preset in PRESETS:
            file_overrides["focus"] = PRESETS[preset]
        # Repository file may add guidelines/excludes but not remove admin-defined ones.
        for key in ("exclude_paths", "rules"):
            if key in file_overrides:
                merged[key] = list(merged.get(key, [])) + list(file_overrides.pop(key) or [])
        if "min_confidence" in file_overrides:
            # The repository file may make the reviewer stricter, never more permissive:
            # a pull request must not be able to lower the bar for its own review.
            floor = float(merged.get("min_confidence", ReviewSettings().min_confidence))
            try:
                requested = float(file_overrides.pop("min_confidence"))
            except (TypeError, ValueError):
                requested = floor
            if requested < floor:
                notes.append(
                    f".prpilot.yml min_confidence {requested} ignored: below the configured "
                    f"minimum {floor}."
                )
            merged["min_confidence"] = max(floor, requested)
        if "guidelines" in file_overrides:
            parts = [merged.get("guidelines", ""), str(file_overrides.pop("guidelines") or "")]
            merged["guidelines"] = "\n\n".join(p for p in parts if p)
        merged.update(file_overrides)
    preset = merged.get("preset")
    if preset and "focus" not in merged and preset in PRESETS:
        merged["focus"] = PRESETS[preset]
    try:
        return ReviewSettings.model_validate(merged), notes
    except ValueError as exc:
        notes.append(f"Invalid review configuration ignored, defaults used: {exc}")
        return ReviewSettings(), notes
