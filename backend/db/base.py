"""Database engine, declarative base, session factory, and startup helpers.

SQLite is the fallback for zero-setup tests; the same schema runs natively on
Microsoft SQL Server (SSMS / pyodbc) and PostgreSQL by pointing
``ESTATEIQ_DATABASE_URL`` at the target connection URL.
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

    if settings.is_production:
        from sqlalchemy import inspect
        for table, column in (("whatsapp_setup", "state"), ("whatsapp_signup_states", "expires_at"), ("workspaces", "tenant_restricted"), ("whatsapp_customers", "unknown_delivery_id")):
            if not inspect(engine).has_table(table) or column not in {c["name"] for c in inspect(engine).get_columns(table)}:
                raise RuntimeError("Apply alembic upgrade head before serving traffic.")
        if not inspect(engine).has_table("inbound_turns") or not {
            "lease_token", "lease_until", "dispatch_state"
        } <= {c["name"] for c in inspect(engine).get_columns("inbound_turns")}:
            raise RuntimeError("Apply alembic upgrade head before serving traffic.")
        return
    from sqlalchemy import inspect
    if inspect(engine).has_table("sales_leads") or (inspect(engine).has_table("workspaces")
            and "broker_alert_email" not in {c["name"] for c in inspect(engine).get_columns("workspaces")}):
        raise RuntimeError("Upgrade this installation with alembic upgrade head before starting.")
    Base.metadata.create_all(bind=engine)
    _ensure_additive_columns(engine)
    _seed_demo_workspace()


def _ensure_additive_columns(engine: Engine) -> None:
    """Idempotently add additive columns to existing tables for local upgrades."""
    from sqlalchemy import inspect, text

    dialect = engine.dialect.name
    inspector = inspect(engine)

    def _add_column_sql(table: str, col_name: str, sqlite_type: str, mssql_type: str) -> str:
        if dialect == "mssql":
            return f"ALTER TABLE [{table}] ADD [{col_name}] {mssql_type}"
        return f"ALTER TABLE {table} ADD COLUMN {col_name} {sqlite_type}"

    for table, column, kind in (("whatsapp_customers", "unknown_delivery_id", "VARCHAR(128)"),
                                ("inbound_turns", "lease_token", "VARCHAR(32)"),
                                ("inbound_turns", "lease_until", "DATETIME"),
                                ("inbound_turns", "dispatch_state", "VARCHAR(20)"),
                                ("wa_batches", "goal", "NVARCHAR(500)"),
                                ("whatsapp_conversations", "operator_message_id", "VARCHAR(128)")):
        if table in inspector.get_table_names() and column not in {c["name"] for c in inspector.get_columns(table)}:
            with engine.begin() as conn:
                sql_type = "TIMESTAMP" if kind == "DATETIME" else "TEXT"
                conn.execute(text(_add_column_sql(table, column, sql_type, kind + " NULL")))

    if "wa_batches" in inspector.get_table_names() and not any(
            c["name"] == "reminder_hours" for c in inspector.get_columns("wa_batches")):
        with engine.begin() as conn:
            conn.execute(text(_add_column_sql("wa_batches", "reminder_hours", "INTEGER", "INT NULL")))

    if "business_answers" in inspector.get_table_names():
        if not any(c["name"] == "retrieval" for c in inspector.get_columns("business_answers")):
            with engine.begin() as conn:
                conn.execute(text(_add_column_sql("business_answers", "retrieval", "JSON", "NVARCHAR(MAX) NULL")))

    if "workspaces" in inspector.get_table_names():
        ws_existing = {col["name"] for col in inspector.get_columns("workspaces")}
        ws_additions = {
            "tenant_restricted": ("BOOLEAN NOT NULL DEFAULT FALSE", "BIT NOT NULL DEFAULT 0"),
            "ai_kill_switch": ("BOOLEAN NOT NULL DEFAULT 0", "BIT NOT NULL DEFAULT 0"),
            "ai_kill_switch_at": ("DATETIME", "DATETIME NULL"),
            "ai_kill_switch_by": ("VARCHAR(64)", "VARCHAR(64) NULL"),
            "ai_kill_switch_reason": ("VARCHAR(300) NOT NULL DEFAULT ''", "NVARCHAR(300) NOT NULL DEFAULT ''"),
        }
        with engine.begin() as conn:
            for col_name, (sqlite_type, mssql_type) in ws_additions.items():
                if col_name not in ws_existing:
                    conn.execute(text(_add_column_sql("workspaces", col_name, sqlite_type, mssql_type)))

    if "whatsapp_scheduled_tasks" in inspector.get_table_names():
        if not any(c["name"] == "sender_key" for c in inspector.get_columns("whatsapp_scheduled_tasks")):
            with engine.begin() as conn:
                conn.execute(text(_add_column_sql("whatsapp_scheduled_tasks", "sender_key",
                                                 "VARCHAR(120)", "VARCHAR(120) NULL")))

    if "whatsapp_connections" in inspector.get_table_names():
        existing = {col["name"] for col in inspector.get_columns("whatsapp_connections")}
        additions = {
            "business_account_status": ("VARCHAR(64)", "VARCHAR(64) NULL"),
            "messaging_capability_status": ("VARCHAR(64)", "VARCHAR(64) NULL"),
            "automation_paused": ("BOOLEAN NOT NULL DEFAULT 0", "BIT NOT NULL DEFAULT 0"),
            "handoff_enabled": ("BOOLEAN NOT NULL DEFAULT 1", "BIT NOT NULL DEFAULT 1"),
            "connected_at": ("DATETIME", "DATETIME NULL"),
        }
        with engine.begin() as conn:
            for col_name, (sqlite_type, mssql_type) in additions.items():
                if col_name not in existing:
                    conn.execute(text(_add_column_sql("whatsapp_connections", col_name, sqlite_type, mssql_type)))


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
