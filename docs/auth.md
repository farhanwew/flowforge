# Authentication & Authorization

JWT access + opaque refresh tokens, RBAC enforced server-side, and the
tenant-context bridge that activates RLS. See
[`Prompts/03-api-auth.md`](../Prompts/03-api-auth.md) for the full design
rationale and the edge cases this was built against.

## Why login/refresh use the admin connection, not `tenant_scoped_session`

Every other authenticated endpoint in the app goes through
`tenant_scoped_session(tenant_id)` — but at login time no `tenant_id` is
known yet, and at refresh time it isn't known until the opaque token is
resolved to a row. A `flowforge_app` connection with no `app.tenant_id` set
fails RLS *closed* (branch 01's whole point): it would see zero `users`
rows, and every login would silently fail. So credential/token lookups run
on the **admin connection** — exactly the same shape as the worker's
claim step in [`docs/engine.md`](./engine.md) — and only *after* a
`tenant_id` is established does the request drop into the normal
RLS-scoped path.

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI (/auth/*)
    participant DB as Postgres

    rect rgb(255, 245, 230)
    note over API,DB: admin connection — tenant not yet known
    Client->>API: POST /auth/login {tenant_slug, email, password}
    API->>DB: SELECT tenants WHERE slug=?
    API->>DB: SELECT users WHERE tenant_id=? AND email=?
    API->>API: verify_password(argon2)
    API->>DB: INSERT refresh_tokens (hashed)
    end
    API-->>Client: {access_token (JWT, ~15min), refresh_token (opaque)}

    rect rgb(230, 245, 255)
    note over API,DB: tenant_scoped_session — tenant verified from JWT claim
    Client->>API: GET /auth/me  (Authorization: Bearer <access>)
    API->>API: decode_access_token() — verify signature + exp
    API->>DB: SELECT set_config('app.tenant_id', <claim>, true)
    API->>DB: SELECT users WHERE id=? (RLS-scoped)
    end
    API-->>Client: {user_id, tenant_id, email, role}

    rect rgb(255, 245, 230)
    note over API,DB: refresh — admin connection again, token not yet resolved
    Client->>API: POST /auth/refresh {refresh_token}
    API->>DB: SELECT refresh_tokens WHERE token_hash=sha256(refresh_token)
    API->>DB: UPDATE refresh_tokens SET revoked_at=now() (rotation: single-use)
    API->>DB: INSERT refresh_tokens (new, hashed)
    end
    API-->>Client: {access_token (new), refresh_token (new)}
```

## RBAC

Enforced by a route dependency (`require(Permission.X)`), never by the UI.
`Permission` and the `Role → {Permission}` matrix live in
[`app/auth/permissions.py`](../backend/app/auth/permissions.py).

| Role   | workflow:read | workflow:write | run:trigger | user:manage |
|--------|:---:|:---:|:---:|:---:|
| Viewer | ✅ | | | |
| Editor | ✅ | ✅ | ✅ | |
| Admin  | ✅ | ✅ | ✅ | ✅ |

`user:manage` was defined and granted from the start, but had no route checking for it until
[`Prompts/08-workflow-completeness.md`](../Prompts/08-workflow-completeness.md) (item 13):
`POST /users` and `GET /users` (`backend/app/auth/user_router.py`), both gated by
`require(Permission.USER_MANAGE)` and tenant-scoped like everything else. An Admin sets the
new user's password directly at creation time — there's no email/SMTP infrastructure in this
take-home to support an invite-link flow, so this follows the same direct-assignment pattern
`app/seed.py` already uses. Frontend: an admin-only `/users` page (nav entry gated on
`role === "admin"`, same pattern as other role-gated UI) listing tenant users with a create
form.

## The 3 edge cases this was built against

1. **Tenant spoofing** — `tenant_id` is read only from the verified JWT
   claim, never from body/params/query. There is no `tenant_id` field on any
   request body for this exact reason.
2. **Expired / tampered / replayed token** — signature + expiry verified on
   every request (`decode_access_token`); refresh tokens are rotated and the
   old one revoked in the same transaction that validates it, so a replayed
   refresh token can never succeed even under a race — this holds server-side
   and is correct. It surfaced a client-side race, not a server one (see
   below): a legitimate client can end up sending its *own already-rotated*
   token, indistinguishable server-side from a real replay, and get logged
   out for something that wasn't an attack.
3. **Privilege escalation** — `require(Permission.X)` 403s server-side
   regardless of what the UI shows or hides.

## The refresh-token race that caused a false "auto-logout" on rapid reload

Found in branch 08 ([`Prompts/08-workflow-completeness.md`](../Prompts/08-workflow-completeness.md),
item 12). Two page loads within the same short window (e.g. a hot-reload dev cycle, or a user
double-navigating) each fire a silent `refresh()` on mount, reading the *same* refresh token
from `localStorage`. If load A's request completes server-side (token rotated: old one revoked,
new pair issued) but the browser tears down before A's `fetch` resolves (navigation aborted it
client-side), load B still holds the old, now-revoked token and sends it too. The server
correctly rejects it — single-use rotation working exactly as designed — but `AuthProvider`'s
catch handler treats any refresh failure as "session is gone," wipes `localStorage`, and logs
the user out, even though a valid session (A's new pair) exists just fine server-side.

This is a client-side coordination problem, not a server-side security gap — nothing wrong with
`refresh_tokens` rotation semantics. Fixed with a module-level in-flight guard in
`web/src/lib/auth-context.tsx`:

```ts
let _refreshInFlight: Promise<string | null> | null = null;

const refresh = useCallback(async (): Promise<string | null> => {
  if (_refreshInFlight) return _refreshInFlight;
  // ... issue the request, store it in _refreshInFlight, await it, clear it in `finally`
}, [applyToken]);
```

A second `refresh()` call while one is already in flight awaits the *same* promise instead of
firing a second request with a token that's about to be (or already has been) rotated out from
under it. Only one `/auth/refresh` call ever goes out per token, so the server never has a
legitimate replay to reject in the first place.

An earlier design considered fixing this server-side — a `replaced_by_id` chain on
`refresh_tokens` with a grace window that tolerates a request against an already-rotated (but
recently-so) token — but that solves a problem the client-side fix already removes, at the cost
of weakening the single-use invariant for every client, not just the racing one. Not built.
