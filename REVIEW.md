# Code Review

> The spec (section F) references a flawed code snippet "provided separately." No such
> snippet was ever received alongside the brief. Rather than fabricate an unrelated
> example, this review is written against **real code from this repository** — genuine
> issues surfaced during self-review across several PRs — reviewed with the same rigor and
> format as if it were a teammate's PR.

**Files under review:** `backend/app/main.py`, `backend/app/config.py`,
`web/src/components/StepConfigSheet.tsx`, plus a full-codebase pass (auth/RLS, workflow
CRUD/triggers, DAG engine/worker, frontend state) on branch `review/full-codebase-audit`.
**Summary verdict:** _Request changes_ — findings 1-3 are resolved. Findings 4-19 (the
full-codebase pass) were newly logged; 8 and 9 have since been resolved (verified against
current code, not just re-asserted), the rest remain open, ranked by severity; 6 and 7 are
the ones I'd block a real PR on — 7 in particular defeats the step-level timeout guarantee
required by spec section A and is the top item to fix next.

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

## 🟠 High — full-codebase pass (`review/full-codebase-audit`, unresolved)

**4. Concurrent DAG-changing writes can 500 instead of 409** (`backend/app/workflows/router.py`,
`_next_version_number` + `patch_workflow`/`rollback_workflow`)
Two concurrent `PATCH`/`rollback` calls on the same workflow can both read the same
`max(version_number)` before either commits, so both `INSERT` the same next version number.
`workflow_versions` has a unique constraint on `(workflow_id, version_number)`, so the second
`INSERT` raises `IntegrityError` — uncaught (only `StaleDataError` is handled) — and the
client gets a bare 500 instead of the documented 409.
**Fix:** catch `IntegrityError` on this insert too (or allocate the version number inside the
same `SELECT ... FOR UPDATE`-guarded transaction as the `lock_version` check).

**5. One failing schedule fire crashes the entire worker** (`backend/app/worker/scheduler.py`,
`backend/app/worker/main.py` `_scheduler_loop`)
`last_fired_at` is committed for every due schedule before any of them are enqueued. The
per-schedule enqueue loop only catches `WorkflowNotTriggerableError` — any other exception
propagates out of `_scheduler_loop`, which has no try/except and runs inside the same
`asyncio.TaskGroup` as `_poll_loop`/`_sweep_loop`. One bad schedule takes down run execution
and stale-run sweeping for every tenant, and every schedule already marked "fired" earlier in
that tick loses that window permanently (next tick's baseline is the new `last_fired_at`).
**Fix:** wrap each `enqueue_run` call in its own try/except logging-and-continuing, and wrap
`_scheduler_loop`'s body so a tick-level failure can't cancel the sibling loops.

---

## 🟡 Medium — full-codebase pass (8 and 9 resolved, rest open)

**6. React Query invalidation never matches parametrized list queries**
(`web/src/lib/query-keys.ts`, `useWorkflows.ts`, `useRuns.ts`, `useTriggerSetup.ts`)
`queryKeys.workflows()`/`.runs()`/`.upcomingSchedules()` default `params` to `undefined`, but
every real caller passes a concrete object (`useWorkflows({limit:50})` → cached key
`["workflows", {limit:50}]`). `invalidateQueries({queryKey: ["workflows", undefined]})`
structurally can't partial-match a populated object at that position — it's a silent no-op,
not a typo. Concretely: creating/deleting a workflow doesn't refresh `WorkflowListPage`;
triggering a run doesn't refresh `HealthPanelPage`'s recent-runs table; toggling a schedule
doesn't refresh its upcoming-schedules list. Masked in most places by `staleTime: 0` +
refetch-on-remount, but visible on pages that stay mounted (e.g. "Run now" on the health
panel doesn't update the table in place).
**Fix:** query-key factories should omit the trailing element entirely when no params are
given, or invalidation should pass `{ queryKey: ["workflows"], exact: false }`.

**7. Sync expression eval can stall the worker event loop and defeats its own step timeout**
(`backend/app/engine/steps.py` `run_conditional`/`run_script`, `backend/app/engine/executor.py`)
`evaluate_expression()` runs synchronously with no `await` inside; `asyncio.wait_for`'s
per-step timeout can only be delivered at an `await` point, so a CPU-heavy expression (e.g. a
large nested comprehension `simpleeval` still permits) can't actually be cancelled by its own
`timeout_ms`, and blocks every other concurrently-running step (and the heartbeat loop) on
that worker while it runs.
**Fix:** run `evaluate_expression` via `asyncio.to_thread`.

> ✅ **Resolved** — `DagCanvas.tsx` now renders with `nodesDraggable={false}`. Verified
> against current code: it's the only occurrence of the prop in the file, so the read-only
> posture is consistent, not just true on one code path.

**8. `DagCanvas` overwrites a manually-dragged node position on the next SSE event**
(`web/src/components/DagCanvas.tsx`)
`nodesDraggable={true}` lets a user reposition a node during a live run; the effect that syncs
`styledNodes` on every `stepStates` change calls `setNodes(styledNodes)` unconditionally,
recomputed from the fixed dagre layout — the drag is lost on the next status delta. Only
reachable on `LiveRunPage` (the only caller that passes `stepStates`).
**Fix:** `nodesDraggable={false}` (it's a read-only status view), or merge status into existing
node positions instead of replacing wholesale.

> ✅ **Resolved** — `auth-context.tsx` now exposes `isBootstrapping` (starts `true`, cleared
> once the mount-only silent refresh resolves); `RequireAuth.tsx` renders a `<Skeleton>`
> while it's true and only redirects to `/login` afterward. This is the same bug the very
> first message of this whole build session reported live ("refresh /history, bounces to
> /login, bounces back") — fixed as part of the httponly-refresh-cookie work, confirmed here
> by reading the current component, not just re-describing the old fix plan.

**9. Auth bootstrap redirects to `/login` before the silent refresh resolves**
(`web/src/components/RequireAuth.tsx`, `web/src/lib/auth-context.tsx`)
`isAuthenticated` is `accessToken !== null`, and `accessToken` starts `null` until the
mount-only `refresh()` effect resolves. `RequireAuth` reads this synchronously on first render
and navigates to `/login` immediately, then bounces back once refresh succeeds. Every reload
of an already-logged-in session flashes the login page and adds a spurious history entry —
worse than cosmetic on a slow connection, where the user sits on the login screen for the
duration of the refresh call. (Overlaps `docs/ux-audit.md` #1, filed there as a visual flash;
this is the same root cause but the bounce is a real navigation/history correctness issue,
not just cosmetic.)
**Fix:** add an `isBootstrapping` flag to `AuthContextValue`; `RequireAuth` renders a loading
state instead of redirecting while it's true.

**10. Role/permission changes don't revoke already-issued access tokens**
(`backend/app/auth/dependencies.py`, `backend/app/auth/user_router.py`)
`Principal.role` comes straight from the JWT claim and is never re-checked against the DB
except on `/auth/me`. Demoting or deleting a user leaves their existing access token fully
functional at the old permission level until it naturally expires (~15 min default).
**Fix:** either shorten the access-token TTL further, or add a DB re-check (role/existence) on
`require()` for at least the write-permission paths.

**11. Webhook requests can be replayed verbatim within the 5-minute signature window**
(`backend/app/triggers/webhook_signing.py`)
`verify()` checks timestamp freshness and HMAC validity, but there's no nonce/seen-signature
tracking and `enqueue_run` has no idempotency check — a captured `(body, signature,
timestamp)` triple can be POSTed repeatedly (not just with a swapped timestamp) for up to 5
minutes, each call enqueuing a new run.
**Fix:** track recently-seen signatures (even an in-memory TTL cache scoped to the replay
window) and reject exact repeats.

---

## 🔵 Low — full-codebase pass (unresolved, lower priority)

**12.** Login has a timing side-channel (`backend/app/auth/router.py`) — `verify_password`
(slow, argon2) only runs when the tenant+email exist, so response latency leaks whether a
tenant_slug/email pair is valid. Fix: run a dummy hash comparison on the not-found paths too.

**13.** No minimum password strength enforced (`backend/app/auth/schemas.py`,
`user_router.py`) — `min_length=1` is the only constraint on any password field.

**14.** TOCTOU race in the "last admin" deletion guard (`backend/app/auth/user_router.py`) —
two concurrent deletes of two different admins can both pass the "another admin exists" check
before either commits, leaving a tenant with zero admins.

**15.** `GET /workflows/{id}/versions` is missing the rate-limit dependency `docs/workflow-crud.md`
documents it as having (`backend/app/workflows/router.py`).

**16.** `rollback_workflow` has no `expected_lock_version` check, unlike `patch_workflow` —
a stale view can roll back and silently clobber a more recent edit with no 409
(`backend/app/workflows/router.py`, `backend/app/workflows/schemas.py`).

**17.** `RetryConfig.max_delay_ms` is never applied to the *first* retry delay, only capping
growth from the second attempt onward — `backoff: "fixed"` never applies the cap at all
(`backend/app/engine/executor.py`).

**18.** A step listed in both a conditional's `if_true` and `if_false` is always skipped
regardless of which branch actually fires — the validator doesn't check the two lists are
disjoint (`backend/app/engine/validator.py`, `backend/app/engine/executor.py`).

**19.** Latent, not currently reachable: `LiveRunPage`/`WorkflowBuilderPage` don't reset
local state when their route param (`runId`/`workflowId`) changes without a remount — no
in-app navigation currently goes param-to-param on either route, so this doesn't fire today,
but neither component is defensive against it (`useRunEvents.ts`, `WorkflowBuilderPage.tsx`
`loadedRef`). Fix: `key={runId}`/`key={workflowId}` on the route element.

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
