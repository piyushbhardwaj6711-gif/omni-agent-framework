# PONDO WhatsApp delivery and contact memory

## Setup

Use the backend Python 3.11 environment. Install the pinned requirements, including `phonenumberslite` and `python-calamine`. For an Alembic-managed database, take a backup and apply the migration from `backend` using the same database URL as the API.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
```

If the project environment was created with uv and has no pip module, install with `uv pip install --python .venv/Scripts/python.exe -r requirements.txt` instead. The schedule sender migration is `07b8c9d0e1f2` after `f6a7b8c9d0e1`. Local demo startup also creates missing tables. Keep `ESTATEIQ_DATABASE_URL` pointed at persistent storage. Restart the API, frontend and local bridge together. The batch worker starts with FastAPI and needs a running API process with lifespan enabled.

- Set a stable `ESTATEIQ_JWT_SECRET` so the API can read existing connector credentials. Use authenticated workspaces for real contact data.
- For Meta, configure the app secret in Connectors or `ESTATEIQ_WHATSAPP_APP_SECRET`. Use the connector's webhook URL, verify token and message subscription. Production ignores unsigned or unverifiable Meta events.
- For a personal linked device, run the updated `backend/wa_bridge/server.mjs`. Set the same private value for `WA_BRIDGE_SECRET` and `ESTATEIQ_WHATSAPP_BRIDGE_SECRET`. Set `PONDO_BACKEND_URL` to the API origin if it differs from the bridge default. Keep the bridge private.
- The upload stores spreadsheet columns in the workspace database, including previews. Upload only fields needed for sending. Users with conversation read access can review and export them. Conversation write access is required to import, start, pause and resume.

## Sender changes and interrupted work

- The scheduler records the connector and sender when creating a schedule. A legacy schedule without a verified sender pauses on execution. Confirm the intended number and recreate that schedule. Switching from a personal account to Meta cannot change an existing schedule into an automatic send.
- Each scheduled occurrence is reserved before handing anything to the provider. Concurrent runs and stale polls cannot reuse it. Run now can advance the first occurrence. Later recurring sends must wait for the next due time. Paused automation requires an operator to resume the schedule.
- If a process stops mid-dispatch, a task can remain in `running` or a review in `sending`. Check the sender's actual chat before resolving it. Do not replay a request with uncertain delivery. The database and provider cannot commit as a single transaction.
- A committed opt-out blocks further sends. Manual and test sends cannot substitute for reviewing a proposal. An unapproved opening is excluded from active negotiation. Rejection pauses a pending deal opening.

## 1. Check a single send

1. Use a test workspace and an opted-in number you control. Connect WhatsApp. In **Connectors → WhatsApp → Send Test Message**, try a short invalid number first. Confirm an actionable error and no dispatch.
2. Enter the full international number and a short message. Double-click Send. Expect one request, a busy button and a confirmation. Check one matching outbound message in the inbox and on the receiving device. On Meta, use an open reply window for text.
3. In the inbox, simulate an offline request, send a draft and verify the text remains in the composer. Restore the connection and check the actual chat before retrying an unconfirmed send. For a stale session, reconnect the same account.
4. Transient connection failures and retryable API responses get up to three attempts with exponential delays. A Meta read timeout after posting has an unknown outcome, so the API requests manual checking. The bridge reuses a request ID for retries. Provider acceptance requires a message ID.

## 2. Verify a batch and its receipts

1. Prepare a UTF-8 CSV or the first worksheet of an XLSX or XLS workbook. Use headers such as `phone`, `name`, and `city`. Add two opted-in test contacts, one repeated number with different spacing, and one invalid number. Format phone cells as text to preserve international prefixes and digits. Fractional numbers and dot separators are rejected. Use digits, spaces, parentheses or hyphens. Maximum size is 5 MB, 50 columns and 10,000 rows.
2. Open **WhatsApp Inbox → Bulk messages**. Choose the file and check the phone column. Expect two valid rows, one duplicate and one invalid. The first valid occurrence wins. The +91 checkbox enables Indian local mobile numbers. Other local numbers need an international prefix. Verify an empty or damaged sheet returns a useful error.
3. Click **Save contacts** without connecting a sender. Check the new and matched counts and confirm no message appeared on the phone. Restart the test API, reopen the batch and reimport it. The valid numbers should match existing contacts. Recognized columns include city, location, area, BHK, budget with units, language, notes, preferences, requirements and last message. Customer corrections take priority over spreadsheet preferences.
4. Preview `Hi {{name}}, is {{city}} still your preferred city?` using the exact header names. For a Meta outreach template, select an approved template and supply its positional body variables in order, such as `{{name}} {{city}}`. Leave the field empty for a template without parameters. Header, media and button parameters are outside this flow. Any missing variable blocks the batch before the first send.
5. Confirm consent. On personal WhatsApp choose **Prepare for review**, then **Review messages**. Every contact needs a separate signed-in operator decision. Verify the phone and full text, tick the review box and approve just one. Reject another. Only the approved recipient should get a message. A personal scheduled task, including Run now, also requires approval for every occurrence. The batch queue can finish preparing proposals before anyone approves them.
6. For Meta, queue the messages. Pause and resume. Pending contacts stay in SQL across API restarts. Each workspace waits at least three seconds after each queued attempt. Rate limits, invalid credentials, disconnection, a changed sender, a paused connector or the AI kill switch can pause a batch. Fix the cause and resume. A message already in progress can finish. After an interrupted send the five-minute lease must expire before recovery. An unknown outcome is marked Failed for manual checking.
7. Open one message and reply from the test phone. **Sent** means the provider accepted the request. **Delivered** and **Read** require actual receipts. The inbox credits a quoted or latest eligible message. Batch rows track a contact response after each accepted send in the same conversation, including a reply to a later follow-up. **Replied** takes precedence over late receipts. A failed receipt displays the provider reason.
8. Choose **No reply yet**. Only accepted, delivered or read rows without a subsequent reply belong here. Draft a follow-up. With the review box checked, send a reply from the test phone. Verify the proposal disappears and cannot be approved. A conversational response may arrive. Repeat with STOP on a different test number and check there is no response or future outreach, even after reimport. The phone must receive the test message before simulating a receipt. A provider call already underway cannot be recalled.
9. Filter by status, refresh the page, reopen the batch from Recent batches, then export CSV. The export includes all original rows, normalized numbers, statuses, errors, message IDs and update times. Spreadsheet formula prefixes are escaped. The panel polls every three seconds while visible. Later receipts can still arrive after the worker finishes. If an approval is interrupted in the sending state, check the phone before any manual action. The server will not replay it automatically.

## 3. Verify memory across restarts

1. In a test conversation, give a property preference, a distinctive request and an initial budget. Exchange at least 36 prior messages, then correct the budget. Keep a second contact with a different budget for comparison.
2. Restart the API without changing the database. From the original phone, ask about the earlier request and updated budget. Check the agent receives the newest facts, recent turns and relevant older excerpts. Check the second contact stays separate. Model wording and the capabilities of the offline rules engine differ.
3. Inspect `whatsapp_messages` for the original turns, `wa_memory_blocks` for dated summaries, and `whatsapp_customers.extra_data.contact_memory` for current facts. The loader retains up to 12 previous messages verbatim, compacts older turns in groups of 24, and supplies the last three summaries, a partial summary and up to four older keyword matches. Failed sends are excluded from conversational context. Raw messages remain available. The inbox API supports `before=<message-id>` for earlier pages.

## Offline regression checks

From `backend`, run `.\.venv\Scripts\python.exe tests/test_whatsapp_batches.py`. The suite uses temporary SQLite databases and simulated providers. It covers retries, timeouts, expired credentials, concurrent claims, workspace isolation, spreadsheet validation, filtering and export, duplicate and out-of-order events, recovery, templates and a 45-day gap. It sends no messages externally.

The existing `tests/test_whatsapp_flow.py` integration suite assumes authentication is enabled and writes fixture data. Run it only with an isolated test database, a temporary JWT secret and external AI credentials disabled.
