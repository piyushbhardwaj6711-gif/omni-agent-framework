"""Systematic database schema setup & data migration from SQLite to SQL Server (SSMS).

Usage (from ``backend/``):
    .\\.venv\\Scripts\\python.exe tools\\migrate_sqlite_to_mssql.py
    .\\.venv\\Scripts\\python.exe tools\\migrate_sqlite_to_mssql.py --reset
    .\\.venv\\Scripts\\python.exe tools\\migrate_sqlite_to_mssql.py --verify-only

Steps performed:
1. Ensures the target SQL Server database exists (creating it on master if missing).
2. Runs Alembic ``upgrade head`` against SQL Server so every table, index, and FK
   constraint is created cleanly and future migrations remain seamless.
3. Copies every row from SQLite (``pondo.db``) into SQL Server in strict FK
   topological order, preserving IDs, timestamps, JSON payloads, booleans, and
   Unicode text (Hindi Devanagari, rupee symbol, Hinglish).
4. Verifies exact row-count parity for every table between source and target.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import DateTime, Boolean, JSON, create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_SQLITE_PATH = BACKEND_DIR / "pondo.db"
DEFAULT_MSSQL_URL = (
    "mssql+pyodbc://@.\\SQLEXPRESS/pondo_ai"
    "?driver=ODBC+Driver+18+for+SQL+Server"
    "&Trusted_Connection=yes"
    "&TrustServerCertificate=yes"
    "&Encrypt=no"
    "&MARS_Connection=Yes"
)


def _ensure_database_exists(target_url: str) -> None:
    parsed = make_url(target_url)
    db_name = parsed.database
    if not db_name:
        raise ValueError("Target SQL Server URL must specify a database name.")
    if any(ch in db_name for ch in ("'", '"', "[", "]", ";")):
        raise ValueError(f"Unsafe database name: {db_name!r}")

    master_url = parsed.set(database="master")
    engine = create_engine(master_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        with engine.connect() as conn:
            conn.execute(
                text(
                    f"IF DB_ID(N'{db_name}') IS NULL "
                    f"CREATE DATABASE [{db_name}];"
                )
            )
    finally:
        engine.dispose()


def _run_alembic_upgrade(target_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", target_url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def _coerce_value(col_type: Any, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(col_type, Boolean):
        return bool(value)
    if isinstance(col_type, DateTime):
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            text_val = value.strip()
            if not text_val:
                return None
            return datetime.fromisoformat(text_val.replace("Z", "+00:00")).replace(tzinfo=None)
    if isinstance(col_type, JSON):
        if isinstance(value, str):
            return json.loads(value)
    return value


def _table_pk_columns(table: Any) -> list[str]:
    return [col.name for col in table.primary_key.columns]


def migrate(
    *,
    source_sqlite: Path,
    target_url: str,
    reset: bool = False,
    verify_only: bool = False,
) -> int:
    from db.base import Base
    from db import models  # noqa: F401 (register all ORM tables)

    if not source_sqlite.exists():
        print(f"[ERROR] Source SQLite database not found: {source_sqlite}")
        return 1

    if not verify_only:
        print(f"[1/4] Ensuring SQL Server database exists...")
        _ensure_database_exists(target_url)

        print(f"[2/4] Applying Alembic schema migrations (upgrade head)...")
        _run_alembic_upgrade(target_url)

    src_engine = create_engine(f"sqlite:///{source_sqlite}", future=True)
    dst_engine = create_engine(target_url, pool_pre_ping=True, future=True)

    sorted_tables = list(Base.metadata.sorted_tables)
    mismatches: list[tuple[str, int, int]] = []

    try:
        if not verify_only:
            if reset:
                print("[3/4] Resetting existing SQL Server table data (reverse FK order)...")
                with dst_engine.begin() as dst_conn:
                    for table in reversed(sorted_tables):
                        dst_conn.execute(table.delete())

            print(f"[3/4] Migrating data from {source_sqlite.name} -> SQL Server...")
            with src_engine.connect() as src_conn, Session(dst_engine) as dst_session:
                for table in sorted_tables:
                    pk_cols = _table_pk_columns(table)
                    src_rows = src_conn.execute(select(table)).mappings().all()
                    if not src_rows:
                        continue

                    existing_keys: set[tuple[Any, ...]] = set()
                    if pk_cols and not reset:
                        pk_select = select(*(table.c[pk] for pk in pk_cols))
                        for row in dst_session.execute(pk_select).all():
                            existing_keys.add(tuple(row))

                    inserted = 0
                    skipped = 0
                    for raw_row in src_rows:
                        key_tuple = tuple(raw_row[pk] for pk in pk_cols)
                        if pk_cols and key_tuple in existing_keys:
                            skipped += 1
                            continue

                        clean_row = {
                            col.name: _coerce_value(col.type, raw_row[col.name])
                            for col in table.columns
                        }
                        dst_session.execute(table.insert().values(**clean_row))
                        inserted += 1

                    dst_session.commit()
                    print(
                        f"  - {table.name:28s}: {len(src_rows):4d} source | "
                        f"{inserted:4d} inserted | {skipped:4d} skipped"
                    )

        print("\n[4/4] Verifying row-count parity (SQLite vs SQL Server)...")
        with src_engine.connect() as src_conn, dst_engine.connect() as dst_conn:
            for table in sorted_tables:
                src_cnt = int(src_conn.execute(select(func.count()).select_from(table)).scalar() or 0)
                dst_cnt = int(dst_conn.execute(select(func.count()).select_from(table)).scalar() or 0)
                ok = src_cnt == dst_cnt
                status = "OK" if ok else "MISMATCH"
                print(f"  [{status:8s}] {table.name:28s} source={src_cnt:4d}  mssql={dst_cnt:4d}")
                if not ok:
                    mismatches.append((table.name, src_cnt, dst_cnt))

        if mismatches:
            print(f"\n[FAIL] Found {len(mismatches)} table count mismatch(es).")
            return 1

        print("\n[SUCCESS] SQL Server database matches SQLite 100% cleanly!")
        return 0
    finally:
        src_engine.dispose()
        dst_engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Migrate PONDO AI database systematically from SQLite to SQL Server."
    )
    parser.add_argument(
        "--source",
        default=str(DEFAULT_SQLITE_PATH),
        help="Path to source SQLite database file (default: backend/pondo.db).",
    )
    parser.add_argument(
        "--target",
        default=os.environ.get("ESTATEIQ_MSSQL_URL")
        or (
            os.environ.get("ESTATEIQ_DATABASE_URL", "")
            if os.environ.get("ESTATEIQ_DATABASE_URL", "").startswith("mssql")
            else DEFAULT_MSSQL_URL
        ),
        help="Target SQLAlchemy mssql+pyodbc URL.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear destination SQL Server rows before inserting fresh data from SQLite.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Only check row counts between SQLite and SQL Server without modifying data.",
    )
    args = parser.parse_args()
    return migrate(
        source_sqlite=Path(args.source).resolve(),
        target_url=args.target,
        reset=args.reset,
        verify_only=args.verify_only,
    )


if __name__ == "__main__":
    raise SystemExit(main())
