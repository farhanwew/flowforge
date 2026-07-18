# 05 — Triggers: Manual, Cron, Webhook

**Branch:** `feat/triggers`
**Depends on:** 04 (workflow CRUD), 02 (enqueue interface), 03 (auth)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)

## Goal

Three ways to start a run — manual API call, cron schedule, and signed webhook — all
feeding the same durable-queue enqueue path. Adds a `schedules` table and per-workflow
webhook secret/token.

## Spec basis

Section B — workflow triggering: manual, scheduled via cron expression, or webhook-triggered.

## Decisions (locked)

**Shared enqueue contract (verify before coding):** grep `app/worker/` and `app/engine/`
first — as of branch 04 there is **no shared enqueue helper**; runs were only ever
inserted manually for testing, and `POST /workflows/{id}/runs` doesn't exist yet. Build
one function (e.g. `app/workflows/enqueue.py::enqueue_run(db, workflow, trigger_type)`)
that inserts a `runs` row (`status='pending'`, `workflow_version_id` = the workflow's
`current_version_id`, given `trigger_type`) and have manual/cron/webhook all call it —
that's what "don't fork the enqueue path" means operationally. All three call sites must
check `workflow.deleted_at IS NULL` (and, for schedules, `schedule.active`) before
enqueuing — RLS doesn't enforce that, same as branch 04's soft-delete rule.

**Manual:** `POST /workflows/{id}/runs` (Editor+) → enqueue run, `trigger_type='manual'`,
via `tenant_scoped_session` like every other branch-04 endpoint (auth already ran, tenant
already known — no bootstrap problem here).

**Cron scheduler — the worker's claim problem again (4th instance of this pattern):**
- Poll loop (~1 min) in the worker process; `croniter` (new dependency, add to
  `pyproject.toml`) computes due schedules from a `schedules` table
  (`id, tenant_id, workflow_id, cron_expr, timezone, active, last_fired_at`).
- The poll loop has no per-request tenant context — it must find due schedules **across
  all tenants**, exactly like `claim_pending_run()`. A `flowforge_app` connection with no
  `app.tenant_id` set fails RLS closed (zero rows), so the "find due schedules" query runs
  on the **admin connection** (`AdminSessionLocal`), identical split to
  `docs/engine.md`'s worker claim. Once a schedule is claimed and its `tenant_id` known,
  the run enqueue drops into `tenant_scoped_session(tenant_id)`.
- `schedules` is still fully RLS-scoped (migration 0006: `ENABLE` + `FORCE` +
  `tenant_isolation` policy, same as the `RLS_TABLES` loop in migration 0001) — that's
  what protects the CRUD endpoints (Editor+ managing their own schedules under
  `tenant_scoped_session`). The admin-connection poll loop still sees across tenants
  because admin bypasses RLS, same as the worker.
- **No double-fire:** claim due schedules with `SELECT … FOR UPDATE SKIP LOCKED` +
  `last_fired_at` guard; a schedule fires once even with two schedulers. `last_fired_at`
  must be updated **inside the same transaction that claims the schedule**, before the
  lock releases — same discipline as the worker's `locked_at`. Single scheduler for MVP;
  leader-election documented as scale path.
- **Timezone:** evaluate `cron_expr` in the schedule's stored tz using a tz-aware base
  (`zoneinfo.ZoneInfo(schedule.timezone)`) — a naive-UTC base silently shifts under DST.
- **Missed windows on downtime:** **skip** missed runs (no replay stampede on restart) —
  documented policy.

**Webhook (signed) — login's bootstrap problem again, plus a real signing gap:**
- `POST /webhooks/{workflow_token}` — **not JWT-authed** (external callers). The
  "which workflow owns this token" lookup has no tenant context yet either, so it **can't**
  run under `tenant_scoped_session` (fail-closed RLS → 404 for every webhook, same
  bootstrap problem as branch 03's login). It runs on the **admin connection**, derives
  `tenant_id` from the row found, then enqueues under `tenant_scoped_session`.
- **Token vs. secret are two different things, not one field:** the `workflow_token` in
  the URL is a public routing identifier (which workflow — looked up on the admin
  connection by a unique indexed column, same "lookup key is a capability" pattern as
  branch 03's `refresh_tokens.token_hash`); the **HMAC secret** is a separate column that
  never appears in a URL or log. Migration 0006 adds both to `workflows` (or a 1:1
  side table): `webhook_token` (unique, indexed) and `webhook_secret`.
- Authed by **HMAC-SHA256**, **signing `f"{timestamp}.{raw_body}"`, not the body alone**
  — signing the body alone leaves the timestamp unprotected: an attacker replays a
  captured body and just sets `X-FlowForge-Timestamp` to now, the signature still matches
  the (unchanged) body, and the replay-window check passes for nothing. Sign
  timestamp-plus-body (Stripe's construction) so the timestamp can't be swapped without
  breaking the HMAC. Verify against `await request.body()` (raw bytes) — never re-serialize
  parsed JSON before verifying, that changes the bytes and breaks the signature. Compare
  with `hmac.compare_digest`.
- `tenant_id` resolved from the workflow, never the request. Invalid/stale/missing sig → 401,
  no run enqueued. `trigger_type='webhook'`.

## Scope — build / stub / cut

**Build now:** manual endpoint; `schedules` CRUD (Editor+) + scheduler loop; webhook
endpoint + secret generation/rotation; migration adding `schedules` + webhook fields.

**Stub with comment:** per-schedule run-history retention; webhook payload → step-input
mapping beyond a basic passthrough (`# TODO`).

**Cut / out-of-scope (state in PR):** distributed leader-election for multi-scheduler;
webhook provider-specific verifiers (GitHub/Stripe formats) — generic HMAC only.

## The 3 nastiest edge cases for *this* slice

1. **Double-fire** — two scheduler ticks (or instances) see the same due schedule. Prove the
   lock + `last_fired_at` guard fires exactly one run.
2. **Webhook replay / forgery** — replayed body with an old timestamp, or a tampered body
   with a stale signature. Both must be rejected (window check + HMAC). Test both.
3. **Cron correctness across tz/DST** — a schedule near a DST boundary or in a non-UTC tz
   fires at the intended local time, not UTC-shifted. Test with an explicit tz.

## Tests required

- Integration: manual trigger enqueues; scheduler enqueues a due schedule exactly once
  (edge 1); webhook accepts a valid signature and rejects replay+forgery (edge 2).
- Unit: cron due-calculation with timezone (edge 3).

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Security** (HMAC constant-time, replay
window, tenant from workflow not request), **Failure modes** (missed-window policy,
exactly-once firing). **Contracts:** all three paths converge on the branch 02 enqueue
contract — don't fork it.

## Definition of done

- Manual, cron, and signed-webhook triggers all create runs via the one enqueue path.
- Scheduler fires exactly once per due window; missed windows skipped.
- Webhook rejects replay and forgery; all edge-case tests pass.

---

### Prompt engineering notes (section G evidence)

- **Webhook security is specified as attacks to defeat** (replay, forgery) rather than "add
  a signature," which forces the timestamp-window + constant-time details a naive impl skips.
- **Exactly-once is stated as a testable invariant**, not a hope — the double-fire test is
  the guard.
- **The missed-window policy is decided in the prompt** so the build session doesn't quietly
  implement replay-stampede behavior.
