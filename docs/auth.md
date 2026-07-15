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

## The 3 edge cases this was built against

1. **Tenant spoofing** — `tenant_id` is read only from the verified JWT
   claim, never from body/params/query. There is no `tenant_id` field on any
   request body for this exact reason.
2. **Expired / tampered / replayed token** — signature + expiry verified on
   every request (`decode_access_token`); refresh tokens are rotated and the
   old one revoked in the same transaction that validates it, so a replayed
   refresh token can never succeed even under a race.
3. **Privilege escalation** — `require(Permission.X)` 403s server-side
   regardless of what the UI shows or hides.
