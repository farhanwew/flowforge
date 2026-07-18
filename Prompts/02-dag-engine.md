# 02 — DAG Definition & Execution Engine

**Branch:** `feat/dag-engine`
**Depends on:** 01 (runs, run_steps, execution_logs, workflow_versions)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [ADR 0002 — execution model](../docs/adr/0002-execution-model.md)

## Goal

The core engine: parse + validate a DAG, topologically sort it, and execute it respecting
dependencies (parallel where possible, sequential where required), with per-step retry +
backoff, per-step and global timeouts. Runs execute in a **separate worker process** that
claims queued runs from Postgres and streams status back via `LISTEN/NOTIFY`.

## Spec basis

Section A — DAG of typed steps (http/script/delay/conditional); parse, validate,
topo-sort; execute honoring dependencies; configurable retry (exponential backoff, max
retries) + global workflow timeout.

## DAG definition format (locked)

Adjacency-list JSON stored in `workflow_versions.dag_definition`:

```json
{
  "name": "nightly-sync",
  "timeout_ms": 60000,
  "steps": [
    { "id": "fetch", "type": "http", "depends_on": [],
      "config": { "method": "GET", "url": "https://..." },
      "retry": { "max_attempts": 3, "backoff": "exponential",
                 "initial_delay_ms": 1000, "max_delay_ms": 30000 },
      "timeout_ms": 10000 }
  ]
}
```

- `id` unique within the workflow; `depends_on` lists predecessor ids (the edges).
- Step `type` ∈ `http | script | delay | conditional`.
- **Conditional:** `config = { expression, if_true: [ids], if_false: [ids] }`. Evaluates the
  expression against prior step outputs, **activates one branch and marks the other
  branch's nodes `skipped`** (not `failed`). The evaluator is a **safe, restricted
  expression evaluator (e.g. `simpleeval`) — never Python `eval`.**
- **Script:** a **sandboxed transform** over prior outputs via the same safe evaluator.
  Arbitrary-code / OS-level script execution is **out of scope** (documented) — it's an RCE
  surface we can't properly isolate in the MVP window; scale path = container/gVisor per run.
- **Http:** outbound request; validate/allowlist scheme+host to blunt SSRF.
- **Delay:** `config = { duration_ms }`; implemented with cancellable `asyncio.sleep`.

## Scope — build / stub / cut

**Build now:**
- **Parser + validator:** reject malformed JSON, unknown step types, duplicate ids,
  references to missing ids, and **cycles** (validation fails with a clear error).
- **Topological sort producing a dependency graph, not levels.** A level-based
  scheduler (`gather` per level) is a barrier: if level 1 has a 10s step A and a
  1s step B, and C depends only on B, C waits for A anyway — that violates the
  spec's "parallel where possible." Instead, run **dependency-driven**: one
  `asyncio.Task` per node that `await`s its own predecessors' completion (not the
  whole level), so C starts the moment B finishes regardless of A. Topo-sort
  still validates the DAG (detects cycles) and gives a deterministic ordering
  for tests; execution itself is graph-driven, not level-barriered.
- **Partial-failure policy is coupled to the async primitive — pick both
  together:** `asyncio.TaskGroup` auto-cancels sibling tasks the moment one
  raises (implements "cancel in-flight siblings on failure"); `asyncio.gather(
  return_exceptions=True)` lets siblings run to completion instead. Choose one,
  document it as the edge-case-3 policy below, and implement accordingly —
  don't leave this implicit.
- **Executor:** per-step `asyncio.wait_for` (step timeout); global
  `asyncio.wait_for` around the whole run (workflow timeout); a concurrency cap
  (e.g. semaphore) so a wide DAG doesn't fire unbounded parallel steps.
- **Retry:** per-step exponential backoff up to `max_attempts`; a step that exhausts
  retries fails the run (unless downstream of a skipped branch).
- **Durable queue, split into a claim phase and an execute phase — do not hold
  the claiming transaction open for the run's duration:**
  - **Claim** (short transaction): `SELECT … FOR UPDATE SKIP LOCKED` a `pending`
    run, flip `status → running`, stamp `locked_at`/`heartbeat_at`, commit
    immediately. **Runs via the admin/owner connection, not `flowforge_app`** —
    see the RLS note below for why.
    Add `locked_at TIMESTAMPTZ` and `heartbeat_at TIMESTAMPTZ` to `runs` in a
    small migration this branch adds (branch 01 didn't anticipate the worker's
    claim mechanism). A periodic sweep marks `running` rows with a stale
    `heartbeat_at` as `interrupted` and re-claimable — this is what makes the
    "interrupted runs are visible/re-claimable" DoD item actually true, not
    just asserted.
  - **Execute** (long-running, no lock held): open `tenant_scoped_session(run.tenant_id)`
    (from `app/db.py`, branch 01) for all `run_steps`/`execution_logs` writes —
    the busiest write path in the system stays under RLS with the correct
    tenant, rather than running the whole engine as superuser with the safety
    net off.
  - **Status/log updates:** `SELECT pg_notify(channel, payload)` — not a bare
    `NOTIFY channel, 'payload'` — because `NOTIFY` is a utility statement and
    doesn't accept bind parameters (same class of bug as branch 01's `SET
    LOCAL $1` issue). `pg_notify()` is a normal function call and takes them.
    Keep the payload tiny (run_id, step_key, status, ts as JSON) — Postgres
    caps NOTIFY payloads at 8000 bytes, so never push log lines or step output
    through it; the dashboard reads those from `run_steps`/`execution_logs`
    directly.

**RLS note (the branch-02 analog of branch 01's superuser-bypass catch):** the
worker has no per-request tenant context — it claims runs *across* tenants.
If the claim query ran as `flowforge_app` with no `app.tenant_id` set, RLS
fails closed (branch 01's whole point) and the worker would see **zero**
pending runs, silently never claiming anything. So claiming is deliberately
privileged (admin connection); only the per-run execute phase — once the
run's `tenant_id` is known — drops into the RLS-scoped session. Verify this
distinction against a real Postgres before considering the branch done: a
`flowforge_app` connection with no tenant set querying `runs` must return
nothing (proves RLS is still intact for that role); the worker's actual claim
path must still find and claim pending runs (proves the admin path works).

**Stub with comment:**
- Multi-worker fairness / priority — single worker for MVP; `# TODO: priority + fair
  scheduling across tenants`.
- Resume of a partially-run workflow after crash — detect + mark `interrupted`; full
  mid-DAG resume is `# TODO`.

**Cut / out-of-scope (state in PR):**
- Arbitrary OS script execution (see above). Sub-workflows / fan-out-fan-in beyond
  static DAG. Dynamic step generation at runtime.

## The 3 nastiest edge cases for *this* slice

1. **Cycle / malformed DAG** — validation must reject before any execution; a cycle can
   never reach the executor. Unit-test each rejection (cycle, orphan ref, dup id, bad type).
2. **Timeout-during-retry** — the global workflow timeout fires while a step is mid-backoff
   sleep. Cancellation must propagate: the sleeping retry is cancelled, the run ends
   `timed_out`, and no zombie tasks linger. Test this exact interleaving.
3. **Partial failure mid-execution** — one branch fails while a parallel branch is still
   running. Policy is picked above alongside the async primitive (`TaskGroup` = cancel
   siblings, `gather(return_exceptions=True)` = let siblings finish) — implement and test
   whichever was chosen. Either way: the run ends `failed`, and every step's final status
   (including cancelled/skipped siblings, if that's the policy) is recorded accurately.

## Documentation deliverable

- **`docs/engine.md`** with two Mermaid diagrams, linked from `README.md`'s architecture
  overview alongside `docs/data-model.md`:
  1. A **state diagram** for a run/step's lifecycle (`pending → running → succeeded/failed/
     timed_out/cancelled`, with `skipped` reachable only via a conditional's inactive branch).
  2. A **sequence diagram** for the claim → execute → notify flow: API enqueues → worker
     claims (admin connection) → worker executes (tenant-scoped session, dependency-driven)
     → `pg_notify` per step transition → (future) SSE layer consumes. Makes the RLS-role
     split from the section above legible as a picture, not just prose.

## Build sequencing (bottom-up, matches how branch 01 was verified)

1. **Pure core first, no DB, no async:** `parse → validate → topo-sort` as pure functions.
   This is where the "heaviest unit-test load" lives and it's trivial to make every
   rejection case fail-on-break.
2. **Async executor next, tested with fake in-memory steps (no DB):** retry/backoff, step
   timeout, global timeout, timeout-during-retry, the TaskGroup/gather partial-failure
   policy — all provable without Postgres.
3. **Worker/DB/NOTIFY shell last, against a real Postgres:** the claim/execute split, the
   RLS distinction above, `pg_notify`. This is where the RLS-collision and heartbeat-sweep
   behaviors actually get proven, not just asserted — verify against the running dev
   database the same way branch 01's fail-closed RLS test was verified via psql first.

## Tests required (this branch carries the heaviest unit-test load — section F names it)

- Unit: parser/validator (all rejection cases), topo-sort (deterministic ordering, cycle
  detection).
- Unit: retry/backoff (attempts + delays), step timeout, global timeout, timeout-during-retry,
  dependency-driven scheduling (C starts as soon as B finishes, not gated on sibling A) —
  all against fake in-memory steps.
- Unit: conditional activate/skip; skipped-node status propagation.
- Integration (real Postgres): enqueue → worker claims (admin connection) → executes a small
  DAG (tenant-scoped session) → run_steps + logs correct; a `flowforge_app` connection with
  no tenant set sees zero pending runs; a stale-heartbeat `running` row is swept to
  `interrupted` and becomes re-claimable.
- **A test must fail if the core behavior breaks** (e.g. break topo-sort → test goes red).

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Correctness** (the 3 edge cases),
**Failure modes** (timeout/partial-state recoverable + accurately recorded), **Security**
(safe evaluator, SSRF allowlist, no arbitrary code). **Contracts:** `run_steps` status
values + the `NOTIFY` payload shape are the contract branch 06 (dashboard) consumes — pin
them here.

## Definition of done

- Validator rejects all four malformed cases with clear errors.
- A sample DAG executes parallel+sequential correctly (dependency-driven, not level-barriered);
  retries, step timeout, and global timeout all provably work (including timeout-during-retry).
- Worker claims runs durably via the admin connection; execution writes go through
  `tenant_scoped_session`; interrupted runs (stale heartbeat) are swept and re-claimable —
  verified against a real Postgres, not just asserted.
- `runs` migration adding `locked_at`/`heartbeat_at` ships with this branch.
- Unit + integration tests green; breaking the core makes a test fail.

---

### Prompt engineering notes (section G evidence)

- **The format is locked in the prompt** so the engine and the dashboard agree on one
  contract; ambiguity here would ripple into branch 06.
- **Security posture is stated as scope, not aspiration** — "arbitrary code is out of
  scope, here's why, here's the scale path" — which both closes the RCE risk and gives the
  reviewer the trade-off reasoning the README rewards.
- **Edge cases are framed as falsifying tests** (timeout-during-retry, partial failure)
  because these concurrency bugs are exactly what a model glosses over unless forced to
  design for the interleaving.
- **Cross-branch contracts (`run_steps`, NOTIFY payload) are pinned here** so downstream
  prompts consume a fixed shape rather than reinventing it.
- **The worker/RLS collision was caught by an advisor pass, not the first draft** — it falls
  directly out of branch 01's fail-closed RLS design (a worker with no per-request tenant
  context claiming across tenants) but wasn't visible without reasoning about who calls the
  claim query and in what security context. Same category of bug as the superuser-bypass
  catch in branch 01: a component "existing" and a component "being reachable under the
  actual runtime role" are different claims.
- **Level-based vs. dependency-driven scheduling was a real trade-off, not a style choice**
  — level barriers silently violate the spec's "parallel where possible" requirement in a
  way that's easy to miss because it still *looks* parallel (multiple steps do run at once
  within a level), just not maximally so. Naming the failure mode explicitly (C waits on
  unrelated sibling A) made the decision concrete instead of leaving "parallel where
  possible" as a vague aspiration.
