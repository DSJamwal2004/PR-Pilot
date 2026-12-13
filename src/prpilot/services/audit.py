"""Append-only audit trail for security-relevant and externally consequential actions."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.review import AuditEvent

logger = structlog.get_logger(__name__)


async def record_audit(
    session: AsyncSession,
    action: str,
    target_type: str,
    target_id: str,
    actor_user_id: UUID | None = None,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details or {},
            ip=ip,
        )
    )
    logger.info(
        "audit",
        action=action,
        target_type=target_type,
        target_id=target_id,
        actor=str(actor_user_id) if actor_user_id else None,
    )
    await session.flush()
