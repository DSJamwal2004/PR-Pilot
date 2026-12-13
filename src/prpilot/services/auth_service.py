"""Authentication: GitHub OAuth sign-in, server-side sessions, API tokens, repository access.

Sessions are opaque random tokens; only their keyed hash is stored. Each session carries a
CSRF token that browser clients must echo in ``X-CSRF-Token`` for state-changing requests.
GitHub user tokens are stored encrypted (Fernet) and used only to discover which
repositories the user can see.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings
from prpilot.core.errors import AuthenticationRequiredError, ValidationError
from prpilot.core.security import encrypt, hash_token, new_api_token, new_token
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import ApiToken, RepositoryAccess, User, UserSession
from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.github.client import GitHubClient
from prpilot.services.audit import record_audit

logger = structlog.get_logger(__name__)

# GitHub permission names mapped to PR-Pilot access levels.
#   read  -> view repositories, reviews and findings
#   write -> also request reviews, triage findings, publish to GitHub
#   admin -> also change repository review settings
_PERMISSION_ORDER = {"read": 0, "write": 1, "admin": 2}


def permission_from_github(perms: dict[str, Any] | None) -> str:
    perms = perms or {}
    if perms.get("admin"):
        return "admin"
    if perms.get("maintain") or perms.get("push"):
        return "write"
    return "read"


def has_permission(granted: str, required: str) -> bool:
    return _PERMISSION_ORDER.get(granted, -1) >= _PERMISSION_ORDER[required]


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)  # SQLite returns naive datetimes
    return value


@dataclass
class Principal:
    """The authenticated caller of a request."""

    user: User
    via: str  # "session" | "token"
    session: UserSession | None = None

    @property
    def is_admin(self) -> bool:
        return bool(self.user.is_admin)


@dataclass
class NewSession:
    token: str
    csrf_token: str
    session: UserSession


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    # ----------------------------------------------------------- users

    async def upsert_github_user(self, gh_user: dict[str, Any]) -> User:
        github_id = int(gh_user["id"])
        login = str(gh_user["login"])
        user = (
            await self.session.execute(select(User).where(User.github_id == github_id))
        ).scalar_one_or_none()
        if user is None:
            # A pre-created account (CLI ``create-admin``) is linked by login on first sign-in.
            user = (
                await self.session.execute(
                    select(User).where(User.login == login, User.github_id.is_(None))
                )
            ).scalar_one_or_none()
        if user is None:
            user = User(github_id=github_id, login=login)
            self.session.add(user)
        user.github_id = github_id
        user.login = login
        user.name = gh_user.get("name") or None
        user.avatar_url = gh_user.get("avatar_url") or None
        admins = {a.lower() for a in self.settings.admin_github_logins}
        if login.lower() in admins:
            user.is_admin = True
        user.last_login_at = _now()
        await self.session.flush()
        return user

    async def get_or_create_local_user(self, login: str, *, admin: bool) -> User:
        user = (
            await self.session.execute(select(User).where(User.login == login))
        ).scalar_one_or_none()
        if user is None:
            user = User(login=login)
            self.session.add(user)
        if admin:
            user.is_admin = True
        await self.session.flush()
        return user

    # -------------------------------------------------------- sessions

    async def create_session(
        self,
        user: User,
        *,
        github_token: str | None = None,
        github_token_expires_in: int | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> NewSession:
        if not user.is_active:
            raise AuthenticationRequiredError("This account is disabled.")
        raw = new_token()
        csrf = new_token(24)
        record = UserSession(
            user_id=user.id,
            token_hash=hash_token(raw, self.settings),
            csrf_token=csrf,
            expires_at=_now() + timedelta(hours=self.settings.session_ttl_hours),
            ip=(ip or "")[:64] or None,
            user_agent=(user_agent or "")[:512] or None,
        )
        if github_token:
            record.github_token_enc = encrypt(github_token, self.settings)
            if github_token_expires_in:
                record.github_token_expires_at = _now() + timedelta(seconds=github_token_expires_in)
        self.session.add(record)
        await self.session.flush()
        record.user = user
        return NewSession(token=raw, csrf_token=csrf, session=record)

    async def resolve_session(self, raw: str) -> Principal | None:
        record = (
            await self.session.execute(
                select(UserSession).where(UserSession.token_hash == hash_token(raw, self.settings))
            )
        ).scalar_one_or_none()
        if record is None or record.revoked_at is not None:
            return None
        expires = _aware(record.expires_at)
        if expires is None or expires <= _now() or not record.user.is_active:
            return None
        return Principal(user=record.user, via="session", session=record)

    async def revoke_session(self, record: UserSession) -> None:
        record.revoked_at = _now()
        record.github_token_enc = None
        await self.session.flush()

    async def purge_expired_sessions(self) -> int:
        result = await self.session.execute(
            delete(UserSession).where(UserSession.expires_at < _now() - timedelta(days=7))
        )
        return int(getattr(result, "rowcount", 0) or 0)

    # ------------------------------------------------------ API tokens

    async def create_api_token(
        self, user: User, name: str, expires_days: int | None = None
    ) -> tuple[str, ApiToken]:
        name = name.strip()
        if not name or len(name) > 100:
            raise ValidationError("Token name must be 1-100 characters.")
        if expires_days is not None and not 1 <= expires_days <= 365:
            raise ValidationError("Token expiry must be between 1 and 365 days.")
        raw, prefix = new_api_token()
        token = ApiToken(
            user_id=user.id,
            name=name,
            token_hash=hash_token(raw, self.settings),
            prefix=prefix,
            expires_at=_now() + timedelta(days=expires_days) if expires_days else None,
        )
        self.session.add(token)
        await self.session.flush()
        await record_audit(
            self.session, "token.created", "api_token", str(token.id), user.id, {"name": name}
        )
        return raw, token

    async def resolve_api_token(self, raw: str) -> Principal | None:
        token = (
            await self.session.execute(
                select(ApiToken).where(ApiToken.token_hash == hash_token(raw, self.settings))
            )
        ).scalar_one_or_none()
        if token is None or token.revoked_at is not None or not token.user.is_active:
            return None
        expires = _aware(token.expires_at)
        if expires is not None and expires <= _now():
            return None
        token.last_used_at = _now()
        return Principal(user=token.user, via="token")

    async def list_api_tokens(self, user: User) -> list[ApiToken]:
        rows = await self.session.execute(
            select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created_at.desc())
        )
        return list(rows.scalars())

    async def revoke_api_token(self, user: User, token_id: UUID) -> bool:
        token = await self.session.get(ApiToken, token_id)
        if token is None or token.user_id != user.id:
            return False
        if token.revoked_at is None:
            token.revoked_at = _now()
            await record_audit(
                self.session, "token.revoked", "api_token", str(token.id), user.id, {}
            )
        await self.session.flush()
        return True

    # ------------------------------------------------ repository access

    async def sync_repository_access(
        self, user: User, client: GitHubClient, github_token: str
    ) -> int:
        """Mirror the repositories the user can see through the app's installations.

        Repositories outside an installation are never added: PR-Pilot can only review code
        the GitHub App was explicitly installed on.
        """
        repos = RepositoryRepository(self.session)
        seen: dict[UUID, str] = {}
        for inst in await client.list_user_installations(github_token):
            installation_id = int(inst["id"])
            for gh_repo in await client.list_user_installation_repositories(
                github_token, installation_id
            ):
                existing = await repos.get_by_github_id(int(gh_repo["id"]))
                repo = await repos.upsert(
                    github_repo_id=int(gh_repo["id"]),
                    owner=str(gh_repo["owner"]["login"]),
                    name=str(gh_repo["name"]),
                    full_name=str(gh_repo["full_name"]),
                    clone_url=str(gh_repo.get("clone_url") or ""),
                    default_branch=str(
                        gh_repo.get("default_branch")
                        or (existing.default_branch if existing else "main")
                    ),
                    installation_id=installation_id,
                    is_active=True,
                )
                seen[repo.id] = permission_from_github(gh_repo.get("permissions"))

        current = {
            a.repository_id: a
            for a in (
                await self.session.execute(
                    select(RepositoryAccess).where(
                        RepositoryAccess.user_id == user.id, RepositoryAccess.source == "github"
                    )
                )
            ).scalars()
        }
        for repo_id, permission in seen.items():
            access = current.pop(repo_id, None)
            if access is None:
                self.session.add(
                    RepositoryAccess(
                        user_id=user.id,
                        repository_id=repo_id,
                        permission=permission,
                        source="github",
                    )
                )
            else:
                access.permission = permission
                access.synced_at = _now()
        for stale in current.values():  # access revoked on GitHub
            await self.session.delete(stale)
        await self.session.flush()
        logger.info("auth.access_synced", user=user.login, repositories=len(seen))
        return len(seen)

    async def grant_access(
        self, user: User, repository: Repository, permission: str
    ) -> RepositoryAccess:
        if permission not in _PERMISSION_ORDER:
            raise ValidationError("permission must be read, write or admin.")
        access = (
            await self.session.execute(
                select(RepositoryAccess).where(
                    RepositoryAccess.user_id == user.id,
                    RepositoryAccess.repository_id == repository.id,
                )
            )
        ).scalar_one_or_none()
        if access is None:
            access = RepositoryAccess(user_id=user.id, repository_id=repository.id, source="manual")
            self.session.add(access)
        access.permission = permission
        access.source = "manual"
        await self.session.flush()
        return access


class AccessService:
    """Authorisation checks for repository-scoped resources."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def permission_for(self, principal: Principal, repository_id: UUID) -> str | None:
        if principal.is_admin:
            return "admin"
        access = (
            await self.session.execute(
                select(RepositoryAccess.permission).where(
                    RepositoryAccess.user_id == principal.user.id,
                    RepositoryAccess.repository_id == repository_id,
                )
            )
        ).scalar_one_or_none()
        return access

    async def visible_repositories(self, principal: Principal) -> list[tuple[Repository, str]]:
        if principal.is_admin:
            rows = await self.session.execute(select(Repository).order_by(Repository.full_name))
            return [(r, "admin") for r in rows.scalars()]
        result = await self.session.execute(
            select(Repository, RepositoryAccess.permission)
            .join(RepositoryAccess, RepositoryAccess.repository_id == Repository.id)
            .where(RepositoryAccess.user_id == principal.user.id)
            .order_by(Repository.full_name)
        )
        return [(r, p) for r, p in result.all()]
