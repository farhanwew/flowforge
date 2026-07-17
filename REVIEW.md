# Code Review

> The spec (section F) references a flawed code snippet "provided separately." No such
> snippet was ever received alongside the brief. Rather than fabricate an unrelated
> example, this review is written against **real code from this repository** — genuine
> issues surfaced during self-review across several PRs — reviewed with the same rigor and
> format as if it were a teammate's PR.

**Files under review:** `backend/app/main.py`, `backend/app/config.py`,
`web/src/components/StepConfigSheet.tsx`
**Summary verdict:** _Comment_ — no blockers for a local-only walking skeleton, but the
`main.py`/`config.py` findings had to be resolved before the API is exposed beyond
`localhost`, and the `StepConfigSheet.tsx` finding was a real, user-visible correctness bug.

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

## 🟠 High — frontend correctness (found in `feat/trigger-ux-conditional-builder`)

> ✅ **Resolved** in the same branch this was found in — see the diff on
> `web/src/components/StepConfigSheet.tsx`.

**3. Sub-form state locks in a stale value one render before its sync effect runs
(`web/src/components/StepConfigSheet.tsx`)**
```tsx
const [draft, setDraft] = useState<Record<string, unknown>>({});
useEffect(() => {
  setDraft(step?.config ?? {});
}, [step]);
// ...
{step.type === "http" && <HttpForm key={step.id} config={draft} onChange={setDraft} />}

// inside HttpForm:
const [url, setUrl] = useState(String(config.url ?? ""));
```
- **Problem:** `draft` is kept in sync with the `step` prop via `useEffect` — which runs
  **after** the render commits, not during it. `HttpForm` (and the other per-type
  sub-forms) are keyed on `step.id`, so switching to a different step mounts a fresh
  instance **in the same render** where `step` first changed — before the effect has had a
  chance to update `draft`. `useState`'s initializer only runs once, at mount, so it reads
  the *previous* step's stale `draft` (often `{}`), and never re-reads it once the effect
  fires a moment later and updates the now-ignored `draft`.
- **Impact:** User-visible and reported: opening an existing HTTP step to edit it showed
  an **empty URL field** instead of the saved value. Easy to miss on cursory review because
  the fix-shaped code (`useEffect` + `key={step.id}`) is all present and looks correct —
  the bug is specifically about the *order* those two mechanisms run in relative to each
  other, not whether they exist. (The `Method` field showing `"GET"` masked this during a
  first look: `"GET"` is *also* the empty-config fallback default, so it happened to look
  right by coincidence while `url`'s empty-string fallback made the bug visible.)
- **Fix:** Replace the `useEffect`-based sync with React's "adjust state during render"
  pattern — compare `step` against a `useRef` and call `setDraft` synchronously in the
  render body when it changed. React discards that render and immediately re-renders with
  the corrected value before anything paints, so sub-forms mount with real data on the
  first render, not one render behind.
- **Lesson for review going forward:** when a child component's `useState` initializer
  depends on a parent's `useEffect`-synced state, check *simultaneity*, not just presence —
  "does the sync exist" is the wrong question; "can the child ever mount before the sync
  effect has run at least once for this value" is the right one.

---

## 🔵 Nitpicks

- The CORS `TODO(03)` comment is good practice — it names *which* branch will resolve it.
  Worth doing the same for the config.py issue once it's tracked.
- `main.py`'s health check swallows all exceptions with a bare `except Exception` — fine
  for a one-off health probe, but worth a `# noqa` justification comment if a linter ever
  flags it more strictly (already has one).

---

## What's good

- Findings 1 and 2 were caught via **self-review before this write-up**, not after — the
  CORS one was flagged in-code the moment it was written, not left silent.
- The DB URL issue is genuinely low-severity *in practice* right now precisely because the
  codebase already follows 12-factor config (env vars override the default in every real
  path) — the fix is a tightening, not a rescue.
- Test coverage for the one endpoint that exists (`test_health_ok`) actually asserts on
  `db: "ok"`, not just HTTP 200 — it would fail if DB connectivity silently broke.
- Finding 3 is the honest counter-case: two rounds of *static* code review missed it
  entirely — the fix-shaped code was present and looked correct on paper. It only surfaced
  from an actual screenshot of the running app showing the wrong behavior. Worth keeping in
  mind for this whole document's own credibility: static review catches a real class of
  bugs, but "I read the code and the safeguard is there" is not the same claim as "I watched
  it work," and this repo's own history is evidence of the gap between the two.

---

## Closing note

Findings 1 and 2 didn't block merging PR #1 as a local-only walking skeleton — both were
already tracked as explicit follow-ups (project task list, and the in-code `TODO(03)`) and
have since been resolved as noted above. They *would* have blocked deploying this API
anywhere beyond `localhost` if left unresolved. Finding 3 was resolved in the same commit
it was found in, since it was a live user-facing bug, not a latent risk with time to plan
around.
