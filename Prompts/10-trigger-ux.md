# 10 — Trigger UX, Conditional Builder, Health Polish

**Branch:** `feat/trigger-ux-conditional-builder` — branched off `main` after PR #12
(workflow-completeness) merged.
**Depends on:** 02 (engine/executor), 05 (triggers/schedules), 06 (dashboard), 08
(workflow-completeness UI patterns this reuses)
**Local reference material only — not committed, per this repo's established convention**
(see `12d1b4f`'s commit message: every prior `Prompts/NN-*.md` file follows this).

## Goal

Close a batch of trigger/scheduling UX gaps and a conditional-authoring safety improvement,
surfaced during live use of the branch-08 builder, plus two small correctness fixes found
along the way.

## Scope (12 items, all shipped)

1. Schedule active/inactive toggle (frontend `useToggleSchedule` — backend `PATCH
   /schedules/{id}` already supported `active` since branch 05, no backend change needed).
2. Forward-looking `next_fire_time()` in `app/triggers/cron.py` + two new endpoints:
   `GET /workflows/{id}/schedules/next` (soonest fire for one workflow) and
   `GET /schedules/upcoming` (tenant-wide, soonest-first, powers the health panel).
3. Fixed `backend/app/seed.py`'s `CRON_DAG` "log" step: an f-string expression
   (`f"heartbeat ok at {...}"`) that `simpleeval` can't parse (no f-string support) —
   replaced with a string-concat form (`"..." + str(...)`).
4. Conditional step UI redesign: structured condition-row builder (field/reference dropdown +
   operator dropdown + value input, chainable, AND-joined) replacing the freeform-textarea +
   insert-snippet UI. **Locked decision: stays binary if/else, no backend/schema change** —
   `ConditionalConfig`, `run_conditional`, and the validator are untouched. Compiles to/from
   the existing single `expression: str` via `web/src/lib/condition-builder.ts` (pure,
   unit-tested — `rowsToExpression`/`expressionToRows`). True multi-branch ELIF was explicitly
   scoped out (would need a schema change, executor rewrite, canvas redesign).
5. Derived `has_active_schedule` field on `WorkflowOut` (batched lookup, same N+1-avoidance
   shape as `get_user_emails`) → a second "Scheduled"/"Webhook"/"Manual only" badge on
   `WorkflowListPage`, separate from the existing `is_active` badge. **Locked decision:
   `is_active` itself is untouched** — it stays the manual enqueue-gate boolean
   `app/workflows/enqueue.py` depends on; this is a purely additive, purely derived signal.
6. Trigger editing in edit mode: `TriggerConfigSheet`'s `readOnly` now only locks trigger
   *type* switching (manual/schedule/webhook), not an existing schedule's cron/timezone.
   `WorkflowBuilderPage`'s `afterSave` reconciles by PATCHing the schedule row the edit started
   from (`existingScheduleIdRef`) instead of minting a duplicate.
7. Cron builder UI: a Custom-expression/Preset tab toggle in `TriggerConfigSheet`. Preset mode
   (Hourly/Daily/Weekly, each with the relevant sub-controls) compiles to a plain cron string
   via `web/src/lib/cron-builder.ts` (pure, unit-tested, best-effort reverse-parse when
   re-opening an existing schedule that matches a preset shape).
8. Health panel stat grid: `grid-cols-4` → `grid-cols-5` (5 tiles were rendering with one
   orphaned on its own row).
9. Health panel "Upcoming schedules" section: tenant-wide list from item 2's endpoint, with
   pause/resume (reuses `useToggleSchedule`) and "Run now" (reuses `useTriggerRun`) per row.
10. `useTriggerRun`/`useToggleSchedule` refactored to take the workflow/schedule id via
    `mutate()` variables instead of a hook-creation-time argument — needed once a single list
    (health panel) has to act on many different workflows' schedules/runs from one hook
    instance. All existing call sites (`WorkflowDetailPage`, `WorkflowBuilderPage`) updated.
11. Step-config preload bug — **root-caused and fixed** (a screenshot repro pinned it: editing
    an existing HTTP step showed an empty URL field, Method showing "GET" only by coincidence
    since that's also the empty-config fallback default). Two rounds of static review had
    missed it by checking *whether* the resync mechanism existed, not *when* it ran: the outer
    `draft` state in `StepConfigSheet` was synced via `useEffect(() => setDraft(step?.config ??
    {}), [step])` — but effects run *after* the render commits, and the per-type sub-forms
    (`HttpForm` etc., keyed `key={step.id}`) mount and read their `useState` initializers
    *during* that same render, one tick before the effect has a chance to populate `draft`. A
    sub-form's `useState` initializer only ever runs once per mount, so it locks in that stale
    (often empty) snapshot permanently, even after the effect fires a moment later and updates
    the now-ignored `draft`. Fixed by switching to React's "adjust state during render"
    pattern — compare `step` against a `useRef` and call `setDraft`/etc. synchronously in the
    render body when it changed, which makes React discard and immediately re-render with the
    corrected draft before anything paints, instead of trailing one render behind.
12. Documentation: added a "Sandboxed expression evaluation" section to `docs/engine.md`
    (previously only written up in `Prompts/02-dag-engine.md`, not `docs/`) and fixed a stale
    cross-reference in `docs/ai-feature.md` that pointed at `docs/engine.md` for content that
    wasn't actually there.

## Decisions (locked, confirmed with the user before implementation)

- **Conditional UI**: structured builder, binary if/else, no backend change (see item 4).
- **`is_active` semantics**: untouched; a separate derived badge instead (see item 5).
- **SSRF hardening** (DNS-rebinding TOCTOU, redirect re-validation on `run_http`): explicitly
  out of scope for this branch — already a documented scope cut from branch 02. Only
  documentation added (item 12), no code change.

## Verification

- Backend: 131/131 pytest passing (`ruff check .` clean), including new tests for
  `next_fire_time` (pure, tz/DST-aware like the existing cron tests), the two new schedule
  endpoints, and `has_active_schedule`'s derivation.
- Frontend: 66/66 vitest passing (13 new for `cron-builder.ts`, 13 new for
  `condition-builder.ts`), typecheck clean, production build clean.
- `docker compose up -d --build` rebuilt all three app images (api/worker/web) with this
  branch's full changes; verified the two new schedule endpoints and `has_active_schedule`
  against real seeded data via direct API calls (no browser tool available in this
  environment — DB/API-level verification only, item 11's UI-level repro still needs the
  user's own browser).
- Compiled conditional-builder expressions spot-checked against the real `simpleeval`
  evaluator (`EvalWithCompoundTypes`) directly, confirming AND-chained multi-condition
  expressions evaluate correctly, not just that the compiler produces syntactically plausible
  strings.
