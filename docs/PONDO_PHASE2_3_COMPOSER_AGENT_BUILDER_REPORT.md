# PONDO Phase 2 + 3 — Composer Actions & Agent Builder

**Status:** Complete and verified
**Date:** 14 November 2026
**Scope approved:** Phase 2 (composer action menu) and Phase 3 (Agent Builder)

---

## 1. What these phases deliver

### Phase 2 — Composer action menu

| Capability | State |
|---|---|
| "+" composer menu on Home | Done |
| Same menu inside an open chat conversation | Done |
| Build an agent → navigates to AI Agents | Done |
| Existing agent → live count, navigates to AI Agents | Done |
| Attach files | Visible, disabled — no upload backend |
| Connectors | Visible, disabled — Phase 4 |
| Honest footer ("unavailable actions stay disabled") | Done |

The previous decorative paperclip on Home was replaced by this menu. Nothing
pretends to upload or connect; disabled entries state why.

### Phase 3 — Agent Builder

| Capability | State |
|---|---|
| Runtime capability catalogue | Done |
| 5-step agent wizard (identity → instructions → capabilities → delivery → review) | Done |
| Draft / active / paused lifecycle | Done |
| Server-side publish validation with machine-readable issues | Done |
| Immutable version snapshot per publish | Done |
| Version history UI | Done |
| Duplicate as a fresh draft | Done |
| Delete (draft/paused only, confirmed) | Done |
| Rules-engine test preview (intent → capability trace) | Done |
| Workspace-scoped list/get/update/delete | Done |
| RBAC-aware UI and API (read/write/publish/delete) | Done |
| Demo mode (auth disabled) remains explorable | Done |

Out of scope and deliberately not built: live WhatsApp/Gmail/voice delivery,
LLM-generated replies, real external actions, the approvals engine, file
uploads, and connector management.

---

## 2. Honesty constraints

PONDO must never claim a capability it cannot execute. The builder enforces
this in the data model and in the UI:

- **Available today:** `general_chat`, `property_search`, `emi_calculator`,
  `lead_scoring`, `site_visit_booking`, the `internal_chat` channel, and the
  `suggest` autonomy level.
- **Published as unavailable:** `send_whatsapp` (needs WhatsApp connector),
  `send_email` (needs Gmail), `whatsapp` / `gmail` / `voice` channels, and
  `execute_with_approval` (approvals engine not built).
- A draft may *store* an unavailable capability so work is not lost, but
  **publish is blocked** with a message naming the missing connector
  (HTTP 422 `validation_failed` + issue list).
- The test preview reports `source: "rules"` and states:
  "Preview uses PONDO's built-in rules engine — no LLM is configured."
  It never fabricates a conversational reply (`response_preview` is `null`).
- The Agents list carries a permanent note that WhatsApp, Gmail and voice are
  unavailable until their connectors are built.

---

## 3. Data model (additive; existing tables untouched)

New tables, created by Alembic revision `3b14fd5d0642` (revises
`c08aa70e450a`):

- `agents` — `id`, `workspace_id` (FK, cascade), `name`, `description`,
  `purpose`, `instructions`, `capabilities` (JSON), `channel`, `autonomy`,
  `status` (`draft|active|paused`), `version`, `validation_issues` (JSON),
  `created_by` (FK, set null), `created_at`, `updated_at`, `published_at`.
  Index on `(workspace_id, status)`.
- `agent_versions` — `id`, `agent_id` (FK, cascade), `version`, `snapshot`
  (JSON), `created_by`, `created_at`. Unique `(agent_id, version)`; index on
  `(agent_id, created_at)`.

`alembic upgrade head` applied to `pondo.db`; `alembic check` reports no drift.
Existing user/workspace data was preserved (1 user, 0 agents after migration).

**Lifecycle rules enforced server-side:**

- New agents always start `draft`, `version = 0`.
- Active agents cannot be edited or deleted (409 → "Pause … first").
- Publish re-validates, writes an immutable snapshot, sets `active`, and
  increments `version`.
- Pause is allowed only from `active`; republishing a paused agent creates the
  next version.
- Names are unique per workspace, case-insensitive.
- Deleting an agent cascades to its version history.

---

## 4. API surface added (existing contracts untouched)

All under `/api/agents`, registered in `backend/main.py`:

| Method | Path (relative to `/api/agents`) | Permission | Purpose |
|---|---|---|---|
| GET | `/catalog` | `agents:read` | Runtime catalogue + workspace industry |
| GET | `/` | `agents:read` | List workspace agents |
| POST | `/` | `agents:write` | Create draft |
| GET | `/{agent_id}` | `agents:read` | Agent detail |
| PATCH | `/{agent_id}` | `agents:write` | Update draft/paused agent |
| DELETE | `/{agent_id}` | `agents:delete` | Delete draft/paused agent |
| POST | `/{agent_id}/validate` | `agents:read` | Validation report |
| POST | `/{agent_id}/publish` | `agents:publish` | Validate + snapshot + activate |
| POST | `/{agent_id}/pause` | `agents:write` | Pause active agent |
| POST | `/{agent_id}/duplicate` | `agents:write` | Copy as new draft |
| GET | `/{agent_id}/versions` | `agents:read` | Immutable version history |
| POST | `/{agent_id}/test` | `agents:read` | Rules-engine preview |

Errors use a structured `detail: { code, message }` shape (plus `issues` for
validation failures): `agent_not_found` (404), `agent_conflict` (409),
`validation_failed` (422), `permission_denied` (403), `missing_token` (401).

**Isolation:** every query filters by the workspace resolved from the
token-verified middleware identity plus a live membership. Client-supplied
tenant headers are never trusted. Cross-workspace agent IDs return 404.

---

## 5. Frontend

- `services/agentTypes.ts` — types mirroring the API.
- `services/agents.ts` — typed client functions; re-exports types.
- `services/api.ts` — agent methods added; existing methods unchanged.
- `features/agents/AgentsView.tsx` — list, empty state, refresh, RBAC-aware
  create entry, real capability labels.
- `features/agents/AgentWizard.tsx` — 5 steps, local pre-flight mirror of the
  publish checks, starter instruction template, unavailable capabilities
  hidden behind a toggle and disabled, honest channel/autonomy states.
- `features/agents/AgentDetail.tsx` — Overview / Test preview / Versions tabs,
  lifecycle actions, publish-issue banner, duplicate-and-select, delete with
  confirmation.
- `shared/components/ComposerActions.tsx` — Phase 2 menu with out-of-scope
  dismissal, keyboard/escape handling, live agent count.
- Wiring: `HomeView` and `ChatView`/`ChatInput` render the menu; `App` owns
  navigation. `AI Agents` replaced its `ComingSoonView` placeholder.

Design follows the existing PONDO palette (charcoal/brown, terracotta accent,
bronze borders, ivory type). No new dependencies.

---

## 6. Bugs found and fixed during verification

1. **StrictMode-stuck loaders (real bug).** The version-history effect and the
   composer agent-count effect bailed out on their own loading flag. Under
   React StrictMode the first run's cleanup cancelled the request, the second
   run saw `loading === true`, and the loader stuck forever. Both effects now
   re-run the request on mount and ignore stale results via a local `active`
   flag.
2. **Duplicate did not open the copy.** Duplicating left the detail page on the
   source agent. `AgentDetail` now reports the copy upward and `AgentsView`
   selects it.
3. **API status for duplicate.** Service returns `201`; the test suite
   expectation was corrected to match.
4. **Analytics identity.** The header showed the demo constant instead of the
   signed-in user; it now reads the auth session.

---

## 7. Verification evidence

### Backend — `backend/tests/test_agent_flow.py`

Runs two throwaway uvicorn instances against a dedicated SQLite database
(ports 8012 auth-enabled, 8013 demo mode); `pondo.db` is never touched.

**76/76 checks pass.** Coverage:

- Catalogue honesty: available tools true; WhatsApp capability/channel and
  approval autonomy false with connector names.
- Auth boundary: anonymous list/catalogue → 401.
- Draft creation, default `draft`/`version 0`, validation issues on incomplete
  drafts, case-insensitive name conflict, publish blocked on invalid draft with
  machine-readable issues.
- Unavailable capability may be stored in a draft but names the missing
  connector.
- Create valid agent, update persists, publish → `active` v1 + timestamp,
  active edit/delete → 409, one immutable snapshot with the published config,
  pause, republish → v2, two snapshots, duplicate → fresh draft v0, delete →
  404.
- Test preview: `source=rules`, `EMI_INQUIRY` → `emi_calculator`, entity
  extraction (`Baner`, budget), no-LLM note, disabled capability reported as
  not executable.
- Workspace isolation: second-workspace viewer sees an empty list and 404 on
  the first workspace's agent; viewer create/publish/delete → 403 with
  `permission_denied`.
- Demo mode: catalogue/list/create/publish/pause/delete work without a token
  and the list returns to its baseline.

### Frontend

- `bun x tsc -p tsconfig.app.json --noEmit` — clean.
- `bun run build` — succeeds, 545.81 kB JS / 159.34 kB gzip.
  The >500 kB chunk warning is expected: `AgentsView` is not code-split yet;
  scheduled for Phase 8 (performance).

### Browser (isolated instance :5176 + throwaway DB, torn down afterwards)

- Composer menu: correct four entries, disabled upload/connectors with honest
  reasons, live "1 agent in this workspace" count, both entries navigate.
- Wizard end-to-end: identity → starter instructions → capabilities (5
  available, 2 hidden/unavailable) → delivery (only PONDO chat selectable) →
  review → save draft.
- Publish v1, test preview shows `EMI_INQUIRY` → EMI tool + no-LLM note,
  versions tab loads v1 without sticking.
- Pause → edit purpose → resume v2; versions show both snapshots with the
  edited purpose only in v2.
- Duplicate opens "Copy of …" as a fresh draft; delete requires confirmation
  and returns to the list.
- Viewer role: no New agent button, no edit/duplicate/publish/delete actions on
  detail — while still seeing agents in its own workspace.
- Chat composer menu renders inside an open conversation.
- Session restored through refresh cookie after reload. Console clean.

### Runtime

- Developer backend on `:8000` restarted after the migration; all nine agent
  routes confirmed in `/openapi.json`; `/api/auth/status` reports
  `auth_required: true`, `users_exist: true`.
- `pondo.db` at revision `3b14fd5d0642`, 1 user, 0 agents.

---

## 8. Files

Backend new:
`backend/agent_builder/{__init__,catalog,schemas,service,dependencies,router}.py`,
`backend/alembic/versions/3b14fd5d0642_agent_builder.py`,
`backend/tests/test_agent_flow.py`.

Backend modified:
`backend/main.py` (agent router registration),
`backend/db/models.py` (`Agent`, `AgentVersion`).

Frontend new:
`frontend/src/services/agentTypes.ts`,
`frontend/src/services/agents.ts`,
`frontend/src/features/agents/{AgentsView,AgentWizard,AgentDetail}.tsx`,
`frontend/src/shared/components/ComposerActions.tsx`.

Frontend modified:
`frontend/src/services/api.ts`,
`frontend/src/App.tsx`,
`frontend/src/features/home/HomeView.tsx`,
`frontend/src/features/chat/{ChatView,ChatInput}.tsx`.

Docs: `PROGRESS.md`, `docs/DECISIONS.md` (ADR-009/010), this report.

---

## 9. Configuration & limitations

- No new environment variables and no new dependencies were introduced.
- `GEMINI_API_KEY` is still absent from `.env`, so agents cannot produce live
  conversational replies; the test preview says so explicitly. The runtime
  chat pipeline remains the existing rules-engine sales assistant.
- Published agents are not yet *executed* by the chat pipeline — publish
  records intent and an immutable configuration; wiring agents into live
  conversations belongs to a later phase.
- The approvals engine does not exist, so `execute_with_approval` stays
  unavailable.
- Access tokens remain valid up to 15 minutes after revocation (JWT behaviour,
  unchanged from Phase 6).
- Production still needs `ESTATEIQ_COOKIE_SECURE=true`, HTTPS, a managed JWT
  secret, and a managed database.

---

## 10. Next: Phase 4 — Connectors (blocked on credentials)

Phase 4 cannot honestly ship until provider credentials exist:

- **WhatsApp Business Cloud API:** Meta app ID/secret, WABA ID, phone number
  ID, permanent token, verify token, public HTTPS webhook.
- **Gmail:** Google OAuth client ID/secret + consent-screen configuration.
- **Voice:** Twilio account SID, auth token, phone number.
- **LLM replies:** Gemini API key.
- **Transactional email:** provider choice (decision D6 still open).

Until then, connectors remain visible-but-disabled, exactly as the composer
menu and catalogue state.
