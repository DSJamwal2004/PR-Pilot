"""Run the review engine over the seeded-defect corpus and score it.

    python -m evaluation.review_eval.run --mode static          # no model, no cost
    python -m evaluation.review_eval.run --mode live            # uses PRPILOT_LLM_* settings

``live`` mode calls the configured LLM provider for every case and may incur API charges.
Results are written to evaluation/review_eval/results/<timestamp>-<mode>.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evaluation.review_eval.corpus import CASES, Case
from evaluation.review_eval.score import CaseScore, score_case, summarize
from prpilot.core.aio import run as run_async
from prpilot.core.config import Settings, get_settings
from prpilot.llm.base import LLMProvider
from prpilot.review.config import ReviewSettings
from prpilot.review.pipeline import ReviewPipeline, outcome_to_json
from prpilot.review.source import snapshot_from_local

RESULTS = Path(__file__).parent / "results"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def build_repo(case: Case, root: Path) -> Path:
    repo = root / case.case_id
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "eval@example.invalid")
    _git(repo, "config", "user.name", "eval")
    _git(repo, "config", "commit.gpgsign", "false")
    for path, content in case.base.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content, encoding="utf-8")
    (repo / "README.md").write_text(f"# {case.case_id}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "checkout", "-qb", "pr")
    for path, content in case.head.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", case.title)
    return repo


async def run_case(
    case: Case, root: Path, settings: Settings, provider: LLMProvider | None
) -> tuple[CaseScore, dict[str, Any]]:
    repo = build_repo(case, root)
    snapshot = await snapshot_from_local(repo, "main", "pr", title=case.title, body=case.body)
    started = time.perf_counter()
    try:
        if provider is None:
            from prpilot.llm.scripted import ScriptedProvider

            pipeline = ReviewPipeline(ScriptedProvider(responses=[]), settings, ReviewSettings())
            outcome = await pipeline.run_static_only(snapshot)
        else:
            outcome = await ReviewPipeline(provider, settings, ReviewSettings()).run(snapshot)
    finally:
        snapshot.cleanup()
    result = outcome_to_json(outcome)
    head_files = {**case.base, **case.head}
    score = score_case(case, result, head_files)
    score.seconds = round(time.perf_counter() - started, 2)
    return score, result


async def main_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    provider: LLMProvider | None = None
    if args.mode == "live":
        from prpilot.llm import create_provider

        provider = create_provider(settings)
    cases = [c for c in CASES if not args.case or c.case_id in args.case]
    scores: list[CaseScore] = []
    raw: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="prpilot-eval-") as tmp:
        slots = asyncio.Semaphore(max(1, args.concurrency))

        async def bounded(case: Case) -> tuple[Case, CaseScore, dict[str, Any]]:
            async with slots:
                score, result = await run_case(case, Path(tmp), settings, provider)
            return case, score, result

        for case, score, result in await asyncio.gather(*(bounded(c) for c in cases)):
            scores.append(score)
            raw[case.case_id] = result
            print(
                f"{case.case_id:28} {score.status:10} TP={len(score.true_positives)} "
                f"FN={len(score.false_negatives)} FP={len(score.false_positives)} "
                f"{score.seconds:.1f}s",
                file=sys.stderr,
            )
    summary = summarize(scores)
    report = {
        "mode": args.mode,
        "provider": settings.llm_provider if provider else "none (static analysis only)",
        "model": settings.llm_model if provider else None,
        "effort": settings.llm_effort if provider else None,
        "created_at": datetime.now(UTC).isoformat(),
        "summary": summary,
        "cases": [asdict(s) for s in scores],
        "raw": raw if args.include_raw else None,
    }
    RESULTS.mkdir(exist_ok=True)
    out = (
        Path(args.output)
        if args.output
        else RESULTS / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-{args.mode}.json")
    )
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"report: {out}", file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--mode", choices=("static", "live"), required=True)
    parser.add_argument("--case", action="append", help="Run only these case ids")
    parser.add_argument("--concurrency", type=int, default=4, help="Cases reviewed at once")
    parser.add_argument("--output", help="Report path")
    parser.add_argument("--include-raw", action="store_true", help="Store full review outputs")
    return run_async(main_async(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
