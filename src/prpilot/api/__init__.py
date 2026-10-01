"""PR-Pilot API package."""

from prpilot.api.dependencies import get_task_service
from prpilot.api.error_handlers import register_error_handlers
from prpilot.api.v1.router import api_v1_router

__all__ = [
    "api_v1_router",
    "get_task_service",
    "register_error_handlers",
]
