# 03 — API Auth, RBAC & Tenant Scoping

**Branch:** `feat/api-auth`
**Depends on:** 01 (users, tenants, RLS), 00 (FastAPI app)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [ADR 0001 — tenant isolation](../docs/adr/0001-tenant-isolation.md)

## Goal

Authentication (JWT), role-based access control (Admin/Editor/Viewer), the tenant-context
bridge that activates RLS, and boundary input validation. This is a cross-cutting
dependency for every subsequent API branch, so it ships before the workflow CRUD.

## Spec basis

Section B — JWT auth with RBAC (Admin/Editor/Viewer); strict multi-tenant isolation; all
inputs validated/sanitized against injection and malformed payloads.

## Decisions (locked)

**Token strategy — access + refresh:**
- **Access token:** short-lived (~15 min), stateless JWT. Claims: `sub` (user_id),
  `tenant_id`, `role`, `exp`, `jti`.
- **Refresh token:** longer-lived, **opaque, stored hashed in DB** → revocable. Refresh
  endpoint issues a new access token and **rotates** the refresh token (old one invalidated).
- Logout revokes the refresh token. **Password hashing: passlib with the `argon2` scheme**
  (not bcrypt — `passlib` + `bcrypt>=4.x` throws `AttributeError: module 'bcrypt' has no
  attribute '__about__'` at runtime; argon2 sidesteps this entirely and is the stronger
  default anyway). Add `passlib[argon2]` as a dependency.

**Tenant context → RLS bridge (contract with branch 01):**
- `tenant_id` is read **only from the verified access token**, never from body/params/query.
- Every authenticated request uses **`tenant_scoped_session(tenant_id)`** from `app/db.py`
  (built in branch 01/02 — `set_config('app.tenant_id', ..., true)` under the hood, *not*
  raw `SET LOCAL`, which doesn't accept bind parameters). Don't reintroduce raw `SET LOCAL`.
- Result: even a query that forgets an app-layer `WHERE tenant_id=` cannot cross tenants.

**The login/refresh RLS bootstrapping problem (same pattern as branches 01's worker-RLS
collision, third instance) — resolve before coding:**
- Credential lookup (`SELECT ... FROM users WHERE ...`) happens **before** any tenant is
  known. If it ran as `flowforge_app` with no `app.tenant_id` set, RLS fails closed (branch
  01's whole point) → **zero rows → every login fails, silently.** Login and refresh
  therefore run their credential/token lookups on the **admin connection**
  (`AdminSessionLocal`), exactly like the worker's claim step. Every *other* authenticated
  endpoint uses `tenant_scoped_session` once the token's `tenant_id` is verified.
- **Hidden constraint:** `users.email` is unique `(tenant_id, email)`, not globally unique —
  `WHERE email = ?` alone can match rows across multiple tenants. **Decision: login takes a
  tenant slug + email + password** (not email alone), preserving the shipped constraint
  rather than reworking it into a global-uniqueness migration. `POST /auth/login` body:
  `{ tenant_slug, email, password }`.
- Verify before coding: `test_rls.py`'s existing fail-closed test already proves the
  mechanism (`flowforge_app` with no tenant set sees zero `users` rows) — that's the exact
  proof that login *must* be privileged.

**`refresh_tokens` — new table, this branch's migration (0004):**
- `id, user_id, token_hash, expires_at, revoked_at (nullable), created_at`. **Not
  RLS-scoped** — its lookup key (`token_hash`) is itself a secret/capability, not a
  tenant-scoped resource; scope it by `token_hash` on the **admin connection**, then derive
  `tenant_id`/`user_id` from the row once found (same rationale as the login lookup).

**RBAC:**
- Role → permission matrix. Viewer = read-only; Editor = read/write workflows + trigger
  runs; Admin = all + user management.
- Enforced by a route dependency (`require(Permission.X)`) **server-side** — never UI-only.

## Scope — build / stub / cut

**Build now:**
- `POST /auth/login` (email+password → access+refresh), `POST /auth/refresh`,
  `POST /auth/logout`.
- JWT verification dependency; tenant-context dependency (`SET LOCAL`); RBAC dependency.
- pydantic request models on every endpoint; reject malformed/oversized payloads.
- A `/auth/me` returning the current principal (user, tenant, role).

**Stub with comment:**
- Password reset / email verification — `# TODO: out of MVP scope`.
- Token blacklist for *access* tokens — rely on short expiry; `# TODO: jti denylist if
  instant access-revocation is needed`.

**Cut / out-of-scope (state in PR):**
- SSO / OAuth providers, MFA, per-resource ACLs (role-based only for MVP).

## The 3 nastiest edge cases for *this* slice

1. **Tenant spoofing** — a valid user of tenant A puts `tenant_id: B` in a request body and
   tries to read B's data. Test that tenant comes from the token and RLS blocks the cross
   read regardless of body content.
2. **Expired / tampered / replayed token** — expired access token is rejected; a token with
   a modified `role` or `tenant_id` claim fails signature verification. Test each.
3. **Privilege escalation** — a Viewer calls a write/trigger endpoint. Server-side RBAC must
   403 even though the UI never showed the button. Test the API directly, not via UI.

## Tests required

- Integration: login/refresh/logout happy path + refresh rotation (old refresh rejected).
- Integration: the three edge cases above (tenant spoof, bad token, privilege escalation).
- Validation: malformed/oversized payloads rejected with 422, not 500.

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Security** (authz server-side, tenant
from token only, RLS active, input validated). **Contracts:** the tenant-context dependency
is the mechanism every later query relies on — pin its behavior here.

## Definition of done

- Access+refresh flow works with rotation + revocation.
- RLS activates from the token claim; tenant-spoof test proves isolation.
- RBAC blocks privilege escalation at the API layer; all three edge-case tests pass.

---

### Prompt engineering notes (section G evidence)

- **The isolation invariant is stated as an attack + a falsifying test** ("user of A sends
  tenant_id B, prove RLS blocks it") — modeling the threat, not just the feature.
- **"Tenant from token only" is called out explicitly** because reading it from the request
  is the single most common multi-tenant bug and a model will do it unless forbidden.
- **RBAC is framed as "test the API, not the UI"** to enforce the spec's server-side rule
  and prevent the model from conflating UI gating with authorization.
