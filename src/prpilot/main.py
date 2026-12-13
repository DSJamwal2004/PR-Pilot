"""PR-Pilot FastAPI application entrypoint."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.error_handlers import register_error_handlers
from prpilot.api.v1.router import api_v1_router
from prpilot.core.config import get_settings
from prpilot.core.logging import configure_logging
from prpilot.db.session import db_manager, get_db_session

STATIC_DIR = Path(__file__).parent / "web" / "static"

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' "
    "https://avatars.githubusercontent.com data:; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self' https://github.com"
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan managing database connections."""
    settings = get_settings()
    configure_logging(settings)
    settings.validate_runtime()
    yield
    await db_manager.close()


def create_app() -> FastAPI:
    """Application factory for PR-Pilot API."""
    settings = get_settings()
    app = FastAPI(
        title="PR-Pilot API",
        description=(
            "AI pull request review assistant. Reviews are advisory: PR-Pilot never "
            "approves, merges or closes pull requests."
        ),
        version="0.2.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    register_error_handlers(app)
    app.include_router(api_v1_router)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
        )

    @app.middleware("http")
    async def security_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > settings.max_request_bytes:
            return JSONResponse(
                status_code=413,
                content={"error": "PAYLOAD_TOO_LARGE", "message": "Request body too large."},
            )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Content-Security-Policy", CSP)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        elif request.url.path.startswith("/app"):
            # Revalidate the UI on every load so upgrades are picked up immediately.
            response.headers.setdefault("Cache-Control", "no-cache")
        if settings.public_base_url.startswith("https://"):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    @app.get("/health/live", tags=["health"])
    def live_check() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def ready_check(
        session: AsyncSession = Depends(get_db_session),
    ) -> dict[str, str | bool]:
        from fastapi import HTTPException

        try:
            await session.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Database unavailable") from exc

        if get_settings().enable_issue_agent:
            # Docker is only needed for the experimental issue agent's sandbox.
            try:
                import docker

                docker.from_env().ping()
            except Exception as exc:
                raise HTTPException(status_code=503, detail="Docker unavailable") from exc

        return {"status": "ok", "ready": True}

    if STATIC_DIR.is_dir():
        app.mount("/app", StaticFiles(directory=STATIC_DIR, html=True), name="web")

        @app.get("/", include_in_schema=False)
        def root() -> RedirectResponse:
            return RedirectResponse("/app/")

    return app


app = create_app()
