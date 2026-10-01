"""API v1 master router aggregating domain endpoints."""

from fastapi import APIRouter

from prpilot.api.v1.jobs import router as jobs_router
from prpilot.api.v1.repositories import router as repositories_router
from prpilot.api.v1.runs import router as runs_router
from prpilot.api.v1.tasks import router as tasks_router
from prpilot.api.v1.webhooks import router as webhooks_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(tasks_router)
api_v1_router.include_router(runs_router)
api_v1_router.include_router(jobs_router)
api_v1_router.include_router(webhooks_router)
api_v1_router.include_router(repositories_router)
