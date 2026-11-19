# Brevo SMTP Setup for PONDO Auth

PONDO sends signup and invitation verification codes through Brevo SMTP. The
transport is SMTP, not the Brevo API, so no vendor SDK is required. Brevo is the
production default; a local dev mailbox remains available for offline work.

---

## 1. One-time Brevo setup

1. Create a Brevo account at <https://www.brevo.com/>.
2. Verify a **sender** address, or preferably the whole **sending domain**.
   Add the SPF and DKIM records Brevo gives you. DMARC is recommended.
3. Open **SMTP & API → SMTP** and copy:
   - the SMTP **login** (usually your Brevo account email);
   - an **SMTP key** (created on the same page).
   The SMTP key is not your Brevo account password.
4. Keep the sender on the verified domain. `no-reply@yourdomain.com` is fine;
   `no-reply@localhost` is rejected in production.

---

## 2. Environment variables

Put this in the project `.env` (never commit it):

```env
ESTATEIQ_ENVIRONMENT=production
ESTATEIQ_EMAIL_PROVIDER=brevo
ESTATEIQ_EMAIL_FROM=PONDO <no-reply@yourdomain.com>
ESTATEIQ_SMTP_USERNAME=your-brevo-login@example.com
ESTATEIQ_SMTP_PASSWORD=your-brevo-smtp-key

# Defaults; only set these if you need to override them.
# ESTATEIQ_SMTP_HOST=smtp-relay.brevo.com
# ESTATEIQ_SMTP_PORT=587
# ESTATEIQ_SMTP_USE_TLS=true
# ESTATEIQ_SMTP_USE_SSL=false
```

For port 465, use implicit TLS instead:

```env
ESTATEIQ_SMTP_PORT=465
ESTATEIQ_SMTP_USE_TLS=false
ESTATEIQ_SMTP_USE_SSL=true
```

Do not set both TLS flags to `true`. The backend rejects that.

---

## 3. Production hardening required at the same time

`ESTATEIQ_ENVIRONMENT=production` turns on fail-fast startup checks. The backend
will not start unless these are also set correctly:

```env
ESTATEIQ_DEBUG=false
ESTATEIQ_AUTH_REQUIRED=true
ESTATEIQ_JWT_SECRET=<at least 32 random characters>
ESTATEIQ_COOKIE_SECURE=true
ESTATEIQ_CORS_ORIGINS=["https://app.yourdomain.com"]
ESTATEIQ_DATABASE_URL=postgresql+psycopg://user:password@host:5432/pondo
ESTATEIQ_RESEND_COOLDOWN_SECONDS=30
```

Notes:

- Generate the JWT secret with a password manager or
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- CORS origins must be exact `https://` origins, not `*`.
- PostgreSQL is required by default. A tiny single-instance deployment can set
  `ESTATEIQ_ALLOW_SQLITE_IN_PRODUCTION=true`, but concurrent auth traffic is
  safer on PostgreSQL.
- Rate limiting and the resend cooldown are in-process. Run one uvicorn worker
  unless you add a shared Redis-backed limiter.

---

## 4. Verify delivery

From `backend`:

```powershell
.\.venv\Scripts\python.exe tools\check_email.py you@example.com
```

The tool prints:

- provider, host, port, and TLS mode;
- `configured: True/False`;
- any configuration problems, without printing the username or key.

It sends a **non-secret** test message and exits non-zero on failure. Check the
inbox and Brevo's delivery log.

Then do one real signup with an external mailbox:

1. Submit the signup form.
2. Confirm the email arrives.
3. Enter the 6-digit code.
4. Replay the same code and confirm `409 already_verified`.
5. Press Resend immediately and confirm the cooldown rejects it.

---

## 5. Common failures

| Symptom | Likely cause | Fix |
|---|---|---|
| `Email delivery is not configured` | Provider or credentials missing | Set `ESTATEIQ_EMAIL_PROVIDER=brevo`, username, and SMTP key |
| `email_delivery_failed` | Brevo rejected login or connection | Re-copy the SMTP key; confirm port/TLS mode |
| `535 Authentication failed` in backend log | Using the account password instead of the SMTP key | Create and use an SMTP key |
| Message lands in spam | Domain alignment/SPF/DKIM/DMARC missing | Finish domain authentication in Brevo |
| Startup fails with production configuration list | One or more hardening rules are unmet | Fix each listed variable |
| `SMTP must use STARTTLS...` | TLS disabled for a non-local host | Enable STARTTLS or SSL |

Backend logs contain only the provider and error class/code. They never contain
the verification code, SMTP username, or SMTP key.

---

## 6. Limits and operations

- Brevo's free plan has a daily sending limit. Check the current limit before
  launch and upgrade if signup volume is higher.
- Keep the sending domain verified if you change DNS providers.
- Rotate the SMTP key periodically; update `.env` and restart the backend.
- Never use a personal Gmail account for production authentication mail.
- The local sink at `127.0.0.1:1025` is development-only and must not run in
  production.
