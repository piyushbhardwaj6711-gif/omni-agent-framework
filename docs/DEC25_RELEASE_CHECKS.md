# EstateIQ release checks for Dec 25

**No-go for customer delivery.** The isolated application paths below passed. Real delivery, model behavior, the target database and operational recovery remain unverified.

## Scope and commands

Each backend suite ran in a fresh temporary copy of the Python and Alembic files, using the installed backend virtual environment. The copies excluded .env files, session directories and existing databases. They used synthetic SQLite data, local test secrets, disabled bridge startup and mocked providers. A Python audit hook in the temporary sitecustomize.py blocked outgoing sockets and DNS, with a narrow exception for the Windows asyncio internal loopback socket pair. Guarded test processes reported zero blocked attempts. No network rules were changed on the host.

These are the commands executed **inside the isolated copies**. Normal shell invocations in a configured checkout would lack the guards. All final commands below exited 0.

| Backend command | Result |
| --- | --- |
| `python -m compileall -q .` | Passed, including ai/gemini_provider.py |
| `python tests/test_chat_evidence.py -v` | 13 passed |
| `python tests/test_whatsapp_batches.py -v` | 38 passed |
| `python tests/test_whatsapp_flow.py` | 10 integration scenarios passed |
| `python tests/test_whatsapp_multiworker.py` | Worker exit codes 0 and 0. Four mock sends, one per distinct operation |
| `python tests/test_release_config.py -v` | 2 passed, including ten invalid setting cases and bridge authentication |
| `python -c "from db.base import init_db; init_db()"` then `python tests/test_hero_journey.py` | Five demo journey checks passed. The visit is simulated |
| `python -m alembic upgrade head`, `python -m alembic downgrade f6a7b8c9d0e1`, `python -m alembic upgrade head` | SQLite revision 07b8c9d0e1f2 → f6a7b8c9d0e1 → 07b8c9d0e1f2. Checked sender_key presence, absence and presence again and ran integrity_check each time |
| `node --check wa_bridge/server.mjs` | Syntax passed. No live bridge launched |

The frontend snapshot used the already installed node_modules and VITE_API_URL=/api. A temporary local-only.cjs preloader denied Node socket connects, DNS lookup and fetch. Both commands exited 0. No frontend source files were edited.

```powershell
node --require ../local-only.cjs ../node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json
node --require ../local-only.cjs ../node_modules/vite/bin/vite.js build
```

## Failures reproduced and regression evidence

- The screenshot replay initially exited 1. A model stub claimed a send with zero provider calls, and a receipt question fell back to a property pitch. Status questions now use the chat's own recorded action and workspace-scoped receipt. A missing record or timeout stays unverified. A previously successful send cannot cover a newer failure. An old claim by itself cannot prove historical delivery.
- Additional probes exited 1 for sending the number as the body, using a planner-invented number and text, losing a corrected budget, reporting a human identity, treating sample listings as verified, failing to retrieve an inbound reply, and sending on a draft instruction. The final chat suite checks all of these, including a new service instance and separate chats.
- The earlier audit reproductions exited 1 before fixes. Concurrent scheduled workers originally sent twice for one occurrence. They now send once across contention and replay. Concurrent first contact went from two sends to one send and one review. A committed STOP during batch preparation went from one send to zero. The exported row is cancelled with an opt-out reason and has no sent status.
- Personal outreach switched to Meta, paused Meta follow-ups, manual and test replays of rejected proposals, negated commands, caption STOP and natural opt-outs are covered. The regressions also cover a foreign-workspace scheduled deal, a rejected deal's visibility and fractional phone cells. Unbound legacy schedules must be checked and recreated against the intended account.
- The commander failure came from an obsolete expectation of immediate personal follow-up delivery. The integration test asserts zero follow-up calls before review, one after exact approval and still one after replay. Two competing approvals returned 200 and 409. A reply committed between claim and dispatch cancels the proposal. A provider call already in flight cannot be withdrawn.
- Meta POST and GET errors in the retry probes were injected by patched urlopen or provider methods. The safe retry test observed delays of 0.5 and 1 seconds. An ambiguous POST timeout made one attempt. The bridge retry reused its request ID. No live Meta endpoint was used.
- The buyer test first exited 1 on a missing city argument. Its next run on a blank database exited 1 on missing tables. After correcting the service and API and running normal schema initialization, the journey passed. Three additional FastAPI TestClient requests to the property routes returned 200 with one default-city match, one explicit Pune match and zero matches for a fictional city.

## Browser evidence

Chrome ran through installed Playwright against the local synthetic server. The browser context blocked external requests and service workers. The temporary harness initially exited 1 on changed tab roles and labels. Only selectors in the harness changed. The final commands `python -X utf8 browser_test.py import`, `python -X utf8 browser_test.py review` and `python -X utf8 browser_test.py chat` each exited 0.

- A malformed workbook showed an error. XLSX, XLS and CSV each showed four valid rows, one duplicate and one invalid row. The first save added four contacts and the next two matched all four. Server restart preserved the contacts and batch with zero sends.
- The review panel opened. Preparing four messages sent none. Two individual approvals sent two mock messages, one rejection sent none, and STOP cancelled a checked proposal. An intervening reply cancelled a subsequent checked follow-up. The only additional mock call was a conversational reply recalling the imported 2 BHK, Pune and ₹90 lakh. No-reply filtering went from two to one. Replied filtering and CSV export passed.
- In one chat both screenshot questions returned unverified before a send. One explicit mock send to +12025550109 was followed by correct English and Hinglish recipient checks, unconfirmed delivery and no reply. Questions and a subsequent draft added zero sends. The same chat identified itself as AI, labelled sample listings, retained a correction from ₹85 lakh to ₹72 lakh and declined to confirm an unbooked visit.

## Before release

1. On a separately authorized staging account and two consenting test devices, verify pairing, disconnect, reconnect, delivery receipts, incoming replies and STOP including media captions. Try rejection, replay and two operators approving at once. Verify the device inbox and provider IDs after a timeout before considering a retry.
2. Rehearse backup, migration, rollback, account binding and multi-worker contention on the actual database engine. The SQLite exercise used an empty database and a one-revision rollback. A downgrade loses sender bindings. Stop workers and reconcile in-flight rows before any rollback. If using PostgreSQL, neither psycopg nor psycopg2 was present in the inspected environment.
3. Verify production secrets, sender and webhook authentication, rate limits, load, backup restoration, alerting and reconciliation of ambiguous sends in staging. Production checks here used synthetic configuration only.
4. Review real-model English, Hindi and Hinglish transcripts for identity, corrections, negotiation limits, opt-outs and accurate claims. The rules, prompts and mock tests cannot prove free-form model quality, actual availability, booking, or deal outcomes. No deployment or live customer test was performed.
