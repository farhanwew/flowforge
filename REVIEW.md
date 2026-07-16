# Code Review

> The spec (section F) references a flawed code snippet "provided separately." No such
> snippet was ever received alongside the brief. Rather than fabricate an unrelated
> example, this review is written against **real code from this repository** — two
> genuine issues surfaced during self-review of PR #1 (`feat/walking-skeleton`) — reviewed
> with the same rigor and format as if it were a teammate's PR.

**Files under review:** `backend/app/main.py`, `backend/app/config.py`
**Summary verdict:** _Comment_ — no blockers for a local-only walking skeleton, but both
findings must be resolved before the API is exposed beyond `localhost`.

---

## 🟠 High (should fix before the API is reachable outside localhost)

> ✅ **Resolved** in `feat/api-auth` — `allow_origins` now reads from
> `CORS_ALLOW_ORIGINS` (comma-separated env var, default `http://localhost:5173`) via
> `settings.cors_origins_list`. Verified live: an `OPTIONS` preflight from
> `http://evil.example` gets no `Access-Control-Allow-Origin` header back; one from
> `http://localhost:5173` does.

**1. CORS allows any origin (`backend/app/main.py`)**
```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
```
- **Problem:** `allow_origins=["*"]` accepts cross-origin requests from any website, not
  just the FlowForge dashboard.
- **Impact:** Once auth lands (JWT in cookies or even in JS-readable storage), a
  malicious site could script requests against this API from a victim's browser. Low risk
  *today* only because there's nothing to steal yet (no auth, no tenant data) — this is a
  ticking clock, not a non-issue.
- **Fix:** Restrict `allow_origins` to the known frontend origin(s), sourced from an env
  var (`ALLOWED_ORIGINS`) rather than hardcoded, so it can differ per environment. Already
  flagged in-code with `# TODO(03)`; tracked to land alongside the auth branch — but "flagged"
  isn't "fixed," and this must not ship to any shared environment as-is.

---

## 🟡 Medium (correct now, but a latent trap)

> ✅ **Resolved** in commit `6c1e716` — `database_url` is now a required field with no
> default; a missing `DATABASE_URL` fails loudly at startup instead of silently falling
> back.

**2. Hardcoded default credentials in config (`backend/app/config.py`)**
```python
database_url: str = (
    "postgresql+asyncpg://flowforge:flowforge@localhost:5432/flowforge"
)
```
- **Problem:** The `Settings` field has a literal connection string — including a
  username/password — baked in as a fallback default.
- **Impact:** Currently harmless: `docker-compose.yml` and CI both set `DATABASE_URL`
  explicitly, so this default is never actually exercised. But it's a **latent trap**: if
  someone runs the API without setting `DATABASE_URL` (e.g. a misconfigured deploy, a
  forgotten env var in a new environment), it will **silently connect to the wrong
  database** instead of failing loudly — the worst failure mode, because it looks like it
  works. And it normalizes checking credentials into source control, which is a habit
  that bites eventually.
- **Fix:** Drop the default entirely — make `database_url: str` a required field with no
  fallback. A missing env var should crash on startup with a clear error, not degrade
  silently.

---

## 🔵 Nitpicks

- The CORS `TODO(03)` comment is good practice — it names *which* branch will resolve it.
  Worth doing the same for the config.py issue once it's tracked.
- `main.py`'s health check swallows all exceptions with a bare `except Exception` — fine
  for a one-off health probe, but worth a `# noqa` justification comment if a linter ever
  flags it more strictly (already has one).

---

## What's good

- Both issues were caught via **self-review before this write-up**, not after — the CORS
  one was flagged in-code the moment it was written, not left silent.
- The DB URL issue is genuinely low-severity *in practice* right now precisely because the
  codebase already follows 12-factor config (env vars override the default in every real
  path) — the fix is a tightening, not a rescue.
- Test coverage for the one endpoint that exists (`test_health_ok`) actually asserts on
  `db: "ok"`, not just HTTP 200 — it would fail if DB connectivity silently broke.

---

## Closing note

Neither finding blocks merging PR #1 as a local-only walking skeleton — both are already
tracked as explicit follow-ups (project task list, and the in-code `TODO(03)`). They *do*
block deploying this API anywhere beyond `localhost` in its current form. Recommend
resolving #1 in the `feat/api-auth` branch and #2 opportunistically before then — it's a
one-line fix.
