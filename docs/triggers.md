# Triggers: Manual, Cron, Webhook

Three ways to start a run, all converging on one enqueue path. See
[`Prompts/05-triggers.md`](../Prompts/05-triggers.md) for the full design
rationale and the edge cases this was built against.

## One enqueue path, three callers

`app/workflows/enqueue.py::enqueue_run()` is the only place a `runs` row
gets inserted outside the seed script. Manual (`POST
/workflows/{id}/runs`), the cron scheduler, and the webhook endpoint all
call it — the eligibility check (soft-deleted / inactive workflows can't be
triggered) lives in exactly one place instead of being duplicated three
times.

```mermaid
flowchart LR
    Manual["POST /workflows/{id}/runs<br/>(Editor+, tenant_scoped_session)"]
    Cron["scheduler poll loop<br/>(admin connection)"]
    Webhook["POST /webhooks/{token}<br/>(HMAC-authed, no JWT)"]
    Enqueue["enqueue_run()<br/>checks deleted_at / is_active"]
    Runs[("runs table<br/>status=pending")]
    Worker["worker poll loop<br/>(existing, branch 02)"]

    Manual --> Enqueue
    Cron --> Enqueue
    Webhook --> Enqueue
    Enqueue --> Runs
    Runs --> Worker
```

## The scheduler is the worker's claim problem again

The poll loop has no per-request tenant context — it must find due
schedules **across all tenants**, the same shape as `claim_pending_run()`
(see [`docs/engine.md`](./engine.md)). It runs on the **admin connection**;
`schedules` itself is still fully RLS-scoped (migration 0006) for the CRUD
endpoints. No double-fire: `FOR UPDATE SKIP LOCKED` + updating
`last_fired_at` in the same transaction that holds the lock, before it
releases.

```mermaid
sequenceDiagram
    participant Scheduler as scheduler poll loop
    participant DB as Postgres
    participant Worker

    loop every 60s
        Scheduler->>DB: SELECT * FROM schedules WHERE active<br/>FOR UPDATE SKIP LOCKED (admin connection)
        Scheduler->>Scheduler: is_due(cron_expr, tz, baseline, now)?
        Scheduler->>DB: UPDATE last_fired_at = now()<br/>(same transaction, before lock releases)
        Note over DB: commit -- lock releases here
        Scheduler->>DB: enqueue_run() via tenant_scoped_session
    end
    Worker->>DB: poll loop picks up the new pending run (existing, branch 02)
```

A second concurrent tick either finds the row still locked (skips it
entirely) or — if it runs after the first tick committed — sees the
already-updated `last_fired_at` and computes `is_due() == False`. Either
way, exactly one tick fires a given due window.

**Never-fired baseline:** `is_due()`'s baseline is `last_fired_at` if the
schedule has ever fired, else `schedule.created_at`. Without this, a
schedule created at 11:59 for a noon cron would immediately fire for
*yesterday's* noon the moment it's created — "never fired" doesn't mean
"any past occurrence counts," it means "nothing before this schedule
existed counts."

## Webhook signing: the timestamp must be inside the signature

`X-FlowForge-Signature` is computed over `f"{timestamp}."` + the raw request
body, not the body alone. Signing the body alone would leave the timestamp
unprotected: a captured `(body, signature)` pair could be replayed with a
fresh `X-FlowForge-Timestamp` and the signature would still match, since the
body never changed — the replay-window check would defend against nothing.
Binding the timestamp into the signed payload (Stripe's construction) means
swapping it invalidates the signature.

```mermaid
sequenceDiagram
    participant Caller as External caller
    participant API as POST /webhooks/{token}
    participant DB

    Caller->>API: body + X-FlowForge-Signature + X-FlowForge-Timestamp

    rect rgb(255, 245, 230)
    note over API,DB: admin connection -- no tenant known until token resolves
    API->>DB: SELECT workflows WHERE webhook_token = :token
    end

    API->>API: verify(secret, timestamp, raw_body, signature)<br/>-- hmac.compare_digest, replay window check
    alt invalid or stale
        API-->>Caller: 401 (same response whether token unknown or sig invalid)
    else valid
        API->>DB: enqueue_run() via tenant_scoped_session(workflow.tenant_id)
        API-->>Caller: 201, trigger_type=webhook
    end
```

Token vs. secret are two different things, both nullable columns on
`workflows` (migration 0006): `webhook_token` is a public routing
identifier (safe in a URL, returned by `GET`); `webhook_secret` is the HMAC
key, returned **only** by `POST .../webhook-secret/rotate`, immediately
after generation — never by any other endpoint.

The token lookup itself runs on the **admin connection**, same bootstrapping
reason as branch 03's login (see [`docs/auth.md`](./auth.md)): no tenant is
known until the token resolves to a workflow row, and a `tenant_scoped_session`
with no tenant set would fail RLS closed before that lookup could ever
succeed.

## Missed windows: skip, don't stampede

If the scheduler is down for multiple cron windows, only the single most
recent missed window counts as due on restart — not one run per missed
window. `is_due()` compares `most_recent_fire_time()` (the *latest*
scheduled instant at or before now) against the baseline; older missed
windows are silently superseded, never queued.

## Forward-looking "next run" (branch 10)

Everything above answers "was this schedule due?" — backward-looking, and
the only question the scheduler poll loop itself needs. The UI needs the
opposite question too ("when will this next fire?"), so `app/triggers/
cron.py` gained a second pure function, `next_fire_time(cron_expr,
timezone, now) -> datetime`, alongside the existing `most_recent_fire_time`
— same tz-aware `croniter` base, just `get_next()` instead of `get_prev()`.
It is **never** used for due-calculation (that stays exclusively
`is_due`/`most_recent_fire_time`); it only powers display.

Two read endpoints in `app/triggers/schedules_router.py` consume it:

- `GET /workflows/{id}/schedules/next` — the soonest fire across one
  workflow's active schedules (a workflow can have more than one schedule
  row; no DB uniqueness constraint), `{schedule_id, next_fire_at,
  in_seconds}` with all fields `null` (not a 404) when there's no active
  schedule — "no schedule configured" is a normal state, not an error.
- `GET /schedules/upcoming?limit=N` — tenant-wide, soonest-first, joins
  `schedules` to `workflows` for a display name. Computed in Python (not
  SQL — `croniter` has no SQL equivalent) by scanning all active schedules
  and sorting in-memory; fine at dev-scale, the documented scale-path fix
  if this ever gets expensive is a materialized `next_fire_at` column the
  scheduler tick keeps current, not a cleverer query.

Both endpoints are pure reads layered on top of the existing `schedules`
table and `PATCH /schedules/{id}` (which already supported toggling
`active` since this branch's predecessor) — no new write path, no schema
change. See `Prompts/10-trigger-ux.md` for the frontend side (the health
panel's "Upcoming schedules" section and the workflow-detail page's
pause/resume + next-run display).
