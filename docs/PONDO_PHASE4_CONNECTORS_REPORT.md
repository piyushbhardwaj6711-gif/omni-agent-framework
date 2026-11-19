# PONDO Phase 4 — Connectors Catalogue

**Status:** Complete and verified (catalogue only; no provider adapters yet)
**Date:** 14 November 2026
**Scope approved:** Phase 4 as defined in
`docs/PONDO_PHASE1_ARCHITECTURE_AUDIT.md` — a real connector catalogue with
honest statuses, explicitly **no real providers yet**.

---

## 1. What Phase 4 delivers

| Capability | State |
|---|---|
| Runtime connector catalogue (5 providers) | Done |
| Read-only `GET /api/connectors` and `GET /api/connectors/{id}` | Done |
| Honest availability / connection status | Done |
| Required configuration **names** and setup steps | Done |
| Provider docs links (real HTTPS URLs) | Done |
| Sidebar **Connectors** destination | Done |
| Composer “+” → **Connectors** navigation | Done |
| Category filters and per-provider setup details | Done |
| Real connect / OAuth / credential storage / webhooks | **Not built — deliberately absent** |

The page exists so the team can review integration scope and setup
requirements. It does not claim any provider is connected, does not request
credentials, and cannot initiate an OAuth flow.

---

## 2. Core decision: catalogue without fabricated connections

No provider adapter exists. Therefore Phase 4 adds:

- **No `connect`, `configure`, or `disconnect` endpoints.** A POST to
  `/api/connectors/{id}/connect` returns 404/405; the test suite asserts this.
- **No connector database table and no connection records.** A persisted
  “connection” row would imply a provider authorised it, which cannot happen
  yet.
- **No credential fields in responses.** Only environment-variable *names*,
  scopes, setup steps, and documentation links are exposed.
- **No simulation flags.** The old `simulated_success` stubs are not reused or
  surfaced.

`REGISTERED_ADAPTERS` in `backend/connectors/catalog.py` is an empty
`frozenset`. It is the single switch Phase 5 flips once an adapter with real
authentication, token storage, and webhook verification exists. Until then
every manifest reports `available: false`, `connected: false`,
`status: "not_available"`, and `status_label: "Not built yet"`.

---

## 3. Backend

### Module layout

| File | Responsibility |
|---|---|
| `backend/connectors/catalog.py` | Five immutable provider manifests; `REGISTERED_ADAPTERS` gate |
| `backend/connectors/schemas.py` | Response models (`ConnectorOut`, `ConnectorListResponse`) |
| `backend/connectors/service.py` | Honest status derivation; 404 on unknown ids |
| `backend/connectors/dependencies.py` | Auth/demo actor resolution + `connectors:read` check |
| `backend/connectors/router.py` | Two read-only routes |
| `backend/main.py` | Registers the router under `settings.api_prefix` |

No Alembic migration was needed: the module is stateless.

### Endpoints

| Method | Path | Behaviour |
|---|---|---|
| GET | `/api/connectors` | Returns `generated_by: "runtime"` and the five manifests |
| GET | `/api/connectors/{id}` | Returns one manifest; unknown id → 404 `connector_not_found` |

Response fields: `id`, `name`, `provider`, `category`, `description`,
`auth_type`, `required_configuration`, `scopes`, `capabilities`,
`setup_steps`, `docs_url`, `available`, `connected`, `status`, `status_label`,
`unavailable_reason`.

### Providers in the catalogue

| Id | Provider | Category | Auth model |
|---|---|---|---|
| `whatsapp` | Meta Cloud API | Messaging | System-user token + webhook |
| `gmail` | Google | Email | OAuth 2.0 offline access |
| `google_calendar` | Google | Scheduling | OAuth 2.0 offline access |
| `voice` | Twilio | Voice | Account SID + auth token |
| `google_sheets` | Google | Data | OAuth 2.0 offline access |

Gmail exposes `gmail.readonly` and `gmail.compose` only; sending is described
as a separate explicit grant. WhatsApp lists the five required environment
variable names without reading or displaying values.

### Access control

- With `ESTATEIQ_AUTH_REQUIRED=true`, both routes require a Bearer token; a
  missing token returns 401.
- `connectors:read` is checked server-side. Owner, admin, manager, employee,
  and viewer hold it. The frontend hides nothing security-relevant.
- Demo mode (`auth_required=false`) resolves the fixed demo tenant/owner, the
  same pattern as the Agent Builder. This is exploration mode, not a security
  boundary.
- Client-supplied workspace identifiers are never consulted.

Known gap: the legacy `broker` role has `agents:read` but not
`connectors:read`, so a broker session would receive 403 from the API. All
current roles are unaffected. Adding it is a one-line permission change and is
left for approval because it touches RBAC.

---

## 4. Frontend

### Navigation

- `Sidebar.tsx`: new `connectors` view and **Connectors** item (plug icon).
- `App.tsx`: renders `ConnectorsView` for that view.
- `ComposerActions.tsx`: the previously disabled Connectors entry is now
  enabled and navigates to the page. Attach files remains disabled.

### Page behaviour

- Loads the catalogue from the authenticated API client, with a refresh
  action, loading state, and retryable error state.
- Shows a banner stating that no integration is connected, no credentials are
  requested/stored/simulated, and adapters arrive with provider credentials.
- Shows `0 of 5 adapters available · 0 connected` from real response values.
- Renders each provider as a card with category icon, provider, auth type,
  capabilities, a “Not built yet” badge, and the explicit reason the adapter
  does not exist.
- “Setup details” expands to required configuration **names**, scopes, setup
  steps, and the provider’s real documentation link.
- Category filter chips (All / Messaging / Email / Scheduling / Voice / Data)
  filter client-side. Cards use a single responsive grid so each category does
  not leave an empty half-row.
- No connect button, credential form, fake progress, or success state exists.

### Files

- `frontend/src/services/connectorTypes.ts`
- `frontend/src/services/connectors.ts`
- `frontend/src/services/api.ts` — `getConnectors`, `getConnector`
- `frontend/src/features/connectors/ConnectorsView.tsx`
- `frontend/src/shared/components/Sidebar.tsx`
- `frontend/src/shared/components/ComposerActions.tsx`
- `frontend/src/App.tsx`

---

## 5. Verification

### Automated backend suite — 43/43 checks pass

`backend/tests/test_connectors_flow.py` starts two throwaway uvicorn
instances against a dedicated SQLite database:

1. Auth-enabled server (`:8016`): setup, 401 without token, catalogue shape,
   exact field set, five provider ids, honest statuses/reasons, real HTTPS
   docs URLs, WhatsApp/Gmail/voice specifics, absence of credential values and
   simulation flags, detail parity, structured 404, no fake connect endpoint,
   viewer can read the same catalogue.
2. Demo-mode server (`:8017`, auth disabled): catalogue readable without a
   token and the same honest statuses.

The developer `pondo.db` is never touched.

### Browser run-through

Isolated demo backend (`:8018`, throwaway DB) + Vite (`:5177`):

- First-run setup completed on the throwaway database, then Home loaded.
- Sidebar shows **Connectors**; the page renders five cards, all
  “Not built yet”, with `0 of 5 adapters available · 0 connected`.
- Filters switch from All to Email (only Gmail) and back.
- WhatsApp setup details expand to five configuration names, two scopes, four
  setup steps, and the Meta docs link.
- Composer “+” shows Connectors enabled and navigates to the page; Attach
  files stays disabled.
- No console errors. Screenshot review led to the uniform grid/filter layout
  described above.

### Static checks and build

- `tsc -p tsconfig.app.json --noEmit` — clean.
- `bun run build` — succeeds: 555.53 kB JS / 160.99 kB gzip.
  The >500 kB chunk warning remains and is deferred to Phase 8
  (code-splitting).

### Cleanup

- Isolated `:8018` and `:5177` servers stopped.
- `frontend/vite.phase4-test.config.ts` and
  `backend/pondo_ui_phase4.db*` deleted.
- The developer servers on `:8000` and `:5173` were left running and
  untouched.

---

## 6. Known issues and follow-ups

1. **Phase 5 is credential-blocked.** Real adapters need Meta (App ID/secret,
   WABA ID, Phone Number ID, permanent token, verify token, public HTTPS
   webhook), a Google OAuth client, Twilio SID/token/number, and a Gemini API
   key for live agent replies. Phase 5 also needs an encrypted token-storage
   key and OAuth state handling before any connect endpoint is added.
2. **Demo-mode setup gate ordering — resolved.** The status endpoint still
   reports `setup_required: true` for an empty database, but `AuthGate` now
   requires `authRequired && setupRequired`, so demo mode proceeds to the app.
   Verified in the signup/email auth work.
3. **Legacy `broker` role** lacks `connectors:read` (see §3). Needs approval
   to align with the other roles.
4. **No runtime use of connectors.** Agent capabilities that require a
   connector remain unavailable and block publish, as designed in ADR-010.

---

## 7. Next unblocked phase

Phase 8 (performance / code-splitting) is the next phase that does not require
external credentials. Phase 5 starts as soon as provider credentials and the
token-encryption approach are approved.
