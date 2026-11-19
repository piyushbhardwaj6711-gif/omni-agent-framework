# PONDO — Build Progress & Status

## Current Status: Auth — Signup, Email Codes & Team Invitations ✅

PONDO now has a real Sign in / Sign up portal. People can create their own
workspace, and owners/admins can invite teammates by email. Both paths verify
the address with a single-use 6-digit code before a session is issued. Detail:
`docs/PONDO_SIGNUP_EMAIL_AUTH_REPORT.md`.

### Delivered
- **Phase 2 — Composer menu:** Build an agent / Attach files (disabled, no
  backend) / Connectors / Existing agent, on Home and inside chat, with live
  agent counts.
- **Phase 3 — Agent Builder:** 5-step wizard, lifecycle
  `draft → active → paused`, immutable publish snapshots, duplicate/delete,
  version history, runtime catalogue gating, rules-engine test preview with
  an honest no-LLM notice, workspace isolation and RBAC.
- **Phase 4 — Connectors catalogue:** five provider manifests (WhatsApp
  Business, Gmail, Google Calendar, Voice/Twilio, Google Sheets), read-only
  `GET /api/connectors` and `GET /api/connectors/{id}`, and a Connectors page
  with category filters, setup requirements, scopes, setup steps, and real
  provider documentation links.
- **Phase 6 — Auth/RBAC:** access JWT in memory, rotating refresh cookie, CSRF
  protection, five roles, session listing/revocation, audit trail.
- **Signup & invitations:** tabbed Sign in / Sign up portal; public signup that
  creates a workspace with a `pending` owner; invite acceptance for new or
  existing accounts; 6-digit email codes (HMAC-hashed, single-use, 10-minute
  TTL, 5-attempt limit); resend with a 30-second cooldown; unverified login
  routed to the code screen; Team card in Settings with member list, pending
  invitations, and role-limited invite form.
- New additive migration `9c41e6b2f7a3` creates `invitations` and
  `email_verifications`; applied to the dev database with `alembic check`
  clean.
- `AuthGate` now requires `authRequired && setupRequired` for first-run setup,
  so demo mode no longer shows the setup gate.

### Email delivery — Brevo wired, credentials pending
Transactional email supports Brevo SMTP (`ESTATEIQ_EMAIL_PROVIDER=brevo`,
defaults to `smtp-relay.brevo.com:587` with STARTTLS) plus any generic `smtp`
relay. Brevo transport, STARTTLS, login, placeholder rejection, and log-secret
checks are tested. Local development still uses the real SMTP sink
(`backend/tools/dev_mail_sink.py`, `127.0.0.1:1025`) that writes to the
gitignored `backend/dev_mail/`; read the newest code from `latest.txt`.
Production still needs your Brevo SMTP login/key and a verified sender domain.
Set `ESTATEIQ_ENVIRONMENT=production` to turn on fail-fast checks for a strong
JWT secret, secure cookies, HTTPS CORS, PostgreSQL, authenticated TLS email, and
a verified sender. After configuring, run
`backend/tools/check_email.py you@example.com`; live Brevo delivery has **not**
been tested because no credentials are in the repo. Setup guide:
`docs/BREVO_SMTP_SETUP.md`.

### Verified
- `backend/tests/test_signup_flow.py` — **154/154 checks pass** (isolated
  servers on `:8020`/`:8021`, local SMTP sink on `:8025`, throwaway DBs):
  signup, email content, hash-only code storage, blocked unverified login,
  verification, replay rejection, invitations, resend invalidation, attempt
  limits, expired-code rejection, concurrent single-use verification, Brevo
  defaults and login, placeholder/header-injection rejection, production
  fail-fast checks, server-side resend cooldown, RBAC, and the honest no-email
  path.
- Earlier suites remain green: auth **58/58**, agents **76/76**, connectors
  **43/43** (viewer fixtures set `email_verified_at`).
- `npx tsc --noEmit` clean; production build succeeds (**574.20 kB JS /
  165.08 kB gzip**; chunk-size warning deferred to Phase 8).
- Browser run-through on the live stack (`:8000` / `:5173` / sink `:1025`),
  Playwright + Chrome: **17/17 checks** — signup, 30-second resend countdown,
  email delivery, wrong-code error with input preserved, correct-code
  verification, no code rendered, no token in browser storage, Settings
  workspace name, sign-out, wrong-password message, and sign-in.
- Interception run: **9/9 checks** for connection failure,
  `email_not_configured`, `email_delivery_failed`, `resend_too_soon`,
  preserved form fields, and no leaked server configuration details.
- Production guard verified at real uvicorn startup: unsafe production values
  exit with code 3 before the database is created and list every unmet rule
  without echoing secrets.
- Three QA owners (`qa.otp.1794739378993@pondo.dev`,
  `qa.otp.1794739433721@pondo.dev`, `qa.otp.1794744139217@pondo.dev`) exist in
  separate `QA OTP Workspace` workspaces as evidence; they can be removed on
  request.
- All changes remain uncommitted.

### Run locally
1. Mail sink: `cd backend && .\.venv\Scripts\python.exe tools\dev_mail_sink.py`
   (port 1025). Read delivered codes in `backend/dev_mail/latest.txt`.
2. Backend: `cd backend && .\.venv\Scripts\python.exe main.py` (port 8000).
3. Frontend: `cd frontend && bun run dev` (port 5173).
4. Use **Sign up** and enter the emailed code, or invite from
   **Settings → Team**. Sign in with an existing verified account.

### Next phase
Phase 5 — real connector adapters — remains blocked on provider credentials
and the encrypted token-storage/OAuth design: Meta app/WABA/phone/token/
webhook, Google OAuth client, Twilio SID/token/number, and a Gemini API key for
live replies. Production email still needs Brevo SMTP credentials, a verified
sender domain, and one live delivery test; local signup/invitations already work
through the dev mailbox. Phase 8 (performance / code-splitting) is the next
unblocked phase. Auth follow-ups: password reset by email, email change, pruning
expired verification/invitation rows, and a shared Redis-backed rate limiter
before running multiple workers. Phases 5–10 remain as planned in
`docs/PONDO_PHASE1_ARCHITECTURE_AUDIT.md`.

---

## Historical: EstateIQ V0 demo (real-estate foundation)

### What is Completed in V0:
1. **Core Infrastructure:**
   - Multi-tenant types (`TenantId`, `TenantContext`, `LeadId`, etc.)
   - In-process event bus (`EventBus`)
   - Policy and risk tier engine (`PolicyEngine`, `ActionApproval`)
   - Activity audit logger (`ActivityLogger`)
   - Application configuration (`AppSettings` with `pydantic-settings`)

2. **Domain Layer (Real Estate - Pune Market):**
   - Pydantic v2 entities: `Property`, `Project`, `Lead`, `SiteVisit`, `Conversation`, `Message`
   - Deterministic Indian financial calculators: `calculate_emi`, `calculate_stamp_duty`, `calculate_affordability`, `format_inr`, `format_lakhs`
   - Micro-market property matching service with Pune corridor intelligence (Baner, Wakad, Hinjewadi, Kharadi, Viman Nagar)
   - Calibrated lead scoring service (weighted across budget fit, location, urgency, engagement, financing)
   - Next-best-action (NBA) recommendation service

3. **Agent & AI Layer:**
   - Provider-agnostic `AIProvider` protocol
   - `MockAIProvider` for Hinglish/English NLU intent and entity extraction
   - `Tool` protocol and registry (`PropertySearchTool`, `EMICalculatorTool`, `LeadScorerTool`, `SiteVisitBookerTool`)
   - `SalesAgent` implementing full conversational sales journey (Hinglish response generation, inventory grounding, EMI estimates, visit booking)

4. **Application & API Layer:**
   - `ConversationService` coordinating conversational state, agent execution, lead generation, and activity audits
   - `LeadService` managing pipeline lifecycle and next-best-actions
   - `PropertyService` querying inventory and projects
   - `TenantMiddleware` providing tenant isolation
   - FastAPI endpoints: `/api/conversations`, `/api/leads`, `/api/properties`, `/api/dashboard`, `/health`

5. **Frontend Experience (React 18 + TypeScript + Vite + Tailwind):**
   - **AI Sales Chat:** Real-time conversational interface with Hinglish quick replies, inline interactive property cards, EMI summaries, site visit confirmation, and typing indicators
   - **Salesperson Intelligence Dashboard:** Live pipeline metrics (Total, Hot, Warm, Cold), prioritized lead feed with animated score gauges, calibrated conversion probabilities, recommended next-best-actions, and an autonomous activity audit timeline
   - **Where EstateIQ Goes Next:** Showcase of 12 planned enterprise capabilities and architectural evolution stages (V0 to V5)
   - Zero compilation or bundling warnings (`tsc -b && vite build` passing)

6. **Automated Verification:**
   - Complete verification test suite in `backend/tests/test_hero_journey.py` testing all 5 stages of the buyer journey with 100% pass rate.

---

### Next Phase: V1 Real Estate Sales Assistant
- Replace Mock NLU with Live LLM (Gemini 2.5 Flash / Claude)
- Live WhatsApp Cloud API webhook receiver
- Google Calendar API two-way integration
- SQLite / PostgreSQL persistent database
