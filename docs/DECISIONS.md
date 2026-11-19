# EstateIQ — Architecture Decision Records (ADRs)

## ADR-001: Hexagonal Domain-Driven Layering
- **Status:** Accepted
- **Context:** EstateIQ aims to be a multi-business, multi-vertical AI operating layer, starting with Indian Real Estate. Business rules must not be coupled to the web framework, AI models, or UI components.
- **Decision:** Split codebase into `core/`, `domains/real_estate/`, `agents/`, `ai/`, `application/`, `integrations/`, and `api/`. Any future vertical (e.g., auto dealership, hospitality) plugs in under `domains/<domain_name>` implementing standardized entity contracts.

## ADR-002: Multi-Tenancy from Day Zero
- **Status:** Accepted
- **Context:** Enterprise brokerages and developers require strict data and model isolation.
- **Decision:** All entities, requests, audit logs, and agent contexts are scoped by `TenantId`. In V0, a demo tenant is injected via `TenantMiddleware`. In V2/V3, this middleware resolves authenticated JWT claims into PostgreSQL Row-Level Security (RLS) policies.

## ADR-003: AI Provider Decoupling & Grounded Tool Execution
- **Status:** Accepted
- **Context:** LLMs hallucinate numbers, prices, and inventory availability when relying on parametric memory. In real estate, misstating prices or RERA statuses causes commercial and regulatory violations.
- **Decision:** All pricing, area measurements, EMI calculations, and availability checks are retrieved through deterministic calculators and read-only tools. The AI provider is abstracted behind an `AIProvider` protocol, allowing seamless switching from deterministic mock NLU to Gemini/Claude/OpenAI or local models.

## ADR-004: Action Risk Tiers and Human-in-the-Loop Governance
- **Status:** Accepted
- **Context:** Autonomous actions like discounts, unit reservations, and payment links carry immediate financial risk.
- **Decision:** Implement risk classification (T0 Read-Only, T1 Low-Risk Write, T2 Commercial Content, T3 Financial Commitment, T4 Destructive). All T3/T4 actions require human manager approval.

## ADR-005: India-First Domain Modeling
- **Status:** Accepted
- **Context:** Indian real estate terminology and transaction habits are distinct from Western markets.
- **Decision:** Support INR Lakhs/Crores natively, code-mixed Hinglish in natural conversations, RERA registration tracking, and Maharashtra stamp duty / registration rules.

## ADR-006: Scrypt Password Hashing Instead of Argon2id
- **Status:** Accepted (substitution)
- **Context:** Argon2id was approved, but this development host's Application Control policy blocks the native `_argon2_cffi_bindings` DLL, so the backend cannot import argon2 here. Password storage must still use a memory-hard, off-the-shelf KDF.
- **Decision:** Use Python's stdlib `hashlib.scrypt` with OWASP parameters (N=2^15, r=8, p=1, 32 MiB, 16-byte salt). The stored hash string carries its parameters (`scrypt$N$r$p$salt$hash`) so a future Argon2id migration can rehash on successful login. Argon2id remains the target once the deployment environment permits its native dependency.

## ADR-007: Session Model — Short Access JWT + Rotating Refresh Cookie
- **Status:** Accepted
- **Context:** A single-page app needs a session that survives reloads without putting long-lived credentials in JavaScript, and revocation must be possible after logout or password change.
- **Decision:** Issue a 15-minute HS256 access JWT held only in memory, plus an opaque 30-day refresh token in an httpOnly `SameSite=Lax` cookie scoped to `/api/auth`. Refresh tokens are stored as SHA-256 hashes and rotated on every use; replay of a rotated token revokes the whole family. A readable `pondo_csrf` cookie (path `/`) plus `X-CSRF-Token` header protects refresh/logout. Logout and password change revoke refresh sessions server-side; access tokens expire naturally within 15 minutes.

## ADR-008: Authentication Feature Flag Preserves Demo Mode
- **Status:** Accepted
- **Context:** The existing demo and its seeded content must keep working for local exploration, while real deployments need enforced auth. Removing demo mode outright would break the current walkthrough.
- **Decision:** Gate the whole auth/tenant-resolution path behind `ESTATEIQ_AUTH_REQUIRED`. When false, the original demo tenant/user context is used and the UI shows demo identity fallbacks. When true, the server refuses to start without `ESTATEIQ_JWT_SECRET`, requires a Bearer token for business routes, ignores client tenant headers, and the UI shows login/setup gates. The flag is configuration, never a per-request client choice.

## ADR-009: Agent Lifecycle with Immutable Publish Snapshots
- **Status:** Accepted
- **Context:** Users need to iterate on an agent safely, but a running agent's behaviour must be reproducible and auditable. Editing an active agent in place would silently change what customers experience and destroy the ability to explain past behaviour.
- **Decision:** Agents use a three-state lifecycle `draft → active → paused`. Every create, duplicate, or edit leaves the agent in `draft` (duplicates are always fresh `draft`/`version 0`). Publishing re-validates server-side, writes an immutable `agent_versions` row containing the full configuration snapshot, sets the status to `active`, and increments `version`. Active agents cannot be edited or deleted; they must be paused first. Republishing a paused agent creates the next version rather than mutating history. Names are unique per workspace (case-insensitive).
- **Consequences:** Agents are workspace-scoped and fully versioned; there is no way to "lost-update" a live configuration. The cost is an extra pause step before any edit, which the UI surfaces explicitly. Runtime execution of published agents is a later phase; publish currently records configuration and version history only.

## ADR-010: Catalogue-Driven, Honest Capability Availability
- **Status:** Accepted
- **Context:** The product must never ship fake integrations or imply an agent can do something the backend cannot execute. Connectors (WhatsApp, Gmail, voice) and the approvals engine do not exist yet.
- **Decision:** Capabilities, channels, and autonomy levels are served by a runtime catalogue (`agent_builder/catalog.py`) with explicit `available` and `requires_connector` fields. The builder UI renders only what the catalogue returns and disables unavailable entries with the reason. A draft may store an unavailable capability so work is not lost, but publish validation rejects it with a machine-readable issue naming the missing connector. The test preview runs the real rules engine, labels its output `source: "rules"`, and states that no LLM is configured instead of fabricating a reply.
- **Consequences:** Availability changes are a one-line catalogue edit, and the UI cannot drift from backend reality. Marketing/UX cannot enable a connector by toggling a frontend flag. Unavailable features stay visible-but-disabled, which is deliberate product honesty.

## ADR-011: Connector Catalogue Honesty — No Connections Before Adapters
- **Status:** Accepted
- **Context:** Phase 4 introduces the connector surface (catalogue, statuses, setup details). No provider adapter can authenticate yet. Showing a “connected” state, accepting credentials, or persisting a connection row would fabricate a capability the backend cannot honour and would create a credential-handling risk with no secure storage in place.
- **Decision:** Phase 4 ships a read-only catalogue. Manifests describe provider metadata, required configuration *names*, scopes, capabilities, setup steps, and documentation links. Status is derived from the `REGISTERED_ADAPTERS` set, which is empty; every provider reports `available: false`, `connected: false`, `status: "not_available"`, and an explicit “Not built yet” reason. There is no connector table, no connect/configure/disconnect route, no token storage, and no simulated success flag. `connected` can only become true after a real adapter verifies credentials. Phase 5 adds those adapters together with encrypted token storage, OAuth state handling, webhook verification, and connection records; registering an adapter flips its catalogue entry to available but still not connected until authorisation succeeds.
- **Consequences:** PONDO never displays a fake integration or requests credentials it cannot protect. Availability is a one-line backend change rather than a frontend toggle, and connector-dependent agent capabilities remain blocked until their adapter exists. The cost is that the Connectors page is informational in Phase 4, which is the honest state of the product.

## ADR-012: Signup with Email Codes, Invitation Joining, and Brevo SMTP Delivery
- **Status:** Accepted
- **Context:** The portal previously offered only Sign in, with a one-time first-run setup. Users need to create their own workspace, and teams need to add members safely. Email addresses must be authorised before an account can sign in. The project has no provider credentials committed to the repository and must not fake delivery.
- **Decision:** Ship a tabbed Sign in / Sign up portal with two ways to join. (1) Public self-service signup creates a workspace, an unverified user, and a `pending` owner membership; no session is issued until a 6-digit code sent to the address is verified. (2) Owners/admins invite an address from Settings; the invitation code creates a verified account (or attaches the membership to an existing verified account without changing its password). Codes are generated with `secrets`, stored only as HMAC-SHA256 digests, single-use, 10-minute TTL, limited to 5 attempts, and are never returned by the API or logged. Delivery uses Brevo SMTP by default (`ESTATEIQ_EMAIL_PROVIDER=brevo`, `smtp-relay.brevo.com:587`, STARTTLS, Brevo login + SMTP key) and also supports any generic `smtp` relay, with no vendor SDK. Local development uses a real SMTP sink (`backend/tools/dev_mail_sink.py`, `127.0.0.1:1025`) that writes messages to the gitignored `backend/dev_mail/`; production must use Brevo or another authenticated provider. When SMTP is absent or invalid, signup and invitation endpoints return `503 email_not_configured` and create no rows; login and team viewing keep working. `ESTATEIQ_ENVIRONMENT=production` enables fail-fast checks for a strong JWT secret, secure cookies, HTTPS CORS, PostgreSQL, an authenticated TLS transport, a verified sender domain, and a server-side resend cooldown. Resend is also rate-limited per IP and address, and the cooldown key is recorded for unknown addresses so it cannot be used for enumeration. Login only reveals `email_not_verified` after the password is verified. Verification is serialised in-process and finished with atomic conditional updates, so two concurrent submissions cannot both consume the same code or issue two sessions.
- **Consequences:** Accounts cannot be activated without control of the email address, and no session exists before verification. The product states exactly what it can do: “email not configured” is an explicit error, not a simulated success. Local delivery works without credentials. Brevo transport code, STARTTLS, login, and configuration validation are tested, but live Brevo delivery remains unproven until a real SMTP login/key is configured and a message reaches an external inbox. Signup returns `email_in_use` for verified addresses, a deliberate enumeration trade-off bounded by rate limits. Expired verification/invitation rows are inert and await a cleanup job. Multiple pending invitations for one address share one effective code: the newest issue invalidates older unconsumed codes. Rate limiting and the resend cooldown are per process; horizontal scaling needs a shared Redis-backed limiter or a single worker. Password reset and email change by email are not included yet.
