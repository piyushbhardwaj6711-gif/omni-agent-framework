"""Serialize a chat across workers sharing a local lock directory.

Use OS locks, not an open database transaction during provider calls. Workers
must share the directory. These are not distributed locks across replicas.
"""
from contextlib import contextmanager
import errno
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from threading import Lock
import time
from weakref import WeakValueDictionary

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class ChatBusy(TimeoutError):
    """The previous turn is still executing. No new operation has started."""


_locks = WeakValueDictionary()
_guard = Lock()


def _try_lock(handle):
    try:
        if os.name == "nt":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            raise
        return False


@contextmanager
def chat_lock(conversation_id, engine, timeout=30.0):
    key = str(conversation_id)
    deadline = time.monotonic() + timeout
    with _guard:
        local = _locks.setdefault(key, Lock())
    if not local.acquire(timeout=timeout):
        raise ChatBusy()
    try:
        if engine is None:
            yield
            return
        if engine.dialect.name == "sqlite" and engine.url.database not in (None, "", ":memory:"):
            directory = Path(engine.url.database).resolve().parent / ".pondo-chat-locks"
        else:
            directory = Path(tempfile.gettempdir()) / "pondo-chat-locks"
        directory.mkdir(mode=0o700, exist_ok=True)
        # Bound file count to 4096 even for unknown IDs. A collision just
        # queues two chats. Never unlink a file another worker may have open.
        stripe = sha256(key.encode()).hexdigest()[:3]
        with (directory / stripe).open("a+b") as handle:
            while not _try_lock(handle):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ChatBusy()
                time.sleep(min(0.025, remaining))
            # Closing this descriptor also releases the lock on worker death.
            yield
    finally:
        local.release()
