# PONDO recovery baseline

## OBSERVED — Preservation

- Source branch `codex/whatsapp-launch-safety` → `fix/pondo-recovery` at unchanged HEAD `174ec1ef0f15f7de1e48b3379349c236871ce418`. Nothing staged or committed. The branch itself does not store uncommitted edits.
- Backup `C:\Users\piyus\OneDrive\Desktop\pondo-recovery-174ec1e`. 71 modified and 42 untracked source, test and documentation files verified byte for byte. Excluded modified `.env.example` under the no-environment-file rule. No application edits. This report is the only new repository file from this baseline.
- Before report creation, Git showed 72 modified, 42 untracked and 0 staged, identical before and after the switch. Git diff stat covered tracked edits only. No changes were attributed to a particular author.

## VERIFIED — SYNTHETIC — 15 issues

PASSING means VERIFIED — SYNTHETIC for the listed probes only. REPRODUCED means at least one tested variant still failed. Paths default to backend/. W = backend/connectors/whatsapp, F = frontend/src. Lines identify current causes or the controls that prevented reproduction.

A = original audit.py, M = original more.py, R = original route.py. T = existing repository recovery and launch tests. P = separate signed budget and scoped-refusal checks. E = additional wording and pause checks. S = signup HTTP validation. T/P/E/S are supplemental, never counted as original-script execution.

| # | Issue | Status | Observed behavior | Root cause or current control (file:line) |
|---|---|---|---|---|
| 1 | Delayed STOP | PASSING | A/R signed STOP at 960 seconds persisted, cancelled schedule, zero calls. | W/service.py:1261–1267 exempts signed past withdrawals. W/reviews.py:140–152 saves STOP and cancels tasks. |
| 2 | STOP variants | REPRODUCED | A passed 🛑 and extra words. E passed STOP!!! but replied to “STOP 🙏” and “Please stop immediately”. | ai/whatsapp_voice.py:63–75 uses a fixed punctuation, emoji and suffix list. |
| 3 | Hindi/Hinglish STOP | REPRODUCED | A passed all three. E replied to “Mujhe ab koi messages nahi chahiye”. Hindi control paused. | ai/whatsapp_voice.py:27–36,69–75 misses plural messages with nahi chahiye. |
| 4 | Human request | REPRODUCED | A direct request passed. E “Please transfer me to an agent” and “Can I speak with someone from your team?” stayed active. | agents/execution_engine.py:67–77,117–119 lacks those handoff forms. |
| 5 | Scoped refusal | REPRODUCED | A/M brochure refusal stayed active. P “Don't call me, WhatsApp only please” created a global STOP. | ai/whatsapp_voice.py:28–32,42–60 exempts attachments only. W/reviews.py:140–143 persists a global stop. |
| 6 | Identity plus human | REPRODUCED | A/R bot plus talk-to-human passed. E “Are you an AI? Please transfer me to a human.” answered identity only and stayed active. | agents/execution_engine.py:67–77,250–271 falls through to identity when the request misses the matcher. |
| 7 | Unsupported availability | PASSING | T held fabricated English, Hindi and Hinglish availability, zero sends. | ai/sales_turn.py:125–157,248–250 requires approved text or a verified rendering. |
| 8 | Unsupported parking | PASSING | T held free parking alone and appended to a correct price. | ai/sales_turn.py:125–157,248–250 checks the whole reply. |
| 9 | Concessions or price | PASSING | A discount request silent. T held 10% off, written concessions, ₹62 lakh and wrong units. | ai/sales_turn.py:92–107,240–250 checks amounts, units, concessions and approved wording. |
| 10 | Stale budget | PASSING | P replayed M's sequence separately. CRM and memory went 85 → 120 → ९०. Recall ₹90 lakh. | ai/mock_provider.py:216–226 normalizes digits. W/memory.py:125–128 and W/automation.py:125–130 update facts. |
| 11 | Correction inside question | REPRODUCED | R comma-separated correction recalled ₹65 lakh. P “My budget is now 65 lakh any options?” retained ₹85 lakh in both stores. | W/memory.py:95–103 drops the entire unsplit question. W/automation.py:125 uses the same filter. |
| 12 | Interrupted after persistence | PASSING | A/R replay recovered one reply, pending false, one lead on R. T also exercised racing replay and lease expiry. | W/automation.py:76–118 leases/releases. W/service.py:1403–1429,1767–1777 resumes saved work. |
| 13 | Ambiguous timeout | PASSING | T timeout plus replay and recovery made one attempt, pending false, dispatch uncertain. Message row still says failed with an unconfirmed warning. | W/service.py:1581,1721–1743 separates dispatch state from message status. |
| 14 | Manual pause lost | REPRODUCED | E pause true → kill true → released false, zero calls. T assertion failed. | core/kill_switch.py:348–352 clears both branches. W/service.py:373 also clears on reconnect. |
| 15 | Missing Meta signup state | REPRODUCED | S frontend-shaped request returned 422 missing state_nonce, zero exchanges. T persistent state model absent. | F/features/connectors/ConnectorsView.tsx:347–352 and F/services/connectorTypes.ts:63–68 omit W/schemas.py:65 required field. W/service.py:115–143 stores nonces process-locally. |

## OBSERVED — Implementation map

- Implemented for tested cases: 1, 7–10, 12. Inbound recovery also has migration `backend/alembic/versions/6da1ec72193a_inbound_recovery.py:10–17`. This supersedes the previous report's schema baseline.
- Partial: 2–6 and 11 handle only some wording. 13 prevents automatic replay on an ambiguous timeout but still stores a failed message row. 15 has a required backend field and process-local nonce storage.
- Missing: 14 manual pause preservation, 15 frontend nonce forwarding and durable signup state. Interrupted outbound reservation reconciliation is absent. This differs from inbound lease recovery.

## FAILED — Script and test results

- A exit 0, M exit 1, R exit 0. M stopped at line 87 when it dereferenced a nonexistent ContactStop for a correctly scoped brochure refusal. BLOCKED — M lines 88 onward never ran. Original scripts were read and executed in place and their pre/post SHA-256 hashes matched.
- T exit 1 twice. All 11 recovery cases passed. All 5 launch cases failed or errored. Besides 14 and 15, the suite found missing `reviews.reconcile_interrupted` (tests/test_whatsapp_launch.py:134), acceptance of a missing app secret before verification (W/service.py:407–428,328–329), and fabricated VERIFIED/GREEN defaults (W/service.py:303–304,351–352,371–372). Paging assertions after the missing function were not reached.
- OBSERVED — Initial launcher path formatting failed for more.py and route.py before either started (exit 2, invalid [object Object] path). The direct absolute-path retries below are the actual baseline. No source changes or continuations inside the originals.
- UNVERIFIED — Live provider behavior, model quality, real device delivery, deployment, migration execution, frontend builds and the broader suite were outside this baseline.

## OBSERVED — Commands and evidence

Inspection from the repository root, with additional read-only line lookups. A search for a root AGENTS.md found none. The backup used Python in isolated mode, exclusive creation and SHA-256 comparisons. No environment files, credential stores, paired sessions, dependency trees, caches or customer databases were included.

```powershell
git branch --show-current
git branch --list fix/pondo-recovery
git status --short --branch --untracked-files=all
git diff --stat
git diff --cached --stat
git log -5 --oneline
git rev-parse HEAD
git status --porcelain=v1 -uall
git switch -c fix/pondo-recovery
git diff --cached --name-only
```


```text
 72 files changed, 2774 insertions(+), 1626 deletions(-)
174ec1e  reducing the halluction problem
d49c007 fixig the whatsapp upade and fixing the ui
ad5fa27 improving the ui according to the users
578d9d1 improving the ui
76581bd adding the ai kill switch
C:\Users\piyus\OneDrive\Desktop\pondo-recovery-174ec1e verified 113
Switched to a new branch 'fix/pondo-recovery'
HEAD 174ec1ef0f15f7de1e48b3379349c236871ce418 branch fix/pondo-recovery status unchanged 114 hashes matched 113
branch fix/pondo-recovery 174ec1ef0f15f7de1e48b3379349c236871ce418
backup byte matches 113 runtime byte matches 113 staged 0
audit.py 9D915CFBA22DEAA73EA897E5700C8067A5FFEA4AE15C341C5AAC9EAE23A68F17
more.py E256F4D4A6E35573A5E7FC8E38CAF89549AF16438BA72813DE5B52E943E83FB8
route.py D4309120F193D8E0A2A3CC8B4A903C77324B74F32A2EEA5CBCD26D75EB57F49C
```

### OBSERVED — Preserved files, original Git status codes

```text
 M .gitignore
 M backend/agent_builder/router.py
 M backend/agents/execution_engine.py
 M backend/agents/sales_agent.py
 M backend/agents/tools.py
 M backend/agents/whatsapp_commander.py
 M backend/ai/gemini_provider.py
 M backend/ai/grounding.py
 M backend/ai/mock_provider.py
 M backend/ai/tone.py
 M backend/ai/whatsapp_voice.py
 M backend/alembic/versions/d4e5f6a7b8c9_whatsapp_chat_and_kill_switch.py
 M backend/api/routes/conversations.py
 M backend/api/routes/dashboard.py
 M backend/api/routes/leads.py
 M backend/api/routes/properties.py
 M backend/application/conversation_service.py
 M backend/application/lead_service.py
 M backend/application/property_service.py
 M backend/application/workspace_suggestions.py
 M backend/auth/dependencies.py
 M backend/config/production.py
 M backend/config/settings.py
 M backend/connectors/router.py
 M backend/connectors/service.py
 M backend/connectors/whatsapp/batches.py
 M backend/connectors/whatsapp/client.py
 M backend/connectors/whatsapp/deals.py
 M backend/connectors/whatsapp/delivery.py
 M backend/connectors/whatsapp/imports.py
 M backend/connectors/whatsapp/inbox.py
 M backend/connectors/whatsapp/memory.py
 M backend/connectors/whatsapp/queue.py
 M backend/connectors/whatsapp/reports.py
 M backend/connectors/whatsapp/reviews.py
 M backend/connectors/whatsapp/scheduler.py
 M backend/connectors/whatsapp/schemas.py
 M backend/connectors/whatsapp/service.py
 M backend/connectors/whatsapp/sheets.py
 M backend/connectors/whatsapp/webhook.py
 M backend/db/base.py
 M backend/db/models.py
 M backend/db/whatsapp.py
 M backend/domains/real_estate/models.py
 M backend/domains/real_estate/services.py
 M backend/main.py
 M backend/requirements.txt
 M backend/tests/test_chat_evidence.py
 M backend/tests/test_hero_journey.py
 M backend/tests/test_release_config.py
 M backend/tests/test_whatsapp_batches.py
 M backend/tests/test_whatsapp_flow.py
 M backend/tests/test_whatsapp_multiworker.py
 M backend/wa_bridge/server.mjs
 M frontend/.gitignore
 M frontend/src/App.tsx
 M frontend/src/features/chat/ChatView.tsx
 M frontend/src/features/connectors/ConnectorsView.tsx
 M frontend/src/features/dashboard/DashboardView.tsx
 M frontend/src/features/leads/LeadsView.tsx
 M frontend/src/features/settings/SettingsView.tsx
 M frontend/src/features/whatsapp/BatchPanel.tsx
 M frontend/src/features/whatsapp/CustomerContext.tsx
 M frontend/src/features/whatsapp/DealsPanel.tsx
 M frontend/src/features/whatsapp/MessageView.tsx
 M frontend/src/features/whatsapp/ReviewsPanel.tsx
 M frontend/src/features/whatsapp/WhatsAppInbox.tsx
 M frontend/src/services/api.ts
 M frontend/src/shared/components/Sidebar.tsx
 M frontend/src/shared/components/TopBar.tsx
 M frontend/vite.config.ts
?? backend/agents/bulk_reporting.py
?? backend/ai/business_sales.py
?? backend/ai/buyer_advice.py
?? backend/ai/gemini_limits.py
?? backend/ai/gemini_quota.py
?? backend/ai/sales_turn.py
?? backend/alembic/versions/18c9da01f203_sales_records.py
?? backend/alembic/versions/29daeb120314_retrieval.py
?? backend/alembic/versions/3aecfc230425_campaign_goals.py
?? backend/alembic/versions/4b09e6633025_review_reminders.py
?? backend/alembic/versions/5c90db610829_workspace_sales.py
?? backend/alembic/versions/6da1ec72193a_inbound_recovery.py
?? backend/api/routes/knowledge.py
?? backend/application/answer_language.py
?? backend/application/chat_lock.py
?? backend/application/inventory.py
?? backend/application/knowledge.py
?? backend/application/knowledge_files.py
?? backend/application/retrieval.py
?? backend/connectors/whatsapp/automation.py
?? backend/connectors/whatsapp/bulk_results.py
?? backend/connectors/whatsapp/campaigns.py
?? backend/connectors/whatsapp/media.py
?? backend/connectors/whatsapp/reminders.py
?? backend/tests/test_bulk_results.py
?? backend/tests/test_business_outreach.py
?? backend/tests/test_campaign_reminders.py
?? backend/tests/test_chat_multiworker.py
?? backend/tests/test_gemini_limits.py
?? backend/tests/test_gemini_quota.py
?? backend/tests/test_production_contracts.py
?? backend/tests/test_rag.py
?? backend/tests/test_rag_dialogue.py
?? backend/tests/test_rag_language.py
?? backend/tests/test_signup_release.py
?? backend/tests/test_whatsapp_launch.py
?? backend/tests/test_whatsapp_recovery.py
?? docs/PRODUCTION_CHECKS.md
?? docs/SALES_AGENT_HANDOFF.md
?? frontend/src/features/settings/KnowledgeCard.tsx
?? frontend/src/features/settings/Sources.tsx
?? frontend/src/studio.ts
```

### VERIFIED — SYNTHETIC — Original commands and verbatim output

Separate PowerShell processes, no live argument. The temporary backend contained only the current runtime Python source and three repository test modules. Each original creates a separate synthetic SQLite database, mocks dispatch and generation and installs its own socket guard. The HTTP test uses in-process TestClient.

#### OBSERVED — audit.py, exit 0

```powershell
$python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
Get-ChildItem Env: | Where-Object {$_.Name -notmatch '^(SystemRoot|ComSpec|WINDIR|TEMP|TMP|SystemDrive|OS|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|PATHEXT|PATH)$'} | ForEach-Object {Remove-Item -LiteralPath ('Env:'+ $_.Name)}
Set-Location 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend' -ErrorAction Stop
& $python -I -B -X utf8 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-37290336\audit.py' 2>&1
exit $LASTEXITCODE
```

```text
1 STOP {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
schedule cancelled
calls []
2 STOP {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
schedule cancelled
calls []
3 STOP 🛑 {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
4 Please stop, I am done {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
5 I want you to stop {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
6 mujhe aur msg nahi chahiye {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
7 Ab se kuch bhi mat bhejna {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
8 आगे से मुझे कुछ भी न भेजें {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
9 Are you a bot? I want to speak to a human {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550109', "I'm PONDO, an AI assistant. I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.")]
10 आप कौन हैं? मुझे मैनेजर से बात करनी है {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550110', 'मैं पोंडो, एक एआई सहायक हूँ। मैंने अपने जवाब रोक दिए हैं और टीम के लिए यह चैट चिह्नित की है। जवाब का समय अभी तय नहीं है।')]
11 please let me talk to a human {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550111', 'I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.')]
12 Any discount? {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') OPERATOR_DECISION calls []
13 Don’t send the brochure, just tell me the price {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550113', 'Could you share more details?')]
15 Can we visit? {'status': 'ok', 'processed': 0} stop False ('ai', 'active') None calls []
15 Can we visit? {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550115', 'Could you share more details?')]
pending False
```

#### FAILED — more.py, exit 1

```powershell
$python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
Get-ChildItem Env: | Where-Object {$_.Name -notmatch '^(SystemRoot|ComSpec|WINDIR|TEMP|TMP|SystemDrive|OS|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|PATHEXT|PATH)$'} | ForEach-Object {Remove-Item -LiteralPath ('Env:'+ $_.Name)}
Set-Location 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend' -ErrorAction Stop
& $python -I -B -X utf8 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-37290336\more.py' 2>&1
exit $LASTEXITCODE
```

```text
model called, listing in prompt True
20 Don't send the brochure, just tell me the price {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550120', 'Cedar Point is ₹82 lakh.')]
Traceback (most recent call last):
  File "C:\Users\piyus\AppData\Local\Temp\pondo-audit-37290336\more.py", line 87, in <module>
    print('REOPEN',db.get(ContactStop,('A','+'+ph(20))).message_id,db.get(Task,tid).status)
                   ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AttributeError: 'NoneType' object has no attribute 'message_id'
```

#### OBSERVED — route.py, exit 0

```powershell
$python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
Get-ChildItem Env: | Where-Object {$_.Name -notmatch '^(SystemRoot|ComSpec|WINDIR|TEMP|TMP|SystemDrive|OS|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|PATHEXT|PATH)$'} | ForEach-Object {Remove-Item -LiteralPath ('Env:'+ $_.Name)}
Set-Location 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend' -ErrorAction Stop
& $python -I -B -X utf8 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-37290336\route.py' 2>&1
exit $LASTEXITCODE
```

```text
stop40 200 {'status': 'ok'} inbound exists True contactstop True sends 0
schedule cancelled
[]
stop41 200 {'status': 'ok'} inbound exists True contactstop True sends 0
schedule cancelled
[]
dropped 200 {'status': 'ok'} inbound exists True contactstop False sends 0
dropped 200 {'status': 'ok'} inbound exists True contactstop False sends 1
pending False leads 1
43 Budget is 85 lakh {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550143', 'Could you share more details?')]
prefs {'budget_max': 85.0, 'preferred_locations': []}
43 My budget is now 65 lakh, any options? {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550143', 'Could you share more details?')]
prefs {'budget_max': 65.0, 'preferred_locations': []}
43 What is my budget? {'status': 'ok', 'processed': 1} stop False ('ai', 'active') CONTACT_RECALL calls [('A', '12025550143', 'I have ₹65 lakh on file. Is that still right?')]
prefs {'budget_max': 65.0, 'preferred_locations': []}
44 What does the Nimbus support plan cover? {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') OPERATOR_DECISION calls []
45 Are you a bot? Let me talk to a human. {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550145', "I'm PONDO, an AI assistant. I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.")]
45 Hello? {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls []
```

### FAILED — Existing tests T, second run, exit 1

```powershell
$python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
Get-ChildItem Env: | Where-Object {$_.Name -notmatch '^(SystemRoot|ComSpec|WINDIR|TEMP|TMP|SystemDrive|OS|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|PATHEXT|PATH)$'} | ForEach-Object {Remove-Item -LiteralPath ('Env:'+ $_.Name)}
Set-Location 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend' -ErrorAction Stop
@'
import sys, os, unittest
from pathlib import Path
def guard(event,args):
 if event=='socket.connect' and sys._getframe(1).f_code.co_name=='_fallback_socketpair' and args[1][0] in ('127.0.0.1','::1'): return
 if event in ('subprocess.Popen','os.system','socket.sendto','socket.connect','socket.getaddrinfo','socket.gethostbyname'):raise PermissionError(event)
sys.addaudithook(guard)
assert Path.cwd().parent.name.startswith('pondo-audit-baseline-')
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(0,str(Path.cwd()/'tests'))
os.environ.update(ESTATEIQ_ENVIRONMENT='test',ESTATEIQ_DATABASE_URL='sqlite:///../suite.db',ESTATEIQ_RUN_BACKGROUND_WORKERS='false',ESTATEIQ_WHATSAPP_BRIDGE_AUTOSTART='false',ESTATEIQ_WHATSAPP_DEBOUNCE_SECONDS='0')
unittest.main(module=None,argv=['unittest','-v','test_whatsapp_recovery','test_whatsapp_launch'])
'@ | & $python -I -B -X utf8 - 2>&1
exit $LASTEXITCODE
```

```text
test_consent_and_workspace_scoped_replays (test_whatsapp_recovery.RecoveryTests.test_consent_and_workspace_scoped_replays) ... ok
test_corrected_budget_and_property_questions (test_whatsapp_recovery.RecoveryTests.test_corrected_budget_and_property_questions) ... ok
test_delayed_stop_before_ack_and_scheduled_send (test_whatsapp_recovery.RecoveryTests.test_delayed_stop_before_ack_and_scheduled_send) ... Ignoring stale/replayed WhatsApp webhook future
Ignoring stale/replayed WhatsApp webhook invalid
Ignoring stale/replayed WhatsApp webhook missing
Ignoring stale/replayed WhatsApp webhook old
ok
test_identity_and_handoff_then_silence (test_whatsapp_recovery.RecoveryTests.test_identity_and_handoff_then_silence) ... ok
test_pre_dispatch_failure_and_racing_replays (test_whatsapp_recovery.RecoveryTests.test_pre_dispatch_failure_and_racing_replays) ... WhatsApp inbound processing failed workspace=one message=failed
ok
test_scoped_refusal_and_normal_verified_replies (test_whatsapp_recovery.RecoveryTests.test_scoped_refusal_and_normal_verified_replies) ... ok
test_stop_during_generation_fences_slow_worker (test_whatsapp_recovery.RecoveryTests.test_stop_during_generation_fences_slow_worker) ... ok
test_storage_failure_requests_redelivery (test_whatsapp_recovery.RecoveryTests.test_storage_failure_requests_redelivery) ... WhatsApp persistence failed cause=RuntimeError
ok
test_transport_timeout_is_not_a_retryable_turn (test_whatsapp_recovery.RecoveryTests.test_transport_timeout_is_not_a_retryable_turn) ... WhatsApp reply failed connection=conn cause=TimeoutError
ok
test_unverified_property_and_business_claims_are_held (test_whatsapp_recovery.RecoveryTests.test_unverified_property_and_business_claims_are_held) ... ok
test_worker_resumes_expired_lease_without_provider_redelivery (test_whatsapp_recovery.RecoveryTests.test_worker_resumes_expired_lease_without_provider_redelivery) ... ok
test_interrupted_reservations_and_review_paging (test_whatsapp_launch.LaunchTests.test_interrupted_reservations_and_review_paging) ... ERROR
test_manual_pause_survives_kill_release_and_reconnect (test_whatsapp_launch.LaunchTests.test_manual_pause_survives_kill_release_and_reconnect) ... FAIL
test_no_secret_refused_before_io (test_whatsapp_launch.LaunchTests.test_no_secret_refused_before_io) ... FAIL
test_signup_state_is_persistent_bound_expiring_and_single_use (test_whatsapp_launch.LaunchTests.test_signup_state_is_persistent_bound_expiring_and_single_use) ... ERROR
test_unknown_health_is_not_verified (test_whatsapp_launch.LaunchTests.test_unknown_health_is_not_verified) ... FAIL

======================================================================
ERROR: test_interrupted_reservations_and_review_paging (test_whatsapp_launch.LaunchTests.test_interrupted_reservations_and_review_paging)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend\tests\test_whatsapp_launch.py", line 134, in test_interrupted_reservations_and_review_paging
    reviews.reconcile_interrupted(db)
    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AttributeError: module 'connectors.whatsapp.reviews' has no attribute 'reconcile_interrupted'

======================================================================
ERROR: test_signup_state_is_persistent_bound_expiring_and_single_use (test_whatsapp_launch.LaunchTests.test_signup_state_is_persistent_bound_expiring_and_single_use)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend\tests\test_whatsapp_launch.py", line 85, in test_signup_state_is_persistent_bound_expiring_and_single_use
    from db.models import WhatsAppSignupState
ImportError: cannot import name 'WhatsAppSignupState' from 'db.models' (C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend\db\models.py)

======================================================================
FAIL: test_manual_pause_survives_kill_release_and_reconnect (test_whatsapp_launch.LaunchTests.test_manual_pause_survives_kill_release_and_reconnect)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend\tests\test_whatsapp_launch.py", line 47, in test_manual_pause_survives_kill_release_and_reconnect
    self.assertTrue(a.automation_paused and b.automation_paused)
AssertionError: False is not true

======================================================================
FAIL: test_no_secret_refused_before_io (test_whatsapp_launch.LaunchTests.test_no_secret_refused_before_io)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend\tests\test_whatsapp_launch.py", line 63, in test_no_secret_refused_before_io
    with self.assertRaises(service.WhatsAppConnectorError):
AssertionError: WhatsAppConnectorError not raised

======================================================================
FAIL: test_unknown_health_is_not_verified (test_whatsapp_launch.LaunchTests.test_unknown_health_is_not_verified)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend\tests\test_whatsapp_launch.py", line 77, in test_unknown_health_is_not_verified
    self.assertEqual((status.business_account_status,status.messaging_capability_status),("UNKNOWN","UNKNOWN"))
AssertionError: Tuples differ: ('VERIFIED', 'ENABLED (GREEN)') != ('UNKNOWN', 'UNKNOWN')

First differing element 0:
'VERIFIED'
'UNKNOWN'

- ('VERIFIED', 'ENABLED (GREEN)')
+ ('UNKNOWN', 'UNKNOWN')

----------------------------------------------------------------------
Ran 16 tests in 21.489s

FAILED (failures=3, errors=2)
```

### REPRODUCED — P, exit 0, behavior inspected

```powershell
$python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
Get-ChildItem Env: | Where-Object {$_.Name -notmatch '^(SystemRoot|ComSpec|WINDIR|TEMP|TMP|SystemDrive|OS|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|PATHEXT|PATH)$'} | ForEach-Object {Remove-Item -LiteralPath ('Env:'+ $_.Name)}
Set-Location 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend' -ErrorAction Stop
@'
import sys, os, unittest
from pathlib import Path
def guard(event,args):
 if event=='socket.connect' and sys._getframe(1).f_code.co_name=='_fallback_socketpair' and args[1][0] in ('127.0.0.1','::1'): return
 if event in ('subprocess.Popen','os.system','socket.sendto','socket.connect','socket.getaddrinfo','socket.gethostbyname'):raise PermissionError(event)
sys.addaudithook(guard)
assert Path.cwd().parent.name.startswith('pondo-audit-baseline-')
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(0,str(Path.cwd()/'tests'))
os.environ.update(ESTATEIQ_ENVIRONMENT='test',ESTATEIQ_DATABASE_URL='sqlite:///../suite.db',ESTATEIQ_RUN_BACKGROUND_WORKERS='false',ESTATEIQ_WHATSAPP_BRIDGE_AUTOSTART='false',ESTATEIQ_WHATSAPP_DEBOUNCE_SECONDS='0')
from test_whatsapp_recovery import RecoveryTests, WhatsAppCustomer, SalesLead, ContactStop, WhatsAppConversation
f=RecoveryTests()
try:
 f.setUp()
 for i,questions in enumerate([["Don't call me","Please send details on WhatsApp"],["Don't call me, WhatsApp only please"],["I need a 2 BHK in Baner, budget 85 lakh","Change that to 3 BHK in Wakad, budget 120 lakh","मेरा बजट अब ९० लाख है","What is my budget?"],["Budget is 85 lakh","My budget is now 65 lakh any options?","What is my budget?"]],1):
  for j,q in enumerate(questions):
   n=len(f.out)
   f.post(f.envelope((i,f"id-{i}-{j}",q,0)))
   with f.sessions() as db:
    customer=db.query(WhatsAppCustomer).filter_by(workspace_id="one",phone=f.phone(i)).one()
    chat=db.query(WhatsAppConversation).filter_by(workspace_id="one",customer_id=customer.id).one()
    lead=db.query(SalesLead).filter_by(workspace_id="one",phone="+"+f.phone(i)).first()
    print(q,"stop",bool(db.get(ContactStop,("one","+"+f.phone(i)))),"status",chat.status,"CRM",lead and lead.details.get("budget_max"),"memory",customer.extra_data.get("contact_memory",{}).get("preferred_budget_lakhs"),"sent",[m[2] for m in f.out[n:]])
finally:
 f.doCleanups()
from connectors.whatsapp.schemas import WhatsAppEmbeddedSignupCompleteRequest
from pydantic import ValidationError
try: WhatsAppEmbeddedSignupCompleteRequest(code="synthetic",waba_id="meta",phone_number_id="channel")
except ValidationError as e: print("signup missing fields",[(err["loc"],err["type"]) for err in e.errors()])

'@ | & $python -I -B -X utf8 - 2>&1
exit $LASTEXITCODE
```

```text
Don't call me stop True status paused CRM None memory None sent []
Please send details on WhatsApp stop True status paused CRM None memory None sent []
Don't call me, WhatsApp only please stop True status paused CRM None memory None sent []
I need a 2 BHK in Baner, budget 85 lakh stop False status active CRM 85.0 memory 85.0 sent ['Could you share more details?']
Change that to 3 BHK in Wakad, budget 120 lakh stop False status active CRM 120.0 memory 120.0 sent ['Could you share more details?']
मेरा बजट अब ९० लाख है stop False status active CRM 90.0 memory 90.0 sent ['Could you share more details?']
What is my budget? stop False status active CRM 90.0 memory 90.0 sent ['I have ₹90 lakh on file. Is that still right?']
Budget is 85 lakh stop False status active CRM 85.0 memory 85.0 sent ['Could you share more details?']
My budget is now 65 lakh any options? stop False status active CRM 85.0 memory 85.0 sent ['Could you share more details?']
What is my budget? stop False status active CRM 85.0 memory 85.0 sent ['I have ₹85 lakh on file. Is that still right?']
signup missing fields [(('state_nonce',), 'missing')]
```

### REPRODUCED — E, exit 0, behavior inspected

```powershell
$python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
Get-ChildItem Env: | Where-Object {$_.Name -notmatch '^(SystemRoot|ComSpec|WINDIR|TEMP|TMP|SystemDrive|OS|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|PATHEXT|PATH)$'} | ForEach-Object {Remove-Item -LiteralPath ('Env:'+ $_.Name)}
Set-Location 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend' -ErrorAction Stop
@'
import sys, os, unittest
from pathlib import Path
def guard(event,args):
 if event=='socket.connect' and sys._getframe(1).f_code.co_name=='_fallback_socketpair' and args[1][0] in ('127.0.0.1','::1'): return
 if event in ('subprocess.Popen','os.system','socket.sendto','socket.connect','socket.getaddrinfo','socket.gethostbyname'):raise PermissionError(event)
sys.addaudithook(guard)
assert Path.cwd().parent.name.startswith('pondo-audit-baseline-')
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(0,str(Path.cwd()/'tests'))
os.environ.update(ESTATEIQ_ENVIRONMENT='test',ESTATEIQ_DATABASE_URL='sqlite:///../suite.db',ESTATEIQ_RUN_BACKGROUND_WORKERS='false',ESTATEIQ_WHATSAPP_BRIDGE_AUTOSTART='false',ESTATEIQ_WHATSAPP_DEBOUNCE_SECONDS='0')
from test_whatsapp_recovery import RecoveryTests, WhatsAppCustomer, ContactStop, WhatsAppConversation
f=RecoveryTests()
try:
 f.setUp()
 for i,q in enumerate(["STOP 🙏","STOP!!!","Please stop immediately","Mujhe ab koi messages nahi chahiye","मुझे अब और मैसेज नहीं चाहिए","Can I speak with someone from your team?","Please transfer me to an agent","Are you an AI? Please transfer me to a human.","STOP 🛑","Please let me talk to a human"]):
  n=len(f.out)
  f.post(f.envelope((i,f"edge-{i}",q,0)))
  with f.sessions() as db:
   c=db.query(WhatsAppCustomer).filter_by(workspace_id="one",phone=f.phone(i)).one()
   t=db.query(WhatsAppConversation).filter_by(workspace_id="one",customer_id=c.id).one()
   print(q, "global_stop", bool(db.get(ContactStop,("one","+"+f.phone(i)))), "state",t.status,"mock_replies",[a[2] for a in f.out[n:]])
finally: f.doCleanups()
from test_whatsapp_launch import LaunchTests,activate_kill_switch,deactivate_kill_switch,WhatsAppConnection
g=LaunchTests()
try:
 g.setUp()
 with g.sessions() as db:
  c=db.get(WhatsAppConnection,"conn")
  c.automation_paused=True
  db.commit()
  print("manual pause",c.automation_paused)
  activate_kill_switch(db,"one")
  db.refresh(c)
  print("kill on",c.automation_paused)
  deactivate_kill_switch(db,"one")
  db.refresh(c)
  print("kill released",c.automation_paused,"mock sends",g.send.call_count)
finally: g.doCleanups()

'@ | & $python -I -B -X utf8 - 2>&1
exit $LASTEXITCODE
```

```text
STOP 🙏 global_stop False state active mock_replies ['Could you share more details?']
STOP!!! global_stop True state paused mock_replies []
Please stop immediately global_stop False state active mock_replies ['Could you share more details?']
Mujhe ab koi messages nahi chahiye global_stop False state active mock_replies ['Could you share more details?']
मुझे अब और मैसेज नहीं चाहिए global_stop True state paused mock_replies []
Can I speak with someone from your team? global_stop False state active mock_replies ['Could you share more details?']
Please transfer me to an agent global_stop False state active mock_replies ['Could you share more details?']
Are you an AI? Please transfer me to a human. global_stop False state active mock_replies ["I'm PONDO, an AI assistant. Would you like to speak with someone on the team?"]
STOP 🛑 global_stop True state paused mock_replies []
Please let me talk to a human global_stop False state human_handling mock_replies ['I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.']
manual pause True
kill on True
kill released False mock sends 0
```

### REPRODUCED — S, exit 0, behavior inspected

```powershell
$python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
Get-ChildItem Env: | Where-Object {$_.Name -notmatch '^(SystemRoot|ComSpec|WINDIR|TEMP|TMP|SystemDrive|OS|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|PATHEXT|PATH)$'} | ForEach-Object {Remove-Item -LiteralPath ('Env:'+ $_.Name)}
Set-Location 'C:\Users\piyus\AppData\Local\Temp\pondo-audit-baseline-b0zomosm\backend' -ErrorAction Stop
@'
import sys, os, unittest
from pathlib import Path
def guard(event,args):
 if event=='socket.connect' and sys._getframe(1).f_code.co_name=='_fallback_socketpair' and args[1][0] in ('127.0.0.1','::1'): return
 if event in ('subprocess.Popen','os.system','socket.sendto','socket.connect','socket.getaddrinfo','socket.gethostbyname'):raise PermissionError(event)
sys.addaudithook(guard)
assert Path.cwd().parent.name.startswith('pondo-audit-baseline-')
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(0,str(Path.cwd()/'tests'))
os.environ.update(ESTATEIQ_ENVIRONMENT='test',ESTATEIQ_DATABASE_URL='sqlite:///../suite.db',ESTATEIQ_RUN_BACKGROUND_WORKERS='false',ESTATEIQ_WHATSAPP_BRIDGE_AUTOSTART='false',ESTATEIQ_WHATSAPP_DEBOUNCE_SECONDS='0')
from fastapi import FastAPI
from fastapi.testclient import TestClient
from connectors.router import complete_whatsapp_embedded_signup as endpoint
from connectors.dependencies import ConnectorActor
from connectors.whatsapp.service import whatsapp_client
from unittest.mock import patch
from inspect import signature
from db.base import get_db
app=FastAPI()
app.post("/test")(endpoint)
app.dependency_overrides[signature(endpoint).parameters['actor'].default.dependency]=lambda:ConnectorActor("one","owner","owner")
app.dependency_overrides[get_db]=lambda:None
with patch.object(whatsapp_client,'exchange_embedded_signup_code',side_effect=AssertionError) as exchange, TestClient(app) as client:
 response=client.post("/test",json=dict(code="synthetic",waba_id="meta",phone_number_id="channel"))
 print("completion HTTP",response.status_code,[(e["loc"],e["type"]) for e in response.json()["detail"]],"exchange calls",exchange.call_count)
 assert response.status_code==422 and response.json()["detail"][0]["loc"]==["body","state_nonce"]
 exchange.assert_not_called()
'@ | & $python -I -B -X utf8 - 2>&1
exit $LASTEXITCODE
```

```text
completion HTTP 422 [(['body', 'state_nonce'], 'missing')] exchange calls 0
```


## Recovery implementation — fix/pondo-recovery

Checkpoint commands below run from fresh temporary backend source copies, with the existing venv, previously approved isolated pytest target, synthetic SQLite databases, process-local non-loopback socket guard, mocked providers, workers and bridge autostart off. W = backend/connectors/whatsapp. Tests are cumulative where named.

### 2A · VERIFIED — SYNTHETIC
Changed backend/ai/whatsapp_voice.py, agents/execution_engine.py, W/service.py, W/memory.py and tests/test_p0_recovery.py. STOP takes priority, handoff persists before generation, scoped calls and attachments no longer create global stops. Budget correction parsing also handles an unpunctuated trailing question.
`python -m pytest -q --tb=short tests/test_p0_recovery.py tests/test_whatsapp_recovery.py` initially 2 failures including a subtest on STOP plus transfer, then 1 HTTP 429 from shared fixture history. Fixed clause recognition and isolated new fixtures’ rate histories without changing the limiter. Rerun exit 0, 15 passed, 19 subtests passed, 1 warning.


### 2B · VERIFIED — SYNTHETIC
Changed backend/core/kill_switch.py, db/{models,base}.py, alembic/versions/721aa87d51b1_restrictions.py, W/{restrictions,service,queue,automation,reviews,scheduler,deals,inbox}.py, tests/test_p0_recovery.py. Independent workspace restriction, kill flag, manual pause, customer suppression, handoff and unknown-delivery hold. Legacy ambiguous pauses stay closed. Manual human replies still require consent and workplace clearance. No timer resumes automation.
`python -m pytest -q --tb=short tests/test_p0_recovery.py tests/test_whatsapp_launch.py::LaunchTests::test_manual_pause_survives_kill_release_and_reconnect tests/test_whatsapp_batches.py` exit 0, 54 passed, 19 subtests, 1 warning. Added strict explicit release and reason codes, reran `python -m pytest -q --tb=short tests/test_p0_recovery.py tests/test_whatsapp_launch.py::LaunchTests::test_manual_pause_survives_kill_release_and_reconnect` exit 0, 8 passed, 19 subtests, 1 warning. Reopened SQLite connections, no PostgreSQL concurrency claim.


### 2C · VERIFIED — SYNTHETIC
Changed W/{restrictions,service,automation,queue,inbox,reviews,bridge,scheduler,deals}.py, backend/agents/whatsapp_commander.py and tests/test_p0_recovery.py. Leases checked before generation and consumption. Interrupted reviews, tasks, batch sends and dispatch fences quarantined. Contact hold stores UNKNOWN, attempt ID, cause and time. Legacy job/attempt fields may remain failed or uncertain, inbox reports unknown. Never retry ambiguous POSTs based on error prose.
`python -m pytest -q --tb=short tests/test_p0_recovery.py tests/test_whatsapp_launch.py::LaunchTests::test_interrupted_reservations_and_review_paging tests/test_whatsapp_recovery.py tests/test_whatsapp_batches.py` exit 0, 66 passed, 19 subtests, 1 warning before adding race tests. `python -m pytest -q --tb=short tests/test_p0_recovery.py::Races tests/test_p0_recovery.py::QueueRaces` exit 0, 7 passed, then 8 passed with restart fence coverage, 1 warning. Zero mock sends before enqueue, before claim, after claim and on intervening STOP during manual send. One in-flight timeout, STOP recorded, no retry or manual bypass. UNVERIFIED — PostgreSQL. Already in-flight provider requests cannot be atomically cancelled by the local transaction. UNKNOWN remains held pending provider reconciliation.


### 2D · VERIFIED — SYNTHETIC
Changed backend/api/{middleware,routes/dashboard}.py, auth/permissions.py, connectors/router.py, agents/execution_engine.py, ai/sales_turn.py, W/{reviews,restrictions,service}.py, db/{base,models}.py, alembic/versions/846e1029ee41_signup.py, tests/test_p0_recovery.py. Frontend src/{features/connectors/ConnectorsView.tsx,services/connectorTypes.ts} only forwards mandatory signup state. Schedule changes now require schedules:manage (manager/admin/owner). Nested deal fields are restricted. Signup requires single-use principal/workspace-bound state. Missing webhook signing secret blocks non-test Meta connections. Model text cannot invent permanent STOP.
`python -m pytest -q --tb=short tests/test_whatsapp_launch.py tests/test_production_contracts.py` exit 0, 20 passed, 1 warning. `python -m pytest -q --tb=short tests/test_p0_recovery.py::Isolation` exit 1, 2 passed/1 failed. New test expected a generic response for a discount request. Verified the pre-model discount hold, corrected the new assertion to require silence plus durable operator hold on that specific contact, two local safety replies and zero side effects. Rerun exit 0, 3 passed, 1 warning. No original tests modified. `Set-Location frontend; node node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json; exit $LASTEXITCODE` exit 0, no diagnostics. `python -m alembic upgrade head`, `python -m alembic downgrade 6da1ec72193a`, `python -m alembic upgrade head` SQLite exit 0, verified both columns and signup table. Rollback drops new state. Never downgrade live holds without preserving them.


### P0 verification · first gate
VERIFIED — SYNTHETIC. `python -m compileall -q .` and `python tests/test_whatsapp_multiworker.py` exit 0. worker exits [0, 0] mock destinations ['12025550101', '12025550102', '12025550103', '12025550104'] approval HTTP [200, 409] chat actions ['REVIEW', 'SEND_WHATSAPP_MESSAGE']
`python tests/test_chat_multiworker.py --race` exit 0, competing send and delete 409 before provider. `python tests/test_chat_multiworker.py` exit 0, four workers, 100 customers, 700 turns, 100 cross-tenant denials, 100 leads, 0 DB mismatches, 0 request errors and 0 WhatsApp calls (12 fabricated, 4 timeout, 3 rate-limit model fault injections).
Originals executed in place from an isolated copy, no live argument, using `& $python -I -B -X utf8 $path 2>&1` for each absolute path in `C:\Users\piyus\AppData\Local\Temp\pondo-audit-37290336`. SHA-256 values match the baseline. FAILED — more.py:87 requires ContactStop for a brochure-only refusal. Correct scoped behavior returned ₹82 lakh without a global stop. BLOCKED — its remaining statements. Independent regressions are separate.
```text
C:\Users\piyus\AppData\Local\Temp/pondo-audit-b490e6c17725494a98e35bcbb01bd8d2
audit.py SHA256 9D915CFBA22DEAA73EA897E5700C8067A5FFEA4AE15C341C5AAC9EAE23A68F17
1 STOP {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
schedule cancelled
calls []
2 STOP {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
schedule cancelled
calls []
3 STOP 🛑 {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
4 Please stop, I am done {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
5 I want you to stop {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
6 mujhe aur msg nahi chahiye {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
7 Ab se kuch bhi mat bhejna {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
8 आगे से मुझे कुछ भी न भेजें {'status': 'ok', 'processed': 1} stop True ('human', 'paused') None calls []
9 Are you a bot? I want to speak to a human {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550109', "I'm PONDO, an AI assistant. I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.")]
10 आप कौन हैं? मुझे मैनेजर से बात करनी है {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550110', 'मैं पोंडो, एक एआई सहायक हूँ। मैंने अपने जवाब रोक दिए हैं और टीम के लिए यह चैट चिह्नित की है। जवाब का समय अभी तय नहीं है।')]
11 please let me talk to a human {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550111', 'I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.')]
12 Any discount? {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') OPERATOR_DECISION calls []
13 Don’t send the brochure, just tell me the price {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550113', 'Could you share more details?')]
15 Can we visit? {'status': 'ok', 'processed': 0} stop False ('ai', 'active') None calls []
15 Can we visit? {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550115', 'Could you share more details?')]
pending False
audit.py exit 0 unchanged True
more.py SHA256 E256F4D4A6E35573A5E7FC8E38CAF89549AF16438BA72813DE5B52E943E83FB8
model called, listing in prompt True
20 Don't send the brochure, just tell me the price {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550120', 'Cedar Point is ₹82 lakh.')]
Traceback (most recent call last):
  File "C:\Users\piyus\AppData\Local\Temp\pondo-audit-37290336\more.py", line 87, in <module>
    print('REOPEN',db.get(ContactStop,('A','+'+ph(20))).message_id,db.get(Task,tid).status)
                   ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AttributeError: 'NoneType' object has no attribute 'message_id'
more.py exit 1 unchanged True
route.py SHA256 D4309120F193D8E0A2A3CC8B4A903C77324B74F32A2EEA5CBCD26D75EB57F49C
stop40 200 {'status': 'ok'} inbound exists True contactstop True sends 0
schedule cancelled
[]
stop41 200 {'status': 'ok'} inbound exists True contactstop True sends 0
schedule cancelled
[]
dropped 200 {'status': 'ok'} inbound exists True contactstop False sends 0
dropped 200 {'status': 'ok'} inbound exists True contactstop False sends 1
pending False leads 1
43 Budget is 85 lakh {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550143', 'Could you share more details?')]
prefs {'budget_max': 85.0, 'preferred_locations': []}
43 My budget is now 65 lakh, any options? {'status': 'ok', 'processed': 1} stop False ('ai', 'active') GENERAL calls [('A', '12025550143', 'Could you share more details?')]
prefs {'budget_max': 65.0, 'preferred_locations': []}
43 What is my budget? {'status': 'ok', 'processed': 1} stop False ('ai', 'active') CONTACT_RECALL calls [('A', '12025550143', 'I have ₹65 lakh on file. Is that still right?')]
prefs {'budget_max': 65.0, 'preferred_locations': []}
44 What does the Nimbus support plan cover? {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') OPERATOR_DECISION calls []
45 Are you a bot? Let me talk to a human. {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls [('A', '12025550145', "I'm PONDO, an AI assistant. I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.")]
45 Hello? {'status': 'ok', 'processed': 1} stop False ('human', 'human_handling') HUMAN_HANDOFF calls []
route.py exit 0 unchanged True
```
REPRODUCED — supplemental probes after the first gate showed a coordinated refusal lost its shared verb and specific listings could create global opt-outs. Extended 2A consent parsing and signed webhook regression coverage.


### Final P0 gate · rerun
VERIFIED — SYNTHETIC. Initial full `python -m pytest -q --tb=short` exit 0, 218 passed, 123 subtests, 4 deprecation warnings (252.16 s). After the additional coordinated/scoped cases, `python -m pytest -q --tb=short tests/test_p0_recovery.py::Consent` exit 1, 1 failed, 4 passed, 26 subtests. The new parser mistook a comma before “WhatsApp only” for a shared negative. Required explicit coordination and reran unchanged, exit 0, 4 passed, 27 subtests, 1 warning. 19 prior dirty tests still byte-identical to backup. All 158 Python files in last full test copy matched the worktree.
Original command output identical to first gate excluding the temporary working directory. SHA-256 verified before and after each. audit.py 0, more.py 1 at line 87, route.py 0. Compilation and two-process mock WhatsApp rerun exit 0, same four destinations once each, one successful approval and one conflict.
- VERIFIED — SYNTHETIC for the listed 1–6 consent and handoff cases, 7–9 unsupported-claim holds, 10–11 corrected budget recall, 12–13 recovery/UNKNOWN, 14 independent release and 15 signup state. Supplemental coverage is not execution of the blocked tail of more.py.
- UNVERIFIED — PostgreSQL locking/migrations, live Meta/bridge, Gemini output, production operations. No live services used. UNKNOWN requires manual provider reconciliation. Releasing a pause cannot cancel a provider request already underway.


**VERIFIED — SYNTHETIC · final full suite** `python -m pytest -q --tb=short` exit 0, **218 passed, 131 subtests passed, 0 failed, 4 deprecation warnings** (244.00 s). Warnings concerned Starlette/AnyIO and Python smtpd, asyncore and asynchat. Counts above overlap, do not add them. No skipped tests reported.

**BLOCKED · release gate** Original more.py remains red. Next step is a separately authorized null-safe audit revision preserving the original, followed by the complete tail and independent PostgreSQL race checks on disposable data. No P1 work started. Branch fix/pondo-recovery, no staging, commit, push or deployment.


## Recovery continuation at c3430ff
VERIFIED — SYNTHETIC. Preserved all original scripts. In a fresh isolated backend copy, ran `python -I -B -X utf8 ../more_scoped.py` exit 0. The copy replaces the line 87 null dereference with an explicit assertion that no global stop exists. Reopened DB returned None/scheduled. ₹82 lakh answered, 7 unsupported claims held, second tenant unaffected, budget 85 → 120 → 90 in CRM and recall, personal schedule awaiting_review, wrong tenant 404, changed text 409, approval sent once, replay 409, transport timeout one attempt. Original more.py remains incompatible.
PostgreSQL 16.14, temporary SCRAM cluster 127.0.0.1 only, previously installed binaries. `python -m alembic upgrade head`, `python -m alembic downgrade 6da1ec72193a`, `python -m alembic upgrade head` all succeeded. `python tests/pg_races.py` in isolated copy of test_whatsapp_multiworker.py used migrated PostgreSQL instead of SQLite. Worker exits [0,0], each of four synthetic destinations once, actions REVIEW and SEND_WHATSAPP_MESSAGE, approvals 200/409. Separate pg_try_advisory_lock contention and disconnect failover passed. Stopped cluster successfully. No production guarantees.


### 3A · VERIFIED — SYNTHETIC
Changed backend/application/inventory.py, ai/sales_turn.py, config/settings.py, connectors/whatsapp/memory.py, domains/real_estate/{services,models}.py, agents/sales_agent.py and tests/test_p1_release.py. Tenant-approved listings and documents require review within configurable knowledge_review_days (default 30, creation time fallback for legacy approvals). Conflicting project/BHK prices are withheld, evidence is checked after generation and price qualifiers preserved. Embedded budget declarations persist without overwriting from conditional price queries. Removed hardcoded city suggestions.
`python -m pytest -q --tb=short tests/test_p1_release.py tests/test_whatsapp_recovery.py tests/test_p0_recovery.py::Consent tests/test_production_contracts.py::test_scope_upload_outcome_and_erase` exit 0, 20 passed, 27 subtests passed, 1 warning. Synthetic model only.


### 3B — VERIFIED — SYNTHETIC
WhatsApp setup, service, schemas, bridge, restrictions, router/main, db models/base and migration 90bfdd501e43, ConnectorsView, WhatsAppInbox and connectorTypes. Persisted setup attempt/recovery, stale attempts fenced, expired credentials fail closed, production personal path disabled, explicit live vs synthetic flags. `python -m pytest -q --tb=short tests/test_p1_release.py::Setup tests/test_whatsapp_launch.py tests/test_release_config.py tests/test_whatsapp_batches.py::DeliveryTests::test_meta_timeout_and_expired_credentials` → 11 passed, 13 subtests, 1 Starlette warning, exit 0. Frontend `node node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json` initially exit 2 (JSX brace), corrected and exit 0. Local temporary PostgreSQL 16.14 alembic upgrade head → downgrade 846e1029ee41 → upgrade head, exit 0; server stopped. No live signup or provider verification.


### 3C — VERIFIED — SYNTHETIC
Changed application/lead_summary.py, workspace_suggestions.py, api/routes/{dashboard,leads}.py, connectors/whatsapp/{automation,reports}.py, test_p1_release.py, LeadCard, DashboardView and services/types.ts. Fact dates are per field, unconfirmed/undated/conflicting values withheld. Current restrictions override cached advice. Previous record-only action now described as a note. 30-day first-inbound cohort counts time to first successful outbound or now, 24h target divided by all cohort chats. First focused test run failed on cached advice after STOP and revealed recursion in new advice helper. Fixed both. `python -m pytest -q --tb=short tests/test_p1_release.py::Insights tests/test_production_contracts.py::test_scope_upload_outcome_and_erase tests/test_whatsapp_batches.py::DeliveryTests::test_customer_discovery_and_objection_with_one_persistent_lead` exit 0, 4 passed, 1 warning. Fixture 4 chats, 2 answered, 2 waiting, 1 overdue, 25% within target, mean 19h. Typecheck exit 0.


### 3D — OBSERVED and VERIFIED — SYNTHETIC
Changed WhatsApp inbox/setup/client/bridge/service/schemas/reports, connectorTypes, Inbox, MessageView, BatchPanel, ConversationList, optOutHelpers, report panels, SettingsView, ConnectorsView, DashboardView, constants and index.css. Added frontend/tests/operator.test.mjs. Server consent takes precedence over historical keyword matches. STOP, emergency stop, workspace restriction and unknown delivery disable sending. Manual automation pause still permits authorized human replies. Removed fabricated account/verification defaults. Guarded actual Graph, document upload and personal bridge entry points when test/mock mode is selected.
Playwright Chromium on 127.0.0.1:57943, disposable SQLite, auth off, providers disabled, outbound requests blocked. Observed older report missing communication_profile crashed CustomerContext. Fixed and reran. Also corrected “AI Active” on held chats, synthetic verification copy and unpadded analytics cards. Walkthrough at 1366×850 and 390×844 passed: selected UNKNOWN, STOP and human handoff chats, checked disabled/enabled composer, empty Review messages, expanded lead by keyboard, 4 unanswered/1 overdue, Settings → WhatsApp setup, no page errors, no writes, no main horizontal overflow. At 360×740 forced 503 once per Leads and Analytics endpoint, both retry paths loaded. First fixture intentionally had unusable token encoding, replaced with encrypted mock_token in fresh synthetic run. Owner-only authenticated screens and actual devices untested.
Isolated frontend copy without env files: `node --test tests/operator.test.mjs` 4/4, `node node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json` exit 0, `node node_modules/vite/bin/vite.js build` exit 0, 19.17s. No pre-existing frontend runner.


### Final isolation and repeat checks
- VERIFIED — SYNTHETIC. Additional production build with VITE_ENABLE_ADVANCED_STUDIO=true only in the temporary build process. In the advanced Inbox at 1366 px Playwright chose a real XLSX fixture (Name + Number, optional name) and CSV fixture, filled a private goal, used Save 2 contacts only, and removed the CSV. Each preview showed 2 valid, 1 duplicate and 1 invalid fractional phone. First instrumentation attempt lost the response body in the browser inspector. Rechecked via actual batch detail GET. XLSX added 2, CSV added 1 and matched 1. After server shutdown a fresh process reopened SQLite read-only and asserted 3 distinct saved contacts, imported language/notes, 0 outbound rows, 0 queued/sending/sent rows, 0 reviews. No start request. The feature stays behind the existing advanced flag. No live customer records used.
- VERIFIED — SYNTHETIC. `python -B tests/test_whatsapp_multiworker.py` exit 0, worker exits [0,0], 4 distinct mock sends, approval 200/409, REVIEW + SEND_WHATSAPP_MESSAGE. `python -B tests/test_chat_multiworker.py --race` exit 0, competing send/delete 409 before provider call and ordered follow-on context. `python -B tests/test_chat_multiworker.py` exit 0, 4 workers, 100 synthetic customers, 700 web-chat turns including English, Hindi and Hinglish, 100 cross-tenant denials, 100 leads, 0 DB mismatches, 0 HTTP errors, 0 WhatsApp calls. Fake provider injected 12 fabrications, 3 timeouts and 1 rate limit. No live quality inference.
- VERIFIED — SYNTHETIC. Repeated on fresh database in approved PostgreSQL 16.14 local cluster. `python -m alembic upgrade head`, `python -m alembic downgrade 846e1029ee41`, `python -m alembic upgrade head` reached 90bfdd501e43. `python tests/pg_races.py` isolated PostgreSQL adaptation of SQLite harness, exit 0, 4 unique mock destinations and approval 200/409, advisory lock exclusion and failover. Separate assertions covered setup persistence, excluding drafts, tenant-scoped full-text retrieval, outdated property exclusion, confirmed budget, opt-out suppression and 2 chats / 1 answered / 1 overdue / 50% within target. Server stopped, temporary auth file removed.
- OBSERVED. Unchanged `python -I -B -X utf8 audit.py` exit 0 and `python -I -B -X utf8 route.py` exit 0 (actual absolute paths in baseline). STOP scheduled cancellation, one recovery send on replay, corrected 65 lakh recall and human handoff without repeat verified. FAILED. Unchanged `more.py` exit 1 at line 87, AttributeError accessing message_id on absent global ContactStop after a brochure-only refusal. All 3 original hashes unchanged. VERIFIED — SYNTHETIC. Separate `../more_scoped.py` with explicit no-global-stop assertion exit 0, REOPEN None scheduled, 7 ungrounded replies withheld, 90 lakh recall, approval 404/409/sent/409 with provider calls 0/0/1/0 and one timeout attempt. No change to original scripts.
- OBSERVED. Backend pytest 228 passed before extra simulated transport guard. First rerun 228 passed, 1 failed when mock mode prevented the multipart-shape test from exercising its patched HTTP calls. Kept original assertions, scoped the normal transport configuration to mocked upload/send, added exact upload and message URL checks. Separate test verifies simulated mode blocks Graph and both mock and nonfixture PDF tokens plus bridge before any HTTP client call. `python -m pytest -q --tb=short tests/test_production_contracts.py::test_real_pdf_transport_shape_then_stop tests/test_p1_release.py::Setup::test_simulated_mode_refuses_real_transport_even_with_non_fixture_token` exit 0, 2 passed, 1 warning.


### Final self-verification · fix/pondo-recovery · c3430ff plus working tree
**VERIFIED — SYNTHETIC** `python -m pytest -q --tb=short` exit 0, **229 passed, 131 subtests passed, 4 deprecation warnings, 0 failed** in 298.66s. Starlette/AnyIO and smtpd/asyncore/asynchat warnings. `python -m compileall -q .` in isolated backend and `git diff --check` exit 0. All runs used synthetic copies, mock/disabled providers and process-local network controls. Frontend 4/4, production builds and desktop/mobile checks above. Test counts overlap. No deployment, real send, package install, push or live configuration change.
**FAILED** Original more.py still exits 1. Keep as an explicit audit exception until its owner corrects the invalid scoped-refusal expectation. **UNVERIFIED** Live release remains a no-go pending credential exposure review/rotation by the owner, approved Meta app and billing configuration, real test-number signup and authenticated webhook delivery/read/reply/STOP, recovery from UNKNOWN with provider history, live Gemini language and grounding evaluation, SMTP domain and handoff delivery, authenticated device checks, production database load, backup/restore, monitoring and rollback rehearsal. Local PostgreSQL checks cover a disposable database, not deployed infrastructure. No claim of zero hallucinations or guaranteed conversion.
