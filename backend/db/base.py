"""Database engine, declarative base, session factory, and startup helpers.

SQLite is the default for local development; the same schema runs on
PostgreSQL by pointing ``ESTATEIQ_DATABASE_URL`` at a Postgres URL.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Generator, Optional

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config.settings import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Declarative base shared by every ORM model."""


_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker[Session]] = None


def utcnow() -> datetime:
    """Naive UTC timestamp — SQLite stores naive datetimes consistently."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _build_engine() -> Optional[Engine]:
    url = (settings.database_url or "").strip()
    if not url:
        logger.info("No ESTATEIQ_DATABASE_URL configured — persistence disabled.")
        return None

    connect_args = {}
    if url.startswith("sqlite"):
        # SQLite + FastAPI worker threads share the connection.
        connect_args = {"check_same_thread": False}

    engine = create_engine(
        url,
        echo=settings.database_echo,
        pool_pre_ping=True,
        future=True,
        connect_args=connect_args,
    )

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def get_engine() -> Optional[Engine]:
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def get_session_factory() -> Optional[sessionmaker[Session]]:
    global _session_factory
    if _session_factory is None:
        engine = get_engine()
        if engine is None:
            return None
        _session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _session_factory


def open_session() -> Optional[Session]:
    """Return a new session, or ``None`` when persistence is disabled."""
    factory = get_session_factory()
    return factory() if factory is not None else None


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    from fastapi import HTTPException

    session = open_session()
    if session is None:
        raise HTTPException(
            status_code=503,
            detail="Database is not configured.",
        )
    try:
        yield session
    finally:
        session.close()


def get_optional_db() -> Generator[Optional[Session], None, None]:
    """Like :func:`get_db` but yields ``None`` when persistence is disabled."""
    session = open_session()
    try:
        yield session
    finally:
        if session is not None:
            session.close()


def init_db() -> None:
    """Create tables (idempotent) and seed the demo workspace."""
    engine = get_engine()
    if engine is None:
        return

    # Import models so every table is registered on ``Base.metadata``.
    from db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_additive_columns(engine)
    _seed_demo_workspace()


def _ensure_additive_columns(engine: Engine) -> None:
    """Idempotently add additive columns to existing tables for local upgrades."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if "workspaces" in inspector.get_table_names():
        ws_existing = {col["name"] for col in inspector.get_columns("workspaces")}
        ws_additions = {
            "ai_kill_switch": "BOOLEAN NOT NULL DEFAULT 0",
            "ai_kill_switch_at": "DATETIME",
            "ai_kill_switch_by": "VARCHAR(64)",
            "ai_kill_switch_reason": "VARCHAR(300) NOT NULL DEFAULT ''",
        }
        with engine.begin() as conn:
            for col_name, col_type in ws_additions.items():
                if col_name not in ws_existing:
                    conn.execute(
                        text(
                            f"ALTER TABLE workspaces ADD COLUMN {col_name} {col_type}"
                        )
                    )
    if "whatsapp_connections" in inspector.get_table_names():
        existing = {col["name"] for col in inspector.get_columns("whatsapp_connections")}
        additions = {
            "business_account_status": "VARCHAR(64)",
            "messaging_capability_status": "VARCHAR(64)",
            "automation_paused": "BOOLEAN NOT NULL DEFAULT 0",
            "handoff_enabled": "BOOLEAN NOT NULL DEFAULT 1",
            "connected_at": "DATETIME",
        }
        with engine.begin() as conn:
            for col_name, col_type in additions.items():
                if col_name not in existing:
                    conn.execute(
                        text(
                            f"ALTER TABLE whatsapp_connections ADD COLUMN {col_name} {col_type}"
                        )
                    )


def _seed_demo_workspace() -> None:
    """Ensure the existing demo workspace exists so seeded data stays visible."""
    from db.models import Workspace
    from domains.real_estate.mock_data import DEMO_TENANT_ID

    session = open_session()
    if session is None:
        return
    try:
        workspace = session.get(Workspace, str(DEMO_TENANT_ID))
        if workspace is None:
            session.add(
                Workspace(
                    id=str(DEMO_TENANT_ID),
                    name="Kohinoor Realtors",
                    slug="kohinoor-realtors",
                    industry="real_estate",
                )
            )
            session.commit()
            logger.info("Seeded demo workspace %s", DEMO_TENANT_ID)
    except Exception:  # pragma: no cover - seed must never block startup
        session.rollback()
        logger.exception("Failed to seed demo workspace")
    finally:
        session.close()
