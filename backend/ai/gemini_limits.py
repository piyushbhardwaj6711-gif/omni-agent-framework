"""Worker and shared host backpressure for Gemini. No messaging or agent action is retried."""
from collections import Counter, OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import wraps
import hashlib
import json
import logging
import math
import random
import sqlite3
from threading import Condition, Lock
import time

import httpx

from ai.gemini_quota import SharedQuota
from config.settings import settings

log = logging.getLogger(__name__)
_deadline = ContextVar("gemini_turn_deadline", default=None)
_workspace = ContextVar("gemini_knowledge_workspace", default=None)


class GeminiUnavailableError(Exception):
    """Fall back to local evidence when the provider cannot serve this turn."""


def turn_budget(fn):
    """Share a single provider deadline across planning, retrieval and rendering."""
    @wraps(fn)
    def bounded(*args, **kwargs):
        if _deadline.get() is not None:
            return fn(*args, **kwargs)
        token = _deadline.set(time.monotonic() + settings.gemini_turn_seconds)
        try:
            return fn(*args, **kwargs)
        finally:
            _deadline.reset(token)
    return bounded


def knowledge_scope(fn):
    @wraps(fn)
    @turn_budget
    def scoped(workspace, *args, **kwargs):
        token = _workspace.set(workspace)
        try:
            return fn(workspace, *args, **kwargs)
        finally:
            _workspace.reset(token)
    return scoped


def _retry_after(response):
    """Parse Retry-After (seconds or HTTP date) and Google RetryInfo."""
    delays = []
    header = response.headers.get("retry-after")
    if header:
        try:
            delays.append(float(header))
        except (TypeError, ValueError):
            try:
                delays.append((parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    try:
        for detail in response.json()["error"].get("details", []):
            if isinstance(detail, dict) and "retryDelay" in detail:
                delays.append(float(str(detail["retryDelay"]).removesuffix("s")))
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return max((n for n in delays if math.isfinite(n) and n > 0), default=0.0)


class _Window:
    def __init__(self):
        self.starts = deque()
        self.resume = 0.0
        self.failures = 0


class GeminiGate:
    """Bound physical HTTP concurrency even if a caller has already timed out."""

    def __init__(self, concurrency, generation_rpm, embedding_rpm, *, shared=None, batch_wait=0):
        self.shared = shared
        self.batch_wait = batch_wait
        self._batch_lock = Lock()
        self._batches = {}
        self.limit = concurrency
        self.rates = {"generateContent": generation_rpm, "batchEmbedContents": embedding_rpm}
        self._windows = {}
        self._condition = Condition()
        self._active = 0
        self._pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="gemini")
        self.counts = Counter()

    def embed_query(self, text, embed_batch):
        """Coalesce simultaneous queries only inside the same workspace/model."""
        workspace = _workspace.get()
        if not self.batch_wait or not workspace:
            return embed_batch([text], query=True)[0]
        key = (workspace, settings.rag_embedding_model, settings.gemini_api_key)
        future = Future()
        with self._batch_lock:
            batch = self._batches.setdefault(key, [])
            leader = not batch
            batch.append((text, future))
            if len(batch) >= 32:
                del self._batches[key]
        deadline = _deadline.get() or (time.monotonic() + settings.gemini_turn_seconds)
        if leader:
            time.sleep(min(self.batch_wait, max(0, deadline - time.monotonic())))
            with self._batch_lock:
                if self._batches.get(key) is batch:
                    del self._batches[key]
            try:
                vectors = embed_batch([question for question, _ in batch], query=True)
                if len(vectors) != len(batch):
                    raise GeminiUnavailableError("Incomplete Gemini query batch.")
            except Exception as exc:
                for _, result in batch:
                    result.set_exception(exc)
            else:
                for (_, result), vector in zip(batch, vectors):
                    result.set_result(vector)
        try:
            return future.result(timeout=max(0, deadline - time.monotonic()))
        except TimeoutError as exc:
            raise GeminiUnavailableError("Gemini query batch timed out.") from exc

    def _reserve(self, endpoint, deadline, units):
        operation = endpoint.rsplit(":", 1)[-1]
        limit = self.rates[operation]
        until = min(deadline, time.monotonic() + 0.75)
        with self._condition:
            window = self._windows.setdefault(endpoint, _Window())
            while True:
                now = time.monotonic()
                while window.starts and window.starts[0] <= now - 60:
                    window.starts.popleft()
                if now < window.resume or len(window.starts) >= limit:
                    self.counts["throttled"] += 1
                    raise GeminiUnavailableError("Gemini quota temporarily unavailable.")
                if now >= until:
                    self.counts["busy"] += 1
                    raise GeminiUnavailableError("Gemini capacity unavailable.")
                if self._active < self.limit:
                    if self.shared is not None:
                        try:
                            delay = self.shared.reserve(endpoint, limit, units)
                        except (sqlite3.Error, OSError) as exc:
                            self.counts["quota_unavailable"] += 1
                            raise GeminiUnavailableError("Shared quota store unavailable.") from exc
                        now = time.monotonic()
                        if delay:
                            # An oversized batch must not block smaller requests.
                            if units == 1:
                                window.resume = max(window.resume, now + delay)
                            self.counts["throttled"] += 1
                            raise GeminiUnavailableError("Shared Gemini budget exhausted.")
                        if now >= deadline:
                            raise GeminiUnavailableError("Gemini deadline elapsed.")
                    self._active += 1
                    window.starts.append(now)
                    self.counts[operation] += 1
                    return window
                self._condition.wait(until - now)

    def _share_pause(self, endpoint, seconds):
        if seconds and self.shared is not None:
            try:
                self.shared.pause(endpoint, seconds)
            except (sqlite3.Error, OSError):
                log.warning("Could not share Gemini cooldown. Local cooldown still active.")

    def _release(self, _future):
        with self._condition:
            self._active -= 1
            self._condition.notify_all()

    def run(self, endpoint, timeout, send, *, units=1):
        deadline = min(time.monotonic() + timeout, _deadline.get() or math.inf)
        for attempt in range(2):
            window = self._reserve(endpoint, deadline, units)
            remaining = max(0.001, deadline - time.monotonic())
            try:
                pending = self._pool.submit(send, remaining)
            except RuntimeError as exc:
                self._release(None)
                raise GeminiUnavailableError("Gemini worker unavailable.") from exc
            cooldown = 0.0
            try:
                status, cooldown, data = self._result(pending, remaining, window, endpoint)
                if status == 200:
                    return data
            finally:
                # Register only after recording any provider cooldown. If the
                # caller expired first, the slot stays occupied until HTTP exits.
                pending.add_done_callback(self._release)
            log.warning("Gemini %s result=%s cooldown=%.1fs", endpoint, status, cooldown)
            delay = random.uniform(0.15, 0.35)
            if (attempt or cooldown or not pending.done() or
                    time.monotonic() + delay + 0.25 >= deadline):
                break
            time.sleep(delay)
        raise GeminiUnavailableError(f"Gemini temporarily unavailable ({status}).")

    def _late_response(self, future, window, endpoint):
        # A provider can finish after the caller used a local answer. Its
        # throttling signal still applies to subsequent requests on every worker.
        if future.cancelled() or future.exception() is not None:
            return
        response = future.result()
        if response.status_code not in (429, 503):
            return
        delay = _retry_after(response) or (30 if response.status_code == 429 else 0)
        if delay:
            with self._condition:
                self.counts["late_cooldown"] += 1
                window.resume = max(window.resume, time.monotonic() + delay)
                self._condition.notify_all()
            self._share_pause(endpoint, delay)

    def _result(self, pending, remaining, window, endpoint):
        cooldown = 0.0
        try:
            response = pending.result(timeout=remaining)
            status = response.status_code
            if status == 200:
                with self._condition:
                    window.failures = 0
                    self.counts["success"] += 1
                try:
                    return status, 0, response.json()
                except ValueError as exc:
                    raise GeminiUnavailableError("Invalid Gemini response.") from exc
            if status not in (408, 429, 500, 502, 503, 504):
                raise GeminiUnavailableError(f"Gemini HTTP {status}")
            cooldown = _retry_after(response)
        except TimeoutError:
            pending.add_done_callback(lambda f: self._late_response(f, window, endpoint))
            status = "timeout"
        except httpx.TimeoutException:
            status = "timeout"
        except httpx.TransportError:
            status = "transport"
        with self._condition:
            window.failures += 1
            self.counts[str(status)] += 1
            if status == 429:
                cooldown = cooldown or 30.0
            elif window.failures >= 2:
                cooldown = max(cooldown, min(30, 2 ** min(window.failures, 5)))
            window.resume = max(window.resume, time.monotonic() + cooldown)
            if cooldown:
                self._condition.notify_all()
        self._share_pause(endpoint, cooldown)
        return status, cooldown, None


class KnowledgeCache:
    """Collapse simultaneous identical, read-only work. Keys contain no plaintext."""
    def __init__(self, capacity=512, ttl=300):
        self.capacity, self.ttl = capacity, ttl
        self._lock = Lock()
        self._inflight = {}
        self._entries = OrderedDict()

    def get(self, key, calculate):
        workspace = _workspace.get()
        if not workspace:
            return calculate()
        identity = (workspace, settings.gemini_api_key, settings.gemini_model,
                    settings.rag_embedding_model, key)
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).digest()
        with self._lock:
            entry = self._entries.get(digest)
            if entry and entry[0] > time.monotonic():
                self._entries.move_to_end(digest)
                return entry[1]
            flight = self._inflight.get(digest)
            leader = flight is None
            if leader:
                flight = self._inflight[digest] = Future()
        if not leader:
            remaining = max(0, (_deadline.get() or math.inf) - time.monotonic())
            try:
                return flight.result(timeout=min(remaining, settings.gemini_turn_seconds))
            except TimeoutError as exc:
                raise GeminiUnavailableError("Shared Gemini lookup timed out.") from exc
        try:
            value = calculate()
            if value is not None:
                with self._lock:
                    self._entries[digest] = (time.monotonic() + self.ttl, value)
                    self._entries.move_to_end(digest)
                    while len(self._entries) > self.capacity:
                        self._entries.popitem(last=False)
            flight.set_result(value)
            return value
        except BaseException as exc:
            flight.set_exception(exc)
            raise
        finally:
            with self._lock:
                del self._inflight[digest]


gate = GeminiGate(settings.gemini_max_concurrent, settings.gemini_generation_rpm,
                  settings.gemini_embedding_rpm, shared=SharedQuota(), batch_wait=.08)
knowledge_cache = KnowledgeCache()
