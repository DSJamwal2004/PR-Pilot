"""Repository for WebhookDelivery entities."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.webhook_delivery import WebhookDelivery
from prpilot.db.repositories.base import BaseRepository


class WebhookDeliveryRepository(BaseRepository[WebhookDelivery]):
    """Data access repository for WebhookDeliveries."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, WebhookDelivery)

    async def get_by_delivery_id(self, delivery_id: str) -> WebhookDelivery | None:
        """Find a webhook delivery by its unique GitHub delivery GUID."""
        result = await self.session.execute(
            select(WebhookDelivery).where(WebhookDelivery.delivery_id == delivery_id)
        )
        return result.scalar_one_or_none()

    async def record_delivery(
        self,
        delivery_id: str,
        event: str,
        action: str | None,
        payload_hash: str,
        status: str = "processed",
    ) -> WebhookDelivery:
        """Record a newly received webhook delivery."""
        delivery = WebhookDelivery(
            delivery_id=delivery_id,
            event=event,
            action=action,
            payload_hash=payload_hash,
            status=status,
        )
        return await self.add(delivery)
