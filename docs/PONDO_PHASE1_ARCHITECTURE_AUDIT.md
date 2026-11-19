# PONDO — Phase 1 Architecture Audit & Implementation Proposal

**Date:** 14 Nov 2026
**Scope:** Full inspection of `backend/` (FastAPI) and `frontend/` (React + Vite), verification of runtime behaviour, security review, and phased plan for the Agent Builder / Connectors / Auth / Conversation programme.
**Status:** Inspection complete. No backend, database, or API changes have been made. Awaiting approval (see §9).

---

## 1. Executive summary

PONDO today is a **working V0 real-estate demo**, not yet a multi-industry platform. It is well-structured (hexagonal layering, protocols/registries, clean frontend separation) and worth preserving — but several capabilities described in the brief **do not exist in the codebase**:

| Expected in brief | Reality in codebase |
|---|---|
| PostgreSQL database | **No database at all.** No SQLAlchemy/asyncpg/psycopg, no migrations, no tables. All state is in-memory Python dicts seeded at startup. `PROGRESS.md` confirms: *"Next Phase: … SQLite / PostgreSQL persistent database"*. |
| Authentication & RBAC | **None.** Requests are "authenticated" by hardcoding user `user-rahul-001` with roles `["broker","admin"]` in middleware. |
| Tenant isolation | **Trusts the client.** `X-Tenant-ID` request header is accepted as-is (`api/middleware.py:18`). |
| Real AI / LLM | **Regex + keyword NLU** (`ai/mock_provider.py`), template response generation. No model, no streaming. |
| Agent Builder | No persistence or API. One code-registered agent (`agent-sales-001`). No CRUD, no draft/publish lifecycle. |
| Connectors | Two **simulated stubs** (`SimulatedWhatsAppIntegration`, `SimulatedCRMIntegration`) whose `connect()` returns `True` and `execute()` returns `{"status": "simulated_success"}`. No OAuth, no webhooks, no token storage. |
| WhatsApp / Gmail / Voice | Not implemented. |
| Public marketing site / SEO | Not present — the Vite app is the authenticated SPA only. |

**Why this matters:** the brief's "preserve the existing database schema and API contracts" cannot apply to a database that does not exist. There is nothing to migrate — which is good news, but it means Phases 3–9 require **new, approved backend modules**. I will not fake them.

**The one thing that must not be preserved as-is:** the current tenant/auth model is insecure (see §4). It is acceptable for a demo; it is not acceptable once real business data and connectors exist.

---

## 2. Verified architecture map

### 2.1 Runtime

- **Frontend:** React 18, TypeScript, Vite 6, Tailwind 3, framer-motion, lucide-react. No router (view switching via React state). Dev proxy `/api → localhost:8000`.
- **Backend:** FastAPI 0.115, Pydantic 2.9, uvicorn, pydantic-settings. Python 3.11. No ORM, no DB driver, no auth library.
- **Persistence:** process memory only. Restart = data reset.

### 2.2 Backend layers and responsibilities

| Layer | Files | Responsibility |
|---|---|---|
| Config | `config/settings.py` | `AppSettings` (env prefix `ESTATEIQ_`): app name, version, debug, default tenant, CORS, API prefix. |
| Core | `core/types.py`, `core/events.py`, `core/policies.py`, `core/observability.py` | ID NewTypes, `TenantContext`, enums; in-process event bus; mock policy engine; in-memory activity log. |
| Domain (real estate) | `domains/real_estate/{models,mock_data,providers,services,calculators}.py` | Pydantic entities (Property, Lead, Conversation, SiteVisit…), Pune mock inventory + optional Apify/99acres live listings, matching/scoring/NBA services, EMI/stamp-duty calculators. |
| AI | `ai/provider.py`, `ai/mock_provider.py` | `AIProvider` protocol + registry; regex-based `MockAIProvider` (`extract_intent`, template `generate_response`, hashed pseudo-embeddings). |
| Agents | `agents/base.py`, `agents/tools.py`, `agents/sales_agent.py` | Agent protocol/config/context/response + registry; tool registry (property search, EMI, lead scorer, site-visit booker); `SalesAgent` flow engine. |
| Application | `application/{conversation,lead,property}_service.py` | Orchestration; singleton services with dict stores; lead seeding; audit logging; event publishing. |
| API | `api/middleware.py`, `api/routes/*.py` | Tenant middleware (header-trust), endpoints. |
| Integrations | `integrations/base.py` | Integration protocol + registry + two **simulated** connectors. |

### 2.3 Existing API surface (must remain contractually intact)

| Method | Path | Notes |
|---|---|---|
| POST | `/api/chat/start` and `/api/conversations` | Creates conversation, returns `conversation_id`, `welcome_message`, `suggestions`, `created_at`, `status`. |
| GET | `/api/chat/{id}` and `/api/conversations/{id}` | Conversation dump; `demo`/`new` auto-creates. |
| POST | `/api/chat/{id}/message` and `/api/conversations/{id}/messages` | Body `{message?, content?}`; returns flattened response **and** nested `agent_response`, `lead`, `conversation`. |
| GET | `/api/leads` | Tenant leads sorted by score. |
| GET | `/api/leads/{id}` | Lead + `next_actions`. |
| POST | `/api/leads/{id}/actions` | Appends audit note; returns `{success, lead, message}`. |
| GET | `/api/properties`, `/api/properties/search`, `/api/properties/{id}`, `/api/projects/all` | Inventory. |
| GET | `/api/dashboard` | Aggregated KPIs, top leads, next actions, activity. |
| GET | `/`, `/health` | System info. |

### 2.4 In-memory state stores (all lost on restart)

- `conversation_service._conversations`, `._context_store`
- `lead_service._leads` (4 seeded demo leads)
- `activity_logger._logs`
- `event_bus` subscribers; `agent_registry`; `tool_registry`; `integration_registry`; `ai_provider_registry`

### 2.5 Frontend map (post-redesign)

Shell (`App.tsx`, `Sidebar`, `TopBar`), views (`Home`, `Chat`, `Dashboard`, `Leads`, `Settings`, `Vision`, `ComingSoon` placeholders), shared components (Badge, Card, EmptyState, LoadingSpinner, PondoMark, ScoreGauge, SimulatedBanner), typed API client (`services/api.ts`, `services/types.ts`), identity constants (`shared/constants.ts` — demo identity, to be replaced by real session).

---

## 3. Capability matrix vs. target programme

| Capability | Current | Needed | Backend approval? |
|---|---|---|---|
| Composer action menu | Paperclip disabled placeholder | Menu: Build Agent / Attach Files / Connectors / Existing Agent | No (frontend) — but destinations need 3 & 4 |
| Agent Builder CRUD + draft→publish | None | Tables + REST + validation + test-run | **Yes** |
| Connectors dashboard + states | Simulated stubs | Catalog + connection records + real status | **Yes** |
| WhatsApp Cloud API | Simulated | OAuth/config, webhook verify, send/receive, statuses, templates | **Yes** + credentials |
| Gmail OAuth | None | OAuth 2.0, scoped read/draft/send, token refresh | **Yes** + credentials |
| Voice/telephony | None | Provider adapter (Twilio recommended), webhooks, transcripts | **Yes** + credentials |
| Auth (register/login/logout/reset/verify) | None | Users, sessions/JWT, email flows | **Yes** (security-critical) |
| RBAC owner/admin/manager/employee/viewer | Hardcoded roles | Roles + permission checks server-side | **Yes** |
| Workspace isolation | Header-trust | Membership-derived workspace, query scoping | **Yes** (security-critical) |
| Streaming / markdown / tables | Non-streaming; minimal bold/bullets renderer | SSE stream + renderer | Yes (depends on LLM choice) |
| Real LLM | Regex mock | Configure provider (Gemini/OpenAI/Claude/local) | Credentials + approval |
| Public SEO/GEO site | None | Public routes/pages, metadata, sitemap, robots | Yes (new surface) |

---

## 4. Security findings

Ordered by severity. None are exploitable for real customer data today (all data is demo), but all must be fixed before real connectors/data.

**P0-1 — No authentication.** Every request is accepted as `user-rahul-001` with admin roles. Anyone who can reach the API has full access.

**P0-2 — Tenant isolation trusts the client.** `TenantMiddleware` reads `X-Tenant-ID` and adopts it (`api/middleware.py:18`). Multi-tenant data isolation is therefore cosmetic. Workspace identity must come from the authenticated session + membership lookup, never from a client-supplied header.

**P0-3 — CORS is wildcard with credentials.** `allow_origins=["*"]` + `allow_credentials=True` (`config/settings.py:19`, `main.py:31-37`). Browsers ignore `*` when credentials are used, and permissive CORS with cookie auth is unsafe. Must become an explicit origin allowlist per environment.

**P1-1 — Simulated integrations report success.** `SimulatedWhatsAppIntegration.execute()` returns `simulated_success`, `connect()` returns `True`. If surfaced naively in a Connectors UI, PONDO would claim connections that don't exist. The new connector layer must treat these as `NOT_CONFIGURED` and never display them as connected.

**P1-2 — No rate limiting / request-size limits.** Chat and action endpoints accept unbounded text. Needed before exposure.

**P1-3 — No secrets management or encryption at rest.** Connector tokens will need envelope encryption (e.g. Fernet key from environment) and must never reach logs or the frontend.

**P1-4 — Hardcoded demo identity/seed data.** Must remain clearly labelled as demo (already disclosed in UI) and be replaced by session identity when auth lands.

**P2-1 — Local `.env` contains a real credential** (an Apify token used by the optional 99acres provider). The file **is** gitignored and `git log --all -- .env` shows it was **never committed**, so it is not exposed in the repo history. I have not printed or copied it. Recommendation: keep as-is; rotate it if it was ever shared. No frontend code references it.

**P2-2 — No CSRF strategy** (moot without cookies; required if we adopt cookie-based sessions). Plan: httpOnly, SameSite=Lax cookies + double-submit CSRF token for state-changing routes, or bearer tokens in memory with refresh rotation. Decision in §9 (D3).

**P2-3 — Error handling leaks framework detail.** FastAPI default 500 responses can include traces in debug mode (`debug=True` default). Must default `debug=False` outside local. Existing handlers stay; we add sanitised error envelopes for new modules only.

---

## 5. Proposed target architecture (all additive)

Guiding rule: **existing endpoints, response shapes and services remain untouched.** New capability ships as new modules and new route namespaces. Persistence is introduced behind a feature flag so the demo keeps working without a database.

### 5.1 Persistence

- **SQLAlchemy 2.0 (sync or async) + Alembic**, PostgreSQL 15+.
- New env: `ESTATEIQ_DATABASE_URL` (unset ⇒ in-memory demo mode, exactly as today).
- Tables (new schema; nothing to migrate):
  - `users` (id, email, password_hash, name, email_verified_at, created_at, disabled_at)
  - `sessions` / `refresh_tokens` (id, user_id, token_hash, expires_at, revoked_at, user_agent_hash, ip_hash)
  - `workspaces` (id, name, slug, industry, created_at)
  - `memberships` (workspace_id, user_id, role) — unique pair; drives RBAC + isolation
  - `agents` (id, workspace_id, name, description, purpose, icon, instructions, config JSONB, status, created_by, created_at, updated_at, published_at, version)
  - `agent_versions` (immutable snapshots for edit history / rollback)
  - `agent_connector_grants` (agent_id, connector_id, scopes JSONB)
  - `connectors` (id, workspace_id, provider, type, status, account_ref, scopes JSONB, config JSONB, last_sync_at, error_code, encrypted_credentials)
  - `oauth_states` (state, workspace_id, provider, expires_at, consumed_at)
  - `conversations`, `messages` (persisted versions of today's in-memory structures; same field names)
  - `activities` (audit), `approvals` (human-in-the-loop), `webhook_events` (dedupe/idempotency)
- Existing domain Pydantic models remain the API DTOs; repositories map them to tables. `conversation_service` and `lead_service` gain a repository dependency with the current dict store as the default implementation — **no response shape changes**.

### 5.2 Auth & RBAC

- Password hashing: Argon2id (`argon2-cffi`) — or bcrypt if you prefer fewer deps.
- Tokens: short-lived access JWT (15 min) + rotating refresh token stored hashed; httpOnly `Secure` cookie for refresh, access token in memory. Optional "remember me".
- Register / login / logout / email verification / forgot+reset password / session list + revoke.
- Email delivery requires a provider decision (SMTP or API) — see D6.
- Roles: **owner, admin, manager, employee, viewer**; permission matrix enforced by a FastAPI dependency (`require_permission("agents:publish")`) on every mutating route; frontend hides what the API refuses, but the API is the source of truth.
- Workspace resolved from membership; all queries scoped by `workspace_id`; repository layer enforces scope (no raw client IDs).
- Approval policies for external/irreversible actions: `AUTO | REQUIRE_APPROVAL | DENY`, per agent + per action class, with an approval inbox and audit trail. Reuses `core/policies.py` concepts, extended.
- Rate limiting: per-IP on auth routes, per-user on AI routes (`slowapi` or a small in-process limiter; Redis later).
- CORS: explicit origin list from env.

**Compatibility:** `ESTATEIQ_AUTH_REQUIRED=false` (default) keeps today's demo access exactly as-is. Turning it on is a deliberate ops step after the frontend login flow ships. No existing endpoint changes its path or response shape; they simply gain real identity when the flag is on.

### 5.3 Agent Builder

- Endpoints (new namespace): `GET/POST /api/agents`, `GET/PATCH/DELETE /api/agents/{id}`, `POST /api/agents/{id}/validate`, `POST /api/agents/{id}/publish`, `POST /api/agents/{id}/pause`, `POST /api/agents/{id}/duplicate`, `POST /api/agents/{id}/test`, `GET /api/agents/{id}/runs`.
- Lifecycle: `draft → validated → active → paused`; `error` state carries machine-readable validation issues. Publishing requires validation pass (identity, instructions, ≥1 capability, connector grants valid, permissions confirmed).
- Config generation: a `POST /api/agents/draft` assist endpoint converts the plain-language description into a structured draft (capabilities, suggested connectors, permission preset) **only when a real LLM provider is configured**; otherwise it returns a deterministic parser result clearly labelled `source: "rules"` (no fake AI claims).
- Capabilities shown in UI come from the backend catalog (`GET /api/agents/catalog`), so the UI can only select capabilities the runtime actually supports.
- Test-run uses the existing agent runtime with the draft config; returns real tool traces, permission denials, and missing-connector errors.

### 5.4 Connector architecture

- Code-defined **provider manifests** (id, name, category, icon key, auth type, required scopes, capabilities, docs URL, availability flag).
- Per-workspace `connectors` records with lifecycle: `not_connected → connecting → connected → expired → error → reauthorization_required`.
- Adapter interface (extends current `Integration` protocol): `begin_auth`, `complete_auth`, `refresh`, `health`, `send`, `receive_webhook`, `capabilities`.
- Encrypted credential storage (Fernet, key from `ESTATEIQ_SECRET_KEY`); tokens never serialised to the client — the API exposes only status, account label, scopes and timestamps.
- WhatsApp (Meta Cloud API): webhook GET verification with verify token, POST signature validation (`X-Hub-Signature-256`), inbound message → agent routing by phone-number ID, outbound via approved templates within the 24-h window, delivery status webhooks, idempotency on `message_id`.
- Gmail (Google OAuth 2.0): least-privilege scopes (`gmail.readonly`, `gmail.compose`, optional `gmail.send`), offline access with refresh token, draft vs send as separate grants.
- Voice (Twilio recommended): inbound webhook + TwiML/Media Streams, STT/TTS, call summaries, consent + recording disclosure config.
- Google Calendar / Sheets: OAuth, scoped.
- Everything else: clearly marked **Coming soon**; never presented as connectable.

### 5.5 Conversation experience

- SSE streaming endpoint `POST /api/chat/{id}/stream` (additive; existing JSON endpoint untouched).
- Markdown rendering (tables, lists, code) via a small renderer; images lazy-loaded; skeleton/streaming states that reflect real state (no fake typing).
- Tool-execution events: `tool_started`, `approval_required`, `tool_succeeded`, `tool_failed` surfaced in the transcript with real outcomes.
- Retry on failed turns with idempotency keys.
- Depends on LLM choice (D1).

### 5.6 Performance

- `React.lazy` per view + Suspense (no router needed), splitting Chat/Dashboard/Vision from the initial bundle.
- AbortController on navigation; dedupe dashboard/leads fetches; memoise derived lists; `content-visibility` for long transcripts; pagination for leads/activities (backend `limit`/`cursor` params, additive).
- Measure with the browser tools (LCP/INP/CLS, bundle size) before/after; report numbers, not guesses.

### 5.7 SEO / GEO

- The authenticated SPA stays `noindex` (`<meta name="robots" content="noindex, nofollow">` + `X-Robots-Tag`).
- Public marketing surface does not exist yet. Proposed: a small public route group (`/`, `/pricing`, `/use-cases/:industry`, `/integrations`, `/docs`) either as static pages in the same Vite app with prerendering, or a separate lightweight site. Needs a decision (D8). No fake testimonials/stats/structured data.

---

## 6. Provider credentials and configuration required

I will not invent any of these. Each is needed before the corresponding phase can be "done":

1. **LLM provider** — choice + API key (e.g. Gemini, OpenAI, Anthropic) + model ID; or explicitly stay on rules-based NLU for V0.
2. **PostgreSQL** — connection string (local Docker is fine) + permission to add Alembic migrations.
3. **Meta WhatsApp Cloud API** — App ID, App Secret, WABA ID, Phone Number ID, permanent System User access token, webhook verify token, and a public HTTPS callback URL (ngrok/cloudflared acceptable for dev).
4. **Google Cloud** — OAuth client ID/secret, redirect URI, Gmail + Calendar APIs enabled, scopes approved; test users while the consent screen is unverified.
5. **Twilio** — Account SID, Auth Token, provisioned number, and (for realtime voice) Media Streams enabled.
6. **Transactional email** — SMTP credentials or an API key (Resend/SES/Postmark) for verification and password reset.
7. **App secret** — a generated `ESTATEIQ_SECRET_KEY` (Fernet) for credential encryption; generated locally, never committed.

---

## 7. Phased delivery plan & gates

| Phase | Deliverable | Gate |
|---|---|---|
| **1** | This audit + approved architecture | **You are here** |
| 2 | Composer action menu (Build Agent / Attach Files / Connectors / Existing Agent) with correct disabled/empty states | Approval of the destinations (3 & 4) |
| 3 | Agent Builder: backend module + DB tables + UI wizard (identity → job → capabilities → connectors → permissions → test → publish) | **Approval: backend + DB** |
| 4 | Connectors dashboard + backend catalog/state (no real providers yet; honest statuses) | Approval + manifest review |
| 5 | WhatsApp (first), then Gmail/Calendar, then Twilio voice | Credentials per provider |
| 6 | Auth + RBAC + workspace isolation + security hardening | **Approval: security-critical change** |
| 7 | Streaming, markdown, tool events, approvals inbox | LLM decision |
| 8 | Performance: code-splitting, request dedupe, pagination, measured budgets | None |
| 9 | Public SEO/GEO surface + noindex for the app | Decision D8 |
| 10 | Regression, security, integration, performance test suite | — |

Each phase ends with: TypeScript + build + runtime verification, updated tests, and a change report. Nothing is marked complete because the UI exists.

---

## 8. Explicitly out of scope until approved

- Any change to existing endpoint paths, request bodies, response shapes, or service signatures.
- Any change to `TenantMiddleware` behaviour in default mode.
- New database tables/migrations.
- New Python or npm dependencies.
- Replacing the regex NLU with a live model.
- Marking any simulated integration as connected.

---

## 9. Decisions required from you

- **D1 — Persistence:** add PostgreSQL + SQLAlchemy + Alembic now (recommended), or keep in-memory for Phase 3 and defer persistence? Without a DB, agents/connectors cannot survive a restart, so Phase 3 is only "real" with persistence.
- **D2 — Auth:** approve the additive auth module (JWT + rotating refresh + Argon2id) with `ESTATEIQ_AUTH_REQUIRED` feature flag, and the role matrix owner/admin/manager/employee/viewer?
- **D3 — Token transport:** httpOnly refresh cookie + in-memory access token (recommended) vs bearer-only?
- **D4 — LLM:** which provider/model should power agent-config generation and conversation? Provide key via `.env` (never in chat).
- **D5 — First connector:** WhatsApp first (recommended for the demo narrative), Gmail first, or both in parallel?
- **D6 — Email provider** for verification/reset flows.
- **D7 — Voice:** Twilio (recommended) or another provider; confirm recording policy/consent wording per operating region.
- **D8 — SEO surface:** public route group inside this app with prerendering, or a separate marketing site?

Once D1–D8 are answered, I will implement Phase 2 and Phase 3 together (the menu needs real destinations), verify end-to-end, and report with diffs and test evidence.
