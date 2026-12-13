"""GitHub Webhook API router."""

from fastapi import APIRouter, Depends, Header, Request, status

from prpilot.api.dependencies import get_github_service
from prpilot.schemas.webhook import WebhookResponse
from prpilot.services.github_service import GitHubService

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post(
    "/github",
    response_model=WebhookResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Receive GitHub webhooks",
    description="Validates HMAC-SHA256 signature, ensures delivery idempotency, and routes event.",
)
async def handle_github_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(None, alias="X-Hub-Signature-256"),
    x_github_event: str = Header(..., alias="X-GitHub-Event"),
    x_github_delivery: str = Header(..., alias="X-GitHub-Delivery"),
    service: GitHubService = Depends(get_github_service),
) -> WebhookResponse:
    """Handle incoming GitHub webhook event with signature verification and deduplication."""
    raw_payload = await request.body()

    result = await service.handle_webhook(
        delivery_id=x_github_delivery,
        event=x_github_event,
        raw_payload=raw_payload,
        signature_header=x_hub_signature_256,
    )

    return WebhookResponse(
        status=result["status"],
        delivery_id=result["delivery_id"],
        event=result["event"],
        message=result.get("message"),
        task_id=result.get("task_id"),
        review_id=result.get("review_id"),
    )
