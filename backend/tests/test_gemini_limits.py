"""Concurrency tests using synthetic workspaces and HTTPX in-process transports."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone, datetime
from email.utils import format_datetime
from pathlib import Path
import sys
from threading import Barrier, Event, Lock
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import httpx
import test_chat_evidence as chat
from ai import gemini_provider as provider
from ai.gemini_limits import (GeminiGate, GeminiUnavailableError, KnowledgeCache,
                              _retry_after, knowledge_scope, turn_budget)
from api.routes import conversations
from api.routes.knowledge import Publication, publish_many
from application.conversation_service import ConversationService
from application.knowledge import lookup
from config.settings import settings
from core.types import TenantContext
from db.base import utcnow
from db.models import BusinessAnswer, ChatSession
from test_rag_dialogue import SOURCES, LOCALIZED

GEN = "gen:generateContent"
EMBED = "embed:batchEmbedContents"
OK = httpx.Response(200, json={"ok": True})


class GateTests(unittest.TestCase):
    def gate(self, concurrent=2, rpm=20):
        gate = GeminiGate(concurrent, rpm, 40)
        self.addCleanup(gate._pool.shutdown)
        return gate

    def test_rate_limit_blocks_other_turns_but_not_embeddings(self):
        gate = self.gate()
        send = Mock(return_value=httpx.Response(429, headers={"Retry-After": "2"},
                    json={"error": {"details": [{"retryDelay": "45s"}]}}))
        started = time.monotonic()
        with self.assertRaises(GeminiUnavailableError):
            gate.run(GEN, 4, send)
        with ThreadPoolExecutor(max_workers=8) as pool:
            calls = [pool.submit(gate.run, GEN, 4, send) for _ in range(24)]
            for result in calls:
                self.assertIsInstance(result.exception(), GeminiUnavailableError)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(gate.counts["throttled"], 24)
        self.assertGreaterEqual(gate._windows[GEN].resume, started + 45)
        self.assertTrue(gate.run(EMBED, 1, lambda _: OK)["ok"])
        date = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=60), usegmt=True)
        self.assertGreater(_retry_after(httpx.Response(429, headers={"Retry-After": date})), 55)

    def test_rolling_limit_and_recovery(self):
        gate = self.gate(rpm=2)
        send = Mock(return_value=OK)
        gate.run(GEN, 1, send)
        gate.run(GEN, 1, send)
        with self.assertRaises(GeminiUnavailableError):
            gate.run(GEN, 1, send)
        gate._windows[GEN].starts[0] -= 61
        self.assertTrue(gate.run(GEN, 1, send)["ok"])
        self.assertEqual(send.call_count, 3)

    def test_bounded_retries_and_no_retry_for_client_errors(self):
        for issue in [httpx.Response(503), httpx.ReadTimeout("mock timeout"),
                      httpx.ConnectError("mock lost connection")]:
            with self.subTest(issue=issue):
                gate = self.gate()
                send = Mock(side_effect=[issue, OK])
                self.assertTrue(gate.run(GEN, 2, send)["ok"])
                self.assertEqual(send.call_count, 2)
        for status in [400, 401, 403, 404, 503]:
            send = Mock(return_value=httpx.Response(status, headers={"Retry-After": "30"}))
            with self.assertRaises(GeminiUnavailableError):
                self.gate().run(GEN, 1, send)
            send.assert_called_once()

    def test_outstanding_call_keeps_its_slot_and_turn_budget(self):
        gate = self.gate(concurrent=1)
        release = Event()
        self.addCleanup(release.set)
        def hang(_):
            release.wait(3)
            return OK
        send = Mock(side_effect=hang)
        @turn_budget
        def turn():
            for endpoint in (GEN, EMBED):
                with self.assertRaises(GeminiUnavailableError):
                    gate.run(endpoint, 5, send)
        with patch.object(settings, "gemini_turn_seconds", .12):
            started = time.monotonic()
            turn()
            self.assertLess(time.monotonic() - started, .8)
        self.assertEqual(gate._active, 1)
        send.assert_called_once()
        release.set()
        self.assertTrue(gate.run(GEN, 2, lambda _: OK)["ok"])

    def test_burst_never_exceeds_physical_limit(self):
        gate = self.gate(concurrent=3)
        lock = Lock()
        active = peak = 0
        def send(_):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(.045)
            with lock:
                active -= 1
            return OK
        with ThreadPoolExecutor(max_workers=15) as pool:
            calls = [pool.submit(gate.run, GEN, 3, send) for _ in range(15)]
            self.assertTrue(all(c.result()["ok"] for c in calls))
        self.assertEqual(peak, 3)

    def test_same_work_shared_only_within_one_workspace(self):
        cache = KnowledgeCache()
        work = Mock(side_effect=lambda: (time.sleep(.10), "verified")[1])
        @knowledge_scope
        def fetch(workspace):
            return cache.get("identical", work)
        with ThreadPoolExecutor(max_workers=16) as pool:
            self.assertEqual(list(pool.map(fetch, ["A"] * 8 + ["B"] * 8)), ["verified"] * 16)
        self.assertEqual(work.call_count, 2)
        self.assertEqual(fetch("A"), "verified")
        self.assertEqual(work.call_count, 2)
        with patch.object(settings, "gemini_model", "other"):
            fetch("A")
        self.assertEqual(work.call_count, 3)

    def test_failure_does_not_poison_next_lookup(self):
        cache = KnowledgeCache()
        work = Mock(side_effect=[RuntimeError("synthetic"), None, "valid"])
        @knowledge_scope
        def fetch(workspace):
            return cache.get("question", work)
        with self.assertRaises(RuntimeError):
            fetch("A")
        self.assertIsNone(fetch("A"))
        self.assertEqual(fetch("A"), "valid")
        self.assertEqual(fetch("A"), "valid")
        self.assertEqual(work.call_count, 3)

    def test_route_never_replays_a_failed_turn(self):
        ctx = TenantContext(tenant_id="one", user_id="qa", roles=["owner"])
        with patch.object(conversations.conversation_service, "process_message",
                          side_effect=TypeError("inside the operation")) as process:
            with self.assertRaises(TypeError):
                conversations.send_message("demo-id", conversations.SendMessageRequest(content="Hello"), ctx)
            process.assert_called_once()


class ParallelChatTests(unittest.TestCase):
    def setUp(self):
        chat.ChatEvidenceTests.setUp(self)
        self.gate = GeminiGate(3, 40, 40)
        self.addCleanup(self.gate._pool.shutdown)
        self.client = httpx.Client(transport=httpx.MockTransport(self.http))
        self.addCleanup(self.client.close)
        for override in (patch.object(provider, "gate", self.gate),
                         patch.object(provider, "knowledge_cache", KnowledgeCache()),
                         patch.object(provider.gemini_provider, "_client", self.client),
                         patch.object(settings, "gemini_api_key", "isolated-mock")):
            override.start()
            self.addCleanup(override.stop)
        self.mode = "ok"
        self.workspace = "one"
        self.publish()
        self.entered = Event()
        self.release = Event()
        self.addCleanup(self.release.set)

    def publish(self):
        payload = Publication(source="Synthetic offer", expires_at="2099-01-01T00:00:00Z",
                              approved_for_customers=True, entries=[
                                  dict(question=q, answer=a) for q, a in SOURCES.values()])
        with self.sessions() as db:
            actor = TenantContext(tenant_id=self.workspace, user_id="qa", roles=["owner"])
            result = publish_many(payload, actor, db)
            self.assertEqual(result["embedded"], len(SOURCES))

    def http(self, request):
        import json
        payload = json.loads(request.content)
        if request.url.path.endswith(":batchEmbedContents"):
            # Split topics so a semantic-only handover query reaches the selector.
            # Identical document vectors would trigger ambiguity before HTTP.
            def vector(entry):
                text = entry["content"]["parts"][0]["text"].lower()
                axis = (0 if any(t in text for t in ("handover", "possession", "move in", "residents"))
                        else 1 if "park" in text else 2)
                values = [0.] * 768
                values[axis] = 1.
                return {"values": values}
            return httpx.Response(200, json={"embeddings": [vector(r) for r in payload["requests"]]})
        if self.mode == "limited":
            return httpx.Response(429, headers={"Retry-After": "60"})
        if self.mode == "timeout":
            raise httpx.ReadTimeout("simulated")
        if self.mode == "slow":
            self.entered.set()
            self.release.wait(8)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "1"}]}}]})

    def test_simultaneous_customers_during_429(self):
        self.mode = "limited"
        customer_count = 12
        chats = [self.chat.start_conversation("one").id for _ in range(customer_count)]
        barrier = Barrier(customer_count, timeout=15)
        def turn(i):
            barrier.wait()
            text = (("Cedar ka 2 BHK kitne ka hai?" if i % 2 else "When can I move into Elm?")
                    if step == 0 else "Parking?")
            answer = self.chat.process_message(chats[i], text, tenant_id="one")["agent_response"]
            if i % 2:
                expected = LOCALIZED["hinglish"]["cedar_price" if step == 0 else "cedar_parking"]
            else:
                expected = SOURCES["elm_handover" if step == 0 else "elm_parking"][1]
            self.assertEqual(answer["message"], expected)
            self.assertEqual(answer["metadata"]["knowledge"]["source"], "Synthetic offer")
        with ThreadPoolExecutor(max_workers=customer_count) as pool:
            for step in range(2):
                self.chat = ConversationService()
                list(pool.map(turn, range(customer_count)))
        self.assertIn(self.gate.counts["429"], (1, 2))
        self.assertEqual(self.gate.counts["generateContent"], self.gate.counts["429"])
        self.assertEqual(self.gate.counts["batchEmbedContents"], 5)  # publish + 4 contextual queries
        with self.sessions() as db:
            self.assertEqual([db.get(ChatSession, cid).message_count for cid in chats], [5]*customer_count)
        self.assertEqual(self.sent, [])

    def test_two_workspaces_different_prices_under_quota_pressure(self):
        names = "Alder Birch Aspen Willow Maple Teak Rowan Ash Linden Oak Spruce Cypress".split()
        clients = []
        for tenant, base in (("one", 80), ("two", 160)):
            entries = []
            for i, project in enumerate(names):
                amount = base + i
                year = 2030 if tenant == "one" else 2032
                price = f"A {project} 2 BHK starts at {amount} lakh, excluding taxes."
                possession = f"{project} handover is planned for May {year}."
                entries.extend([dict(question=f"What is the price of a 2 BHK at {project}?", answer=price),
                                dict(question=f"When is possession at {project}?", answer=possession)])
                cid = self.chat.start_conversation(tenant).id
                clients.append((tenant, cid, project, price, possession))
            with self.sessions() as db:
                data = Publication(source=f"Rate card {tenant}", entries=entries,
                                   expires_at="2099-01-01T00:00:00Z", approved_for_customers=True)
                publish_many(data, TenantContext(tenant_id=tenant, user_id="qa", roles=["owner"]), db)
        self.gate.rates.update(generateContent=3, batchEmbedContents=8)
        barrier = Barrier(len(clients), timeout=20)
        def run(client):
            tenant, cid, project, price, possession = client
            barrier.wait()
            for question, expected in [(f"How much does a 2 bedroom apartment at {project} cost?", price),
                                       ("When can I move in?", possession)]:
                result = ConversationService().process_message(cid, question, tenant_id=tenant)["agent_response"]
                self.assertEqual(result["message"], expected)
                self.assertEqual(result["metadata"]["knowledge"]["source"], f"Rate card {tenant}")
        with ThreadPoolExecutor(max_workers=len(clients)) as pool:
            list(pool.map(run, clients))
        self.assertEqual(self.gate.counts["batchEmbedContents"], 8)
        self.assertEqual(self.gate.counts["generateContent"], 3)
        self.assertGreater(self.gate.counts["throttled"], 0)
        self.assertEqual(self.sent, [])

    def test_followup_queued_only_for_same_chat(self):
        self.mode = "slow"
        other = self.chat.start_conversation("one").id
        def turn(cid, text):
            return ConversationService().process_message(cid, text, tenant_id="one")["agent_response"]["message"]
        with ThreadPoolExecutor(max_workers=3) as pool:
            first = pool.submit(turn, self.cid, "Cedar ka 2 BHK kitne ka hai?")
            self.assertTrue(self.entered.wait(4))
            follow = pool.submit(turn, self.cid, "Parking?")
            independent = pool.submit(turn, other, "When is possession at Elm?")
            try:
                self.assertEqual(independent.result(timeout=2), SOURCES["elm_handover"][1])
                self.assertFalse(follow.done())
            finally:
                self.release.set()
            self.assertEqual(first.result(), LOCALIZED["hinglish"]["cedar_price"])
            self.assertEqual(follow.result(), LOCALIZED["hinglish"]["cedar_parking"])
        with self.sessions() as db:
            self.assertEqual(db.get(ChatSession, self.cid).message_count, 5)
        self.assertEqual(self.sent, [])

    def test_cached_choice_never_overrides_withdrawal(self):
        question = "When can I move into Cedar?"
        for _ in range(2):
            self.assertEqual(lookup("one", question, {})[0], SOURCES["cedar_handover"][1])
        self.assertEqual(self.gate.counts["generateContent"], 1)
        with self.sessions() as db:
            db.get(BusinessAnswer, ("one", "when is possession at cedar")).expires_at = utcnow()
            db.commit()
        self.assertNotIn("source", lookup("one", question, {})[1])
        self.assertIsNone(lookup("two", question, {}))

    def test_generation_is_private_and_obeys_the_same_cooldown(self):
        with patch.object(self.client, "post", side_effect=[
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
            for text in ("first reply", "second reply")
        ] + [httpx.Response(429, headers={"Retry-After": "30"})]) as send:
            for expected in ("first reply", "second reply"):
                self.assertEqual(provider.gemini_provider.generate_response("Same question", {}), expected)
            with self.assertRaises(GeminiUnavailableError):
                provider.gemini_provider.generate_response("Another question", {})
            with self.assertRaises(GeminiUnavailableError):
                provider.gemini_provider.select_evidence("Question?", [{"id": 1}])
            self.assertEqual(send.call_count, 3)

    def test_reuse_only_verified_translation_for_unchanged_approval(self):
        from application.answer_language import render
        from ai.whatsapp_voice import style
        original = "The visitor entrance at Birch is next to the garden."
        tone = style("Birch mein visitor entrance kahan hai?")
        @knowledge_scope
        def translated(workspace, revision):
            return render(original, tone, approval=("entrance", revision))

        with patch.object(provider.gemini_provider, "translate_passage",
                          return_value="[[F0]] mein visitor entrance garden ke bagal mein hai.") as trans, \
             patch.object(provider.gemini_provider, "verify_translation",
                          side_effect=[False, True, True, True]) as verify:
            self.assertEqual(translated("one", 1)[1], "original_fallback")
            for _ in range(2):
                self.assertEqual(translated("one", 1), (
                    "Birch mein visitor entrance garden ke bagal mein hai.", "checked_translation", "hinglish"))
            self.assertEqual(verify.call_count, 2)
            translated("one", 2)
            translated("two", 2)
            self.assertEqual(trans.call_count, 4)
            self.assertEqual(verify.call_count, 4)

    def test_stale_selector_result_cannot_publish_after_concurrent_edit(self):
        self.mode = "slow"
        with ThreadPoolExecutor(max_workers=2) as pool:
            answer = pool.submit(lookup, "one", "When can I move into Cedar?", {})
            self.assertTrue(self.entered.wait(3))
            try:
                with self.sessions() as db:
                    entry = db.get(BusinessAnswer, ("one", "when is possession at cedar"))
                    entry.answer = "Cedar handover is planned for May 2032."
                    entry.approved_at = utcnow()
                    db.commit()
            finally:
                self.release.set()
            text, info = answer.result()
            self.assertNotIn("source", info)
            self.assertNotIn("2030", text)
            self.assertEqual(lookup("one", "When is possession at Cedar?", {})[0],
                             "Cedar handover is planned for May 2032.")

    def test_ambiguous_project_avoids_selector(self):
        self.assertEqual(lookup("one", "When can I move in?", {})[1]["method"], "ambiguous")
        self.assertEqual(self.gate.counts["generateContent"], 0)

    def test_timeout_does_not_authorize_a_semantic_guess(self):
        self.mode = "timeout"
        evidence = lookup("one", "When will Cedar be ready for residents?", {})[1]
        self.assertNotIn("source", evidence)
        self.assertEqual(evidence["method"], "unverified")
        self.assertEqual(self.gate.counts["generateContent"], 2)
        self.assertEqual(self.gate.counts["timeout"], 2)
        self.assertEqual(lookup("one", "Cedar possession?", {})[0], SOURCES["cedar_handover"][1])
        self.assertEqual(self.gate.counts["timeout"], 2)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
