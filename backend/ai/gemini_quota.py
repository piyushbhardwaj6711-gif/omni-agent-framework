"""Same-host Gemini request budget. No prompts, responses or credentials on disk."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import tempfile
import time

from sqlalchemy.engine import make_url

from config.settings import settings


def _directory():
    if settings.database_url:
        url = make_url(settings.database_url)
        if url.get_backend_name() == "sqlite" and url.database not in ("", None, ":memory:"):
            return Path(url.database).resolve().parent / ".pondo-gemini"
    return Path(tempfile.gettempdir()) / "pondo-gemini"


class SharedQuota:
    """An atomic rolling window across processes, separate from chat transactions."""

    def __init__(self, directory=None):
        self.directory = directory

    def reserve(self, endpoint, limit, units=1):
        if not 1 <= units <= limit:
            return 60.0
        return self._record(endpoint, limit, 0, units)

    def pause(self, endpoint, seconds):
        self._record(endpoint, 0, seconds)

    def _record(self, endpoint, limit, pause, units=1):
        directory = self.directory or _directory()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        bucket = sha256((settings.gemini_api_key.strip() + "\0" + endpoint).encode()).digest()
        # Use a new, short-lived connection per reservation. No DB lock during HTTP.
        with closing(sqlite3.connect(directory / "usage.sqlite3", timeout=.5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS usage "
                       "(bucket BLOB, expires REAL, paused INTEGER)")
            now = time.time()
            db.execute("DELETE FROM usage WHERE expires <= ?", (now,))
            if pause:
                db.execute("INSERT INTO usage VALUES (?, ?, 1)", (bucket, now + pause))
                return 0
            rows = db.execute("SELECT expires, paused FROM usage WHERE bucket=? ORDER BY expires",
                              (bucket,)).fetchall()
            starts = [end for end, paused in rows if not paused]
            resume = max((end for end, paused in rows if paused), default=now)
            if len(starts) + units > limit:
                resume = max(resume, starts[len(starts) + units - limit - 1])
            if resume > now:
                return resume - now
            db.executemany("INSERT INTO usage VALUES (?, ?, 0)", [(bucket, now + 60)] * units)
            return 0
