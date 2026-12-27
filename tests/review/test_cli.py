"""`prpilot review` against a real local git repository (static analysis only, no model)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from support.seeded import make_seeded_repo

from prpilot.cli import main
from prpilot.core.config import get_settings
from prpilot.db.base import Base
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import ApiToken, RepositoryAccess
from prpilot.db.session import DatabaseManager
from prpilot.services.auth_service import AuthService


@pytest.fixture
def seeded(tmp_path: Path) -> Path:
    return make_seeded_repo(tmp_path / "repo")


def test_review_json_report_and_fail_on_threshold(seeded: Path, tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    argv = ["review", "--repo", str(seeded), "--base", "main", "--head", "feature", "--static-only"]
    code = main([*argv, "--format", "json", "--output", str(out)])
    assert code == 0  # no --fail-on: findings alone do not fail the command
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["status"] == "partial"
    assert any("static analysis only" in note for note in data["limitations"])
    secrets = [f for f in data["findings"] if f["source"] == "static:secrets"]
    assert secrets and all("sk_live" not in (f["evidence"] or "") for f in secrets)  # masked

    assert main([*argv, "--format", "json", "--output", str(out), "--fail-on", "high"]) == 2


def test_review_markdown_to_stdout(seeded: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["review", "--repo", str(seeded), "--base", "main", "--head", "feature", "--static-only"]
    )
    text = capsys.readouterr().out
    assert code == 0
    assert text.startswith("# ")
    assert "Limitations" in text and "app/users.py" in text


def test_review_unknown_ref_is_a_clean_error(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["review", "--repo", str(seeded), "--base", "no-such-branch", "--static-only"])
    assert code == 1
    assert "error:" in capsys.readouterr().err


def test_serve_command_is_wired() -> None:
    from prpilot.cli import _serve, build_parser

    args = build_parser().parse_args(["serve", "--port", "8123"])
    assert args.func is _serve and args.port == 8123 and args.host == "127.0.0.1"


# ------------------------------------------------------------ user administration


@pytest.fixture
def cli_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DatabaseManager:
    """The admin commands against a throwaway SQLite database."""
    manager = DatabaseManager(f"sqlite+aiosqlite:///{(tmp_path / 'cli.db').as_posix()}")

    async def create() -> None:
        async with manager.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with manager.session_factory() as session:
            session.add(
                Repository(
                    github_repo_id=1,
                    owner="acme",
                    name="app",
                    full_name="acme/app",
                    clone_url="",
                    default_branch="main",
                    installation_id=1,
                    is_active=True,
                )
            )
            await session.commit()
        await manager.close()

    asyncio.run(create())
    monkeypatch.setattr("prpilot.db.session.db_manager", manager)
    return manager


def test_create_admin_token_and_grant(
    cli_db: DatabaseManager, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["create-admin", "--login", "dana"]) == 0
    admin_token = capsys.readouterr().out.splitlines()[-1]
    assert main(["create-token", "--login", "dana", "--name", "ci"]) == 0
    ci_token = capsys.readouterr().out.strip()
    assert ci_token.startswith("prp_") and "\n" not in ci_token  # safe to pipe
    assert main(["grant", "--login", "dana", "--repo", "acme/app", "--permission", "write"]) == 0
    assert "Granted write on acme/app to dana." in capsys.readouterr().out

    async def check() -> None:
        async with cli_db.session_factory() as session:
            auth = AuthService(session, get_settings())
            for raw in (admin_token, ci_token):
                principal = await auth.resolve_api_token(raw)
                assert principal is not None and principal.is_admin
            access = (await session.execute(select(RepositoryAccess))).scalars().all()
            assert [a.permission for a in access] == ["write"]
            stored = (await session.execute(select(ApiToken.token_hash))).scalars().all()
            assert admin_token not in stored and ci_token not in stored
        await cli_db.close()

    asyncio.run(check())


def test_admin_commands_report_unknown_names(
    cli_db: DatabaseManager, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["create-token", "--login", "ghost", "--name", "x"]) == 1
    assert "No user 'ghost'" in capsys.readouterr().out
    assert main(["grant", "--login", "ghost", "--repo", "acme/none"]) == 1
    assert "Unknown user or repository" in capsys.readouterr().out
