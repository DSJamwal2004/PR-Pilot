"""``prpilot`` command-line interface.

    prpilot review --repo . --base main --head HEAD [--static-only] [--format markdown|json]
    prpilot create-admin --login octocat
    prpilot create-token --login octocat --name ci [--days 90]
    prpilot grant --login octocat --repo owner/name --permission write

``review`` works on a local clone and needs no database or GitHub App. Unless
``--static-only`` is given it calls the configured LLM provider (PRPILOT_LLM_*), which may
incur API charges.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import structlog

from prpilot.core.aio import run as run_async
from prpilot.core.config import get_settings
from prpilot.core.errors import PRPilotError
from prpilot.review.config import SEVERITY_RANK, Severity, parse_repo_config, resolve_settings
from prpilot.review.pipeline import ReviewOutcome, ReviewPipeline, outcome_to_json
from prpilot.review.source import snapshot_from_local

SEVERITY_ICON = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵", "info": "⚪"}


def render_markdown(data: dict[str, Any]) -> str:
    out = [f"# PR-Pilot review — risk: **{data['overall_risk']}** ({data['status']})", ""]
    summary = data.get("summary") or {}
    if summary.get("summary"):
        out += ["## Summary", "", str(summary["summary"]), ""]
    findings = data["findings"]
    out += [f"## Findings ({len(findings)})", ""]
    if not findings:
        out.append("No findings.")
    for f in findings:
        icon = SEVERITY_ICON.get(f["severity"], "")
        out += [
            f"### {icon} {f['severity'].upper()} · {f['category']} — {f['title']}",
            f"`{f['path']}:{f['start_line']}-{f['end_line']}` · source: {f['source']} · "
            f"confidence {f['confidence']:.2f} · {f['verification']}",
            "",
            f["description"],
        ]
        if f.get("impact"):
            out += ["", f"**Impact:** {f['impact']}"]
        if f.get("suggestion"):
            out += ["", f"**Suggestion:** {f['suggestion']}"]
        if f.get("evidence"):
            out += ["", "Evidence:", "```", f["evidence"], "```"]
        out.append("")
    if data.get("test_suggestions"):
        out += ["## Suggested tests", ""]
        for t in data["test_suggestions"]:
            out.append(f"- `{t.get('target_path', '')}`: {t.get('scenario', '')}")
        out.append("")
    if data.get("limitations"):
        out += ["## Limitations", ""] + [f"- {item}" for item in data["limitations"]] + [""]
    stats = data.get("stats") or {}
    out.append(
        f"_Files: {stats.get('files_reviewed', '?')}/{stats.get('files_total', '?')} reviewed · "
        f"LLM calls: {stats.get('llm_calls', 0)} · tokens in/out: "
        f"{stats.get('input_tokens', 0)}/{stats.get('output_tokens', 0)}_"
    )
    return "\n".join(out)


async def _review(args: argparse.Namespace) -> int:
    settings = get_settings()
    repo_path = Path(args.repo).resolve()
    snapshot = await snapshot_from_local(repo_path, args.base, args.head)
    try:
        file_cfg: dict[str, Any] | None = None
        notes: list[str] = []
        cfg_text = await snapshot.read_base(".prpilot.yml", 64_000)
        if cfg_text:
            try:
                file_cfg = parse_repo_config(cfg_text)
            except ValueError as exc:
                notes.append(f".prpilot.yml ignored: {exc}")
        review_settings, cfg_notes = resolve_settings({}, file_cfg)
        snapshot.notes.extend(notes + cfg_notes)

        if args.static_only:
            from prpilot.llm.scripted import ScriptedProvider

            pipeline = ReviewPipeline(ScriptedProvider(responses=[]), settings, review_settings)
            outcome: ReviewOutcome = await pipeline.run_static_only(snapshot)
        else:
            from prpilot.llm import create_provider

            pipeline = ReviewPipeline(create_provider(settings), settings, review_settings)
            outcome = await pipeline.run(snapshot)
    finally:
        snapshot.cleanup()

    data = outcome_to_json(outcome)
    text = json.dumps(data, indent=2) if args.format == "json" else render_markdown(data)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")

    if args.fail_on:
        threshold = SEVERITY_RANK[Severity(args.fail_on)]
        if any(SEVERITY_RANK[Severity(f.severity)] >= threshold for f in outcome.findings):
            return 2
    return 1 if outcome.status == "failed" else 0


async def _with_session(fn: Any) -> int:
    from prpilot.db.session import db_manager

    try:
        async with db_manager.session_factory() as session:
            code: int = await fn(session)
            await session.commit()
            return code
    finally:
        await db_manager.close()


async def _create_admin(args: argparse.Namespace) -> int:
    from prpilot.services.auth_service import AuthService

    async def run(session: Any) -> int:
        auth = AuthService(session, get_settings())
        user = await auth.get_or_create_local_user(args.login, admin=True)
        raw, _ = await auth.create_api_token(user, args.token_name, args.days)
        print(f"Administrator '{user.login}' ready.")
        print("API token (shown once; store it securely):")
        print(raw)
        return 0

    return await _with_session(run)


async def _create_token(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from prpilot.db.models.review import User
    from prpilot.services.auth_service import AuthService

    async def run(session: Any) -> int:
        user = (
            await session.execute(select(User).where(User.login == args.login))
        ).scalar_one_or_none()
        if user is None:
            print(f"No user '{args.login}'. They must sign in once, or use create-admin.")
            return 1
        raw, _ = await AuthService(session, get_settings()).create_api_token(
            user, args.name, args.days
        )
        print(raw)
        return 0

    return await _with_session(run)


async def _grant(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from prpilot.db.models.review import User
    from prpilot.db.repositories.repository_repository import RepositoryRepository
    from prpilot.services.auth_service import AuthService

    async def run(session: Any) -> int:
        user = (
            await session.execute(select(User).where(User.login == args.login))
        ).scalar_one_or_none()
        repo = await RepositoryRepository(session).get_by_full_name(args.repo)
        if user is None or repo is None:
            print("Unknown user or repository.")
            return 1
        await AuthService(session, get_settings()).grant_access(user, repo, args.permission)
        print(f"Granted {args.permission} on {repo.full_name} to {user.login}.")
        return 0

    return await _with_session(run)


async def _serve(args: argparse.Namespace) -> int:
    """Run the API server on PR-Pilot's event loop.

    ``uvicorn`` on Windows uses the Proactor event loop, which psycopg's async driver
    cannot use; running the server through :func:`prpilot.core.aio.run` selects a
    compatible loop on every platform.
    """
    import uvicorn

    config = uvicorn.Config(
        "prpilot.main:app",
        host=args.host,
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips=args.forwarded_allow_ips,
        log_level=args.log_level,
    )
    await uvicorn.Server(config).serve()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prpilot", description="PR-Pilot review assistant")
    sub = parser.add_subparsers(dest="command", required=True)

    review = sub.add_parser("review", help="Review a local branch diff")
    review.add_argument("--repo", default=".", help="Path to a local git repository")
    review.add_argument("--base", required=True, help="Base ref (e.g. main)")
    review.add_argument("--head", default="HEAD", help="Head ref (default HEAD)")
    review.add_argument("--format", choices=("markdown", "json"), default="markdown")
    review.add_argument("--output", help="Write the report to a file")
    review.add_argument(
        "--static-only", action="store_true", help="Skip the LLM (no API usage or cost)"
    )
    review.add_argument(
        "--fail-on",
        choices=[s.value for s in Severity],
        help="Exit with status 2 if a finding at or above this severity exists (CI gate)",
    )
    review.set_defaults(func=_review)

    admin = sub.add_parser("create-admin", help="Create an administrator and an API token")
    admin.add_argument("--login", required=True, help="GitHub login of the administrator")
    admin.add_argument("--token-name", default="bootstrap")
    admin.add_argument("--days", type=int, default=30)
    admin.set_defaults(func=_create_admin)

    token = sub.add_parser("create-token", help="Create an API token for a user")
    token.add_argument("--login", required=True)
    token.add_argument("--name", required=True)
    token.add_argument("--days", type=int, default=90)
    token.set_defaults(func=_create_token)

    grant = sub.add_parser("grant", help="Grant a user access to a repository")
    grant.add_argument("--login", required=True)
    grant.add_argument("--repo", required=True, help="owner/name")
    grant.add_argument("--permission", choices=("read", "write", "admin"), default="read")
    grant.set_defaults(func=_grant)

    serve = sub.add_parser("serve", help="Run the API server (works on Windows too)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    serve.add_argument(
        "--forwarded-allow-ips",
        default="127.0.0.1",
        help="Proxies trusted for X-Forwarded-* headers",
    )
    serve.add_argument("--log-level", default="info")
    serve.set_defaults(func=_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Logs go to stderr so that stdout holds only the report or token (safe to redirect).
    structlog.configure(logger_factory=lambda *_: structlog.PrintLogger(sys.stderr))
    try:
        return int(run_async(args.func(args)))
    except PRPilotError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
