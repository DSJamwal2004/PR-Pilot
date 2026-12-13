"""API v1 master router aggregating domain endpoints."""

from fastapi import APIRouter, Depends

from prpilot.api.security import require_admin
from prpilot.api.v1.auth import router as auth_router
from prpilot.api.v1.jobs import router as jobs_router
from prpilot.api.v1.repositories import router as repositories_router
from prpilot.api.v1.reviews import router as reviews_router
from prpilot.api.v1.runs import router as runs_router
from prpilot.api.v1.tasks import router as tasks_router
from prpilot.api.v1.webhooks import router as webhooks_router

api_v1_router = APIRouter(prefix="/api/v1")

# Webhooks authenticate with the HMAC signature, not a user session.
api_v1_router.include_router(webhooks_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(repositories_router)
api_v1_router.include_router(reviews_router)

# Experimental issue-to-PR agent endpoints: administrators only (audit finding C-1).
_admin = [Depends(require_admin)]
api_v1_router.include_router(tasks_router, dependencies=_admin)
api_v1_router.include_router(runs_router, dependencies=_admin)
api_v1_router.include_router(jobs_router, dependencies=_admin)
