"""Network-free tests for request accounting and multi-customer query isolation."""
from concurrent.futures import ThreadPoolExecutor
import multiprocessing as mp
from pathlib import Path
import sys
import tempfile
from threading import Barrier, Event, Lock
import unittest
from unittest.mock import Mock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai.gemini_limits import GeminiGate, GeminiUnavailableError, knowledge_scope
from ai.gemini_quota import SharedQuota
from config.settings import settings


GEN = "sales:generateContent"
EMBED = "search:batchEmbedContents"


def contend(directory, start, results):
    settings.gemini_api_key = "synthetic-same-key"
    gate = GeminiGate(2, 5, 60, shared=SharedQuota(directory))
    send = Mock(return_value=httpx.Response(200, json={"accepted": True}))
    try:
        start.wait(timeout=45)
        for _ in range(6):
            try:
                gate.run(GEN, 1, send)
            except GeminiUnavailableError:
                pass
        results.put((send.call_count, gate.counts["throttled"]))
    finally:
        gate._pool.shutdown()


class SharedQuotaTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.quota = SharedQuota(self.directory)
        fake = patch.object(settings, "gemini_api_key", "synthetic")
        fake.start()
        self.addCleanup(fake.stop)

    def gate(self):
        gate = GeminiGate(3, 12, 60, shared=SharedQuota(self.directory), batch_wait=.08)
        self.addCleanup(gate._pool.shutdown)
        return gate

    def test_four_workers_share_one_limit(self):
        ctx = mp.get_context("spawn")
        start, results = ctx.Barrier(4), ctx.Queue()
        jobs = [ctx.Process(target=contend, args=(self.directory, start, results)) for _ in range(4)]
        for job in jobs:
            job.start()
        try:
            for job in jobs:
                job.join(60)
                self.assertEqual(job.exitcode, 0)
            counts = [results.get(timeout=5) for job in jobs]
            self.assertEqual(sum(pair[0] for pair in counts), 5)
            self.assertEqual(sum(pair[1] for pair in counts), 19)
        finally:
            for job in jobs:
                if job.is_alive():
                    job.terminate()
                    job.join()
            results.close()

    def test_batch_size_key_endpoint_and_expiry(self):
        other = SharedQuota(self.directory)
        with patch("ai.gemini_quota.time.time", return_value=100):
            self.assertEqual(self.quota.reserve(EMBED, 8, 6), 0)
            self.assertEqual(other.reserve(EMBED, 8, 3), 60)
            self.assertEqual(other.reserve(EMBED, 8, 2), 0)
            self.assertEqual(self.quota.reserve(EMBED, 8), 60)
            self.assertEqual(other.reserve(GEN, 8), 0)
            with patch.object(settings, "gemini_api_key", "another"):
                self.assertEqual(other.reserve(EMBED, 8), 0)
        with patch("ai.gemini_quota.time.time", return_value=161):
            self.assertEqual(self.quota.reserve(EMBED, 8, 8), 0)

    def test_late_429_also_stops_another_worker(self):
        first, second = self.gate(), self.gate()
        release, entered = Event(), Event()
        def slow(_):
            entered.set()
            release.wait(5)
            return httpx.Response(429, headers={"Retry-After": "30"})
        try:
            with self.assertRaises(GeminiUnavailableError):
                first.run(GEN, .15, slow)
            self.assertTrue(entered.is_set())
        finally:
            release.set()
            first._pool.shutdown()
        self.assertEqual(first.counts["late_cooldown"], 1)
        send = Mock(return_value=httpx.Response(200, json={}))
        with self.assertRaises(GeminiUnavailableError):
            second.run(GEN, 1, send)
        send.assert_not_called()
        self.assertEqual(second.run(EMBED, 1, send), {})

    def test_workspace_batches_preserve_order_and_fail_closed(self):
        gate = self.gate()
        start, batches, lock = Barrier(12), [], Lock()
        def embed(texts, *, query):
            with lock:
                batches.append(texts)
            return [["reply for " + text] for text in texts]
        @knowledge_scope
        def query(workspace, i):
            start.wait(timeout=10)
            return gate.embed_query(workspace + str(i), embed)
        with ThreadPoolExecutor(max_workers=12) as pool:
            jobs = [(name, i, pool.submit(query, name, i)) for name in ("a", "b") for i in range(6)]
            for name, i, job in jobs:
                self.assertEqual(job.result(), ["reply for " + name + str(i)])
        self.assertEqual(sorted(map(len, batches)), [6, 6])
        for batch in batches:
            self.assertEqual(len(set(text[0] for text in batch)), 1)
        @knowledge_scope
        def incomplete(workspace):
            return gate.embed_query("p", lambda *a, **k: [])
        with self.assertRaises(GeminiUnavailableError):
            incomplete("one")


if __name__ == "__main__":
    unittest.main()
