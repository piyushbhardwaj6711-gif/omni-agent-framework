# PONDO — Signup, Email Verification & Team Invitations

**Status:** Complete and verified locally. Signup, invitations, and 6-digit
verification work against a real SMTP transport. Brevo SMTP is wired for
production, and production startup now fails fast on unsafe defaults. A live
Brevo delivery still needs your SMTP login/key and has not been tested against
the provider yet.
**Date:** 15 November 2026
**Scope approved:** Add a real Sign up flow alongside Sign in, authorise email
addresses with 6-digit codes, and support both self-service workspace creation
and invitation-based joining.

---

## 1. What this delivers

| Capability | State |
|---|---|
| Tabbed **Sign in / Sign up** portal | Done |
| Public self-service signup with workspace creation | Done |
| Invitation-based joining (existing or new account) | Done |
| 6-digit email authorisation codes | Done |
| Verify-code screen, resend, 30-second UI cooldown, server-side cooldown | Done |
| Unverified-login routing to the code screen | Done |
| Team member list + pending invitations in Settings | Done |
| Invitation form with server-enforced role limits | Done |
| Brevo SMTP provider (production transport) | Implemented; needs credentials |
| Generic SMTP provider | Done |
| Local dev mailbox for offline development | Done |
| Production configuration fail-fast checks | Done |
| Live Brevo delivery | **Not tested** — needs SMTP login/key |
| Honest `503 email_not_configured` when SMTP is absent | Done |
| Social/OAuth login, magic links, SMS codes | Not built |
| Password reset / email change | Not built |

The core rule is unchanged: **no session is issued before the email code is
verified**. A pending signup creates a workspace, user, and `pending` owner
membership, but cannot sign in until the code is entered.

---

## 2. Auth flows

### 2.1 Public signup

1. `POST /api/auth/signup` validates the password policy, normalises the email,
   and rejects addresses that already have a **verified** account
   (`409 email_in_use`).
2. A workspace (`industry="general"`), an unverified user, and a `pending`
   owner membership are created in one transaction.
3. A 6-digit code is generated, stored as an HMAC-SHA256 digest, and emailed.
   The plaintext code is never returned by the API or written to logs.
4. The UI moves to **Check your email**. `POST /api/auth/verify-email` with the
   code marks the user verified, activates the owner membership, consumes the
   code, and issues the normal access token + refresh cookie pair.
5. An unverified account that tries to sign in with the right password gets
   `403 email_not_verified`; the portal routes it to the code screen. A wrong
   password still gets the generic `401 invalid_credentials`, so the
   unverified state is not disclosed before the password is proven.
6. Re-submitting signup for an unverified address reuses the existing pending
   workspace and password and only issues a fresh code.

### 2.2 Invitation-based joining

1. An owner or admin opens **Settings → Team** and invites an email with a
   role. `POST /api/workspaces/current/invitations` creates or refreshes a
   pending invitation and emails a code.
2. The invitee opens **Sign in → Have an invitation code?** and submits the
   email, code, and (for a new account) name + password to
   `POST /api/auth/accept-invitation`.
3. A new account is created already verified, because the emailed code proves
   control of the address. An existing account keeps its password; the code
   only authorises the new membership.
4. The membership is created with the invited role and the user is signed into
   the inviting workspace.
5. Reusing an accepted invitation returns `404 invitation_not_found`; a newer
   invitation for the same address invalidates the older code.

### 2.3 Sign in

`POST /api/auth/login` now checks, in order: password validity → account
disabled → email verified → active membership. Existing workspace selection
and refresh-token rotation are unchanged.

### 2.4 First-run setup vs. signup

`AuthGate` now applies the gates as:

1. `authRequired && setupRequired` → **Setup** (first owner on an empty DB)
2. `authRequired && !isAuthenticated` → **Sign in / Sign up**
3. otherwise → the application

Demo mode (`auth_required=false`) therefore skips the setup gate correctly,
which also resolves the ordering issue recorded in the Phase 4 report.

---

## 3. Backend

### New and changed modules

| File | Purpose |
|---|---|
| `backend/auth/email.py` | Brevo/generic SMTP delivery, plain + HTML code email, provider validation, honest errors |
| `backend/auth/verification.py` | Code generation, HMAC hashing, expiry, attempt limit, single use |
| `backend/auth/registration.py` | Signup, resend, verification, invitations, member listing, atomic single-use claims, cooldown recording |
| `backend/auth/router.py` | Public endpoints; login rejects unverified accounts; resend cooldown |
| `backend/config/production.py` | Production fail-fast checks for secrets, cookies, CORS, database, and email |
| `backend/tools/dev_mail_sink.py` | Dev-only SMTP sink that writes messages to `backend/dev_mail/` |
| `backend/tools/check_email.py` | Sends a non-secret SMTP test message and reports config problems |
| `backend/workspaces/schemas.py` | Member/invitation response models |
| `backend/workspaces/router.py` | Members and invitations routes with RBAC |
| `backend/config/settings.py` | SMTP, Brevo, cooldown, and production settings |
| `backend/db/models.py` | `Invitation`, `EmailVerification` ORM models |
| `backend/main.py` | Registers the workspaces router; runs production validation at startup |

### Endpoints

| Method | Path | Auth | Behaviour |
|---|---|---|---|
| POST | `/api/auth/signup` | Public | `202` challenge; `409 email_in_use`; `422 weak_password`; `503 email_not_configured` / `email_delivery_failed` |
| POST | `/api/auth/verify-email` | Public | `200` session; `400 invalid_code` / `code_expired` / `too_many_attempts`; `409 already_verified` |
| POST | `/api/auth/resend-verification` | Public | `202` for unknown addresses; `429 resend_too_soon` during the server cooldown; sends only when a pending signup/invitation exists |
| POST | `/api/auth/accept-invitation` | Public | `200` session; `404 invitation_not_found`; `409 membership_exists`; `400` code errors; `422 weak_password` |
| POST | `/api/auth/login` | Public | `200`; `403 email_not_verified`; `403 no_workspace` |
| GET | `/api/workspaces/current/members` | `members:read` | Member list for the authenticated workspace |
| GET | `/api/workspaces/current/invitations` | `members:manage` | Pending invitations only |
| POST | `/api/workspaces/current/invitations` | `members:manage` | Creates/sends an invitation; `403 invalid_role`; `409 membership_exists` |

Request bodies:

- Signup: `name`, `email`, `password`, `workspace_name?`.
- Verify: `email`, `code` (exactly six digits).
- Resend: `email`, `purpose` (`signup` | `invite`, default `signup`).
- Accept invitation: `email`, `code`, optional `name` and `password` for new
  accounts.
- Invite: `email`, `role` (`admin` | `manager` | `employee` | `viewer`).

Workspace context always comes from the authenticated session
(`auth.workspace.id`). Client-supplied tenant identifiers are never consulted.

### Schema and migration

Alembic revision `9c41e6b2f7a3` (down revision `3b14fd5d0642`) adds:

- `invitations`: `id`, `workspace_id`, `email`, `role`, `invited_by`,
  `status`, `expires_at`, `created_at`, `accepted_at`, with indexes on
  `(email, status)` and `(workspace_id, status)`; cascades from workspace/user.
- `email_verifications`: `id`, `email`, `purpose`, `user_id`, `invitation_id`,
  `code_hash`, `expires_at`, `attempts`, `consumed_at`, `created_at`, with a
  lookup index on `(email, purpose, created_at)`.

`users.email_verified_at` already existed; it is now enforced at login. The
migration was tested on a throwaway database, applied to the development
`pondo.db`, and `alembic check` reports no drift. The downgrade drops both
tables and their indexes. The actual development database is SQLite
(`backend/pondo.db`), not PostgreSQL; the schema is portable, but the migration
has **not** been run against a live PostgreSQL instance here. Run
`alembic upgrade head` on staging PostgreSQL before production.

### Security properties

- Codes are 6 digits from `secrets`, stored only as a 64-character
  HMAC-SHA256 digest and compared with `hmac.compare_digest`.
- Codes are single-use, expire after 10 minutes, and are invalidated when a
  new code is issued or the attempt limit (5) is reached. Expiry also consumes
  the row.
- The code is never returned by the API, logged, or included in error
  messages. Only the email transport receives the plaintext.
- Signup rate limits: 10/IP; verify: 30/IP and 12/email; resend: 12/IP and
  5/email; acceptance: 20/IP and 10/email (per configured window).
- Invitations expire after 7 days. Only one pending invitation per
  workspace/email is reused; role changes update it and re-issue the code.
- Role assignment is server-side: owners may invite admin/manager/employee/
  viewer; admins may invite manager/employee/viewer; nobody can invite an
  owner. A viewer/employee attempt is rejected before any email is sent.
- Resend behaves identically for unknown addresses, avoiding an enumeration
  oracle there. Signup intentionally returns `email_in_use` for verified
  addresses (see limitations).
- Concurrent verification is serialised in-process and finished with atomic
  conditional updates (`users.email_verified_at IS NULL`,
  `invitations.status = 'pending'`). Two simultaneous requests with the same
  code produce exactly one session; the loser gets `409 already_verified` or
  `404 invitation_not_found` and cannot consume the code twice.
- Verification validates the invitee's name/password before checking the code,
  so a missing field does not burn an attempt.

### Transactional email configuration

Delivery supports two providers:

- **`brevo`** — recommended production transport. Defaults to
  `smtp-relay.brevo.com:587` with STARTTLS and requires the Brevo account login
  plus an SMTP key.
- **`smtp`** — any standards-compliant relay (Resend, SES, Postmark, a private
  relay). No vendor SDK is added.

| Variable | Meaning |
|---|---|
| `ESTATEIQ_EMAIL_PROVIDER` | `brevo` or `smtp`; empty disables delivery |
| `ESTATEIQ_EMAIL_FROM` | Sender on a domain verified with the provider |
| `ESTATEIQ_SMTP_HOST` | Optional for Brevo; defaults to `smtp-relay.brevo.com` |
| `ESTATEIQ_SMTP_PORT` | Default `587` |
| `ESTATEIQ_SMTP_USERNAME` | Brevo account login, or the relay username |
| `ESTATEIQ_SMTP_PASSWORD` | Brevo SMTP key, or the relay password; never logged |
| `ESTATEIQ_SMTP_USE_TLS` | STARTTLS, default `true` (port 587) |
| `ESTATEIQ_SMTP_USE_SSL` | Implicit TLS, default `false` (use `true` with port 465) |
| `ESTATEIQ_SMTP_ALLOW_ANONYMOUS` | Only for private IP-allowlist relays |
| `ESTATEIQ_EMAIL_TIMEOUT_SECONDS` | SMTP socket timeout, default `15` |
| `ESTATEIQ_EMAIL_CODE_SECRET` | Optional; falls back to `ESTATEIQ_JWT_SECRET` |
| `ESTATEIQ_EMAIL_CODE_TTL_MINUTES` | Optional; default `10` |
| `ESTATEIQ_EMAIL_CODE_MAX_ATTEMPTS` | Optional; default `5` |
| `ESTATEIQ_INVITATION_TTL_DAYS` | Optional; default `7` |
| `ESTATEIQ_RESEND_COOLDOWN_SECONDS` | Server-side resend gap; default `30` |
| `ESTATEIQ_ENVIRONMENT` | Set `production` to enable fail-fast checks |

#### Brevo production setup

1. Create a Brevo account and verify the sender address or, preferably, the
   whole sending domain. Add SPF and DKIM records; DMARC is recommended.
2. In Brevo, open **SMTP & API → SMTP**. Copy the SMTP **login** (usually the
   account email) and create an **SMTP key**. The SMTP key is not your account
   password.
3. Put these in the project `.env` (never commit it):

```env
ESTATEIQ_ENVIRONMENT=production
ESTATEIQ_EMAIL_PROVIDER=brevo
ESTATEIQ_EMAIL_FROM=PONDO <no-reply@yourdomain.com>
ESTATEIQ_SMTP_USERNAME=your-brevo-login@example.com
ESTATEIQ_SMTP_PASSWORD=your-brevo-smtp-key
# Optional overrides; these are the defaults:
# ESTATEIQ_SMTP_HOST=smtp-relay.brevo.com
# ESTATEIQ_SMTP_PORT=587
# ESTATEIQ_SMTP_USE_TLS=true
# ESTATEIQ_SMTP_USE_SSL=false
```

4. Restart the backend. In production, startup refuses to continue if the
   sender, credentials, TLS, JWT secret, secure cookies, CORS, or database are
   unsafe.
5. Send a real test message without creating an account:

```powershell
cd backend
.\.venv\Scripts\python.exe tools\check_email.py you@example.com
```

The tool prints the provider, host, port, and TLS mode, but never the username,
password, or message contents. It exits non-zero if delivery fails.

6. Sign up with an external mailbox and confirm the message in Brevo's
   delivery log. Real delivery is proven only when the message reaches an inbox.

Brevo's free tier has daily sending limits. For higher volume, use a paid plan
or another authenticated SMTP relay.

#### Local development mailbox (current setup)

This host uses a real SMTP server that never leaves localhost:
`backend/tools/dev_mail_sink.py` listens on `127.0.0.1:1025` and writes each
message to `backend/dev_mail/*.eml` plus a readable `latest.txt`. The project
`.env` points the backend at it:

```env
ESTATEIQ_ENVIRONMENT=development
ESTATEIQ_EMAIL_PROVIDER=smtp
ESTATEIQ_EMAIL_FROM=PONDO <no-reply@pondo.local>
ESTATEIQ_SMTP_HOST=127.0.0.1
ESTATEIQ_SMTP_PORT=1025
ESTATEIQ_SMTP_USERNAME=
ESTATEIQ_SMTP_PASSWORD=
ESTATEIQ_SMTP_USE_TLS=false
ESTATEIQ_SMTP_USE_SSL=false
```

Start it in a separate terminal before testing signup:

```powershell
cd backend
.\.venv\Scripts\python.exe tools\dev_mail_sink.py
```

After a signup, open `backend/dev_mail/latest.txt` to read the code. The sink
never prints message contents, and `backend/dev_mail/` is gitignored. This is a
development convenience, not a production configuration: it cannot deliver to
an external inbox. Never run the sink in production.

#### Production rules

1. A sending domain with SPF and DKIM configured (and DMARC recommended).
2. `ESTATEIQ_EMAIL_FROM` on that verified domain; `localhost` and `.local` are
   rejected by the production guard.
3. Authenticated SMTP with STARTTLS on 587 or implicit TLS on 465.
4. `ESTATEIQ_ENVIRONMENT=production`, `ESTATEIQ_COOKIE_SECURE=true`, a strong
   `ESTATEIQ_JWT_SECRET`, HTTPS CORS origins, and PostgreSQL.
5. A restart after changing `.env`.
6. A real signup test with an external mailbox before launch.

Do not use a personal Gmail account for production transactional email. Gmail
SMTP has low limits, weak sender alignment, and no delivery log suitable for
authentication mail. Brevo (or a comparable transactional provider) is the
supported path.

---

## 4. Frontend

### Files

- `frontend/src/features/auth/LoginView.tsx` — tabbed auth portal with four
  screens: Sign in, Sign up, Verify code, Accept invitation.
- `frontend/src/features/auth/AuthProvider.tsx` — `signup`, `verifyEmail`,
  `resendVerification`, `acceptInvitation`, `hasPermission`.
- `frontend/src/features/auth/AuthGate.tsx` — corrected gate ordering.
- `frontend/src/features/auth/SetupView.tsx` — copy now points to signup and
  Settings-based invitations.
- `frontend/src/features/settings/TeamCard.tsx` — member list, pending
  invitations, invite form, refresh.
- `frontend/src/features/settings/SettingsView.tsx` — renders `TeamCard` for
  roles with `members:read`.
- `frontend/src/services/auth.ts` — signup/verify/resend/invite and member/
  invitation API clients.
- `frontend/src/features/auth/authErrorMessage.ts` — shared, user-safe
  messages for `email_not_configured`, `email_delivery_failed`,
  `resend_too_soon`, `no_workspace`, `rate_limited`, and `network_error`.

### Behaviour

- The portal keeps the existing charcoal/terracotta design language; no new
  visual system was introduced.
- Client-side checks mirror the server policy (6-digit format, 10-character
  password with a letter and a digit, matching confirmation) but the server
  remains authoritative.
- An unverified login automatically opens the verify screen with a clear
  explanation.
- Resend is disabled during a 30-second cooldown and reports when a new code
  was sent. The backend enforces its own `ESTATEIQ_RESEND_COOLDOWN_SECONDS`
  (default 30) and returns `429 resend_too_soon` if the UI is bypassed.
- The invitation screen supports both new and existing accounts and explains
  that existing passwords are unchanged.
- `TeamCard` shows member name, email, role, verification state, and status;
  owners/admins also see pending invitations and the invite form. Roles without
  `members:read` do not see the card at all.
- Email failures are surfaced honestly with a user-safe message, never replaced
  with a fake success state. Infrastructure details stay in server logs and
  the `check_email.py` operator tool, not in the browser.
- Wrong, expired, and attempt-limited codes each get a specific message; the
  six-digit input is preserved when a request fails so the user does not have
  to retype it.

---

## 5. Verification

### Automated backend suite — 154/154 checks pass

`backend/tests/test_signup_flow.py` starts two throwaway uvicorn instances
against dedicated SQLite databases plus a local SMTP sink:

1. Email-enabled server (`:8020`, SMTP sink `:8025`): public signup, response
   shape, email delivery/subject/recipient, hash-only storage, zero initial
   attempts, blocked unverified login, wrong-code rejection, successful
   verification, cookie issuance, replay rejection, duplicate signup, member
   listing, role-restricted invitations, invitation acceptance, single-use
   invitations, resend invalidation, attempt-limit consumption, expired-code
   rejection, concurrent single-use verification, server-side resend cooldown,
   and viewer/admin RBAC.
2. Server without email configuration (`:8021`): signup and invitation return
   `503 email_not_configured` and create no user/invitation rows; first-run
   setup still works.
3. In-process transport and configuration checks (`section 0`):
   - an unreachable SMTP host and a mocked `535` auth failure raise
     `EmailDeliveryError`, and neither the exception nor the logs contain the
     code or SMTP password;
   - Brevo resolves `smtp-relay.brevo.com:587`, uses STARTTLS, and logs in with
     the configured login/key;
   - missing and placeholder Brevo credentials are rejected before connecting;
   - a newline/`Bcc:` injection in `EMAIL_FROM` is rejected;
   - the production guard rejects debug mode, disabled auth, a weak JWT secret,
     insecure cookies, wildcard CORS, SQLite, a disabled mailbox, and a missing
     resend cooldown;
   - one hardened Brevo/PostgreSQL production configuration passes cleanly;
   - an issued email starts the server-side resend cooldown.

The developer `pondo.db` is never touched by this suite.

### Regression suites

- Auth/RBAC/isolation: 58/58.
- Agent Builder: 76/76.
- Connector catalogue: 43/43.

The Agent and Connector suites seeded viewer accounts with raw SQL; their
fixtures set `email_verified_at`, matching real active users and the login rule.

### Static checks and build

- `npx tsc --noEmit` — clean.
- `npm run build` — succeeds: **574.20 kB JS / 165.08 kB gzip**. The >500 kB
  chunk warning remains and is deferred to Phase 8 (code-splitting).

### Browser run-through — 17/17 checks pass

Live backend (`:8000`), Vite (`:5173`), and dev mail sink (`:1025`), driven by
Playwright against installed Chrome:

- Signup form submits and opens **Check your email** with the address shown.
- Resend is disabled during the 30-second cooldown and shows a live countdown.
- The verification email arrives in `backend/dev_mail/`; the 6-digit code is
  read from there and never printed by the test.
- A wrong code shows a clear error and does **not** clear the input.
- The correct code signs the new owner in, and the code is not rendered on the
  page afterwards.
- No access token is written to `localStorage` or `sessionStorage`.
- Settings shows the new workspace name.
- Sign out returns to the portal; a wrong password gets the generic
  “Invalid email or password”; the email is preserved; the right password
  signs back in.
- Zero unexpected browser console or page errors (the deliberate 400/401
  responses are expected).

A separate interception run (**9/9 checks**) verifies the failure states without
creating an account: an aborted login request shows the connection message; a
simulated `email_not_configured` shows the user-safe temporary-unavailable
message and does not leak `ESTATEIQ_*` details; a simulated
`email_delivery_failed` asks the user to retry or contact support without
exposing SMTP settings; the signup fields survive a failed request; a simulated
successful signup opens the verification screen; resend becomes available after
the UI cooldown; and a simulated `429 resend_too_soon` explains that the user
must wait. Infrastructure details remain in server logs, not the browser.

The production guard was also exercised at real startup, not only as a helper
function. Uvicorn was launched with `ESTATEIQ_ENVIRONMENT=production` and
deliberately unsafe values; it exited with code 3 before creating the database,
listing every problem (debug mode, disabled auth, weak JWT secret, insecure
cookies, wildcard CORS, SQLite, missing cooldown, unverified sender domain,
unauthenticated SMTP). No secret value appeared in the output.

Three QA owners were created in the development database during the browser
runs: `qa.otp.1794739378993@pondo.dev`, `qa.otp.1794739433721@pondo.dev`, and
`qa.otp.1794744139217@pondo.dev`, each the owner of a separate workspace named
`QA OTP Workspace`. They exist only to prove the flow and can be removed on
request; remove them before deploying a copy of this database. An earlier manual
signup (`piyushbhardwaj6711@gmail.com`, workspace “motilal retalors”) is still
unverified; requesting a new code and completing verification will activate it.

### Cleanup

- Throwaway test databases and temporary logs removed.
- The live dev mailbox remains in `backend/dev_mail/` (gitignored) so the last
  delivered messages can be inspected.
- Developer servers left running on `:8000`, `:5173`, and the sink on `:1025`.
- All changes remain uncommitted.

---

## 6. Production deployment checklist

1. **Environment:** set `ESTATEIQ_ENVIRONMENT=production` and
   `ESTATEIQ_DEBUG=false`. The backend now refuses to start if production
   hardening is incomplete.
2. **Database:** point `ESTATEIQ_DATABASE_URL` at the production PostgreSQL
   instance and run `python -m alembic upgrade head` (current head
   `9c41e6b2f7a3`). The migration only adds `invitations` and
   `email_verifications` plus indexes; it does not rewrite existing rows.
   `alembic check` should report no drift. SQLite is rejected unless
   `ESTATEIQ_ALLOW_SQLITE_IN_PRODUCTION=true` is explicitly set.
3. **Secrets:** set a random `ESTATEIQ_JWT_SECRET` of at least 32 characters
   and, preferably, a separate `ESTATEIQ_EMAIL_CODE_SECRET`. Never reuse the
   development secret.
4. **Email:** set `ESTATEIQ_EMAIL_PROVIDER=brevo`,
   `ESTATEIQ_EMAIL_FROM` on a domain verified in Brevo, and the Brevo
   `ESTATEIQ_SMTP_USERNAME` + `ESTATEIQ_SMTP_PASSWORD` (SMTP key). Keep
   STARTTLS on 587, or use SSL on 465. Do not run
   `backend/tools/dev_mail_sink.py` in production. If the provider is
   deliberately unset, signup and invitations fail closed with `503`.
5. **Transport security:** serve the API over HTTPS and set
   `ESTATEIQ_COOKIE_SECURE=true`; set `ESTATEIQ_COOKIE_DOMAIN` if the frontend
   and API are on sibling subdomains. Set the frontend `VITE_API_URL` to the
   public API origin and list that exact `https://` origin in CORS.
6. **Verify the deployment:** run
   `python tools/check_email.py you@example.com`, then call `/health` and
   `/api/auth/status`, perform a real signup to an external mailbox, verify the
   code, replay it (expect `409 already_verified`), and request a resend
   (expect the cooldown to reject an immediate retry). Confirm the messages in
   Brevo's delivery log.
7. **Rollback:** `alembic downgrade` removes both new tables and their data.
   It is safe only when no invitations or verification records must be kept.

---

## 7. Known limitations and follow-ups

1. **Live Brevo delivery is not tested.** The code path, configuration
   validation, STARTTLS, login, and message construction are covered by tests,
   but the repository does not contain Brevo credentials. Add your Brevo SMTP
   login/key to `.env`, run `python tools/check_email.py you@example.com`, and
   complete one real signup before calling production delivery proven.
2. **Signup account enumeration.** `email_in_use` reveals that a verified
   account exists for an address. Rate limiting reduces abuse. A future change
   could always return `202` and send a “you already have an account” email,
   but that alters the published contract and needs approval.
3. **Codes and invitations are not pruned.** Expired/consumed rows remain and
   are inert; they contain only HMAC digests. A scheduled cleanup job is a
   follow-up, not a correctness issue.
4. **One effective invitation code per email at a time.** Issuing a newer
   invitation invalidates an older unconsumed invitation code for the same
   address. The older invitation remains pending and can be re-sent from
   Settings.
5. **Self-signup workspaces use `industry="general"`.** There is no industry
   picker or onboarding yet, and the product still presents the real-estate
   demo dataset. Industry selection belongs to a later phase.
6. **Pre-existing raw-SQL accounts may be unverified.** Accounts created
   through first-run setup are verified at creation. Any account inserted
   manually without `email_verified_at` will now be blocked from login until
   verified; test fixtures were updated accordingly.
7. **Team visibility follows the permission matrix.** `members:read` is held by
   owner, admin, manager, and viewer; employees do not see the Team card.
   Inviting requires `members:manage` (owner/admin only). This matrix was
   pre-existing and was not changed.
8. **Rate limiting is per process.** Login, resend, and cooldown counters use an
   in-process sliding window. A single uvicorn worker is correct. Multiple
   workers or replicas would each keep separate counters, so use one worker or
   add a shared Redis-backed limiter before horizontal scaling.
9. **Production validation is deliberately strict.** It requires PostgreSQL,
   HTTPS CORS origins, secure cookies, an authenticated SMTP transport, and a
   resend cooldown of at least 30 seconds. SQLite can be allowed explicitly
   with `ESTATEIQ_ALLOW_SQLITE_IN_PRODUCTION=true`; anonymous SMTP can be
   allowed with `ESTATEIQ_SMTP_ALLOW_ANONYMOUS=true` for a private relay.
10. **No email change or password reset by email yet.** Password changes require
    the current password. A reset flow would reuse the code infrastructure but
    is a separate feature; it is the main remaining auth feature for a public
    consumer launch.
11. **Dev SMTP sink depends on Python 3.11.** `backend/tools/dev_mail_sink.py`
    and the signup test use `smtpd`/`asyncore`, removed in Python 3.12. Migrate
    them to `aiosmtpd` before upgrading the interpreter; production SMTP does
    not depend on them.
