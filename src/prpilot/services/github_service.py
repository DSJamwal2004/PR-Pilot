"""GitHub application service coordinating authentication, webhooks, and repository ingestion."""

import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings, get_settings
from prpilot.core.errors import (
    GitHubWebhookError,
    RepositoryNotFoundError,
)
from prpilot.db.models.repository import Repository
from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.db.repositories.webhook_delivery_repository import WebhookDeliveryRepository
from prpilot.git.manager import GitManager
from prpilot.git.workspace import WorkspaceManager
from prpilot.github.client import GitHubClient
from prpilot.github.security import verify_webhook_signature
from prpilot.schemas.task import TaskCreate
from prpilot.services.task_service import TaskService

logger = structlog.get_logger(__name__)


class GitHubService:
    """Service layer managing GitHub integrations and repository workflows."""

    def __init__(
        self,
        session: AsyncSession,
        github_client: GitHubClient,
        git_manager: GitManager | None = None,
        workspace_manager: WorkspaceManager | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.client = github_client
        self.git_manager = git_manager or GitManager()
        self.workspace_manager = workspace_manager or WorkspaceManager()
        self.settings = settings or get_settings()

        self.repo_repository = RepositoryRepository(session)
        self.delivery_repository = WebhookDeliveryRepository(session)
        self.task_service = TaskService(session)

    async def handle_webhook(
        self,
        delivery_id: str,
        event: str,
        raw_payload: bytes,
        signature_header: str | None,
    ) -> dict[str, Any]:
        """Validate, verify, deduplicate, and process an incoming GitHub webhook."""
        # 1. Verify cryptographic signature
        webhook_secret = (
            self.settings.github_webhook_secret.get_secret_value()
            if self.settings.github_webhook_secret
            else None
        )
        if not webhook_secret or not verify_webhook_signature(
            raw_payload,
            webhook_secret,
            signature_header,
        ):
            logger.warning(
                "github.webhook.invalid_signature",
                delivery_id=delivery_id,
                gh_event=event,
            )
            raise GitHubWebhookError(
                "Invalid or missing GitHub webhook signature.",
                {"delivery_id": delivery_id, "event": event},
            )

        # 2. Check for duplicate delivery (idempotency)
        existing_delivery = await self.delivery_repository.get_by_delivery_id(delivery_id)
        if existing_delivery:
            logger.info("github.webhook.duplicate", delivery_id=delivery_id, gh_event=event)
            return {
                "status": "duplicate",
                "delivery_id": delivery_id,
                "event": event,
                "message": "Webhook delivery already processed.",
            }

        payload_hash = hashlib.sha256(raw_payload).hexdigest()

        # Parse JSON safely
        try:
            payload: dict[str, Any] = json.loads(raw_payload.decode("utf-8"))
        except Exception as exc:
            logger.error("github.webhook.malformed_json", delivery_id=delivery_id)
            await self.delivery_repository.record_delivery(
                delivery_id=delivery_id,
                event=event,
                action=None,
                payload_hash=payload_hash,
                status="failed",
            )
            raise GitHubWebhookError("Malformed JSON webhook payload.") from exc

        action = payload.get("action")
        logger.info(
            "github.webhook.received",
            delivery_id=delivery_id,
            gh_event=event,
            action=action,
        )

        # 3. Event routing
        if event == "ping":
            await self.delivery_repository.record_delivery(
                delivery_id=delivery_id,
                event=event,
                action=action,
                payload_hash=payload_hash,
                status="processed",
            )
            return {
                "status": "pong",
                "delivery_id": delivery_id,
                "event": event,
                "message": "Ping acknowledged successfully.",
            }

        if event == "issues":
            return await self._handle_issues_event(
                delivery_id=delivery_id,
                payload=payload,
                payload_hash=payload_hash,
            )

        if event in ("installation", "installation_repositories"):
            return await self._handle_installation_event(
                delivery_id=delivery_id,
                event=event,
                payload=payload,
                payload_hash=payload_hash,
            )

        # Unsupported event: acknowledge and record without failing
        await self.delivery_repository.record_delivery(
            delivery_id=delivery_id,
            event=event,
            action=action,
            payload_hash=payload_hash,
            status="ignored",
        )
        return {
            "status": "ignored",
            "delivery_id": delivery_id,
            "event": event,
            "message": "Unsupported or unhandled webhook event.",
        }

    async def _handle_issues_event(
        self,
        delivery_id: str,
        payload: dict[str, Any],
        payload_hash: str,
    ) -> dict[str, Any]:
        """Handle issue events, triggering agent task creation on 'labeled' action."""
        action = payload.get("action")
        label = payload.get("label", {})
        label_name = label.get("name") if isinstance(label, dict) else None

        # Only 'labeled' with 'pr-pilot' triggers task ingestion
        if action != "labeled" or label_name != "pr-pilot":
            await self.delivery_repository.record_delivery(
                delivery_id=delivery_id,
                event="issues",
                action=action,
                payload_hash=payload_hash,
                status="ignored",
            )
            return {
                "status": "ignored",
                "delivery_id": delivery_id,
                "event": "issues",
                "message": f"Action '{action}' with label '{label_name}' ignored.",
            }

        repo_data = payload.get("repository", {})
        github_repo_id = int(repo_data["id"])
        owner = str(repo_data.get("owner", {}).get("login", ""))
        name = str(repo_data.get("name", ""))
        full_name = str(repo_data.get("full_name", f"{owner}/{name}"))
        clone_url = str(repo_data.get("clone_url", ""))
        default_branch = str(repo_data.get("default_branch", "main"))
        installation_id = int(payload.get("installation", {}).get("id", 0))

        # Register or update repository record
        if installation_id:
            await self.repo_repository.upsert(
                github_repo_id=github_repo_id,
                owner=owner,
                name=name,
                full_name=full_name,
                clone_url=clone_url,
                default_branch=default_branch,
                installation_id=installation_id,
            )

        issue_data = payload.get("issue", {})
        issue_number = int(issue_data["number"])
        title = str(issue_data.get("title", ""))
        body = str(issue_data.get("body") or "")
        author = str(issue_data.get("user", {}).get("login", ""))

        # Deduplication key for idempotent task creation
        dedupe_key = f"github-issue-{full_name}-{issue_number}"

        task_create = TaskCreate(
            repo_id=full_name,
            issue_number=issue_number,
            title=title,
            body=body,
            author=author,
            base_sha=None,  # Will be resolved at execution time to default branch HEAD
            dedupe_key=dedupe_key,
        )

        task, _run, _job = await self.task_service.create_task(task_create)

        await self.delivery_repository.record_delivery(
            delivery_id=delivery_id,
            event="issues",
            action=action,
            payload_hash=payload_hash,
            status="processed",
        )

        logger.info(
            "github.webhook.task_created",
            delivery_id=delivery_id,
            task_id=str(task.id),
            repo=full_name,
            issue=issue_number,
        )

        return {
            "status": "accepted",
            "delivery_id": delivery_id,
            "event": "issues",
            "task_id": task.id,
            "message": "Task and initial agent run created.",
        }

    async def _handle_installation_event(
        self,
        delivery_id: str,
        event: str,
        payload: dict[str, Any],
        payload_hash: str,
    ) -> dict[str, Any]:
        """Handle installation and installation_repositories events."""
        action = payload.get("action")
        installation_id = int(payload.get("installation", {}).get("id", 0))

        if not installation_id:
            await self.delivery_repository.record_delivery(
                delivery_id=delivery_id,
                event=event,
                action=action,
                payload_hash=payload_hash,
                status="ignored",
            )
            return {
                "status": "ignored",
                "delivery_id": delivery_id,
                "event": event,
                "message": "Missing installation ID.",
            }

        repositories = payload.get("repositories", [])
        if event == "installation_repositories":
            repositories = payload.get("repositories_added", [])

        for repo in repositories:
            github_repo_id = int(repo["id"])
            full_name = str(repo["full_name"])
            owner, _, name = full_name.partition("/")
            clone_url = f"https://github.com/{full_name}.git"

            await self.repo_repository.upsert(
                github_repo_id=github_repo_id,
                owner=owner,
                name=name,
                full_name=full_name,
                clone_url=clone_url,
                default_branch="main",
                installation_id=installation_id,
                is_active=(action != "deleted"),
            )

        await self.delivery_repository.record_delivery(
            delivery_id=delivery_id,
            event=event,
            action=action,
            payload_hash=payload_hash,
            status="processed",
        )

        return {
            "status": "processed",
            "delivery_id": delivery_id,
            "event": event,
            "message": f"Installation event '{action}' processed.",
        }

    async def get_or_sync_repository(
        self,
        installation_id: int,
        owner: str,
        repo: str,
    ) -> Repository:
        """Fetch repository details from GitHub API and synchronize with persistence."""
        full_name = f"{owner}/{repo}"
        data = await self.client.get_repository(installation_id, owner, repo)

        return await self.repo_repository.upsert(
            github_repo_id=int(data["id"]),
            owner=owner,
            name=repo,
            full_name=full_name,
            clone_url=str(data.get("clone_url", f"https://github.com/{full_name}.git")),
            default_branch=str(data.get("default_branch", "main")),
            installation_id=installation_id,
            is_active=True,
        )

    async def prepare_repository_workspace(
        self,
        run_id: UUID,
        full_name: str,
        base_sha: str | None = None,
    ) -> Path:
        """Provision workspace and clone repository at the target revision."""
        repo = await self.repo_repository.get_by_full_name(full_name)
        if not repo:
            raise RepositoryNotFoundError(
                f"Repository '{full_name}' is not registered with PR-Pilot.",
                {"full_name": full_name},
            )

        token = await self.client.get_installation_token(repo.installation_id)

        workspace_path = self.workspace_manager.create_workspace(run_id)
        repo_target_dir = self.workspace_manager.get_repo_path(run_id)

        # Clone repository
        await self.git_manager.clone(
            clone_url=repo.clone_url,
            target_dir=repo_target_dir,
            token=token,
            branch=repo.default_branch if not base_sha else None,
            base_sha=base_sha,
        )

        # Synchronize sandbox view (copy minus .git)
        self.workspace_manager.sync_sandbox_view(run_id)

        return workspace_path
