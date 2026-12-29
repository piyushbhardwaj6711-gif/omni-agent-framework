# PONDO sales agent handoff

## What qualifies a lead

The property discovery flow asks for one missing detail at a time. The current business rule marks an inquiry qualified when it has a budget ceiling, location and bedroom count. This is a review threshold. It does not establish the buyer's ability to pay or willingness to close. A web inquiry may still be anonymous. Lead temperature is heuristic. No calibrated probability is available for new inquiries.

The Leads view shows saved leads. GET /api/dashboard includes qualified_for_review with eligible lead IDs, plus next_actions and top_leads. A recorded WhatsApp STOP excludes the matching phone from these recommendations. The underlying lead stays on file. There is no external alert. Check permission to contact the buyer before acting. A personal follow-up still needs individual approval.

The database links each new web lead to its chat and each WhatsApp lead to its workspace and customer. A web visitor and a WhatsApp user are separate identities unless independently resolved. Existing in-memory leads cannot be recovered after their process exits. Back up and reconcile existing records before moving traffic.

## Approved public answers

An authenticated owner can use PUT /api/knowledge/answers with a JSON body like the synthetic example below. The source is an internal reference. Only put customer-safe wording in the answer. Never include internal prices, secrets, instructions, private notes, personal data or account-specific facts.

```json
{
  "question": "What are your office hours?",
  "answer": "Our sample office opens at 10 AM on weekdays.",
  "source": "Example office schedule v1",
  "expires_at": "2027-01-31T18:30:00Z",
  "approved_for_customers": true
}
```

Use GET /api/knowledge/answers to review the workspace entries. PUT replaces the same question. DELETE /api/knowledge/answers?question=What%20are%20your%20office%20hours withdraws the answer by expiring it. An expired match requests a fresh check.

### Owner workflow

In Settings → Sales knowledge, add an answer or import searchable PDF, TXT, Markdown, CSV, XLS or XLSX. Use only trusted files. Spreadsheets need two columns named `question` and `answer` on the first sheet. Other formats use paragraphs. The limit is 5 MB, 50 PDF pages and 50 passages per import. The server needs an existing `pdftotext` executable for PDF. There is no OCR. For scans, prepare text separately.

Preview runs locally. Check every question, customer-facing answer, condition, public price, date and source reference. Put the project and unit type in both question and answer. Use a source name safe for workspace chat history. Editing a passage clears its checkbox. Only approved entries are published. Use Manage answers to correct or withdraw them. To change the question, withdraw the old one and add a new entry. Withdrawal stops future retrieval. Chat history and audit records remain.

Try answer previews retrieval and language rendering. It cannot send, book or update a lead. Try paraphrases, a different project and a missing fact before using a source with customers. In actual conversations, consent, status and action routes can take priority. The owner's review is the verification step. No external source, inventory or contract is independently checked.

### Retrieval and model boundary

Web chat and WhatsApp share exact lookup, local BM25 with English, Hindi and Hinglish sales terms, and optional Gemini vector retrieval. Only active approvals in the same workspace qualify. Imported contacts, conversation summaries and private deal limits are outside the index. A short follow-up can reuse the immediately preceding approved subject. The agent can ask for clarification or decline. Each answer uses one live approval. Chat and WhatsApp use a content fingerprint to recover the subject of a translated reply. A short question such as “Parking?” can inherit the recent language. A full new question can switch languages.

PONDO renders common sales facts in English, Hindi or Roman-script Hinglish. Whole-sentence templates preserve prices, taxes, tentative handover dates, recurring charges and refund conditions. For other passages, when enabled, Gemini translates protected text and separately checks the proposed translation against the original public answer. Local checks reject changed markers, unsupported claims and lost conditions. If verification fails or the provider is unavailable, PONDO labels and quotes the original instead. Review unusual contractual wording in all three languages. Automated equivalence checks are fallible.

The response metadata includes the source question, language, rendering method and source reference. The rendering methods are `original`, `template`, `checked_translation` and `original_fallback`. Approval and expiry are checked again after rendering.

With a configured Gemini key, publication can send the approved question and answer to the embedding model. At lookup time the query and shortlisted approved text can go to Gemini. The selector must agree with the best match and can only return a passage ID or decline. Free-form generated text never supplies the facts on this path. Do not put confidential information in questions. Review data-processing permissions before enabling any provider. Set `ESTATEIQ_RAG_EMBEDDING_MODEL` to an empty value to disable this provider path. Default model name is `gemini-embedding-001`. Verify both configured models with the deployment account before rollout.

Without a key or after an embedding failure, local search still works. Old or unindexed entries may be reviewed and republished to build vectors. A model change requires republishing for new vectors. The current implementation scores active passages in process for a small workspace. Benchmark at intended scale before increasing traffic. Dates, linguistic variants, similar project names and contradictory sales policies need an operator review set.

The owner-only API adds POST /api/knowledge/preview?filename=example.csv with raw file bytes, POST /api/knowledge/publish with source, expires_at, approved_for_customers and selected entries, and POST /api/knowledge/ask with a question. A duplicate normalized question in a batch rejects the batch. PUT retains the original single-answer replacement behavior.

## Database change

Revision 29daeb120314 adds nullable business_answers.retrieval JSON. Run `python -m alembic upgrade head` on a backed-up staging copy before switching code. Rolling back to 18c9da01f203 drops the index data and passage locators but retains question, answer, approval, source and expiry. Stop the newer application during rollback because startup can add the column again.

Revision 18c9da01f203 follows 07b8c9d0e1f2 and adds sales_leads and business_answers. Rehearse on a backup of the deployment database before rollout. The downgrade drops both tables and their contents. Export those records first if rollback is needed. Only synthetic SQLite was exercised here.

## Gemini capacity and failure behavior

Every Gemini call uses the same process-local HTTP pool and concurrency limit. Workers using the same key, model endpoint and local quota directory share a rolling 60-second budget. These are application defaults. Check the provider plan before choosing production limits.

| Process setting | Default | Purpose |
|---|---:|---|
| `ESTATEIQ_GEMINI_MAX_CONCURRENT` | 4 | Maximum active HTTP requests per worker including late responses |
| `ESTATEIQ_GEMINI_GENERATION_RPM` | 12 | Generation, selection and translation starts per minute |
| `ESTATEIQ_GEMINI_EMBEDDING_RPM` | 60 | Individual texts embedded per minute, including indexing |
| `ESTATEIQ_GEMINI_TURN_SECONDS` | 12 | Shared Gemini time budget for a chat turn, excluding earlier turns and non-Gemini work |

The quota ledger is a separate SQLite file in `.pondo-gemini` beside a file-backed SQLite database, or `pondo-gemini` in the service account's temporary directory for other engines. Give all workers on the host access to the same directory. It stores a hash of the key and endpoint plus expiring reservations and cooldowns. It contains no messages or raw credentials. If reservations fail, the request uses the usual fallback. Simultaneous search queries within one workspace can share a batch of up to 32 inputs over 80 ms. An incomplete batch is discarded.

A 429 pauses new requests to that endpoint according to Retry-After or RetryInfo, with a 30-second default when neither is available. Transient failures get at most one retry with jitter inside the original time budget. A timed-out operation still running occupies its slot. The service never retries a chat turn, customer action or WhatsApp send as part of the Gemini retry. When a call cannot be served, PONDO can use a local approval, quote the original wording when translation is unavailable, or decline an unverified match.

Within a workspace, identical retrieval requests can share a result for up to five minutes. The cache holds at most 512 results per process. Keys incorporate model settings and the actual input, including shortlisted evidence for selection and approval version, language and tone for translations. Only successfully checked translations are reused. Ordinary generated chat answers, owner commands and customer profiles are outside this cache. The active approval is read from the database before releasing any answer.

Web chat sends and deletes take a per-chat lock before loading a conversation. Workers on the same host must share a writable lock directory. With file-backed SQLite this is `.pondo-chat-locks` beside the database. Other engines use `pondo-chat-locks` under the service account's temporary directory. Do not clear it while workers are running. At most 4096 empty files are created. Different chats can occasionally share a lock and wait. After 30 seconds of contention the API returns HTTP 409 before processing the new operation. This protects an in-progress turn through commit. It does not guarantee arrival order among multiple waiting requests. Multiple hosts or containers with separate filesystems still need a shared ordering mechanism. Account separately for other hosts, keys, or consumers of the same Gemini project quota. These limits do not enforce a project-wide token budget or daily quota across independent servers.

### Capacity checks

From backend in a disposable environment, run `python -m unittest discover -s tests -p "test_gemini*.py" -v`. These checks use synthetic databases and HTTPX mock transports. They cover simultaneous customers, identical questions, quota exhaustion, timeouts, overlapping turns and edits to an approval during selection.

Chat and lead changes commit together. SQLite queues the short write section within each process, after the provider returns. An interrupted save rolls back both records. Live conversation processing is never automatically replayed to recover from a database error.

### Reproducing the multi-worker chat test

Use an isolated backend copy without live settings. Run `python tests/test_chat_multiworker.py --race` and `python tests/test_chat_multiworker.py` separately with the installed interpreter. The first holds a price answer immediately before commit while another process requests possession. The second releases 100 concurrent ASGI handlers per wave across four spawned workers, rotating each chat to a different worker on every turn. The tests use disposable SQLite, simulated authentication, a process-local network guard, disabled WhatsApp and mocked Gemini HTTP. They check the exact sales replies, source references, corrected budgets, transcript order, CRM lead ownership and workspace denials. This does not measure end-to-end network latency, live model errors, production database handling or external quota capacity.

### Live Gemini checks with 100 synthetic customers

A temporary harness permitted only Gemini HTTPS. It used the same synthetic workspaces, exact seven-turn expectations and database assertions as the offline stress test. Gemini 3.5 Flash Lite selected approved passages and Gemini Embedding 001 embedded search questions and 20 approved entries. The check used the ASGI chat router with test identity injection and four local processes. WhatsApp was disabled.

| Worker assignment | Exact replies | Customers using a Gemini query vector | Replies using Gemini evidence selection | Local evidence replies | Provider errors |
|---|---:|---:|---:|---:|---|
| Original round robin | 700/700 | 40 | 12 | 188 | None |
| Group repeated questions within each workspace and rotate each turn | 700/700 | 100 | 38 | 162 | One HTTP 503 |

The second assignment was a test variation only. It assigned customer i at step s to worker `(i % 15 + 2 * int(tenant(i) == "north") + s) % 4`. Both tests used 100 simultaneous requests per wave. The grouped run returned 136 query vectors from 40 embedded inputs through same-workspace reuse. Eleven successful generation requests supported 38 selections including seven English, 17 Hindi and 14 Hinglish replies. Neither run encountered a provider 429 or timeout after the fixes. The local budget still limited requests. The other 500 replies per run covered budget recording and recall, corrections and refusing an unsupported discount. Each run verified 100 separate leads, all saved transcripts, and 100 cross-workspace denials. This measures constrained retrieval and local business logic. It does not test hundreds of unique free-form model generations.

A separate Gemini-only run used 12 simultaneous synthetic customers following four repeated conversation patterns in English, Hindi and Hinglish. The service was recreated before the third wave. All 36 replies matched the expected wording and source fingerprint. All sessions had seven messages including the greeting. The pooled run used ten successful embedding requests including publication, eight successful generation requests and one HTTP 503. Thirty-three turns used hybrid retrieval and three used local evidence. This short test does not establish sustained throughput for distinct questions or multiple backend processes.

## Multilingual sales checks

The synthetic conversations in `backend/tests/test_rag_dialogue.py` cover seven chats and 36 turns. Run `python -m unittest discover -s tests -p "test_rag*.py" -v` from backend for the offline replay and RAG suite. The offline replay simulates transliteration. With no provider, an unknown spelling in another script can lead to clarification or abstention. The offline replay checks translated wording and source references. The separate language suite includes tampered translations, language changes after restart, provider failure, withdrawal during translation and simulated WhatsApp STOP.

During a separate live evaluation, a temporary SQLite workspace used seven fictional approvals. Only Gemini HTTPS was allowed in the test process. Delivery was disabled. The first 23 turns scored 9/23 before corrections and 23/23 afterward. A further 13 turns exposed a missed negative parking policy, a unit change routed to budget discovery and a safe booking refusal that went through general generation. The updated booking check refuses to confirm personal unit bookings from public information.

After fixes the combined live run scored 36/36. Sixteen replies used Gemini evidence selection, six used local matching, two matched exactly, eleven declined and one requested clarification. Four generation requests returned HTTP 429 and one returned HTTP 503. A separate repeat of the four affected mixed-script turns passed with all four generation requests successful, including project spelling and negative parking policy selection. The live tests checked approved text and refusal behavior. They do not establish free-form conversation quality, throughput or conversion performance.

### Language and context regression checks

From the backend directory, run `python -m unittest discover -s tests -p "test_rag*.py" -v` in a disposable test copy with outbound traffic blocked. The language tests simulate dropped deposit terms, swapped refund and fee conditions, lost negation, duplicate or reordered placeholders and verification timeouts. They also check the exact translated text after reloading a conversation, switching languages, changing projects and receiving STOP through a mocked provider. A withdrawal during translation must suppress the answer.

For a live language evaluation, use fictional sources only, a disposable database and disabled messaging. Compare source question, language, numeric values, conditions and response text for every turn. Record fallback separately from successful translation. A model or network error can leave the customer with the approved source in its original language. Inspect HTTP 429 responses before sizing traffic. The evaluation's pacing is external to the production service.

## Retrieval verification

In a disposable copy without live settings, use the existing test interpreter, a synthetic SQLite database and a process-local socket guard. From backend run `python -m compileall -q .` and `python tests/test_rag.py -v`. All 12 tests passed locally. The PDF case requires the installed extractor. Tests cover owner permissions, preview and atomic approval, persistence, project clarification, follow-up context, unrelated facts, language variants, withdrawal during model selection, tenant isolation, mocked HTTP responses, timeout fallback and an inbound mock WhatsApp conversation with STOP.

The embedding fixture uses synthetic vectors and a stubbed HTTP client. This checks request shape, vector persistence, shortlisting and rejection of invented responses. It cannot measure real embedding recall. Separately, both synthetic XLS and XLSX files passed the preview parser. Chrome checked CSV preview, editing, approval reset, publishing a subset, citations, withdrawal, restart persistence and a narrow-screen edit. No WhatsApp sends occurred in the knowledge editor tests.

Before release, label realistic questions by project, expected passage and cases requiring clarification. Test the configured live models in authorized staging against that set, including false-positive prices, project switches, stale offers and latency. Confirm that citations resolve to the intended approval and that messages use only authorized public information.

## Verification

The commands below ran in disposable copies with the installed Python environment, synthetic SQLite databases, test-only mock credentials and a process-local socket guard. A normal checkout does not include the temporary guard. Final backend test processes reported zero blocked attempts. The early unmocked local bridge checks were blocked before connection and the affected tests now explicitly simulate bridge status, contacts or recent history.

| Command in the isolated backend | Final result |
| --- | --- |
| `python -m compileall -q .` | Exit 0 |
| `python tests/test_chat_evidence.py -v` | 18 passed, exit 0 |
| `python tests/test_whatsapp_batches.py -v` | 46 passed, exit 0 |
| `python tests/test_whatsapp_flow.py` | 10 integration scenarios passed, exit 0 |
| `python tests/test_whatsapp_multiworker.py` | Both processes exited 0. Four total mock calls for four operations. Concurrent approvals returned 200 and 409 |
| `python tests/test_release_config.py -v` | 2 passed, exit 0 |
| `python -c "from db.base import init_db; init_db()"` then `python tests/test_hero_journey.py` | Five demo sections passed, exit 0. Booking is only a simulation |
| `python -m alembic upgrade head`, `python -m alembic downgrade 07b8c9d0e1f2`, `python -m alembic upgrade head` | All exited 0. Checked revisions, tables and SQLite integrity |
| `git diff --check -- backend` from repository root | Exit 0 |

A separate writer and reader process preserved the same chat ID, lead ID and preferences. Another workspace was denied. The frontend snapshot used the installed dependencies with a local-only Node preloader. Both `node --require ../local-only.cjs ../node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json` and `node --require ../local-only.cjs ../node_modules/vite/bin/vite.js build` exited 0.

The temporary Chrome harness ran `python -X utf8 browser_test.py chat` with external requests blocked. Login, a new chat, unverified send questions, one simulated send, recipient recall, reply status, draft-only behavior, AI identity, price objection, corrected budget, unconfirmed visit and the Leads card passed. The final card showed one qualified 2 BHK inquiry in Baner at ₹72 lakh with a score of 65 and no probability. No customer message was sent.

## Before customer use

- Have a sales operator review the qualification criteria and public answers. Check language, objections, genuine corrections and handoff in a separately approved live-model evaluation.
- Verify device pairing, delivery receipts, timeout reconciliation, STOP and approval races with authorized staging devices. Never retry ambiguous sends without checking provider history.
- Rehearse recovery, monitoring, backups, worker contention and migration on the target database. Verify permissions and configuration in staging. The synthetic tests cannot establish live conversion performance or guarantee error-free free-form answers.

## Checking bulk outreach in PONDO chat

Use the **Latest bulk report** suggestion after starting a batch. The report is read-only. These prompts use the existing chat and require conversation read permission.

| Question | Scope |
|---|---|
| Latest bulk report | Most recently started sheet in this workspace |
| Bulk report for Asha | One unique full name from the sheet. A full WhatsApp number also works |
| Bulk report rows 2, 5, 9 | A group using original spreadsheet row numbers |
| Bulk report for Asha and Rohan | Exact names. An ambiguous or missing name stops the whole lookup |
| Bulk report no reply | Accepted rows with no linked reply |
| Bulk report overall | Current sheet including excluded rows and delivery failures |
| List campaigns | Workspace totals and the ten most recent short IDs |
| Bulk report 1234abcd rows 2, 5 | Choose a sheet using its actual short ID |

The chat shows up to ten rows. The connector's read-only `GET /whatsapp/batches/{batch_id}/report?selector=rows%202,5` route returns up to 100 rows. Counts cover the whole selection. Rates use accepted sends with stored outbound IDs, excluding failures. A linked reply is evidence of a response and can include an opt-out. It does not prove interest. Current CRM stages may predate the campaign. No revenue or causal sales lift is inferred. The latest chat message can be newer than the first campaign reply and is labeled separately.

A quote identifies its outbound message. Without a quote, attribution uses the most recent eligible outbound message in the thread. A reviewed follow-up can resolve its original row. Old duplicate reply links are marked uncertain in individual reports. Historical records are not rewritten.

For a first response such as “Price?”, include a project column (`project`, `project_name` or `project name`), mention that project in the sent text, and publish an approved question and answer in the same workspace. The project and any mentioned unit guide retrieval. Prices and terms must come from approved answers. Template labels without the original outbound wording do not establish a project. A saved language guides short replies until the customer supplies a clearer language signal.

Run `python -m unittest discover -s tests -p "test_bulk_results.py" -v` in an isolated backend copy with the process-local network guard. The test uses disposable SQLite, a fake WhatsApp dispatch function, and synthetic phone numbers. Its 100-contact case exercises queue processing and interleaved conversations after reopening storage. It does not measure simultaneous load, model fluency or actual provider delivery.
