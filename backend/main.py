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
from api.routes import conversations, dashboard, leads, properties, knowledge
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
    import asyncio
    import logging
    import os
    import threading
    import time
    from connectors.whatsapp import bridge as wa_bridge
    from connectors.whatsapp.scheduler import start_background_scheduler, stop_background_scheduler
    from connectors.whatsapp.queue import worker
    from db.base import get_engine
    from sqlalchemy import text
    async def supervise():
        engine=get_engine()
        while engine is not None:
            lock = task = None
            try:
                if engine.dialect.name=="postgresql":
                    lock=await asyncio.to_thread(engine.connect)
                    acquired=await asyncio.to_thread(lock.scalar,text("select pg_try_advisory_lock(728451113)"))
                    lock.commit()
                    if not acquired:
                        lock.close()
                        lock=None
                        await asyncio.sleep(10)
                        continue
                start_background_scheduler(poll_seconds=15.0)
                task=asyncio.create_task(worker(),name="whatsapp-batches")
                while not task.done():
                    await asyncio.sleep(5)
                    if lock is not None:
                        await asyncio.to_thread(lock.scalar,text("select 1"))
                        lock.commit()
            except Exception as exc:
                logging.getLogger(__name__).error("Worker lease lost (%s)",type(exc).__name__)
            finally:
                if task:
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
                    await stop_background_scheduler()
                if lock is not None:
                    # Close the physical session, never pool a held advisory lock.
                    lock.invalidate()
                    lock.close()
            await asyncio.sleep(5)
    leader=asyncio.create_task(supervise()) if settings.run_background_workers else None
    if not settings.is_production:
        from auth.email import ensure_dev_mail_sink_running
        ensure_dev_mail_sink_running()

    def _autostart_and_reconcile_wa_bridge() -> None:
        from db.base import open_session
        from db.models import WhatsAppConnection
        from connectors.whatsapp import service as wa_service

        ws_ids: list[str] = []
        sess = open_session()
        if sess is not None:
            try:
                rows = (
                    sess.query(WhatsAppConnection)
                    .filter(WhatsAppConnection.waba_id == "wa_web_bridge")
                    .all()
                )
                ws_ids = [r.workspace_id for r in rows if r.status in ("connected", "pending")]
            except Exception:
                ws_ids = []
            finally:
                sess.close()

        if not ws_ids and not wa_bridge.has_paired_sessions_on_disk():
            return
        try:
            wa_bridge.ensure_bridge_running()
        except Exception:
            return
        # Poll briefly so DB reflects live connected/disconnected state right after boot.
        deadline = time.time() + 18.0
        pending = set(ws_ids)
        while pending and time.time() < deadline:
            for ws_id in list(pending):
                try:
                    snap = wa_bridge.get_session_status(ws_id)
                except Exception:
                    continue
                st = str(snap.get("status") or "")
                if st in ("connected", "disconnected", "expired", "error"):
                    sync_db = open_session()
                    if sync_db is not None:
                        try:
                            wa_service._sync_bridge_connection_state(
                                sync_db, workspace_id=ws_id, bridge_snap=snap
                            )
                        except Exception:
                            pass
                        finally:
                            sync_db.close()
                    pending.discard(ws_id)
            if pending:
                time.sleep(1.5)

    if not settings.is_production and settings.whatsapp_bridge_autostart and not wa_bridge._is_test_runtime():
        threading.Thread(
            target=_autostart_and_reconcile_wa_bridge,
            name="wa-bridge-startup-sync",
            daemon=True,
        ).start()
    try:
        yield
    finally:
        if leader:
            leader.cancel()
            await asyncio.gather(leader,return_exceptions=True)
        wa_bridge.stop_bridge_if_owned()
    if not settings.is_production:
        from auth.email import stop_dev_mail_sink
        stop_dev_mail_sink()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description="AI Business Operating Platform — secure multi-workspace intelligence.",
    debug=False if settings.is_production else settings.debug,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)

# Multi-tenancy context middleware (inner)
app.add_middleware(TenantMiddleware)


@app.middleware("http")
async def security_headers_middleware(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.is_production or request.url.scheme == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    path = request.url.path or ""
    if path.startswith("/api/auth") or path.startswith("/api/connectors/whatsapp"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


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
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Accept",
        "Authorization",
        "Content-Type",
        "X-CSRF-Token",
        "X-Tenant-ID",
        "X-Setup-Token",
        "X-Bridge-Secret",
        "X-Requested-With",
    ],
)

# Register route modules under /api
app.include_router(auth_router.router, prefix=settings.api_prefix)
app.include_router(agent_builder_router.router, prefix=settings.api_prefix)
app.include_router(connectors_router.router, prefix=settings.api_prefix)
app.include_router(workspaces_router.router, prefix=settings.api_prefix)
app.include_router(conversations.router, prefix=settings.api_prefix)
app.include_router(leads.router, prefix=settings.api_prefix)
app.include_router(knowledge.router, prefix=settings.api_prefix)
app.include_router(properties.router, prefix=settings.api_prefix)
app.include_router(dashboard.router, prefix=settings.api_prefix)


@app.get("/", tags=["system"])
def root() -> dict[str, str]:
    info: dict[str, str] = {
        "name": settings.app_name,
        "version": settings.version,
        "status": "running",
        "mode": settings.environment,
        "provider": "gemini-configured" if settings.gemini_api_key.strip() else "offline",
    }
    if not settings.is_production:
        info["docs_url"] = "/docs"
    return info


@app.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "version": settings.version,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
