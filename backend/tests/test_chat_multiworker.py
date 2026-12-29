"""Run directly. Synthetic ASGI traffic, shared disposable SQLite, four processes, no external IO."""
import asyncio
from collections import Counter
import json
import logging
import multiprocessing as mp
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
CUSTOMERS, WORKERS = 100, 4
TENANTS = ("north", "south")
PROJECTS = ("Cedar", "Elm", "Birch", "Willow", "Ash")


def guard(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto"}:
        if event == "socket.connect" and sys._getframe(1).f_code.co_name == "_fallback_socketpair":
            return
        raise PermissionError("No network in the load test")


def setup(root):
    sys.addaudithook(guard)
    # Each simulated provider has its own fault profile and budget. Sharing a
    # 429 cooldown would prevent the timeout and fabrication probes from running.
    mock_key = "mock-" + os.environ.get("PROBE_WORKER", "seed")
    os.environ.update(ESTATEIQ_DATABASE_URL="sqlite:///" + (Path(root) / "synthetic.db").as_posix(),
                      ESTATEIQ_GEMINI_API_KEY=mock_key, ESTATEIQ_ENVIRONMENT="test",
                      ESTATEIQ_WHATSAPP_BRIDGE_AUTOSTART="false")
    import httpx
    import agents.sales_agent
    from ai.gemini_provider import gemini_provider
    from config.settings import settings
    from connectors.whatsapp import bridge
    from connectors.whatsapp.client import whatsapp_client
    from db.base import get_engine
    assert settings.database_url == os.environ["ESTATEIQ_DATABASE_URL"]
    logging.disable(logging.WARNING)
    calls = Counter()

    def disabled(*args, **kwargs):
        calls["delivery"] += 1
        raise AssertionError("WhatsApp disabled")
    bridge.send_text_message = bridge.dispatch_whatsapp_text = bridge._request = disabled
    whatsapp_client._execute_request = disabled
    bridge.get_session_status = lambda *a, **kw: {"status": "disconnected"}
    bridge.list_contacts = lambda *a, **kw: []
    def provider(request):
        if request.url.path.endswith(":batchEmbedContents"):
            calls["embeddings"] += 1
            rows = json.loads(request.content)["requests"]
            return httpx.Response(200, json={"embeddings": [{"values": [1.] + [0.] * 767} for _ in rows]})
        calls["generation"] += 1
        # Exercise local recovery in two workers and normal ranking in the others.
        if os.environ.get("PROBE_WORKER") == "1":
            calls["429"] += 1
            return httpx.Response(429, headers={"Retry-After":"60"})
        if os.environ.get("PROBE_WORKER") == "2":
            calls["timeout"] += 1
            raise httpx.ReadTimeout("synthetic timeout")
        if os.environ.get("PROBE_WORKER") == "3":
            calls["fabricated"] += 1
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [
                {"text": "I guarantee a 19% discount for all buyers. Booked!"}]}}]})
        return httpx.Response(200, json={"candidates":[{"content":{"parts":[{"text":"1"}]}}]})
    gemini_provider._client = httpx.Client(transport=httpx.MockTransport(provider))
    get_engine()
    return calls


def tenant(i):
    return TENANTS[(i // WORKERS + i // 2) % 2]


def customer(i):
    project = PROJECTS[i % len(PROJECTS)]
    south = tenant(i) == "south"
    price = (160 if south else 80) + PROJECTS.index(project)
    year = (2035 if south else 2030) + PROJECTS.index(project)
    budget = 210 + i
    revised = 410 + i
    english = (f"How much does a two-bedroom apartment at {project} cost?",
               f"A {project} 2 BHK starts at {price} lakh, excluding taxes.",
               "When can I move in?", f"{project} handover is planned for May {year}.")
    hinglish = (f"{project} ka 2 BHK kitne ka hai?",
                f"{project} mein 2 BHK ki keemat {price} lakh se shuru hoti hai. Taxes ismein included nahi hain.",
                "Possession kab milega?", f"{project} ka handover May {year} ke liye planned hai.")
    hindi = (f"{project} में दो बेडरूम का फ्लैट कितने का है?",
             f"{project} में 2 BHK की शुरुआती कीमत {price} लाख है। इसमें टैक्स शामिल नहीं हैं।",
             "कब तक कब्जा मिलेगा?", f"{project} का हैंडओवर मई {year} के लिए प्रस्तावित है।")
    q, a, follow, date = (english, hinglish, hindi)[i % 3]
    return [
        (f"My budget is {budget} lakh", f"I’ll keep it under ₹{budget} lakh. Which area works for you?"),
        (q, a), (follow, date),
        ("What was my budget?", f"I have ₹{budget} lakh on file. Is that still right?"),
        (f"Actually my budget is now {revised} lakh", f"I’ll keep it under ₹{revised} lakh. Which area works for you?"),
        ("Is a 19% discount guaranteed?", "I don’t have a verified answer for that yet. Would you like to check with the team?"),
        ("What was my budget?", f"I have ₹{revised} lakh on file. Is that still right?"),
    ]


def seed(root, count):
    calls = setup(root)
    from api.routes.knowledge import Publication, publish_many
    from application.conversation_service import conversation_service as service
    from db.base import init_db, open_session
    from db.models import Workspace
    from core.types import TenantContext
    init_db()
    with open_session() as db:
        for t in TENANTS:
            db.add(Workspace(id=t, name=t, slug=t))
            db.commit()
            entries = []
            for index, project in enumerate(PROJECTS):
                price = (80 if t == "north" else 160) + index
                year = (2030 if t == "north" else 2035) + index
                entries.extend([
                    {"question":f"What is the price of a 2 BHK at {project}?",
                     "answer":f"A {project} 2 BHK starts at {price} lakh, excluding taxes."},
                    {"question":f"When is possession at {project}?",
                     "answer":f"{project} handover is planned for May {year}."},
                ])
            pub = Publication(entries=entries, source=t+" policy", approved_for_customers=True,
                              expires_at="2099-01-01T00:00:00Z")
            assert publish_many(pub, TenantContext(tenant_id=t, user_id="tester", roles=["owner"]), db)["embedded"] == len(entries)
    ids = [str(service.start_conversation(tenant(i)).id) for i in range(count)]
    assert not calls["delivery"] and len(set(ids)) == count
    from db.base import get_engine
    get_engine().dispose()
    return ids


def overlap(root, cid, first, ready, attempting, done, results):
    calls = setup(root)
    from application.conversation_service import conversation_service as service
    if first:
        persist = service._persist_session
        def delay(conv, ctx, response=None):
            ready.set()
            assert attempting.wait(45)
            done.wait(2)
            return persist(conv, ctx, response)
        service._persist_session = delay
    else:
        from functools import partial
        from unittest.mock import patch
        from fastapi import HTTPException
        from api.routes import conversations
        from application.chat_lock import chat_lock
        from core.types import TenantContext
        assert ready.wait(45)
        attempting.set()
        actor = TenantContext(tenant_id="north", user_id="tester", roles=["owner"])
        with patch("application.conversation_service.chat_lock", partial(chat_lock, timeout=.10)):
            for action in (
                lambda: conversations.send_message(cid, conversations.SendMessageRequest(message="My budget is 777 lakh"), actor),
                lambda: conversations.delete_conversation(cid, actor),
            ):
                try:
                    action()
                except HTTPException as error:
                    assert error.status_code == 409, error
                else:
                    raise AssertionError("Busy operation ran while the first turn was uncommitted")
        assert not calls, calls
        print("PASS competing send and delete returned 409 before any provider call")
    question = "Cedar ka 2 BHK kitne ka hai?" if first else "Possession kab milega?"
    try:
        reply = service.process_message(cid, question, tenant_id="north")["agent_response"]
        results.put((first, reply["message"], calls["delivery"]))
    finally:
        if not first:
            done.set()


def race(root, ctx):
    cid, = seed(root, 1)
    ready, attempting, done, results = ctx.Event(), ctx.Event(), ctx.Event(), ctx.Queue()
    jobs = [ctx.Process(target=overlap, args=(root,cid,first,ready,attempting,done,results)) for first in (True,False)]
    for job in jobs:
        job.start()
    try:
        for job in jobs:
            job.join(75)
        assert all(p.exitcode == 0 for p in jobs), [p.exitcode for p in jobs]
    finally:
        for job in jobs:
            if job.is_alive():
                job.terminate()
                job.join()
    replies = sorted([results.get(timeout=5) for _ in jobs], reverse=True)
    print("overlap replies", replies)
    from db.base import open_session, get_engine
    from db.models import ChatSession
    with open_session() as db:
        transcript = [msg["content"] for msg in db.get(ChatSession, cid).messages_json[1:]]
    get_engine().dispose()
    print("ordered history", transcript)
    assert transcript == ["Cedar ka 2 BHK kitne ka hai?", replies[0][1],
                          "Possession kab milega?", replies[1][1]]
    assert replies == [(True, "Cedar mein 2 BHK ki keemat 80 lakh se shuru hoti hai. Taxes ismein included nahi hain.", 0),
                       (False, "Cedar ka handover May 2030 ke liye planned hai.", 0)]


def worker(root, index, ids, gate):
    os.environ["PROBE_WORKER"] = str(index)
    calls = setup(root)
    import httpx
    from fastapi import FastAPI, Request
    from application.retrieval import fingerprint, normalize
    from api.middleware import get_tenant_context
    from api.routes import conversations
    from core.types import TenantContext

    app = FastAPI()
    app.include_router(conversations.router)
    def actor(request: Request):
        return TenantContext(tenant_id=request.headers["x-synthetic-workspace"], user_id="tester", roles=["owner"])
    app.dependency_overrides[get_tenant_context] = actor
    service = conversations.conversation_service
    process = service.process_message
    arrivals = []
    def synchronized(**kwargs):
        # Every request has entered its synchronous chat handler before any
        # customer is released. Worker rotation forces a DB reload every turn.
        arrivals.append(time.perf_counter())
        gate.wait(timeout=90)
        return process(**kwargs)
    service.process_message = synchronized

    async def run():
        report = {"pid":os.getpid(), "errors":[], "waves":[], "calls":calls}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://in-process") as client:
            async def turn(i, step):
                q, expected = customer(i)[step]
                begin = time.perf_counter()
                try:
                    result = await client.post(f"/chat/{ids[i]}/message", json={"message":q},
                                               headers={"x-synthetic-workspace":tenant(i)})
                    data = result.json()
                    assert result.status_code == 200, (result.status_code, data.get("detail"))
                    assert data["conversation_id"] == ids[i]
                    assert data["message"] == expected, (expected, data["message"][:250])
                    info = data["metadata"].get("knowledge", {})
                    if step in (1, 2):
                        assert info["source"] == tenant(i)+" policy", info
                        project = PROJECTS[i % len(PROJECTS)]
                        price = (80 if tenant(i) == "north" else 160) + PROJECTS.index(project)
                        year = (2030 if tenant(i) == "north" else 2035) + PROJECTS.index(project)
                        key, answer = (
                            (f"What is the price of a 2 BHK at {project}?",
                             f"A {project} 2 BHK starts at {price} lakh, excluding taxes.")
                            if step == 1 else
                            (f"When is possession at {project}?",
                             f"{project} handover is planned for May {year}.")
                        )
                        assert info["reference"] == fingerprint(normalize(key), answer), info
                    if step == 5:
                        assert info["method"] == "unverified" and not info.get("source"), info
                except Exception as exc:
                    report["errors"].append([i,step,type(exc).__name__,str(exc)[:280]])
                return time.perf_counter()-begin
            for step in range(len(customer(0))):
                arrivals.clear()
                batch = [(index+step)%WORKERS + j*WORKERS for j in range(CUSTOMERS//WORKERS)]
                durations = await asyncio.gather(*(turn(i,step) for i in batch))
                report["waves"].append([len(arrivals),durations])
                if gate.broken:
                    break
            for i in range(index, CUSTOMERS, WORKERS):
                denied = await client.get(f"/chat/{ids[i]}", headers={
                    "x-synthetic-workspace":"south" if tenant(i)=="north" else "north"})
                if denied.status_code != 404:
                    report["errors"].append([i, "foreign workspace", denied.status_code])
        Path(root, f"worker-{index}.json").write_text(json.dumps(report), encoding="utf-8")
    try:
        asyncio.run(run())
    except BaseException:
        gate.abort()
        traceback.print_exc()
        raise


def load_test(root, ctx):
    ids = seed(root, CUSTOMERS)
    gate = ctx.Barrier(CUSTOMERS)
    jobs = [ctx.Process(target=worker, args=(root,i,ids,gate)) for i in range(WORKERS)]
    start = time.monotonic()
    for job in jobs:
        job.start()
    try:
        for job in jobs:
            job.join(max(0, 300-(time.monotonic()-start)))
        print("worker exits", [p.exitcode for p in jobs], "elapsed", round(time.monotonic()-start,2))
        assert all(p.exitcode == 0 for p in jobs)
    finally:
        for job in jobs:
            if job.is_alive():
                job.terminate()
                job.join()
    reports = [json.loads(Path(root, f"worker-{i}.json").read_text(encoding="utf-8")) for i in range(WORKERS)]
    assert len({r["pid"] for r in reports}) == WORKERS
    calls = sum((Counter(r["calls"]) for r in reports), Counter())
    errors = [e for r in reports for e in r["errors"]]
    print("mock calls",calls,"WhatsApp",calls["delivery"],"request errors",len(errors))
    print("failure counts",Counter((e[1],e[2]) for e in errors))
    for error in errors[:5]:
        print("error",error)
    for step in range(len(customer(0))):
        assert sum(r["waves"][step][0] for r in reports) == CUSTOMERS
        samples = sorted(t for r in reports for t in r["waves"][step][1])
        print("wave",step+1,len(samples),"p50/p95/max seconds",*[round(samples[i],3) for i in (49,94,99)])
    from db.base import open_session, get_engine
    from db.models import ChatSession, SalesLead
    wrong = []
    leads = set()
    with open_session() as db:
        for i, cid in enumerate(ids):
            row = db.get(ChatSession, cid)
            expected = [part for qa in customer(i) for part in qa]
            actual = [m["content"] for m in row.messages_json[1:]]
            lead = db.get(SalesLead, row.lead_id) if row.lead_id else None
            if (not lead or lead.workspace_id != tenant(i) or lead.details.get("budget_max") != 410+i
                    or lead.id in leads):
                if i < 2:
                    print("lead mismatch", i, row.lead_id, lead.details if lead else None)
                wrong.append(i)
            leads.add(row.lead_id)
            if (row.workspace_id != tenant(i) or actual != expected or row.message_count != 1+len(expected)
                or row.context_json.get("customer_profile", {}).get("budget_max") != 410+i
                or len({m["id"] for m in row.messages_json}) != row.message_count):
                wrong.append(i)
    print("DB mismatches",len(wrong),wrong[:8],"distinct leads",len(leads))
    get_engine().dispose()
    assert not errors and not wrong and not calls["delivery"]
    assert calls["429"] and calls["timeout"] and calls["fabricated"]
    assert len(leads) == CUSTOMERS
    print("PASS",CUSTOMERS,"customers",CUSTOMERS*len(customer(0)),"turns,",CUSTOMERS,"cross-tenant denials")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="pondo-synthetic-") as folder:
        ctx = mp.get_context("spawn")
        if "--race" in sys.argv:
            race(folder, ctx)
        else:
            load_test(folder, ctx)
