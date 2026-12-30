# PONDO isolated release checks

## Scope and decision

**Go for an isolated demo. Hold live customer rollout.** The supplied overhaul directive ends during Part D after stage 4. No acceptance criteria for stages 5–11 or Parts E–G were included. This report covers the supplied requirements and the tests listed below. It is not a security certification, a legal assessment, a sales forecast or evidence of live model quality.

## Reproduction environment

- Windows, an existing Python virtual environment and the project's installed Node modules. The only new test dependencies were the approved PyPI packages pytest, psycopg with its binary extra, PyMuPDF and their dependencies in a temporary target. PostgreSQL 16 ran from the approved EnterpriseDB Windows binaries in a temporary directory. No service installation.
- A new directory per backend run contained only Python source files, migration templates and configuration files with extensions .ini and .toml. No project .env, live database, personal WhatsApp session or saved contact file was copied. The test processes used synthetic secrets and a Python startup audit hook denying non-loopback socket connects, lookups, sends and binds. This is a process-local control. The tests used intercepted provider calls. No system networking settings were changed.
- Isolated backend environment used ESTATEIQ_ENVIRONMENT=test, ESTATEIQ_AUTH_REQUIRED=true, ESTATEIQ_RUN_BACKGROUND_WORKERS=false, ESTATEIQ_WHATSAPP_BRIDGE_AUTOSTART=false, ESTATEIQ_ALLOW_MOCK_WHATSAPP=true, ESTATEIQ_WHATSAPP_DEBOUNCE_SECONDS=0, and a new SQLite database unless running the PostgreSQL checks. Tests override specific settings within their fixtures. The production validation fixture explicitly requires mock delivery to be off.
- The frontend build used a separate copy of source, index and build configuration with the existing node_modules and no project .env files. A Node preload blocked socket connections for the build. The browser used a loopback-only server, self-only connection policy, synthetic owner account and disabled delivery. The static asset server had to sit outside the API authentication middleware. An initial run served JS and CSS with HTTP 401 until that test server was corrected.
- The commands below use python to denote the project's Python executable with the temporary dependency and socket-guard directories on PYTHONPATH. Run them only from a disposable copy with these controls. Do not point migration tests at a working database.

## What the checks demonstrated

- The personal WhatsApp commander produced a pending proposal. The transport count for this follow-up stayed at 0 before approval and after an unchecked confirmation, increased to 1 on explicit approval, and stayed at 1 on replay. Parallel approval returned 200 and 409. A new inbound message committed between reservation and dispatch cancelled the proposal with HTTP 409 and zero sends. A STOP committed before the batch provider call yielded zero sends and a cancelled export with no Sent status.
- The two-worker WhatsApp test used four distinct synthetic destinations. The chat race test checked ordering and rejection of a competing send and delete. The four-worker 100-customer run was a separate ASGI chat exercise. It ran before the final WhatsApp-only budget and notice changes. The final pytest run covered those changes. It used English, Hindi and Hinglish questions, corrections to budgets, a discount question and follow-up references. It used synthetic model responses. The 100-contact bulk restart test is a different scenario from simultaneous chat traffic.
- The webhook replay probe initially failed with 1 reply instead of 2 across 2 unique turns. A trailing duplicate prevented a new message from being processed. The fix groups successfully persisted turns per conversation, and the new test checks both model and transport counts across replays. Another test injects an incorrect model budget of 99 lakh after a database reconnect. The exact recall questions in three languages use the recorded budgets of 80, 81 and 82 lakh.
- The browser reached Review messages, Analytics, Leads and Settings. A synthetic inventory CSV uploaded as a draft. Explicit approval and a page reload preserved the verified 2 BHK listing and its 80 lakh price. Analytics showed zero lead activity. In the advanced build, CSV preview showed one valid, one invalid and one duplicate contact. Excel with Number before Name matched the existing contact and added one. Reopening SQLite after server shutdown showed two named contacts and zero message rows. The UI test servers each recorded zero provider attempts.
- Tests cover real local text PDF parsing with PyMuPDF, approval before retrieval, synthetic webhook signatures, mock Meta document upload and message calls, media size and duration guards, operator takeover during inference, handoff email fallback, a mock SMTP STARTTLS sequence and failed-login diagnostics. Tests of legacy personal campaign records simulate the old eligibility path in fixtures. The separate current-policy tests verify personal bulk delivery is blocked. The browser did not exercise live connectors, a real incoming approval item, legacy XLS files or file drag-and-drop.
- No tests used a paid Gemini account, Meta account, real customer contact, linked personal device or live email relay. Exact price and unit checks narrow the risk of hallucinations. Free-form claims, summaries, translations, quoted conditions, audio recognition and real sales outcomes still require human evaluation.

## Before a real pilot

1. Restore a representative sanitized copy to staging, back it up and rehearse an upgrade with workers stopped. Run `python -m alembic upgrade head` before serving requests. Avoid using the tested downgrade as a data recovery procedure. It drops the new tables and columns, including verified sources, outcomes and turn logs. Restore a snapshot to recover their contents.
2. Review production configuration using the example environment file. Use PostgreSQL, secure cookies, explicit HTTPS origins, strong independent secrets, correct trusted proxy ranges and authenticated webhooks. Keep mock delivery disabled. Enable only the required worker processes and verify advisory lock failover on staging. Keep both advanced studio flags disabled for the three-tab launch. A Vite flag change needs a frontend rebuild.
3. Test real Gemini separately on approved synthetic inputs, including supported model and schema compatibility, paraphrases, Hindi/Hinglish voice notes, misleading numbers and terms, load, quotas, cost and response times. Check extraction from representative scanned and text PDFs against their originals before approving anything.
4. With separate permission, use a Meta test number and consenting test devices for delivery, templates, receipts, PDF and media, reply after approval, manual takeover, STOP and reconnect. Use disposable numbers only for the personal bridge. Check actual broker alerts and email delivery, including failure handling. No such messages were sent during this run.
5. Review operational monitoring, backups, retention, suppression-key rotation, consent and erasure with the operator. A notice timestamp records provider acceptance of a disclosure. It does not prove affirmative consent, reading or deletion from external providers, exports, logs or backups. The full pytest suite was run on SQLite. Standalone scripts outside pytest collection were only run where listed below. The four deprecation warnings come from the Starlette test client and legacy Python SMTP test modules. PostgreSQL had focused integration probes, not the complete suite.

## Commands and output

Temporary path prefixes are omitted. The migration transcript shows the last line of each Alembic command and the exit codes, plus separate integration assertions. Test counts overlap between focused and full runs.

### Backend regression suite

```text
python -m compileall -q .
python -m pytest -q --tb=short
compileall exit 0
.................................................................. [ 35%]
...................................................................................................................... [100%]
============================== warnings summary ===============================
..\..\..\..\..\..\OneDrive\Desktop\estateiq\backend\.venv\Lib\site-packages\starlette\testclient.py:40
  <user>\OneDrive\Desktop\estateiq\backend\.venv\Lib\site-packages\starlette\testclient.py:40: DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.
    _PortalFactoryType = typing.Callable[[], typing.ContextManager[anyio.abc.BlockingPortal]]

tests\test_signup_flow.py:19
  <isolated>/backend\tests\test_signup_flow.py:19: DeprecationWarning: The smtpd module is deprecated and unmaintained and will be removed in Python 3.12.  Please see aiosmtpd (https://aiosmtpd.readthedocs.io/) for the recommended replacement.
    import smtpd

..\..\..\..\..\Roaming\uv\python\cpython-3.11-windows-x86_64-none\Lib\smtpd.py:96
  <user>\AppData\Roaming\uv\python\cpython-3.11-windows-x86_64-none\Lib\smtpd.py:96: DeprecationWarning: The asyncore module is deprecated and will be removed in Python 3.12. The recommended replacement is asyncio
    import asyncore

..\..\..\..\..\Roaming\uv\python\cpython-3.11-windows-x86_64-none\Lib\smtpd.py:97
  <user>\AppData\Roaming\uv\python\cpython-3.11-windows-x86_64-none\Lib\smtpd.py:97: DeprecationWarning: The asynchat module is deprecated and will be removed in Python 3.12. The recommended replacement is asyncio
    import asynchat

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
184 passed, 4 warnings, 104 subtests passed in 231.43s (0:03:51)
exit 0
```

### Focused release checks

```text
python -m pytest -q tests/test_production_contracts.py tests/test_signup_release.py tests/test_bulk_results.py --disable-warnings --tb=short
37 passed, 1 warning in 90.97s (0:01:30)
exit 0
```

### Chat and WhatsApp races

```text
python tests/test_chat_multiworker.py --race
python tests/test_whatsapp_multiworker.py
PASS competing send and delete returned 409 before any provider call
overlap replies [(True, 'Cedar mein 2 BHK ki keemat 80 lakh se shuru hoti hai. Taxes ismein included nahi hain.', 0), (False, 'Cedar ka handover May 2030 ke liye planned hai.', 0)]
ordered history ['Cedar ka 2 BHK kitne ka hai?', 'Cedar mein 2 BHK ki keemat 80 lakh se shuru hoti hai. Taxes ismein included nahi hain.', 'Possession kab milega?', 'Cedar ka handover May 2030 ke liye planned hai.']
chat race exit 0
worker exits [0, 0]
mock destinations ['12025550101', '12025550102', '12025550103', '12025550104'] approval HTTP [200, 409] chat actions ['REVIEW', 'SEND_WHATSAPP_MESSAGE']
WhatsApp race exit 0
```

### 100 customers across four workers

```text
python tests/test_chat_multiworker.py
worker exits [0, 0, 0, 0] elapsed 25.02
mock calls Counter({'embeddings': 62, 'generation': 31, 'fabricated': 12, 'timeout': 4, '429': 3}) WhatsApp 0 request errors 0
failure counts Counter()
wave 1 100 p50/p95/max seconds 2.693 3.385 3.569
wave 2 100 p50/p95/max seconds 2.626 3.375 3.465
wave 3 100 p50/p95/max seconds 1.841 2.85 3.008
wave 4 100 p50/p95/max seconds 0.947 1.393 1.458
wave 5 100 p50/p95/max seconds 1.227 2.279 2.429
wave 6 100 p50/p95/max seconds 1.722 2.225 2.316
wave 7 100 p50/p95/max seconds 1.028 1.634 1.768
DB mismatches 0 [] distinct leads 100
PASS 100 customers 700 turns, 100 cross-tenant denials
exit 0
```

### Migrations and PostgreSQL integration

```text
python -m alembic upgrade head
python -m alembic downgrade -1
[inserted a synthetic legacy lead]
python -m alembic upgrade head
python -m alembic current
waiting for server to start.... done
server started
compileall exit 0
sqlite alembic upgrade head exit 0
INFO  [alembic.runtime.migration] Running upgrade 4b09e6633025 -> 5c90db610829, Verified sources, lead outcomes, turn telemetry and scoped incoming IDs.
sqlite alembic downgrade -1 exit 0
INFO  [alembic.runtime.migration] Running downgrade 5c90db610829 -> 4b09e6633025, Verified sources, lead outcomes, turn telemetry and scoped incoming IDs.
seeded old lead after downgrade
sqlite alembic upgrade head exit 0
INFO  [alembic.runtime.migration] Running upgrade 4b09e6633025 -> 5c90db610829, Verified sources, lead outcomes, turn telemetry and scoped incoming IDs.
sqlite alembic current exit 0
5c90db610829 (head)
populated legacy lead backfill PASS
postgres alembic upgrade head exit 0
INFO  [alembic.runtime.migration] Running upgrade 4b09e6633025 -> 5c90db610829, Verified sources, lead outcomes, turn telemetry and scoped incoming IDs.
postgres alembic downgrade -1 exit 0
INFO  [alembic.runtime.migration] Running downgrade 5c90db610829 -> 4b09e6633025, Verified sources, lead outcomes, turn telemetry and scoped incoming IDs.
seeded old lead after downgrade
postgres alembic upgrade head exit 0
INFO  [alembic.runtime.migration] Running upgrade 4b09e6633025 -> 5c90db610829, Verified sources, lead outcomes, turn telemetry and scoped incoming IDs.
postgres alembic current exit 0
5c90db610829 (head)
populated legacy lead backfill PASS
advisory lock contention + release PASS
PostgreSQL verified retrieval and tenant isolation PASS
PostgreSQL message + silent escalation + dashboard PASS
PostgreSQL erasure PASS
waiting for server to shut down..... done
server stopped
shutdown exit 0
exit 0
```

### Bridge syntax and default frontend build

```text
node --check backend/wa_bridge/server.mjs
exit 0
node --require ../local-only.cjs node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json
tsc exit 0
node --require ../local-only.cjs node_modules/vite/bin/vite.js build
vite v6.4.6 building for production...
transforming...
✓ 1993 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                            1.34 kB │ gzip:   0.70 kB
dist/assets/index-CvWAIM6j.css            69.06 kB │ gzip:  13.02 kB
dist/assets/check-D-1_zQSM.js              0.29 kB │ gzip:   0.24 kB
dist/assets/SuccessCheck-C3idFkm1.js       0.33 kB │ gzip:   0.27 kB
dist/assets/clock-C1qAhFVR.js              0.35 kB │ gzip:   0.27 kB
dist/assets/message-square-BE1RyQDX.js     0.35 kB │ gzip:   0.27 kB
dist/assets/Card-CW-zEknq.js               0.36 kB │ gzip:   0.27 kB
dist/assets/history-CsIx7e3g.js            0.41 kB │ gzip:   0.30 kB
dist/assets/circle-pause-C2zai-KD.js       0.41 kB │ gzip:   0.29 kB
dist/assets/user-check-CAsOm6m1.js         0.42 kB │ gzip:   0.32 kB
dist/assets/triangle-alert-Bbd2OArA.js     0.43 kB │ gzip:   0.31 kB
dist/assets/shield-BQg_Tqc7.js             0.44 kB │ gzip:   0.32 kB
dist/assets/send-CsPim9So.js               0.46 kB │ gzip:   0.33 kB
dist/assets/refresh-cw-D7BHp8oX.js         0.49 kB │ gzip:   0.33 kB
dist/assets/trash-2-DFR65CHH.js            0.53 kB │ gzip:   0.35 kB
dist/assets/utils-BL7HEORr.js              0.56 kB │ gzip:   0.31 kB
dist/assets/phone-Bud6RKZ-.js              0.56 kB │ gzip:   0.36 kB
dist/assets/Badge-B-rfilAL.js              0.63 kB │ gzip:   0.37 kB
dist/assets/map-pin-nKs7CmjD.js            0.80 kB │ gzip:   0.42 kB
dist/assets/DashboardView-D2D3cvZN.js      2.56 kB │ gzip:   1.16 kB
dist/assets/optOutHelpers-cVo-1ubU.js      2.65 kB │ gzip:   1.12 kB
dist/assets/AgentsView-BYtje7FR.js         7.50 kB │ gzip:   2.87 kB
dist/assets/LeadsView-D0wYz2uu.js         14.45 kB │ gzip:   4.59 kB
dist/assets/VisionView-BFWPWoZa.js        14.63 kB │ gzip:   5.07 kB
dist/assets/AgentDetail-BO_gO-I9.js       19.59 kB │ gzip:   5.05 kB
dist/assets/AutomationsView-pUUoiHGM.js   21.87 kB │ gzip:   5.67 kB
dist/assets/AgentWizard-DKFM7Tc9.js       22.23 kB │ gzip:   5.89 kB
dist/assets/ChatView-Bh8NCNpX.js          25.74 kB │ gzip:   8.10 kB
dist/assets/SettingsView-BasbM41y.js      33.08 kB │ gzip:   9.02 kB
dist/assets/ConnectorsView-Cbx9WxI3.js    48.49 kB │ gzip:  11.94 kB
dist/assets/WhatsAppInbox-DO4ZFq9s.js    132.77 kB │ gzip:  31.62 kB
dist/assets/index-DiImy7PT.js            373.89 kB │ gzip: 112.73 kB
✓ built in 11.85s
exit 0
```

### Advanced view build for spreadsheet tests

```text
$env:VITE_ENABLE_ADVANCED_STUDIO='true'
node --require ../local-only.cjs node_modules/vite/bin/vite.js build --outDir advanced-test
vite v6.4.6 building for production...
transforming...
✓ 1993 modules transformed.
rendering chunks...
computing gzip size...
advanced-test/index.html                            1.34 kB │ gzip:   0.69 kB
advanced-test/assets/index-CvWAIM6j.css            69.06 kB │ gzip:  13.02 kB
advanced-test/assets/check-DzKt7idv.js              0.29 kB │ gzip:   0.24 kB
advanced-test/assets/SuccessCheck-DXsDr5sR.js       0.33 kB │ gzip:   0.26 kB
advanced-test/assets/clock-BDMmpW_7.js              0.35 kB │ gzip:   0.27 kB
advanced-test/assets/message-square-C5gSBzw0.js     0.35 kB │ gzip:   0.27 kB
advanced-test/assets/Card-DZslmn3R.js               0.36 kB │ gzip:   0.26 kB
advanced-test/assets/history-DWUrZ9M_.js            0.41 kB │ gzip:   0.30 kB
advanced-test/assets/circle-pause-Dc73Qhw3.js       0.41 kB │ gzip:   0.29 kB
advanced-test/assets/user-check-JmvOXb4u.js         0.42 kB │ gzip:   0.32 kB
advanced-test/assets/triangle-alert-DlGqYORx.js     0.43 kB │ gzip:   0.31 kB
advanced-test/assets/shield-Obs4SjpG.js             0.44 kB │ gzip:   0.32 kB
advanced-test/assets/send-6D7eQdN1.js               0.46 kB │ gzip:   0.33 kB
advanced-test/assets/refresh-cw-Biq8Guzu.js         0.49 kB │ gzip:   0.33 kB
advanced-test/assets/trash-2-CtOi7Q4f.js            0.53 kB │ gzip:   0.35 kB
advanced-test/assets/utils-BL7HEORr.js              0.56 kB │ gzip:   0.31 kB
advanced-test/assets/phone-BUBnPmS3.js              0.56 kB │ gzip:   0.36 kB
advanced-test/assets/Badge-DRcRmAki.js              0.63 kB │ gzip:   0.36 kB
advanced-test/assets/map-pin-CzcRwBOS.js            0.80 kB │ gzip:   0.42 kB
advanced-test/assets/DashboardView-AEgWpKOA.js      2.56 kB │ gzip:   1.16 kB
advanced-test/assets/optOutHelpers-wVLn2ON7.js      3.11 kB │ gzip:   1.22 kB
advanced-test/assets/AgentsView-Dy6T-6X1.js         7.50 kB │ gzip:   2.87 kB
advanced-test/assets/LeadsView-Ck_65KTX.js         14.45 kB │ gzip:   4.59 kB
advanced-test/assets/VisionView-awEk5BTp.js        14.63 kB │ gzip:   5.07 kB
advanced-test/assets/AgentDetail-Ci5J7oPS.js       19.59 kB │ gzip:   5.05 kB
advanced-test/assets/AutomationsView-Dmy6nYH9.js   21.42 kB │ gzip:   5.55 kB
advanced-test/assets/AgentWizard-BJZrVQCa.js       22.23 kB │ gzip:   5.88 kB
advanced-test/assets/ChatView-pMVs3Xtx.js          25.74 kB │ gzip:   8.10 kB
advanced-test/assets/SettingsView-BMz1rQ0G.js      33.08 kB │ gzip:   9.02 kB
advanced-test/assets/ConnectorsView-2b05XcmQ.js    49.36 kB │ gzip:  12.00 kB
advanced-test/assets/WhatsAppInbox-BrbDPnBw.js    134.43 kB │ gzip:  31.75 kB
advanced-test/assets/index-BmGqmjlr.js            374.36 kB │ gzip: 112.81 kB
✓ built in 37.17s
exit 0
```
