# 18 — Cursor Pagination + Row Actions

**Branch:** `feat/list-pagination-row-actions`
**Depends on:** 04 (workflow CRUD + cursor pagination contract), 06 (run history page), 08
(workflow list/detail role gating)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [docs/workflow-crud.md](../docs/workflow-crud.md)

## What

Wires the two list views (`WorkflowListPage`, `RunHistoryPage`) up to the backend's already-
existing keyset (cursor) pagination contract, which the frontend never fully consumed —
`WorkflowListPage` had no pagination UI at all (`limit: 50`, hard cap), and `RunHistoryPage`
only paginated forward ("Load more" replaced the page with no way back). Also adds a "..."
row-actions menu: rename/delete on the workflows list, delete on run history.

## Decisions (locked)

1. **Previous/Next only, no page-number jump.** The backend is keyset-cursor, not offset —
   there's no cheap way to jump to an arbitrary page N the way the shadcn `<Pagination>` demo
   (Radix-based, doesn't match this project's `@base-ui/react` anyway) shows. The shadcn
   "Icons Only" variant (just Previous/Next) is the honest analog for this backend.
2. **Delete run only for terminal-status runs.** `pending`/`running` runs can't be deleted —
   blocks deleting a run out from under the worker mid-execution. No such guard existed before
   because no delete-run endpoint existed before.
3. **Delete run permission: `Permission.WORKFLOW_WRITE` (editor + admin), not admin-only.**
   Follows the precedent `delete_version` already set (destructive but editor-allowed),
   deliberately looser than `delete_workflow`'s admin-only `WORKFLOW_DELETE`.
4. **Rename is UI-only, no new backend surface.** `PATCH /workflows/{id}` already accepts a
   name-only body (`{expected_lock_version, name}`) and already skips minting a new version
   when `dag_definition` is omitted — `useUpdateWorkflow` already exists and already
   invalidates the list query on success.
5. **`useCursorPagination` hook takes `next(cursor)` as a call-time argument, not a
   constructor prop** — avoids a circular dependency between "what cursor to fetch next" and
   "what the fetch just returned." `previous()` replays an already-seen cursor from local
   history rather than re-deriving it, so paging backward is free (already cached by
   react-query).

## Implementation

### Backend

| File | What |
|------|------|
| `backend/app/runs/router.py` | `DELETE /runs/{run_id}` — `Permission.WORKFLOW_WRITE`, `get_visible_run_or_404`, 409 on `pending`/`running` status, hard delete (`run_steps`/`execution_logs` already `ondelete="CASCADE"` on `runs.id` — no manual cascade needed) |

### Frontend

| File | What |
|------|------|
| `web/src/hooks/useCursorPagination.ts` | Pure pagination state hook — `{cursor, pageIndex, next(cursor), previous(), reset()}` |
| `web/src/components/CursorPagination.tsx` | Previous/Next icon-button pair, presentational |
| `web/src/components/ui/dropdown-menu.tsx` | New — wraps `@base-ui/react/menu`, mirrors `popover.tsx`/`tooltip.tsx`'s wrapping convention (not shadcn/Radix) |
| `web/src/hooks/useRuns.ts` | `useDeleteRun()` — mirrors `useDeleteWorkflow` exactly |
| `web/src/routes/WorkflowListPage.tsx` | `useCursorPagination`, `<CursorPagination>`, "..." menu (Rename dialog + delete `ConfirmDialog`), `limit: 50` → `20` |
| `web/src/routes/RunHistoryPage.tsx` | Replace forward-only cursor state + "Load more" with `useCursorPagination` + `<CursorPagination>`; "..." menu (delete `ConfirmDialog`, only shown for terminal-status rows) |

`HealthPanelPage.tsx`'s "Recent runs" card is deliberately untouched — fixed `limit: 8`
dashboard summary, not a browsing view.

## Tests required

- [ ] `useCursorPagination.test.ts`: `next()` advances and caches, `previous()` replays without
      needing a fresh cursor, `reset()` returns to page 1
- [ ] Backend integration: `delete_run` 409 on `running` status, 204 + cascade-verified
      steps/logs gone on `succeeded` status, 404 cross-tenant, 403 viewer-role

## Verification

- [ ] `uv run pytest -q` (backend), `npm run typecheck` / `npm run test -- --run` / `npm run
      build` (frontend) all pass
- [ ] Manual: seed enough workflows/runs to exceed one page, click Next/Previous on both list
      pages, confirm Previous is disabled on page 1
- [ ] Manual: rename a workflow from its row menu, confirm no new version is minted
- [ ] Manual: delete a workflow and a terminal-status run from their row menus
- [ ] Manual: confirm a `running`-status run has no delete option in its row menu
