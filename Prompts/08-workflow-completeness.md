# 08 — Workflow Management Completeness

**Branch:** `feat/workflow-completeness` — actually branched off `feat/workflow-builder`
(PR #10, already merged to `main` as of this branch's creation) rather than `main` directly,
since a stray local commit (`PLAN.md` renumbering) landed on `feat/workflow-builder` after
its PR merged; carrying it forward here was simpler than a separate one-commit PR.
**Depends on:** 02 (engine/executor), 04 (workflow CRUD/versioning/rollback), 05 (triggers),
06 (dashboard), 07/`feat/workflow-builder` (the interactive canvas)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)

## Goal

Close a specific, verified class of gap: backend capability that already exists and is
tested, with no UI surface (or, for D.1, a genuinely missing backend write) — found by
re-reading the spec against the actual shipped UI after branch 07, not invented busywork.

## Spec basis

Section B ("Full CRUD for workflows, with versioning — users can roll back to previous
definitions") and section C ("run history view with logs, duration, and outcome per step").
Both are explicit spec requirements that the branch-06 dashboard did not fully satisfy —
this phase closes that gap rather than treating it as "nice to have."

## The 5 items (each independently verified against the actual code before being scoped)

1. **D.1 — Worker never writes to `execution_logs`.** The table, `GET /runs/{id}/logs`
   endpoint, and `RunLogsSheet` UI all exist (branch 01/06) and work correctly — they've just
   never had anything to show, because `worker/runner.py`'s `_persist_step_result` only ever
   updates `run_steps`. Its own docstring claims otherwise ("All run_steps/execution_logs
   writes go through tenant_scoped_session") — stale/aspirational, not accurate. Verified via
   `grep -rn "ExecutionLog(" app/` returning only the model's own definition.
2. **B.2 — No rollback UI.** `POST /workflows/{id}/rollback` (branch 04) is fully built and
   tested; `WorkflowDetailPage` shows the current DAG read-only with no version history and
   no rollback action anywhere in the frontend.
3. **C.1 — Run history is run-level only.** `RunHistoryPage` shows id/status/trigger per row;
   `GET /runs/{id}/steps` (branch 06) is built, tested, and has a ready-to-use frontend hook
   (`useRunSteps`) that has never been called from any page.
4. **Edit an existing workflow.** Only workflow *creation* has a UI (`/workflows/new`,
   branch 07). `PATCH /workflows/{id}` (copy-forward versioning, branch 04) has no frontend
   caller at all.
5. **Retry/timeout config + a conditional expression reference helper.** `RetryConfig`
   (`max_attempts`/`backoff`/`initial_delay_ms`/`max_delay_ms`) and `timeout_ms` have existed
   on every step since branch 02's schema — `StepConfigSheet`'s forms never expose them, so
   the builder can only ever produce steps with default retry behavior. Separately: the
   engine already lets a conditional's `expression` reference any completed predecessor's
   output (`steps.<id>.output.<field>`, confirmed live in `app/engine/expressions.py` +
   `steps.py` — `evaluate_expression(expr, {step_id: {"output": ...}})`), but nothing in the
   UI tells the user that syntax exists or what fields are available.
6. **HTTP form has no retry/timeout/auth/import-from-curl.** Extends item 5: the HTTP form
   specifically also gets an Authorization section (None/Bearer/Basic/API-Key-header dropdown
   writing into the `headers` JSON -- no schema change) and a "Import from curl" action
   (parses a pasted `curl` command into method/url/headers/body).
7. **Conditional form gets operator snippets, not a full builder.** Extends item 5: alongside
   the ancestor-field reference list, add click-to-insert snippets for common operators
   (`in`/`not in` for contains/not-contains, `== ""`/`!= ""` for is-empty/not-empty,
   `==`/`!=` for is/is-not). Still one freeform expression string; still no schema change. A
   full field+operator+value structured builder, AND/OR chaining, and true ELIF chains (vs.
   today's binary if_true/if_false) were all discussed and explicitly deferred -- ELIF in
   particular would need a `ConditionalConfig` schema change plus validator/executor updates,
   out of scope for this phase.
8. **Edge-level delete (click a connector line, delete just that edge) — deferred/stub.**
   Discussed alongside drag-to-connect (already cut in `feat/workflow-builder`); this
   specific slice is smaller but still needs new React Flow edge-click handling plus reducer
   logic that branches on whether the edge is a plain `depends_on` link or part of a
   conditional's `if_true`/`if_false`. `# TODO`, not built this phase.
9. **No `created_by` on `WorkflowOut`; `WorkflowVersionOut.created_by` is a raw UUID.**
   `Workflow.created_by` exists in the DB (branch 01) but was never added to the API
   response. The version's `created_by` *is* exposed but unresolved to a human-readable
   email, so today's UI (if it displayed it at all, which it doesn't) would just show a UUID.
10. **`DagCanvas`'s read-only nodes don't visually match `BuilderStepNode`.** The dashboard's
    DAG view (`WorkflowDetailPage`, `LiveRunPage`) renders plain colored boxes (branch 06);
    the interactive builder's nodes (branch `feat/workflow-builder`) are bordered cards with
    a type label and icon. Inconsistent visual language between "building" and "viewing" the
    same kind of object.
11. **`HealthPanelPage` has no recent-runs view.** Stat tiles only; a monitoring page
    conventionally pairs aggregate numbers with a short recent-activity list.
12. **Refresh-token race causes forced logout on rapid page reload.** Root-caused by reading
    `app/auth/router.py`: refresh tokens rotate strictly single-use (revoked in the same
    transaction that validates them, branch 03's design -- correct security posture on its
    own). The race: reload A's refresh request reaches the server and completes (old token
    revoked, new pair issued) but the response never reaches the browser (navigation aborted
    it client-side); reload B reads the same *now-stale* token from `localStorage`, the
    server correctly rejects it as already-revoked, `AuthProvider`'s catch handler wipes
    `localStorage` and logs the user out -- even though the *first* reload's refresh actually
    succeeded. A structural race in per-page-load silent refresh, not a typo-level bug.
13. **No user-management endpoint or UI at all.** `Permission.USER_MANAGE` is defined
    (`app/auth/permissions.py`) and granted to `Role.ADMIN`, but no route anywhere checks for
    it or lets an Admin create/list users. An Admin today cannot add an Editor or Viewer to
    their own tenant through the product at all -- only via `app/seed.py` or direct DB access.

## Extras shipped beyond the original 13 (surfaced during implementation, not pre-scoped)

14. **Client-side DAG validation (`web/src/lib/dag-validate.ts`).** A pure TS mirror of
    `backend/app/engine/validator.py`'s checks (empty DAG, duplicate ids, unknown step type,
    missing/cyclic dependencies via Kahn's algorithm, per-type config completeness, conditional
    branch/depends_on coupling) run in `WorkflowBuilderPage`'s save flow before the network
    round-trip. Surfaces the same errors the server would 422 on, but immediately and without a
    request — same "pure, dependency-free, directly unit-tested" pattern as `builder-state.ts`
    and `curl-parser.ts`.
15. **Standalone "Run" button in the builder (edit mode only).** Distinct from "Save & Run":
    triggers the *already-saved* version as-is via the existing `useTriggerRun` hook, without
    persisting whatever draft edits are currently in the canvas. Useful for testing a workflow
    that's already live without accidentally publishing in-progress edits.

## Decisions (locked)

- **execution_logs content — shipped richer than originally locked.** The plan below was one
  completion row per step, deferring a "started" line for lack of an executor callback. What
  actually got built: `execute_dag()` gained an `on_step_start` callback (fired once per step,
  right before `_run_with_retry`, skipped steps excluded), so there's now a `step_started` log
  row *and* a `step_<status>` completion row per step — plus two run-level bookend rows
  (`run_started` before the DAG executes, `run_<final_status>` after), all written via the same
  `_write_log()` helper with `step_key=None` for the run-level pair (stored as `""`, not
  `NULL` — `execution_logs.step_key` has no explicit NOT NULL relaxation for this case,
  simplest to keep the column always a string). `run_steps.started_at` also gets set for the
  first time here (previously only `finished_at` was ever written), so a step now visibly
  passes through "running" before reaching a final status, both in the log stream and in the
  DAG view's live status overlay.
  <details><summary>Original (superseded) plan</summary>

  One log row per step completion (level `info` for succeeded/skipped, `error` for
  failed/timed_out), message summarizes the outcome. A "step started" log line would need a
  new executor callback (none exists today) — deferred, not blocking.
  </details>
- **Rollback UI:** a version list + "Roll back to this version" button on
  `WorkflowDetailPage`. Needs a full-list versions hook (existing `useCurrentVersion` only
  fetches the latest) and a `useRollback` mutation.
- **Per-step run history:** a drill-in (reuse the `Sheet` pattern already established by
  `RunLogsSheet`) showing status/attempts/duration per step, wired to the existing
  `useRunSteps` hook.
- **Edit workflow:** new route `/workflows/:id/edit`, reusing `WorkflowBuilderPage`'s canvas.
  Loads the existing `dag_definition` into builder state (the reverse of the `reset` action)
  and the existing trigger config (schedule/webhook) if any, so editing doesn't silently
  drop them. Saves via `PATCH /workflows/{id}` with `expected_lock_version` (optimistic
  concurrency, branch 04's existing contract) instead of `POST /workflows`.
- **HTTP output stays `{status_code, body}`** — no `headers` field added. Confirmed with the
  user that most REST APIs don't need response headers for workflow logic (redirects/rate
  limits being the main real exceptions); adding it would be a backend change for a need that
  doesn't exist yet. The reference helper only ever offers what the engine actually exposes.
- **Reference helper UI:** a click-to-insert list under the conditional's expression
  textarea, listing each *ancestor* step (walked via `depends_on`, not every step in the
  workflow) and its available output fields — `steps.<id>.output.status_code` /
  `.output.body` for http, `.output.result` for script. Clicking inserts the reference text.
- **HTTP auth section:** UI-only convenience, no schema change. The chosen auth
  type/value(s) are written directly into the `headers` object on save (e.g. Bearer ->
  `Authorization: Bearer <token>`); nothing about them is stored specially or reused across
  steps — a deliberately smaller scope than a reusable-secret system (discussed, explicitly
  declined by the user as too large for this phase).
- **curl import:** a bounded parser (not a full shell lexer) handling `-X`/`--request`,
  `-H`/`--header` (repeatable), `-d`/`--data`/`--data-raw` (implies POST if no method given),
  `-u`/`--user` (Basic auth -> a `Authorization` header), and the bare URL. Populates the
  same method/url/headers/body fields the form already has; parse failure surfaces a clear
  inline error, never a silent partial fill.
- **Operator snippets:** plain string-insert buttons next to the reference helper, not a
  second input mode — `in`, `not in`, `== ""`, `!= ""`, `==`, `!=`.
- **created_by/created_by_email:** resolve via a join to `users` in the serializer (or
  service layer), not a second round-trip from the frontend — avoids N+1 on list endpoints.
  `WorkflowOut` gains both fields; `WorkflowVersionOut` gains `created_by_email` alongside
  its existing raw `created_by`.
- **DagCanvas restyle:** reuse `BuilderStepNode`'s card shell (border, per-type icon, type
  label) for the read-only viewer too, keeping the existing status-color overlay logic
  (`stepStatusStyle`) for live runs — one visual language, still two components (read-only
  has no `+`/`-`/click-to-configure).
- **Recent runs on Health panel:** reuse `useRuns` (already built), no new endpoint; a short
  list (~5-10), most-recent-first, no filters.
- **Refresh-token race — actually shipped a simpler fix than originally locked.** The
  `replaced_by_id`-chain design below was the plan going in, but the race turns out to be
  entirely client-side, not something the server needs to tolerate: reload A and reload B both
  fire `refresh()` with the *same* stored token because nothing on the client serializes them.
  A single module-level in-flight guard (`_refreshInFlight` in `web/src/lib/auth-context.tsx`)
  makes the second caller await the first call's promise instead of starting a parallel
  request — so only one `/auth/refresh` ever goes out per token, and the server-side single-use
  rotation (correct as designed) never sees a legitimate replay to reject. No backend/schema
  change needed. The server-side design originally sketched here is kept below for context but
  was **not built** — it would have been solving a problem the client-side fix already removes.
  <details><summary>Original (unbuilt) server-side design</summary>

  Add `replaced_by_id` (nullable, self-referential) to `refresh_tokens` (new migration). On a
  request using an already-revoked token: if within a short grace window (~30s) of its
  revocation *and* it has a `replaced_by_id`, walk the chain to the current non-revoked
  frontier and proceed with normal rotation from there, instead of rejecting outright.
  </details>
- **User management:** `POST /users` + `GET /users`, both `Permission.USER_MANAGE`
  (Admin-only), tenant-scoped like everything else. Password is set directly by the admin at
  creation time (no email/SMTP infrastructure exists in this take-home to support an
  invite-link flow — consistent with `app/seed.py`'s existing pattern of direct password
  assignment).

## Scope — build / stub / cut

**Build now:** all 13 items above.

**Stub with comment:** a "step started" execution log (needs a new executor hook — `# TODO`);
`headers`/`files` in HTTP step output (`# TODO` — no engine support, would need
`run_http` changed plus a schema note); drag-to-connect editing of the DAG and edge-level
delete (both explicitly out of scope this phase, item 8); a full ELIF-chain conditional
(would need a `ConditionalConfig` schema change, item 7); email/SMTP-based user invites
(item 13 uses direct password assignment instead).

**Cut / out-of-scope:** a full expression-builder UI (dropdown-driven AND/OR condition
builder) — `simpleeval` already accepts compound boolean expressions in one string
(`count > 10 and status == 'active'`), so the freeform textarea plus the reference helper
covers this without a structured builder.

## The 3 nastiest edge cases for *this* slice

1. **Rollback while a run is in flight against the current version** — rolling back changes
   `current_version_id`, but an already-running run is pinned to its own
   `workflow_version_id` (branch 02/04's existing design), so this shouldn't actually be able
   to break anything. Confirm this invariant still holds; test rollback immediately after
   triggering a run.
2. **Editing a workflow that has schedules/webhook already configured** — the edit flow must
   load and preserve existing trigger config, not silently reset it to "manual" (the
   `WorkflowBuilderPage`'s current default). Test: edit a workflow with an active schedule,
   confirm the schedule survives the save unless explicitly changed.
3. **Concurrent edit** — two tabs editing the same workflow; the second Save must hit 409
   (existing `expected_lock_version` mechanism, branch 04) with a clear error, not silently
   overwrite. Test the 409 path end-to-end through the new edit UI.

## Tests required

- Backend: a test asserting `execution_logs` actually gets a row after a run completes (unit
  or integration, hitting `_persist_step_result` or a full run through the worker).
- Frontend: `useRollback`/edit-load logic covered where it's pure (e.g. "load existing DAG
  into builder state" as a pure function, unit-tested like `builder-state.ts`'s other
  actions).

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Contracts** (rollback/edit both reuse
branch 04's exact versioning/concurrency semantics, not a parallel implementation),
**Consistency** (the new execution_logs writes use the same tenant-scoped write path every
other worker write already uses).

## Definition of done

- [x] A completed run shows real log lines in `RunLogsSheet` (not empty).
- [x] A workflow can be rolled back to a prior version from the UI.
- [x] Run history shows per-step outcome via drill-in.
- [x] An existing workflow can be edited (steps + trigger) and saved as a new version.
- [x] Step config forms expose retry/timeout; conditional's expression field has a working
  reference helper for ancestor step outputs.
- [x] All 13 originally-scoped items built (item 8, edge-level delete, remains an explicit
  stub — see "Scope — build / stub / cut" above). Items 14-15 shipped as extras.
- [x] Full verification pass: 124/124 backend tests, 44/44 frontend tests, frontend typecheck
  and production build all green (re-run multiple times to rule out the flaky-under-full-suite
  pattern noted below before calling it done).

## Test-hygiene fixes found during verification (not product bugs)

Two integration tests turned out to be flaky specifically under a full-suite run against the
shared local dev Postgres (no per-test transaction rollback — `conftest.py`'s `admin_session`
fixture commits for real):

- `test_scheduler_fires_due_schedule_exactly_once_under_concurrency` asserted a *tenant-wide*
  fired-count of exactly 1, but `claim_and_fire_due_schedules()` fires ALL due schedules in one
  tick — any other active always-due schedule left over from a prior run (or from live
  dev-server usage against the same DB) inflates that count without the test's own schedule
  having actually double-fired. Fixed by scoping the assertion to the test's own
  workflow/schedule (run count + `last_fired_at`) and cleaning up its own row in a `finally`.
  `test_cross_tenant_schedule_access_returns_404` was a second source of the same leak — it
  intentionally leaves its schedule `active=True` (the point of the test is that the
  deactivate PATCH correctly 404s from the wrong tenant), but never cleaned it up afterward;
  now deletes it via the admin connection once the 404 is asserted.
- `test_execute_claimed_run_writes_execution_logs` needed its assertions updated (not its
  premise) once the run-level bookend logs (item 14 in "Decisions," above) landed — it now
  expects `{"", "a", "b"}` step keys instead of just `{"a", "b"}`, and checks for the delay
  step's actual message format (`"waited Nms"`) instead of a stale `"succeeded"` substring
  assumption.

Both are now stable across repeated full-suite runs; documented here since "test fails only in
the full suite, passes in isolation" is easy to misdiagnose as a real regression on a future
pass through this branch.
