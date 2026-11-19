# PONDO Phase 6 — Authentication, RBAC & Workspace Isolation

**Status:** Complete and verified
**Date:** 14 November 2026
**Scope approved:** Phase 6 (Authentication/RBAC) of the PONDO platform plan

---

## 1. What this phase delivers

| Capability | State |
|---|---|
| First-run workspace owner setup | Done |
| Email + password sign-in | Done |
| Short-lived access JWT (15 min, memory only) | Done |
| Rotating refresh token (30 days, httpOnly cookie) | Done |
| CSRF protection (double-submit cookie) | Done |
| Sign-out (current device) | Done |
| Active-session list + per-session revoke | Done |
| Change password (revokes other sessions) | Done |
| Role/permission catalogue (owner→viewer) | Done |
| Server-enforced workspace isolation | Done |
| Auth audit trail | Done |
| Login/setup rate limiting | Done |
| Demo mode preserved when auth is disabled | Done |
| Login / setup / loading / error screens | Done |
| Session-aware shell (sidebar, top bar, home, settings) | Done |

Out of scope for this phase (unchanged): invitations, email verification delivery,
password reset by email, SSO, MFA, billing roles UI, member management API.

---

## 2. Security model

- **Passwords** are hashed with scrypt (stdlib, N=32768, r=8, p=1, 32 MiB,
  16-byte random salt). The stored format includes parameters so hashes can be
  upgraded transparently.
  *Deviation:* Argon2id was the approved first choice, but this machine's
  Application Control policy blocks the `_argon2_cffi_bindings` native DLL.
  scrypt is OWASP-approved and dependency-free. Documented in
  `backend/auth/security.py`.
- **Access token:** HS256 JWT, 15-minute expiry, held only in JS memory —
  never localStorage or sessionStorage. Claims: `sub`, `ws`, `role`, `jti`,
  `iat`, `exp`, `iss`, `aud`, `typ=access`.
- **Refresh token:** opaque 384-bit random value, stored server-side as SHA-256
  only, scoped to `/api/auth`, `httpOnly`, `SameSite=Lax`. Every refresh rotates
  the token; replay of a rotated token revokes the whole token family.
- **CSRF:** readable `pondo_csrf` cookie (path `/`) must match the
  `X-CSRF-Token` header on refresh/logout. The refresh cookie stays httpOnly.
  *Fixed during verification:* the CSRF cookie was originally scoped to
  `/api/auth`, which made it unreadable from the SPA at `/`, so a page reload
  could not restore the session. It is now scoped to `/` and old
  `/api/auth`-scoped cookies are expired on the next auth response.
- **Workspace isolation:** when `ESTATEIQ_AUTH_REQUIRED=true`, the tenant is
  resolved only from the signed token *plus* a live membership row. The
  client-supplied `X-Tenant-ID` header is ignored. When auth is disabled the
  original demo middleware behaviour is unchanged.
- **Rate limiting:** in-process sliding window per IP and per email for
  login/setup. Single-process only; Redis is required before horizontal scaling.
- **Timing enumeration:** unknown emails still run a dummy scrypt verification.
- **Audit:** setup, login success/failure, blocked logins, refresh rotation,
  refresh reuse, logout, session revocation, password change are persisted in
  `auth_audit_logs` (no secrets or tokens).
- **Least privilege:** the role map is server-side. The frontend only hides
  controls; every protected route re-checks permissions.

---

## 3. Data model (additive, SQLite now / Postgres later)

New tables, created by Alembic revision `c08aa70e450a`:

- `users` — identity, `password_hash`, verification/disabled timestamps
- `workspaces` — id, name, slug, industry
- `memberships` — user↔workspace with role/status (unique per pair)
- `refresh_sessions` — rotating families, hashes, device/IP metadata
- `auth_audit_logs` — append-only security events

The existing demo workspace `demo-tenant-001` ("Kohinoor Realtors") is seeded
idempotently at startup so existing demo data stays attached to the first
workspace owner. Domain services remain in-memory in this phase.

`alembic upgrade head` applied; `alembic check` reports no drift.

---

## 4. API surface added (existing contracts untouched)

All under `/api/auth`:

| Method | Path | Purpose |
|---|---|---|
| GET | `/status` | auth flag, DB readiness, first-run detection |
| POST | `/setup` | one-time owner + workspace creation (409 afterwards) |
| POST | `/login` | credentials → access token + cookies |
| POST | `/refresh` | rotate refresh token, new access token |
| POST | `/logout` | revoke current refresh session, clear cookies |
| GET | `/me` | current user, workspace, role, permissions |
| GET | `/sessions` | active sessions, one flagged `current` |
| DELETE | `/sessions/{id}` | revoke a session owned by the caller |
| POST | `/change-password` | verify current password, revoke other sessions |

Existing endpoints (`/api/leads`, `/api/dashboard`, `/api/properties`,
`/api/chat/*`) keep their request/response shapes; they now require a Bearer
token when `ESTATEIQ_AUTH_REQUIRED=true`.

---

## 5. Frontend

- `AuthProvider` — bootstrap handshake (`/status` → optional `/refresh`),
  login/setup/logout, permission helper, session-expiry event.
- `AuthGate` — splash, unreachable-server retry, first-run setup, login, app.
- `AuthLayout` / `LoginView` / `SetupView` — identity-consistent screens, inline
  validation, honest copy (no fake SSO or "remember me").
- `services/auth.ts` — in-memory access token, single-flight refresh, typed
  errors, CSRF header, cookie helpers.
- `services/api.ts` — Bearer injection and one retry after a successful refresh;
  `ApiError` carries `status`/`code`.
- Session-aware UI: sidebar identity/role/initials, top-bar account menu with
  sign-out, Home greeting, Analytics "Signed in: …" line, Settings account,
  workspace ID/status, change-password form, active-session list/revoke.
- Demo fallbacks remain only for `ESTATEIQ_AUTH_REQUIRED=false` installations.
- `<meta name="robots" content="noindex, nofollow">` on the app shell.

---

## 6. Configuration

`.env` (values never printed or committed):

```
ESTATEIQ_DATABASE_URL=sqlite:///./pondo.db
ESTATEIQ_AUTH_REQUIRED=true
ESTATEIQ_JWT_SECRET=<generated, 64 chars>
ESTATEIQ_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]
```

Additional settings with safe defaults: `ESTATEIQ_COOKIE_SECURE=false`
(local HTTP), `ESTATEIQ_ACCESS_TOKEN_MINUTES=15`,
`ESTATEIQ_REFRESH_TOKEN_DAYS=30`, `ESTATEIQ_LOGIN_RATE_LIMIT_*`.

**Production must set** `ESTATEIQ_COOKIE_SECURE=true` and a managed secret.
`ESTATEIQ_AUTH_REQUIRED=true` refuses to start without `ESTATEIQ_JWT_SECRET`.

---

## 7. Verification evidence

Backend (`backend/tests/test_auth_flow.py`, isolated DB + server on :8011):

- 59 checks, all passing: first-run status, weak-password rejection, setup,
  duplicate setup 409, unauthenticated 401s, tenant-spoof rejection, login
  failure/success, 4 seeded leads, dashboard, `/me`, two-device session list,
  current-session flag, revoke, refresh rotation, replay → family revocation,
  password change → other sessions revoked, old password rejected, logout,
  audit events persisted.
- `alembic upgrade head` + `alembic check` clean.
- Existing `tests/test_hero_journey.py` remains intact for the domain layer.

Frontend:

- `bun x tsc -p tsconfig.app.json --noEmit` — clean.
- `bun run build` — succeeds, 495.62 kB JS / 149.44 kB gzip.

Browser (isolated instance :5175 + throwaway DB, closed afterwards):

- First-run setup → Home "Hi UI," + sidebar "UI Verify".
- Analytics shows seeded pipeline (4 leads, 2 hot) and the real signed-in user.
- Leads shows all 4 records.
- Settings shows real email, Owner role, workspace ID, "This device" session.
- Page reload restores the session through the rotated refresh cookie.
- Top-bar sign-out returns to login and clears the CSRF cookie; re-login works.
- Console clean throughout.

---

## 8. Files

Backend new:
`backend/db/__init__.py`, `backend/db/base.py`, `backend/db/models.py`,
`backend/auth/__init__.py`, `backend/auth/permissions.py`,
`backend/auth/security.py`, `backend/auth/schemas.py`,
`backend/auth/service.py`, `backend/auth/dependencies.py`,
`backend/auth/router.py`, `backend/alembic.ini`, `backend/alembic/env.py`,
`backend/alembic/script.py.mako`,
`backend/alembic/versions/c08aa70e450a_auth_foundation.py`,
`backend/tests/test_auth_flow.py`.

Backend modified:
`backend/main.py` (lifespan, auth router, CORS order),
`backend/api/middleware.py` (flag-gated tenant resolution),
`backend/config/settings.py` (DB/JWT/cookie/rate-limit settings),
`backend/requirements.txt` (SQLAlchemy, Alembic, PyJWT, email-validator).

Frontend new:
`frontend/src/services/auth.ts`, `frontend/src/services/events.ts`,
`frontend/src/features/auth/{AuthProvider,AuthGate,AuthLayout,LoginView,SetupView}.tsx`.

Frontend modified:
`frontend/src/main.tsx`, `frontend/src/services/api.ts`,
`frontend/src/shared/constants.ts`, `frontend/src/shared/components/Sidebar.tsx`,
`frontend/src/shared/components/TopBar.tsx`,
`frontend/src/features/home/HomeView.tsx`,
`frontend/src/features/dashboard/DashboardView.tsx`,
`frontend/src/features/settings/SettingsView.tsx`,
`frontend/index.html`.

Docs/infra: `.env` (local only), `.gitignore` (`*.db`, WAL/SHM),
`PROGRESS.md`, `docs/DECISIONS.md`, this report.

---

## 9. Known limitations / next work

1. Access tokens remain valid until their 15-minute expiry after a session is
   revoked — standard JWT behaviour; shortening expiry does not fix it. A
   token-version check or Redis denylist is the follow-up when scaling.
2. Rate limiting is per-process and in-memory.
3. No email delivery, so verification and password-reset flows are deferred
   (decision D6 still open). The first owner is marked verified.
4. No invitations/member-management API yet; roles exist in the model and
   permission map.
5. Demo domain data (leads/properties) is still in-memory; migrating it behind
   workspace-scoped repositories is the next persistence step.
6. Add the real `GEMINI_API_KEY` to `.env` before AI features go live.
7. Before deploying anywhere public: `ESTATEIQ_COOKIE_SECURE=true`, HTTPS,
   managed DB, managed JWT secret, Redis for sessions/rate limits.
