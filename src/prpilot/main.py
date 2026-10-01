"""PR-Pilot FastAPI application entrypoint."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.error_handlers import register_error_handlers
from prpilot.api.v1.router import api_v1_router
from prpilot.db.session import db_manager, get_db_session


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan managing database connections."""
    from prpilot.core.config import get_settings

    settings = get_settings()
    settings.validate_runtime()
    yield
    await db_manager.close()


def create_app() -> FastAPI:
    """Application factory for PR-Pilot API."""
    app = FastAPI(
        title="PR-Pilot API",
        description="Controlled AI software engineering agent persistence and execution API.",
        version="0.1.0",
        lifespan=lifespan,
    )

    register_error_handlers(app)
    app.include_router(api_v1_router)

    @app.get("/health/live", tags=["health"])
    def live_check() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def ready_check(
        session: AsyncSession = Depends(get_db_session),
    ) -> dict[str, str | bool]:
        try:
            from sqlalchemy import text

            await session.execute(text("SELECT 1"))
        except Exception as e:
            from fastapi import HTTPException

            raise HTTPException(status_code=503, detail=f"Database unavailable: {e}")

        try:
            import docker

            client = docker.from_env()
            client.ping()
        except Exception as e:
            from fastapi import HTTPException

            raise HTTPException(status_code=503, detail=f"Docker unavailable: {e}")

        return {"status": "ok", "ready": True}

    return app


app = create_app()
