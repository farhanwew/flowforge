# 20 — Refresh Token as HttpOnly Cookie

**Branch:** `feat/httponly-refresh-cookie` (off `feat/tenant-activity-sse`)
**Depends on:** 03 (auth) — replaces its localStorage refresh-token storage decision
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)

## What

Moves the refresh token from `localStorage` (JS-managed) to an HttpOnly+Secure+SameSite=Strict
cookie (browser-managed via `Set-Cookie`). Access token is unchanged — stays in-memory only,
sent as `Authorization: Bearer`.

## Why

A real bug, traced live this session: rapid repeated hard-refreshes of the browser force-logged
the user out. The refresh token is single-use and rotates; the backend revokes the presented
token and commits that *before* the response (carrying the new one) is sent. If the browser tab
reloads again before `localStorage.setItem(new_token)` runs, the new token is lost — the JS
context that would have persisted it is destroyed mid-flight. The next load reads back the
now-revoked old token and gets rejected. A `_REFRESH_GRACE_PERIOD` (10s tolerance) helps but
doesn't fully close it — sufficiently persistent rapid reloading can outlast any fixed window,
because the actual failure is "the write never executes," not "the window is too short."

An HttpOnly cookie is structurally immune: `Set-Cookie` is persisted by the browser as part of
processing the HTTP response itself, with no JS callback needing to fire.

## Decisions (locked)

1. **Access token stays in memory, not a cookie.** Only the refresh token moves.
2. **Cookie**: `refresh_token`, `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api/auth`
   (scopes it to only the endpoints that need it, not every API request).
3. **`secure` flag is configurable** (`settings.cookie_secure`, default `True`) rather than
   hardcoded — the dev docker stack is plain HTTP and relies on browsers' `localhost`-only
   exception for `Secure` cookies; not guaranteed for every deployment target.
4. **Response bodies drop `refresh_token` entirely** (login/register/refresh) — it only ever
   travels via `Set-Cookie` now. `/auth/refresh` and `/auth/logout` stop taking a request body;
   they read `request.cookies["refresh_token"]` instead.
5. **`_REFRESH_GRACE_PERIOD` stays** as a secondary safety net for the (now much narrower)
   remaining race window — no longer the primary defense, but cheap to keep.

## Implementation

### Backend

| File | What |
|------|------|
| `app/config.py` | `cookie_secure: bool = True` |
| `app/auth/router.py` | `login`/`register`/`refresh` gain `response: Response`, call `response.set_cookie(...)`; `refresh`/`logout` swap `body: RefreshRequest` for reading `Request.cookies`; `logout` also `response.delete_cookie(...)` |
| `app/auth/schemas.py` | Slim `AccessTokenOut` (`{access_token, token_type}`) response model for login/register/refresh |

### Frontend

| File | What |
|------|------|
| `web/src/api/client.ts` | `credentials: "include"` on the shared client |
| `web/src/lib/auth-context.tsx` | Remove all `localStorage`/`REFRESH_TOKEN_KEY` code; raw `fetch` calls (`postJson`, the bootstrap refresh) get `credentials: "include"` |

## Tests required

- [ ] Backend: existing `test_auth_integration.py` refresh/logout tests updated to read/send
      the cookie via `httpx`'s cookie jar instead of JSON body fields
- [ ] Frontend: `npm run typecheck` / `test` / `build`

## Verification

- [ ] Login response has no `refresh_token` in the JSON body but a `Set-Cookie` header with
      `HttpOnly; Secure; SameSite=Strict; Path=/api/auth`
- [ ] `document.cookie` in browser devtools console does NOT show `refresh_token` (HttpOnly
      actually keeps it out of JS reach)
- [ ] Rapid repeated hard-refresh no longer force-logs-out
- [ ] Logout actually clears the cookie (DevTools > Application > Cookies)
