"""PONDO — AI Business Operating Platform (V0 API)."""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure backend root is on sys.path for local imports
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Force registration of AI providers and sales agent
import agents.sales_agent  # noqa: F401
import ai.gemini_provider  # noqa: F401
import ai.mock_provider  # noqa: F401
from agent_builder import router as agent_builder_router
from api.middleware import TenantMiddleware
from api.routes import conversations, dashboard, leads, properties
from auth import router as auth_router
from config.production import validate_production_settings
from config.settings import settings
from connectors import router as connectors_router
from db.base import init_db
from workspaces import router as workspaces_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Fail before accepting traffic rather than running with development
    # defaults in production.
    if settings.is_production:
        validate_production_settings()
    if settings.auth_required and not (settings.jwt_secret or "").strip():
        raise RuntimeError(
            "ESTATEIQ_AUTH_REQUIRED=true requires ESTATEIQ_JWT_SECRET to be set."
        )
    init_db()
    from connectors.whatsapp.scheduler import start_background_scheduler, stop_background_scheduler
    import asyncio
    from connectors.whatsapp.queue import worker
    start_background_scheduler(poll_seconds=15.0)
    batch_worker = asyncio.create_task(worker(), name="whatsapp-batches")
    if not settings.is_production:
        from auth.email import ensure_dev_mail_sink_running
        ensure_dev_mail_sink_running()
    try:
        yield
    finally:
        batch_worker.cancel()
        await asyncio.gather(batch_worker, return_exceptions=True)
        await stop_background_scheduler()
    if not settings.is_production:
        from auth.email import stop_dev_mail_sink
        stop_dev_mail_sink()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description="AI Business Operating Platform — secure multi-workspace intelligence.",
    debug=settings.debug,
    lifespan=lifespan,
)

# Multi-tenancy context middleware (inner)
app.add_middleware(TenantMiddleware)

# CORS middleware for frontend communication (outermost so errors carry CORS headers)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=(
        r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(:\d+)?$"
        if not settings.is_production
        else None
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register route modules under /api
app.include_router(auth_router.router, prefix=settings.api_prefix)
app.include_router(agent_builder_router.router, prefix=settings.api_prefix)
app.include_router(connectors_router.router, prefix=settings.api_prefix)
app.include_router(workspaces_router.router, prefix=settings.api_prefix)
app.include_router(conversations.router, prefix=settings.api_prefix)
app.include_router(leads.router, prefix=settings.api_prefix)
app.include_router(properties.router, prefix=settings.api_prefix)
app.include_router(dashboard.router, prefix=settings.api_prefix)


@app.get("/", tags=["system"])
def root() -> dict[str, str]:
    return {
        "name": settings.app_name,
        "version": settings.version,
        "status": "running",
        "mode": "DEMO / SIMULATED",
        "docs_url": "/docs",
    }


@app.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "version": settings.version,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
